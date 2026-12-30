from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from funestra.hud_kinds import HudFacts, HudKind
from funestra.hud_title import IN_ORDER_LABELS, LATEST_LABEL
from funestra.loop_cycle import ACTION, SEED
from funestra.modes import Osr2State
from funestra.satellite_hud import HudCell, HudModel, place_rects, showing_the_loop

from origenerator.gui.hud_nav_map import NavMap
from origenerator.gui.slideshow_set import thumb_of
from origenerator.inclusion_presses import GEOMETRY_PRESSES, MEDIA_PRESSES

THE_SLIDESHOWS_OWN = frozenset({
    *MEDIA_PRESSES, *GEOMETRY_PRESSES,
    "favorites", "enhanced", "reset", "shuffle", "latest", "no_loop", "seed_loop",
    "action_loop", "loop", "more_seeds", "play_video", "lock_video", "filter",
    "no_filter", "nav_left", "nav_right", "nav_up", "nav_down", "cycle_seed",
    "cycle_action", "cycle_version", "cycle_version_back", "clip_seconds_up",
    "clip_seconds_down", "next_fix", "prev_fix",
})

COLLAPSES = {"hud_minimize": True, "hud_restore": False}
OPENS_IN = "hud_restore_at"


def _cell(slide, name_of: Callable[[str | None], str], label: str = "") -> HudCell:
    return HudCell(path="" if slide.is_live else str(slide.path), thumb=thumb_of(slide),
                   label=label, name=name_of(slide.prompt_id))


def the_map(shown: NavMap, name_of: Callable[[str | None], str]) -> dict:
    drawn = place_rects(origin=(0, 0), place=(0, 0), seeds=len(shown.seeds), actions=len(shown.column))
    seeds = shown.seeds if shown.loop == SEED else shown.seeds[:len(drawn.seeds)]
    column = shown.column if shown.loop == ACTION else shown.column[:len(drawn.actions)]
    return {
        "corner": _cell(shown.corner, name_of),
        "seeds": tuple(_cell(slide, name_of) for slide in seeds),
        "actions": tuple(_cell(row.slide, name_of, row.label) for row in column),
        "current_action": shown.label,
        "seed_count": len(shown.seeds) + 1,
        "action_count": len(shown.column) + 1,
        "playing": shown.playing,
    }


@dataclass(frozen=True)
class HudPlacement:
    hosted: bool = True
    drives_the_osr2: bool = False

    @property
    def osr2(self) -> str:
        return Osr2State.ROBOT_HAND if self.drives_the_osr2 else ""


USUAL_PLACEMENT = HudPlacement()


def _in_order(slideshow) -> str:
    label = slideshow.hud_order_label
    return label if label in IN_ORDER_LABELS else LATEST_LABEL


def slideshow_hud_model(geometry: str, slideshow, placement: HudPlacement = USUAL_PLACEMENT, *,
                        foot=None) -> HudModel | None:
    shown = slideshow.hud_map()
    if shown is None:
        return None
    action_filter = slideshow.hud_action_filter
    portrait, landscape = slideshow.hud_geometries
    facts = HudFacts(
        funestra=geometry, locked=slideshow.locked, favorite=slideshow.hud_is_favorite,
        favorites=slideshow.hud_favorites_filter, enhanced=slideshow.hud_enhanced_filter,
        latest=slideshow.hud_order_label in IN_ORDER_LABELS, in_order=_in_order(slideshow),
        media=slideshow.hud_media,
        plays_portrait=portrait, plays_landscape=landscape,
        hosted=placement.hosted,
        other_versions=slideshow.other_versions, clip_seconds=slideshow.clip_seconds,
        has_osr2=placement.drives_the_osr2 or slideshow.transport.has_osr2,
        **slideshow.transport.row_facts())
    return showing_the_loop(HudModel(
        funestra=geometry,
        osr2=placement.osr2,
        locked=facts.locked,
        kind=HudKind.SLIDESHOW,
        facts=facts,
        is_favorite=facts.favorite,
        item_name=slideshow.hud_item_name,
        item_note=slideshow.hud_item_note,
        foot=foot,
        action_filter=action_filter,
        next_up=None if slideshow.following is None else _cell(slideshow.following, slideshow.hud_name_of),
        **the_map(shown, slideshow.hud_name_of),
    ), shown.loop)
