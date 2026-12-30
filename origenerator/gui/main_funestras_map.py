from __future__ import annotations

from collections.abc import Callable

from funestra.loop_cycle import ACTION
from funestra.playlist import Playlist
from funestra.satellite_hud import HudModel

from origenerator.gui.hud_nav_map import NavMapNeighbors, build_nav_map
from origenerator.gui.slideshow_hud import the_map
from origenerator.gui.slideshow_pass import playlist_entry, playlist_items
from origenerator.slideshow import Slide
from origenerator.slideshow_deal import looping

MAIN = "main"


def main_funestras_map(column: tuple[Slide, ...], *,
                       neighbors_of: Callable[[str | None], NavMapNeighbors],
                       name_of: Callable[[str | None], str]) -> HudModel:
    shown = build_nav_map(looping(column, ACTION), neighbors_of)
    return HudModel(funestra=MAIN, **the_map(shown, name_of))


def main_funestras_column(column: tuple[Slide, ...], *, versions: dict,
                          plays_in_genau: Callable[[str], bool]) -> Playlist:
    return playlist_items(
        [playlist_entry(slide, versions=versions, plays_in_genau=plays_in_genau) for slide in column],
        loop=ACTION)
