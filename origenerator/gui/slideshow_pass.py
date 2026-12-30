from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from types import MappingProxyType

from funestra.playlist import Playlist, PlaylistItem

from origenerator.funscript import funscript_of
from origenerator.media import MediaType
from origenerator.one_look import one_look


def playlist_item(path, media_type: str, points_of_interest: tuple = (), *,
                  scripts: Mapping = MappingProxyType({}), in_genau: bool = False) -> PlaylistItem:
    path = Path(str(path))
    if in_genau:
        return PlaylistItem(path, in_genau=True)
    if media_type != MediaType.VIDEO:
        return PlaylistItem(path, points_of_interest=points_of_interest)
    if str(path) in scripts:
        return PlaylistItem(path, scripts[str(path)])
    return PlaylistItem(path, funscript_of(path))


def playlist_entry(slide, *, versions: Mapping,
                   plays_in_genau: Callable[[str], bool]) -> tuple[str, str, tuple, bool]:
    path = str(slide.path)
    shown = versions.get(path)
    return (path, slide.media_type, shown[0].points_of_interest if shown else (),
            plays_in_genau(slide.prompt_id))


def playlist_items(entries, *, loop: str, scripts: Mapping = MappingProxyType({})) -> Playlist:
    with one_look():
        return Playlist((playlist_item(*entry, scripts=scripts, in_genau=in_genau)
                         for *entry, in_genau in entries), loop=loop)


def rotated_onto(items: list, current) -> list:
    if current is None:
        return items
    for index, item in enumerate(items):
        if item is current or (item.prompt_id is not None
                               and item.prompt_id == current.prompt_id):
            return items[index:] + items[:index]
    return items
