"""Tasks for linking hunting places to their creatures, loot and images."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, TYPE_CHECKING

from colorama import Fore, Style

from tibiawikisql.schema import HuntingPlaceCreatureTable, HuntingPlaceImageTable, HuntingPlaceLootTable
from tibiawikisql.tasks.images import save_files

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable

    from tibiawikisql.models.hunting_place import HuntingPlace


def resolve_titles(names: set[str], article_ids: dict[str, int], wiki_client: Any) -> dict[str, int]:
    """Get the article ID of every name that is in the database, following redirects.

    Args:
        names: The names to resolve.
        article_ids: The IDs of the articles in the database by their lowercase title.
        wiki_client: The client used to look for redirects.

    Returns:
        A mapping of names to article IDs, without the names that could not be resolved.

    """
    resolved = {name: article_ids[name.lower()] for name in names if name.lower() in article_ids}
    pending = sorted(names - resolved.keys())
    if not pending:
        return resolved
    for name, target in wiki_client.get_redirects(pending).items():
        article_id = article_ids.get(target.lower())
        if article_id is not None:
            resolved[name] = article_id
    return resolved


def get_unique_ids(names: Iterable[str], resolved: dict[str, int]) -> list[int]:
    """Get the article IDs of the names that were resolved, in order and without duplicates."""
    return list(dict.fromkeys(resolved[name] for name in names if name in resolved))


def report_missing(names: Iterable[str], description: str, echo: Any) -> None:
    """Print the names that could not be found, if there are any."""
    missing = sorted(names)
    if not missing:
        return
    echo(f"{Fore.RED}Could not find {len(missing):,} {description} of hunting places.{Style.RESET_ALL}")
    echo(f"\t-> {Fore.RED}{f'{Style.RESET_ALL},{Fore.RED}'.join(missing)}{Style.RESET_ALL}")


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
        resolved = resolve_titles(names, data_store["creatures_map"], wiki_client)
        for place in hunting_places:
            creature_ids = get_unique_ids((creature.creature_title for creature in place.creatures), resolved)
            for sort_order, creature_id in enumerate(creature_ids):
                HuntingPlaceCreatureTable.insert(
                    conn,
                    hunting_place_id=place.article_id,
                    creature_id=creature_id,
                    sort_order=sort_order,
                )
            saved += len(creature_ids)
    report_missing(names - resolved.keys(), "creatures", echo)
    echo(f"{Fore.GREEN}\tSaved {saved:,} creatures of hunting places in {t.elapsed:.2f} seconds.{Style.RESET_ALL}")


def generate_hunting_place_loot(
    conn: sqlite3.Connection,
    data_store: dict[str, Any],
    *,
    wiki_client: Any,
    timed: Any,
    echo: Any,
) -> None:
    """Save the notable loot of every hunting place, resolving the names used in the articles."""
    hunting_places: list[HuntingPlace] = data_store["hunting_places_entries"]
    names = {item.item_title for place in hunting_places for item in place.loot}
    saved = 0
    with timed() as t, conn:
        resolved = resolve_titles(names, data_store["items_map"], wiki_client)
        for place in hunting_places:
            item_ids = get_unique_ids((item.item_title for item in place.loot), resolved)
            for sort_order, item_id in enumerate(item_ids):
                HuntingPlaceLootTable.insert(
                    conn,
                    hunting_place_id=place.article_id,
                    item_id=item_id,
                    sort_order=sort_order,
                )
            saved += len(item_ids)
    report_missing(names - resolved.keys(), "items", echo)
    echo(f"{Fore.GREEN}\tSaved {saved:,} notable items of hunting places in {t.elapsed:.2f} seconds.{Style.RESET_ALL}")


def generate_hunting_place_images(
    conn: sqlite3.Connection,
    data_store: dict[str, Any],
    *,
    wiki_client: Any,
    progress_bar: Any,
    timed: Any,
    echo: Any,
) -> None:
    """Fetch and save the maps and pictures of every hunting place."""
    hunting_places: list[HuntingPlace] = data_store["hunting_places_entries"]
    images = defaultdict(list)
    for place in hunting_places:
        for image in place.images:
            images[image.name].append(image)
    files = [file for file in wiki_client.get_images_info(sorted(images)) if file is not None]
    rows = [(file.file_name, file.file_url) for file in files]

    def save_image(name: str, image_bytes: bytes) -> None:
        for image in images[name]:
            HuntingPlaceImageTable.insert(
                conn,
                hunting_place_id=image.hunting_place_id,
                sort_order=image.sort_order,
                name=name,
                image=image_bytes,
            )

    with conn:
        save_files(
            "hunting_place_image",
            rows,
            "hunting place",
            save_image,
            progress_bar=progress_bar,
            timed=timed,
            echo=echo,
        )
    report_missing(images.keys() - {name for name, _ in rows}, "images", echo)
