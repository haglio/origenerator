from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any

from funestra.funestra_verbs import NEXT_FUNSCRIPTED
from funestra.hud_overlay import FOOT_DRAG, FOOT_MENU, FOOT_PRESS, FOOT_RELEASE, FOOT_WHEEL
from funestra.hud_place import HUD_CORNER, HUD_MINIMIZED
from funestra.inclusion_pair import Included, media_pair
from funestra.loop_cycle import ACTION, SEED

from origenerator.geometry_presses import GEOMETRY_PRESSES
from origenerator.osr2_controls_commands import FILTER

logger = logging.getLogger(__name__)

_NEWER, _OLDER = -1, 1

LOCK_ON_LED_BY_THE_SESSION = "lock_on_led_by_the_session"


def _inclusion_presses(asked: Mapping[str, Included],
                       press: Callable[[Any, Included], object]) -> dict:
    return {verb.removeprefix("_"): (lambda host, kept=included: press(host, kept))
            for verb, included in asked.items()}


def _reset(host) -> None:
    host.transport.back_to_normal_speed()
    host.slideshow_reset()


_PRESSES: dict[str, Callable[[Any], object]] = {
    "prev": lambda host: host.slideshow_step(-1),
    "next": lambda host: host.slideshow_step(1),
    "nudge_prev": lambda host: host.transport.nudge(-1),
    "nudge_next": lambda host: host.transport.nudge(1),
    "funscript_jump": lambda host: host.transport.funscript_jump(),
    "next_funscripted": lambda host: host.slideshow_step(1, verb=NEXT_FUNSCRIPTED),
    "lock": lambda host: host.slideshow_toggle_lock(),
    "lock_on": lambda host: host.set_locked(True),
    LOCK_ON_LED_BY_THE_SESSION: lambda host: host.set_locked(True, the_session_leads=True),
    "lock_off": lambda host: host.set_locked(False),
    "trash": lambda host: host.slideshow_cull(),
    "reset": _reset,
    "shuffle": lambda host: host.slideshow_order(latest=False),
    "latest": lambda host: host.slideshow_order(latest=True),
    "favorites": lambda host: host.toggle_favorites_filter(),
    "favorites_on": lambda host: host.set_favorites_filter(True),
    "favorites_off": lambda host: host.set_favorites_filter(False),
    "enhanced": lambda host: host.toggle_enhanced_filter(),
    "enhanced_on": lambda host: host.set_enhanced_filter(True),
    "enhanced_off": lambda host: host.set_enhanced_filter(False),
    **_inclusion_presses(media_pair("").asked, lambda host, kept: host.set_media(kept)),
    **_inclusion_presses(GEOMETRY_PRESSES, lambda host, kept: host.set_geometries(kept)),
    "seed_loop": lambda host: host.slideshow_loop("seed"),
    "action_loop": lambda host: host.slideshow_loop("action"),
    "no_loop": lambda host: host.slideshow_loop(""),
    "loop": lambda host: host.slideshow_loop_cycle(),
    "more_seeds": lambda host: host.slideshow_more_seeds(),
    "no_filter": lambda host: host.action_presses.clear_filter(),
    "lock_action": lambda host: host.action_presses.filter_to_the_one_on_screen(),
    "wrong_action": lambda host: host.action_presses.strike_the_one_on_screen(),
    "nav_left": lambda host: host.slideshow_nav("left"),
    "nav_right": lambda host: host.slideshow_nav("right"),
    "nav_up": lambda host: host.slideshow_nav("up"),
    "nav_down": lambda host: host.slideshow_nav("down"),
    "cycle_seed": lambda host: host.slideshow_cycle(SEED),
    "cycle_action": lambda host: host.slideshow_cycle(ACTION),
    "cycle_version": lambda host: host.slideshow_step_version(_NEWER),
    "cycle_version_back": lambda host: host.slideshow_step_version(_OLDER),
    "next_fix": lambda host: host.slideshow_step_fix(1),
    "prev_fix": lambda host: host.slideshow_step_fix(-1),
    "clip_seconds_up": lambda host: host.step_clip_seconds(1),
    "clip_seconds_down": lambda host: host.step_clip_seconds(-1),
}
_PRESSES_ABOUT_A_FILE: dict[str, Callable[[Any, str], object]] = {
    "play_video": lambda host, path: host.switch_to(path),
    "lock_video": lambda host, path: host.show_item(path, lock=True),
}
HAS_THE_OSR2 = "osr2"
HUD_FACTS: dict[str, str] = {HUD_CORNER: "{corner}", HUD_MINIMIZED: "{on}", HAS_THE_OSR2: "{has}"}

PRESSES = tuple(_PRESSES)
PRESSES_ABOUT_THE_SLIDE = frozenset({"trash", "lock_action", "wrong_action", "seed_loop",
                                     "action_loop", "loop", "more_seeds",
                                     "cycle_seed", "cycle_action",
                                     "cycle_version", "cycle_version_back",
                                     "next_fix", "prev_fix"})
PRESSES_ABOUT_A_FILE = tuple(_PRESSES_ABOUT_A_FILE)
STEPS = frozenset({"next", "prev"})
PRESSES_ON_THE_QUEUE = {FOOT_PRESS: "{x}|{y}", FOOT_DRAG: "{x}|{y}", FOOT_RELEASE: "{x}|{y}",
                        FOOT_WHEEL: "{steps}|{x}|{y}", FOOT_MENU: "{x}|{y}"}


def answer(host, action: str, argument: str = "") -> bool:
    if action in _PRESSES:
        _PRESSES[action](host)
    elif action in _PRESSES_ABOUT_A_FILE:
        _PRESSES_ABOUT_A_FILE[action](host, argument)
    elif action in PRESSES_ON_THE_QUEUE:
        host.press_the_queue(action, argument)
    elif action == FILTER:
        host.action_presses.filter(argument)
    else:
        return False
    return True


def answer_pressed_over(host, action: str, argument: str, said_at: float | None) -> bool:
    if said_at is not None and action in STEPS and host.moved_on_by_itself_since(said_at):
        logger.info("%s was pressed on a slide the slideshow has since left; "
                    "the step it asked for has happened", action)
        return True
    if said_at is not None and action in PRESSES_ABOUT_THE_SLIDE:
        host.back_to_what_was_said_over(said_at)
    return answer(host, action, argument)
