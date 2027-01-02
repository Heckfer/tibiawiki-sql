import datetime
import unittest

from tests import load_resource
from tibiawikisql.api import Article
from tibiawikisql.errors import TemplateNotFoundError
from tibiawikisql.models import HuntingPlace
from tibiawikisql.parsers import HuntingPlaceParser


def parse(content: str) -> HuntingPlace:
    article = Article(
        article_id=1,
        title="Hunting Place",
        timestamp=datetime.datetime.fromisoformat("2024-01-01T00:00:00+00:00"),
        content=content,
    )
    return HuntingPlaceParser.from_article(article)


def parse_resource(name: str) -> HuntingPlace:
    content = load_resource(name)
    return parse(content)


def get_position(place: HuntingPlace) -> tuple[int | None, int | None, int | None]:
    return place.x, place.y, place.z


def get_creature_names(place: HuntingPlace) -> list[str]:
    return [creature.creature_title for creature in place.creatures]


class TestHuntingPlaceParser(unittest.TestCase):
    def test_coordinates_first(self):
        place = parse_resource("content_hunting_place.txt")

        self.assertEqual("Ghostlands", place.name)
        self.assertEqual("Carlin", place.city)
        self.assertEqual("West of Carlin, here.", place.location)
        self.assertEqual("6.2", place.version)
        self.assertEqual("active", place.status)
        self.assertEqual((32202, 31822, 7), get_position(place))

    def test_label_first(self):
        place = parse_resource("content_hunting_place_label_first.txt")

        self.assertEqual((33893, 32714, 8), get_position(place))
        self.assertEqual("Under Emerald Gardens, here.", place.location)

    def test_named_coordinates(self):
        place = parse("{{Infobox Hunt|name=A|location={{Mapper Coords|text=north|z=7|y=124.78|x=125.202}}}}")

        self.assertEqual((32202, 31822, 7), get_position(place))
        self.assertEqual("north", place.location)

    def test_position_only_in_body(self):
        place = parse_resource("content_hunting_place_position_in_body.txt")

        self.assertEqual((32094, 32137, 7), get_position(place))
        self.assertEqual("North of Rookgaard", place.location)

    def test_location_position_has_priority_over_body(self):
        place = parse(
            "{{Mapper Coords|125.94|125.137|7|4}}"
            "{{Infobox Hunt|name=A|location={{Mapper Coords|125.202|124.78|7|3}}}}",
        )

        self.assertEqual((32202, 31822, 7), get_position(place))

    def test_invalid_positions_are_skipped(self):
        invalid_positions = (
            "{{Mapper Coords|?|124.78|7}}",
            "{{Mapper Coords|125.202||7}}",
            "{{Mapper Coords|125.202|124.78}}",
            "{{Mapper Coords|125.202|124.78|16}}",
            "{{Mapper Coords|123.255|124.78|7}}",
            "{{Mapper Coords|125.202|129.0|7}}",
        )
        for invalid_position in invalid_positions:
            with self.subTest(invalid_position):
                infobox = f"{{{{Infobox Hunt|name=A|location={invalid_position}}}}}"

                place_without_position = parse(infobox)
                place_with_position = parse(infobox + "{{Mapper Coords|125.94|125.137|7|4}}")

                self.assertEqual((None, None, None), get_position(place_without_position))
                self.assertEqual((32094, 32137, 7), get_position(place_with_position))

    def test_no_position(self):
        place = parse_resource("content_hunting_place_no_position.txt")

        self.assertEqual("Pits of Inferno Levers", place.name)
        self.assertEqual((None, None, None), get_position(place))

    def test_infobox_in_onlyinclude(self):
        place = parse_resource("content_hunting_place_onlyinclude.txt")

        self.assertEqual("The Cave", place.name)
        self.assertEqual((32534, 31629, 7), get_position(place))
        self.assertEqual(8, len(place.creatures))

    def test_no_infobox(self):
        with self.assertRaises(TemplateNotFoundError):
            parse("{{CreatureList|Rat}}")

    def test_several_creature_lists_without_duplicates(self):
        place = parse_resource("content_hunting_place.txt")

        names = get_creature_names(place)
        sort_orders = [creature.sort_order for creature in place.creatures]
        self.assertEqual(["Ghoul", "Rat", "Cave Rat", "Bat"], names[:4])
        self.assertEqual(17, len(names))
        self.assertEqual(17, len(set(names)))
        self.assertEqual(list(range(17)), sort_orders)

    def test_nested_creature_list(self):
        place = parse("{{Infobox Hunt|name=A}}{{Spoiler|{{CreatureList|type=List|caption=Wolf|Rat|Bat}}}}")

        self.assertEqual(["Rat", "Bat"], get_creature_names(place))

    def test_comment_and_underscore_in_creature_name(self):
        place = parse_resource("content_hunting_place_comment_in_name.txt")

        names = get_creature_names(place)
        self.assertEqual(["Bonebeast", "Cobra", "Scorpion", "Ghost", "Crypt Shambler", "Demon Skeleton"], names[:6])

    def test_image_creature_missing_from_lists(self):
        place = parse("{{Infobox Hunt|name=A|image=Cave_Rat}}{{CreatureList|Rat|rat|Bat}}")

        self.assertEqual(["Cave Rat", "Rat", "Bat"], get_creature_names(place))

    def test_requirements(self):
        place = parse_resource("content_hunting_place.txt")

        requirements = [
            (r.area_order, r.area_name, r.vocation, r.level, r.attack_skill, r.defense_skill, r.magic_level, r.notes)
            for r in place.requirements
        ]
        self.assertEqual(
            [
                (0, None, "knight", 20, 40, 40, None, None),
                (0, None, "paladin", 20, 40, None, None, None),
                (0, None, "mage", 13, None, None, None, None),
            ],
            requirements,
        )

    def test_requirements_of_other_areas(self):
        place = parse(
            "{{Infobox Hunt|name=A|lvlknights=20|lowerlevels={{Infobox Hunt Skills|areaname=For [[Demon]]s"
            "|lvlknights=100|lvlmonks=90|skmonks=80|defmonks=30}}{{Infobox_Hunt Skills|areaname=Top|lvlmages=50}}}}",
        )

        requirements = [(r.area_order, r.area_name, r.vocation, r.level) for r in place.requirements]
        self.assertEqual(
            [
                (0, None, "knight", 20),
                (1, "For Demons", "knight", 100),
                (1, "For Demons", "monk", 90),
                (2, "Top", "mage", 50),
            ],
            requirements,
        )
        monk = place.requirements[2]
        self.assertEqual((80, None, 30), (monk.attack_skill, monk.defense_skill, monk.magic_level))

    def test_requirements_that_are_not_numbers(self):
        place = parse(
            "{{Infobox Hunt|name=A|lvlknights=60+|skknights=95 ([[Fire Damage|Fire]])|lvlpaladins=?|defpaladins=--"
            "|lvlmages=70|defmages=Death}}",
        )

        knight, mage = place.requirements
        self.assertEqual((60, 95), (knight.level, knight.attack_skill))
        self.assertEqual("Level: 60+; Attack skill: 95 (Fire)", knight.notes)
        self.assertEqual((70, None), (mage.level, mage.defense_skill))
        self.assertEqual("Defense skill: Death", mage.notes)

    def test_ratings(self):
        cases = (
            ("", "", None, None),
            ("Unknown", "", None, None),
            ("very good", "", 5, None),
            ("", "2", 2, None),
            ("Good", "4", 4, None),
            ("Good", "2", 2, "Good"),
            ("60k+", "4", 4, "60k+"),
            ("Varies", "", None, "Varies"),
            ("Bad", "Bad", 2, None),
        )
        for text, stars, rating, note in cases:
            with self.subTest(text=text, stars=stars):
                place = parse(f"{{{{Infobox Hunt|name=A|exp={text}|expstar={stars}|loot={text}|lootstar={stars}}}}}")

                self.assertEqual((rating, note), (place.experience_rating, place.experience_note))
                self.assertEqual((rating, note), (place.loot_rating, place.loot_note))

    def test_loot_and_images(self):
        place = parse(
            "{{Infobox Hunt|name=A|bestloot=Wolf_Trophy|bestloot2=|bestloot3=Rope|map=Map_1.png|map2=map 2.gif}}",
        )

        self.assertEqual(["Wolf Trophy", "Rope"], [item.item_title for item in place.loot])
        self.assertEqual(["Map 1.png", "Map 2.gif"], [image.name for image in place.images])
