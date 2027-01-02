from sqlite3 import Connection, Cursor
from typing import Any

from pydantic import Field
from typing_extensions import Self

from tibiawikisql.api import WikiEntry
from tibiawikisql.models.base import RowModel, WithStatus, WithVersion
from tibiawikisql.schema import HuntingPlaceCreatureTable, HuntingPlaceTable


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
    creatures: list[HuntingPlaceCreature] = Field(default_factory=list)
    """The creatures found in the hunting place, starting with the one that represents it.

    They are not saved by `insert`, as their names have to be resolved first.
    See [tibiawikisql.tasks.hunting_place_creatures][]."""

    @classmethod
    def get_one_by_field(cls, conn: Connection | Cursor, field: str, value: Any, use_like: bool = False) -> Self | None:
        """Get a single hunting place matching the field's value, with its creatures.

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
        return hunting_place
