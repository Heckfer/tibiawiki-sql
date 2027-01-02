from sqlite3 import Connection, Cursor
from typing import Any

from pydantic import Field
from typing_extensions import Self

from tibiawikisql.api import WikiEntry
from tibiawikisql.models.base import RowModel, WithStatus, WithVersion
from tibiawikisql.schema import (
    HuntingPlaceCreatureTable,
    HuntingPlaceImageTable,
    HuntingPlaceLootTable,
    HuntingPlaceRequirementTable,
    HuntingPlaceTable,
)


class HuntingPlaceCreature(RowModel, table=HuntingPlaceCreatureTable):
    """A creature found in a hunting place."""

    hunting_place_id: int
    """The article id of the hunting place."""
    creature_id: int | None = None
    """The article id of the creature. Unknown until the name used in the article is resolved."""
    creature_title: str
    """The title of the creature."""
    sort_order: int
    """The position of the creature in the hunting place's list, starting at 0."""


class HuntingPlaceLoot(RowModel, table=HuntingPlaceLootTable):
    """A notable item dropped in a hunting place."""

    hunting_place_id: int
    """The article id of the hunting place."""
    item_id: int | None = None
    """The article id of the item. Unknown until the name used in the article is resolved."""
    item_title: str
    """The title of the item."""
    sort_order: int
    """The position of the item in the hunting place's list, starting at 0."""


class HuntingPlaceRequirement(RowModel, table=HuntingPlaceRequirementTable):
    """The recommended level and skills for a vocation."""

    hunting_place_id: int
    """The article id of the hunting place."""
    area_order: int
    """The position of the area in the article. The hunting place as a whole is 0."""
    area_name: str | None = None
    """The part of the hunting place this applies to, if it has a name."""
    vocation: str
    """The vocation: `knight`, `paladin`, `mage` or `monk`."""
    level: int | None = None
    """The recommended level."""
    attack_skill: int | None = None
    """The recommended weapon skill. For paladins it is distance fighting, and for monks, fist fighting."""
    defense_skill: int | None = None
    """The recommended shielding."""
    magic_level: int | None = None
    """The recommended magic level."""
    notes: str | None = None
    """The values that are more than a number, as written in the article."""


class HuntingPlaceImage(RowModel, table=HuntingPlaceImageTable):
    """A map or picture of a hunting place."""

    hunting_place_id: int
    """The article id of the hunting place."""
    sort_order: int
    """The position of the image in the article, starting at 0."""
    name: str
    """The name of the file."""
    url: str | None = None
    """The URL to the page of the file, with its authors and license."""
    file_url: str | None = None
    """The URL to the image."""
    image: bytes | None = Field(None, exclude=True)
    """The bytes of the image, if they were downloaded."""


class HuntingPlace(WikiEntry, WithStatus, WithVersion, RowModel, table=HuntingPlaceTable):
    """Represents a place where creatures can be hunted."""

    name: str | None
    """The name of the hunting place."""
    city: str | None
    """The city closest to the hunting place."""
    location: str | None
    """A description of where the hunting place is."""
    x: int | None = None
    """The X coordinate of the hunting place. If a coordinate is unknown, all of them are."""
    y: int | None = None
    """The Y coordinate of the hunting place."""
    z: int | None = None
    """The Z coordinate of the hunting place."""
    experience_rating: int | None = None
    """How good the experience is, from 1 (very bad) to 5 (very good)."""
    experience_note: str | None = None
    """What the article says about the experience, if it is not the same as the rating."""
    loot_rating: int | None = None
    """How good the loot is, from 1 (very bad) to 5 (very good)."""
    loot_note: str | None = None
    """What the article says about the loot, if it is not the same as the rating."""
    requirements: list[HuntingPlaceRequirement] = Field(default_factory=list)
    """The recommended level and skills of every vocation."""
    creatures: list[HuntingPlaceCreature] = Field(default_factory=list)
    """The creatures found in the hunting place, starting with the one that represents it.

    Creatures, loot and images are not saved by `insert`, as their names have to be resolved first.
    See [tibiawikisql.tasks.hunting_places][]."""
    loot: list[HuntingPlaceLoot] = Field(default_factory=list)
    """The notable items dropped in the hunting place."""
    images: list[HuntingPlaceImage] = Field(default_factory=list)
    """The maps and pictures of the hunting place."""

    def insert(self, conn: Connection | Cursor) -> None:
        """Insert the hunting place and its requirements.

        Args:
            conn: A cursor or connection to the database.

        """
        super().insert(conn)
        for requirement in self.requirements:
            requirement.insert(conn)

    @classmethod
    def get_one_by_field(cls, conn: Connection | Cursor, field: str, value: Any, use_like: bool = False) -> Self | None:
        """Get a single hunting place matching the field's value, with its related entries.

        Args:
            conn: A connection or cursor of the database.
            field: The field to filter with.
            value: The value to look for.
            use_like: Whether to use ``LIKE`` as a comparator instead of ``=``.

        Returns:
            The object found, or ``None`` if no entries match.

        """
        hunting_place: Self | None = super().get_one_by_field(conn, field, value, use_like)
        if hunting_place is None:
            return None
        rows = HuntingPlaceCreatureTable.get_list_by_hunting_place_id(conn, hunting_place.article_id)
        hunting_place.creatures = [HuntingPlaceCreature.from_row(row) for row in rows]
        rows = HuntingPlaceLootTable.get_list_by_hunting_place_id(conn, hunting_place.article_id)
        hunting_place.loot = [HuntingPlaceLoot.from_row(row) for row in rows]
        hunting_place.requirements = HuntingPlaceRequirement.get_list_by_field(
            conn, "hunting_place_id", hunting_place.article_id, sort_by="area_order",
        )
        hunting_place.images = HuntingPlaceImage.get_list_by_field(
            conn, "hunting_place_id", hunting_place.article_id, sort_by="sort_order",
        )
        return hunting_place
