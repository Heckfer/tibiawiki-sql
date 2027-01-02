"""Parser for hunting places."""
from __future__ import annotations

import html
from typing import TYPE_CHECKING, Any, ClassVar

import mwparserfromhell

from tibiawikisql.errors import TemplateNotFoundError
from tibiawikisql.models.hunting_place import HuntingPlace, HuntingPlaceCreature
from tibiawikisql.parsers.base import AttributeParser, BaseParser
from tibiawikisql.schema import HuntingPlaceTable
from tibiawikisql.utils import clean_links, convert_tibiawiki_position, find_template, find_templates, strip_code
from tibiawikisql.walkthrough import normalize_title

if TYPE_CHECKING:
    from mwparserfromhell.nodes import Template

    from tibiawikisql.api import Article

POSITION_TEMPLATE = "Mapper Coords"
CREATURES_TEMPLATE = "CreatureList"
DEFAULT_POSITION_TEXT = "here"
"""The text displayed by the wiki for positions without one."""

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
        main_creature = normalize_title(strip_code(mwparserfromhell.parse(raw_attributes.get("image", ""))))
        row["creatures"] = cls._build_creatures(article, [main_creature, *find_creature_names(article.content)])
        return row

    @classmethod
    def _build_creatures(cls, article: Article, names: list[str]) -> list[HuntingPlaceCreature]:
        unique_names: dict[str, str] = {}
        for name in filter(None, names):
            unique_names.setdefault(name.lower(), name)
        return [
            HuntingPlaceCreature(hunting_place_id=article.article_id, creature_title=name, sort_order=i)
            for i, name in enumerate(unique_names.values())
        ]
