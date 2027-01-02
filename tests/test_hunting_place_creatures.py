import datetime
import sqlite3
import unittest
from unittest.mock import Mock, patch

from tibiawikisql import generation, schema
from tibiawikisql.api import Article, WikiEntry
from tibiawikisql.models import HuntingPlace

TIMESTAMP = datetime.datetime.fromisoformat("2024-01-01T00:00:00+00:00")
CREATURES = {1: "Rat", 2: "Demon (Goblin)", 3: "Bonebeast"}
HUNTING_PLACE_ID = 10


class TestHuntingPlaceCreatures(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        schema.create_tables(self.conn)
        for article_id, title in CREATURES.items():
            schema.CreatureTable.insert(self.conn, article_id=article_id, title=title, timestamp=TIMESTAMP)

    def generate(self, content: str, redirects: dict[str, str]) -> tuple[Mock, str]:
        entry = WikiEntry(article_id=HUNTING_PLACE_ID, title="Cellar", timestamp=TIMESTAMP)
        article = Article(**entry.model_dump(exclude={"url"}), content=content)
        creatures_map = {title.lower(): article_id for article_id, title in CREATURES.items()}
        data_store = {"hunting_places": [entry], "creatures_map": creatures_map}
        enabled_categories = {"hunting_places", "creatures"}
        wiki_client = Mock()
        wiki_client.get_articles.return_value = iter([article])
        wiki_client.get_redirects.return_value = redirects
        with (
            patch.object(generation, "wiki_client", wiki_client),
            patch.object(generation.click, "echo") as echo,
        ):
            generation.parse_articles(self.conn, data_store, {"hunting_places"})
            generation.run_post_tasks(self.conn, data_store, enabled_categories, {"images", "loot_statistics"})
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

    def test_category_requires_creatures(self):
        enabled, auto_skipped = generation.resolve_enabled_categories({"creatures"})

        self.assertNotIn("hunting_places", enabled)
        self.assertEqual({"creatures"}, auto_skipped["hunting_places"])
