"""Parser for hunting places."""
from __future__ import annotations

import html
import re
from typing import TYPE_CHECKING, Any, ClassVar

import mwparserfromhell

from tibiawikisql.errors import TemplateNotFoundError
from tibiawikisql.models.hunting_place import (
    HuntingPlace,
    HuntingPlaceCreature,
    HuntingPlaceImage,
    HuntingPlaceLoot,
    HuntingPlaceRequirement,
)
from tibiawikisql.parsers.base import AttributeParser, BaseParser
from tibiawikisql.schema import HuntingPlaceTable
from tibiawikisql.utils import clean_links, convert_tibiawiki_position, find_template, find_templates, strip_code
from tibiawikisql.walkthrough import normalize_file_name, normalize_title

if TYPE_CHECKING:
    from collections.abc import Iterable

    from mwparserfromhell.nodes import Template

    from tibiawikisql.api import Article

POSITION_TEMPLATE = "Mapper Coords"
CREATURES_TEMPLATE = "CreatureList"
DEFAULT_POSITION_TEXT = "here"
"""The text displayed by the wiki for positions without one."""

REQUIREMENTS_TEMPLATE = "Infobox Hunt Skills"
REQUIREMENT_PARAMETERS = {
    "knight": {"level": ("lvlknights",), "attack_skill": ("skknights",), "defense_skill": ("defknights",)},
    "paladin": {"level": ("lvlpaladins",), "attack_skill": ("skpaladins",), "defense_skill": ("defpaladins",)},
    "mage": {"level": ("lvlmages",), "magic_level": ("skmages",), "defense_skill": ("defmages",)},
    "monk": {
        "level": ("lvlmonks", "lvlmonk"),
        "attack_skill": ("skmonks", "skmonk"),
        "magic_level": ("defmonks", "mlmonk"),
    },
}
"""The parameters with the requirements of every vocation."""

LOOT_PARAMETERS = ("bestloot", "bestloot2", "bestloot3", "bestloot4", "bestloot5")
IMAGE_PARAMETERS = ("map", "map2", "map3", "map4")
RATINGS = ("very bad", "bad", "average", "good", "very good")
UNKNOWN_VALUES = ("", "?", "--", "unknown")

number_pattern = re.compile(r"\d+")

VALID_X = range(31744, 34304)
VALID_Y = range(30976, 33024)
VALID_Z = range(16)


def get_parameter(template: Template, *names: str) -> str:
    """Get the plain text of the first of these parameters that has a value, or an empty string."""
    for name in names:
        if template.has(name, ignore_empty=True):
            return strip_code(template.get(name))
    return ""


def parse_position(template: Template) -> tuple[int, int, int] | None:
    """Get the coordinates in a `Mapper Coords` template, or `None` if they are not a valid position."""
    x = convert_tibiawiki_position(get_parameter(template, "x", "1"))
    y = convert_tibiawiki_position(get_parameter(template, "y", "2"))
    z = get_parameter(template, "z", "3")
    if x not in VALID_X or y not in VALID_Y or not z.isdecimal() or int(z) not in VALID_Z:
        return None
    return x, y, int(z)


def find_position(content: str) -> tuple[int, int, int] | None:
    """Get the first valid position in the content, if there is any."""
    positions = map(parse_position, find_templates(content, POSITION_TEMPLATE, recursive=True))
    return next(filter(None, positions), None)


def parse_location(value: str) -> str | None:
    """Get the plain text of a location, keeping only the displayed text of its positions."""
    wikicode = mwparserfromhell.parse(value)
    for template in list(find_templates(wikicode, POSITION_TEMPLATE, recursive=True)):
        wikicode.replace(template, get_parameter(template, "text") or DEFAULT_POSITION_TEXT)
    return clean_links(str(wikicode)) or None


def find_creature_names(content: str) -> list[str]:
    """Get the names in every creature list of the content, in order."""
    return [
        normalize_title(strip_code(param))
        for template in find_templates(content, CREATURES_TEMPLATE, recursive=True)
        for param in template.params
        if not param.showkey
    ]


def parse_rating(text: str, stars: str) -> tuple[int | None, str | None]:
    """Get a rating from 1 to 5, and the text of the article if it is not the same as the rating.

    Like in the wiki, the stars have priority over the text.
    """
    text = clean_links(text)
    stars = stars.strip()
    label = text.lower()
    rating = RATINGS.index(label) + 1 if label in RATINGS else None
    if stars in ("1", "2", "3", "4", "5"):
        rating = int(stars)
    if label in UNKNOWN_VALUES or label == str(rating) or (rating and label == RATINGS[rating - 1]):
        return rating, None
    return rating, text


def parse_requirements(template: Template, hunting_place_id: int, area_order: int) -> list[HuntingPlaceRequirement]:
    """Get the requirements of every vocation that has any in a template."""
    area_name = clean_links(str(template.get("areaname").value)) if template.has("areaname") else None
    requirements = []
    for vocation, parameters in REQUIREMENT_PARAMETERS.items():
        values = {}
        notes = []
        for field, names in parameters.items():
            text = get_requirement_text(template, names)
            if text.lower() in UNKNOWN_VALUES:
                continue
            number = number_pattern.search(text)
            if number:
                values[field] = int(number.group())
            if not text.isdecimal():
                notes.append(f"{field.replace('_', ' ').capitalize()}: {text}")
        if not values and not notes:
            continue
        requirements.append(HuntingPlaceRequirement(
            hunting_place_id=hunting_place_id,
            area_order=area_order,
            area_name=area_name or None,
            vocation=vocation,
            notes="; ".join(notes) or None,
            **values,
        ))
    return requirements


def get_requirement_text(template: Template, names: Iterable[str]) -> str:
    """Get the plain text of a requirement, or an empty string if it has none or contains other templates."""
    for name in names:
        if template.has(name, ignore_empty=True) and not template.get(name).value.filter_templates():
            return strip_code(template.get(name))
    return ""


def get_unique_names(names: Iterable[str]) -> list[str]:
    """Get the names that are not empty, without case-insensitive duplicates."""
    unique_names: dict[str, str] = {}
    for name in filter(None, names):
        unique_names.setdefault(name.lower(), name)
    return list(unique_names.values())


class HuntingPlaceParser(BaseParser):
    """Parser for hunting places."""

    model = HuntingPlace
    table = HuntingPlaceTable
    template_name = "Infobox_Hunt"
    attribute_map: ClassVar = {
        "name": AttributeParser.optional("name", html.unescape),
        "city": AttributeParser.optional("city", clean_links),
        "location": AttributeParser.optional("location", parse_location),
        "version": AttributeParser.optional("implemented"),
        "status": AttributeParser.status(),
    }

    @classmethod
    def parse_attributes(cls, article: Article) -> dict[str, Any]:
        """Parse the attributes of an article into a mapping.

        The infobox is searched at any depth, because some articles wrap it in `<onlyinclude>`.

        Args:
            article: The article to extract the data from.

        Returns:
            A dictionary containing the parsed attribute values.

        Raises:
            TemplateNotFoundError: If the article has no infobox.

        """
        infobox = find_template(article.content, cls.template_name, recursive=True)
        if infobox is None:
            raise TemplateNotFoundError(article, cls)
        row = super().parse_attributes(article.model_copy(update={"content": str(infobox)}))
        raw_attributes = row["_raw_attributes"]
        position = find_position(raw_attributes.get("location", "")) or find_position(article.content)
        if position:
            row["x"], row["y"], row["z"] = position
        row["experience_rating"], row["experience_note"] = parse_rating(
            raw_attributes.get("exp", ""), raw_attributes.get("expstar", ""),
        )
        row["loot_rating"], row["loot_note"] = parse_rating(
            raw_attributes.get("loot", ""), raw_attributes.get("lootstar", ""),
        )
        areas = [infobox, *find_templates(str(infobox), REQUIREMENTS_TEMPLATE, recursive=True)]
        row["requirements"] = [
            requirement
            for i, area in enumerate(areas)
            for requirement in parse_requirements(area, article.article_id, i)
        ]
        main_creature = normalize_title(get_parameter(infobox, "image"))
        creature_names = get_unique_names([main_creature, *find_creature_names(article.content)])
        row["creatures"] = [
            HuntingPlaceCreature(hunting_place_id=article.article_id, creature_title=name, sort_order=i)
            for i, name in enumerate(creature_names)
        ]
        item_names = get_unique_names(normalize_title(get_parameter(infobox, name)) for name in LOOT_PARAMETERS)
        row["loot"] = [
            HuntingPlaceLoot(hunting_place_id=article.article_id, item_title=name, sort_order=i)
            for i, name in enumerate(item_names)
        ]
        file_names = get_unique_names(normalize_file_name(get_parameter(infobox, name)) for name in IMAGE_PARAMETERS)
        row["images"] = [
            HuntingPlaceImage(hunting_place_id=article.article_id, name=name, sort_order=i)
            for i, name in enumerate(file_names)
        ]
        return row
