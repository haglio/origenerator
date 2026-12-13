from __future__ import annotations

from dataclasses import dataclass

from funestra.hud_kinds import HudFacts, HudKind, slideshow_title
from funestra.hud_title import IN_ORDER_LABELS, LATEST_LABEL
from funestra.inclusion_pair import media_pair, orientation_pair
from funestra.loop_cycle import SEED
from funestra.modes import Osr2State
from funestra.satellite_hud import HudCell, HudModel, next_up_waits_for, place_rects

from origenerator.gui.slideshow_set import thumb_of

THE_SLIDESHOWS_OWN = frozenset({
    *(verb.removeprefix("_") for pair in (media_pair(""), orientation_pair(""))
      for verb in pair.asked),
    "favorites", "enhanced", "reset", "shuffle", "latest", "no_loop", "seed_loop",
    "action_loop", "loop", "more_seeds", "play_video", "lock_video", "filter",
    "no_filter", "nav_left", "nav_right", "nav_up", "nav_down", "cycle_seed",
    "cycle_action", "cycle_version", "cycle_version_back", "clip_seconds_up",
    "clip_seconds_down", "next_fix", "prev_fix",
})

COLLAPSES = {"hud_minimize": True, "hud_restore": False}
OPENS_IN = "hud_restore_at"


def _cell(slide, slideshow, label: str = "") -> HudCell:
    return HudCell(path="" if slide.is_live else str(slide.path), thumb=thumb_of(slide),
                   label=label, name=slideshow.hud_name_of(slide.prompt_id))


@dataclass(frozen=True)
class HudPlacement:
    hosted: bool = True
    drives_the_osr2: bool = False


USUAL_PLACEMENT = HudPlacement()


def _in_order(slideshow) -> str:
    label = slideshow.hud_order_label
    return label if label in IN_ORDER_LABELS else LATEST_LABEL


def slideshow_hud_model(orientation: str, slideshow, placement: HudPlacement = USUAL_PLACEMENT, *,
                        foot=None) -> HudModel | None:
    shown = slideshow.hud_map()
    if shown is None:
        return None
    action_filter = slideshow.hud_action_filter
    portrait, landscape = slideshow.hud_orientations
    placed = place_rects(origin=(0, 0), place=(0, 0), seeds=len(shown.seeds),
                         actions=len(shown.column))
    facts = HudFacts(
        funestra=orientation, locked=slideshow.locked, favorite=slideshow.hud_is_favorite,
        favorites=slideshow.hud_favorites_filter, enhanced=slideshow.hud_enhanced_filter,
        latest=slideshow.hud_order_label in IN_ORDER_LABELS, in_order=_in_order(slideshow),
        media=slideshow.hud_media,
        plays_portrait=portrait, plays_landscape=landscape,
        hosted=placement.hosted,
        other_versions=slideshow.other_versions, clip_seconds=slideshow.clip_seconds,
        has_osr2=placement.drives_the_osr2 or slideshow.transport.has_osr2,
        **slideshow.transport.row_facts())
    return HudModel(
        funestra=orientation,
        osr2=Osr2State.ROBOT_HAND if placement.drives_the_osr2 else "",
        locked=facts.locked,
        kind=HudKind.SLIDESHOW,
        facts=facts,
        title=slideshow_title(facts, loop=shown.loop, action_filter=action_filter),
        is_favorite=facts.favorite,
        item_name=slideshow.hud_item_name,
        item_note=slideshow.hud_item_note,
        foot=foot,
        corner=_cell(shown.corner, slideshow),
        seeds=tuple(_cell(slide, slideshow) for slide in shown.seeds[:len(placed.seeds)]),
        actions=tuple(_cell(row.slide, slideshow, row.label)
                      for row in shown.column[:len(placed.actions)]),
        current_action=shown.label,
        filter_query=action_filter or (shown.label if shown.loop == SEED else ""),
        seed_count=len(shown.seeds) + 1,
        action_count=len(shown.column) + 1,
        playing=shown.playing,
        active_loop=shown.loop,
        next_up=None if slideshow.following is None else _cell(slideshow.following, slideshow),
        next_up_waits=next_up_waits_for(locked=facts.locked, loop=shown.loop),
    )
