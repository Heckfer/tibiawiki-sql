import datetime
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from tibiawikisql import generation, schema
from tibiawikisql.api import Article, Image, WikiEntry
from tibiawikisql.models import HuntingPlace, HuntingPlaceImage
from tibiawikisql.tasks import hunting_places as hunting_place_tasks

TIMESTAMP = datetime.datetime.fromisoformat("2024-01-01T00:00:00+00:00")
CREATURES = {1: "Rat", 2: "Demon (Goblin)", 3: "Bonebeast"}
ITEMS = {20: "Rope", 21: "Wolf Trophy"}
HUNTING_PLACE_ID = 10
MAP = Image(article_id=30, title="File:Cellar Map.png", timestamp=TIMESTAMP, file_url="https://map?cb=1")


class TestHuntingPlaces(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        schema.create_tables(self.conn)
        for article_id, title in CREATURES.items():
            schema.CreatureTable.insert(self.conn, article_id=article_id, title=title, timestamp=TIMESTAMP)
        for article_id, title in ITEMS.items():
            schema.ItemTable.insert(self.conn, article_id=article_id, title=title, timestamp=TIMESTAMP)

    def generate(self, content: str, redirects: dict[str, str]) -> tuple[Mock, str]:
        entry = WikiEntry(article_id=HUNTING_PLACE_ID, title="Cellar", timestamp=TIMESTAMP)
        article = Article(**entry.model_dump(exclude={"url"}), content=content)
        creatures_map = {title.lower(): article_id for article_id, title in CREATURES.items()}
        items_map = {title.lower(): article_id for article_id, title in ITEMS.items()}
        data_store = {"hunting_places": [entry], "creatures_map": creatures_map, "items_map": items_map}
        enabled_categories = {"hunting_places", "creatures", "items"}
        skipped_tasks = {"images", "hunting_place_images", "loot_statistics", "item_proficiency_perks"}
        wiki_client = Mock()
        wiki_client.get_articles.return_value = iter([article])
        wiki_client.get_redirects.return_value = redirects
        with (
            patch.object(generation, "wiki_client", wiki_client),
            patch.object(generation.click, "echo") as echo,
        ):
            generation.parse_articles(self.conn, data_store, {"hunting_places"})
            generation.run_post_tasks(self.conn, data_store, enabled_categories, skipped_tasks)
        output = "\n".join(call.args[0] for call in echo.call_args_list)
        return wiki_client, output

    def get_creatures(self) -> list[tuple[int, str]]:
        place = HuntingPlace.get_by_title(self.conn, "Cellar")
        return [(creature.sort_order, creature.creature_title) for creature in place.creatures]

    def test_redirects_are_resolved_without_duplicates(self):
        wiki_client, output = self.generate(
            "{{Infobox Hunt|name=Cellar|image=Bone Beast}}{{CreatureList|RAT|Demongoblin|Bonebeast}}",
            {"Demongoblin": "Demon (Goblin)", "Bone Beast": "Bonebeast"},
        )

        wiki_client.get_redirects.assert_called_once_with(["Bone Beast", "Demongoblin"])
        creatures = self.get_creatures()
        self.assertEqual([(0, "Bonebeast"), (1, "Rat"), (2, "Demon (Goblin)")], creatures)
        self.assertNotIn("Could not find", output)

    def test_unresolved_names_are_reported(self):
        _, output = self.generate(
            "{{Infobox Hunt|name=Cellar|image=Rottin Wood}}{{CreatureList|Unknown|Renamed|Rat}}",
            {"Renamed": "Not a Creature"},
        )

        creatures = self.get_creatures()
        self.assertEqual([(0, "Rat")], creatures)
        self.assertIn("Could not find 3 creatures", output)
        for name in ("Rottin Wood", "Unknown", "Renamed"):
            self.assertIn(name, output)

    def test_no_redirects_requested_when_all_names_are_titles(self):
        wiki_client, _ = self.generate("{{Infobox Hunt|name=Cellar}}{{CreatureList|Rat}}", {})

        wiki_client.get_redirects.assert_not_called()

    def test_foreign_keys_and_uniqueness(self):
        self.generate("{{Infobox Hunt|name=Cellar}}{{CreatureList|Rat|Bonebeast}}", {})

        violations = self.conn.execute("PRAGMA foreign_key_check(hunting_place_creature)").fetchall()
        self.assertEqual([], violations)
        with self.assertRaises(sqlite3.IntegrityError):
            schema.HuntingPlaceCreatureTable.insert(
                self.conn, hunting_place_id=HUNTING_PLACE_ID, creature_id=1, sort_order=5,
            )

    def test_requirements_are_saved(self):
        self.generate("{{Infobox Hunt|name=Cellar|lvlknights=20|skknights=40|lvlmages=13|defmages=Fire}}", {})

        place = HuntingPlace.get_by_title(self.conn, "Cellar")
        requirements = [(r.area_order, r.vocation, r.level, r.attack_skill, r.notes) for r in place.requirements]
        self.assertCountEqual(
            [(0, "knight", 20, 40, None), (0, "mage", 13, None, "Defense skill: Fire")],
            requirements,
        )

    def test_loot_is_resolved(self):
        _, output = self.generate(
            "{{Infobox Hunt|name=Cellar|bestloot=Wolf_Trophy|bestloot2=Old Rope|bestloot3=rope|bestloot4=Nothing}}",
            {"Old Rope": "Rope"},
        )

        place = HuntingPlace.get_by_title(self.conn, "Cellar")
        loot = [(item.sort_order, item.item_id, item.item_title) for item in place.loot]
        self.assertEqual([(0, 21, "Wolf Trophy"), (1, 20, "Rope")], loot)
        self.assertIn("Could not find 1 items", output)
        self.assertIn("Nothing", output)

    def test_images_are_not_saved_by_default(self):
        wiki_client, _ = self.generate("{{Infobox Hunt|name=Cellar|map=Cellar Map.png}}", {})

        wiki_client.get_images_info.assert_not_called()
        self.assertEqual([], HuntingPlace.get_by_title(self.conn, "Cellar").images)

    def test_images_are_downloaded_once_and_shared(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        places = [
            HuntingPlace(
                article_id=place_id,
                title=f"Cellar {place_id}",
                timestamp=TIMESTAMP,
                name="Cellar",
                city=None,
                location=None,
                version=None,
                status="active",
                images=[
                    HuntingPlaceImage(hunting_place_id=place_id, sort_order=0, name="Missing.png"),
                    HuntingPlaceImage(hunting_place_id=place_id, sort_order=1, name=MAP.file_name),
                ],
            )
            for place_id in (1, 2)
        ]
        wiki_client = Mock()
        wiki_client.get_images_info.return_value = iter([MAP, None])
        session = Mock()
        session.get.return_value.content = b"image"
        echo = Mock()

        with patch("tibiawikisql.tasks.images.requests.Session", return_value=session):
            hunting_place_tasks.generate_hunting_place_images(
                self.conn,
                {"hunting_places_entries": places},
                wiki_client=wiki_client,
                progress_bar=generation.progress_bar,
                timed=generation.timed,
                echo=echo,
            )

        session.get.assert_called_once_with("https://map?cb=1")
        rows = self.conn.execute("SELECT hunting_place_id, sort_order, name, image FROM hunting_place_image").fetchall()
        self.assertEqual([(1, 1, "Cellar Map.png", b"image"), (2, 1, "Cellar Map.png", b"image")], rows)
        output = "\n".join(call.args[0] for call in echo.call_args_list)
        self.assertIn("Could not find 1 images", output)
        self.assertIn("Missing.png", output)

    def test_category_requires_creatures(self):
        enabled, auto_skipped = generation.resolve_enabled_categories({"creatures"})

        self.assertNotIn("hunting_places", enabled)
        self.assertEqual({"creatures"}, auto_skipped["hunting_places"])
