"""Task for linking hunting places to their creatures."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

from colorama import Fore, Style

from tibiawikisql.schema import HuntingPlaceCreatureTable

if TYPE_CHECKING:
    import sqlite3

    from tibiawikisql.models.hunting_place import HuntingPlace


def resolve_creatures(names: set[str], creature_ids: dict[str, int], wiki_client: Any) -> dict[str, int]:
    """Get the article ID of every creature name that is in the database, following redirects.

    Args:
        names: The names to resolve.
        creature_ids: The article IDs of the creatures in the database by their lowercase title.
        wiki_client: The client used to look for redirects.

    Returns:
        A mapping of names to article IDs, without the names that could not be resolved.

    """
    resolved = {name: creature_ids[name.lower()] for name in names if name.lower() in creature_ids}
    pending = sorted(names - resolved.keys())
    if not pending:
        return resolved
    for name, target in wiki_client.get_redirects(pending).items():
        creature_id = creature_ids.get(target.lower())
        if creature_id is not None:
            resolved[name] = creature_id
    return resolved


def generate_hunting_place_creatures(
    conn: sqlite3.Connection,
    data_store: dict[str, Any],
    *,
    wiki_client: Any,
    timed: Any,
    echo: Any,
) -> None:
    """Save the creatures of every hunting place, resolving the names used in the articles."""
    hunting_places: list[HuntingPlace] = data_store["hunting_places_entries"]
    names = {creature.creature_title for place in hunting_places for creature in place.creatures}
    saved = 0
    with timed() as t, conn:
        resolved = resolve_creatures(names, data_store["creatures_map"], wiki_client)
        for place in hunting_places:
            found = (resolved.get(creature.creature_title) for creature in place.creatures)
            creature_ids = dict.fromkeys(creature_id for creature_id in found if creature_id is not None)
            for sort_order, creature_id in enumerate(creature_ids):
                HuntingPlaceCreatureTable.insert(
                    conn,
                    hunting_place_id=place.article_id,
                    creature_id=creature_id,
                    sort_order=sort_order,
                )
            saved += len(creature_ids)
    unresolved = sorted(names - resolved.keys())
    if unresolved:
        echo(f"{Fore.RED}Could not find {len(unresolved):,} creatures of hunting places.{Style.RESET_ALL}")
        echo(f"\t-> {Fore.RED}{f'{Style.RESET_ALL},{Fore.RED}'.join(unresolved)}{Style.RESET_ALL}")
    echo(f"{Fore.GREEN}\tSaved {saved:,} creatures of hunting places in {t.elapsed:.2f} seconds.{Style.RESET_ALL}")
