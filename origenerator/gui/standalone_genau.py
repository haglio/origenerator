from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from app_support.file_channel import publish_whole, read_key_values
from funestra.file_channel import append_command
from funestra.flick_list import RELOAD_FLICKS, write_flicks
from funestra.funestra_verbs import LOCK_OFF, LOCK_ON, NEXT, TOGGLE_LOCK, play_file
from funestra.genau_buttons import FLIP_THE_FLICK, GENAU_VERBS, TRASH_FLICK
from funestra.genau_controls import FLICK_SECONDS
from funestra.genau_status import GenauStatus, genau_status_from
from funestra.hud_kinds import HudFacts, HudKind, main_title
from funestra.inclusion_pair import geometry_pair
from funestra.main_hud import ModeHud
from funestra.modes import MainMode
from funestra.playlist import PlaylistItem
from funestra.said_to_either_app import LOCK_FLICK, UNLOCK_FLICK, flick_seconds_said
from funestra.satellite_hud import HudModel

from origenerator.content import genau_flick_words
from origenerator.genau_flicks import (
    AS_GENAU_STARTS,
    NO_FILTER,
    Flick,
    FlicksLibrary,
    GenauFilters,
    GenauLeft,
    flicks_of,
)
from origenerator.gui.genau_on_screen import GenauOnScreen
from origenerator.gui.motion_hud import SPEED_PRESSES
from origenerator.gui.slideshow_hud import HudPlacement
from origenerator.inclusion_presses import GEOMETRY_PRESSES

GENAU_RESET = "genau_reset"
_RESETS = (GENAU_RESET, "reset")
_ORDERS = {"latest": True, "shuffle": False}
_COLLECTIONS = ("favorites", "enhanced")


@dataclass(frozen=True)
class GenauSources:
    library: Callable[[], FlicksLibrary]
    is_favorite: Callable[[str], bool]
    unfavorite: Callable[[str], None]
    trash: Callable[[str], None]
    flip: Callable[[str, bool], None]
    name_of: Callable[[str], str]
    generation_of_file: Callable[[str], str | None]
    robot_hand: object = None
    starts_with: GenauLeft = AS_GENAU_STARTS
    flick_words: Callable[[], tuple[str, str]] = genau_flick_words


_LOCKS_SAID = {LOCK_FLICK: LOCK_ON, UNLOCK_FLICK: LOCK_OFF}


class StandaloneGenau:
    def __init__(self, program, sources: GenauSources) -> None:
        self._launch = program.genau
        self._channel = program.channel
        self._sources = sources
        self._left_on = sources.starts_with.flick
        self.filters = sources.starts_with.filters
        self.latest = sources.starts_with.latest
        self.heard = GenauStatus()
        self.on_screen = GenauOnScreen(program.genau.command, prompt_id_of=self._prompt_id_of)
        self._flicks: dict[Path, Flick] = {}
        self._flipped_here: dict[str, bool] = {}
        self._gone: set[str] = set()
        self._paused: bool | None = None

    def get_going(self) -> None:
        self._list()
        self._put_back_as(self._sources.starts_with)

    def lined_up_from(self, path: Path | None) -> Path | None:
        self._list()
        left_on, self._left_on = self._left_on, ""
        opens_on = path or next((path for path, flick in self._flicks.items()
                                 if flick.prompt_id == left_on), None)
        if opens_on is not None and not self._has_been_heard:
            self._tell(play_file(PlaylistItem(Path(opens_on))))
        return opens_on

    @property
    def _has_been_heard(self) -> bool:
        return self.heard != GenauStatus()

    def unlock(self) -> None:
        self._tell(LOCK_OFF)

    def _put_back_as(self, left: GenauLeft) -> None:
        self._tell("LATEST" if left.latest else "SHUFFLE")
        self._tell(LOCK_ON if left.locked else LOCK_OFF)
        self._tell(f"{FLICK_SECONDS} {left.seconds}")

    def left(self, *, showing: bool) -> GenauLeft:
        if not self._has_been_heard:
            return replace(self._sources.starts_with, filters=self.filters, latest=self.latest,
                           showing=showing)
        return GenauLeft(filters=self.filters, showing=showing, latest=self.latest,
                         locked=self.heard.locked, seconds=self.heard.interval,
                         flick=self._left_on or self.prompt_id_on_screen() or "")

    def press(self, action: str) -> bool:
        if action in GENAU_VERBS:
            if action == FLIP_THE_FLICK:
                self._flip()
            self._tell(GENAU_VERBS[action])
        elif action == TRASH_FLICK:
            self._trash()
        elif action == "lock":
            self._tell(TOGGLE_LOCK)
        elif action in _LOCKS_SAID:
            self._tell(_LOCKS_SAID[action])
        elif flick_seconds_said(action) is not None:
            self._tell(f"{FLICK_SECONDS} {flick_seconds_said(action)}")
        elif action in _RESETS:
            self._reset()
        elif action in _ORDERS:
            self.latest = _ORDERS[action]
            self._tell(action.upper())
        elif action in _COLLECTIONS:
            self._narrow(replace(self.filters, **{action: not getattr(self.filters, action)}))
        elif action in GEOMETRY_PRESSES:
            included = GEOMETRY_PRESSES[action]
            self._narrow(replace(self.filters, geometries=included),
                         says=geometry_pair("").flash(included))
        elif action in SPEED_PRESSES and self._sources.robot_hand is not None:
            self._sources.robot_hand.press(SPEED_PRESSES[action])
        else:
            return False
        return True

    def read_status(self) -> dict[str, str]:
        try:
            return read_key_values(self._launch.status)
        except OSError:
            return {}

    def heard_from(self, values: dict[str, str]) -> bool:
        heard = genau_status_from(values) if values else self.heard
        changed, self.heard = heard != self.heard, heard
        return changed

    def prompt_id_on_screen(self) -> str | None:
        return self._prompt_id_of(self.heard.flick) if self.heard.flick else None

    def _prompt_id_of(self, flick: str) -> str | None:
        listed = self._flicks.get(Path(flick))
        return self._sources.generation_of_file(flick) if listed is None else listed.prompt_id

    def hud_model(self, geometry: str, placement: HudPlacement, *, foot) -> HudModel:
        one, many = self._sources.flick_words()
        prompt_id = self.prompt_id_on_screen()
        heard, filters = self.heard, self.filters
        portrait, landscape = filters.geometries
        facts = HudFacts(
            funestra=geometry, main_mode=MainMode.GENAU, hosted=placement.hosted, locked=heard.locked,
            flipped=heard.flipped,
            favorite=prompt_id is not None and self._sources.is_favorite(prompt_id),
            favorites=filters.favorites, enhanced=filters.enhanced, latest=self.latest,
            plays_portrait=portrait, plays_landscape=landscape, pace_s=heard.interval,
            nothing_to_reset=filters == NO_FILTER and heard.locked and not self.latest,
            flick_one=one, flick_many=many)
        return HudModel(
            funestra=geometry, osr2=placement.osr2, locked=facts.locked,
            kind=HudKind.SLIDESHOW, facts=facts,
            title=main_title(facts, ModeHud()), is_favorite=facts.favorite,
            item_name="" if prompt_id is None else self._sources.name_of(prompt_id), foot=foot)

    def set_paused(self, paused: bool) -> None:
        if paused == self._paused:
            return
        self._paused = paused
        publish_whole(self._launch.paused, "1" if paused else "0")

    def _tell(self, verb: str) -> None:
        append_command(self._launch.command, verb)

    def _list(self, says: str = "") -> None:
        listed = [replace(flick, flipped=self._flipped_here.get(flick.prompt_id, flick.flipped))
                  for flick in flicks_of(self._sources.library(), self.filters)
                  if flick.prompt_id not in self._gone]
        self._flicks = {flick.path: flick for flick in listed}
        write_flicks(self._launch.flicks, [flick.path for flick in listed],
                     flipped={flick.path for flick in listed if flick.flipped})
        self._channel.send(f"{RELOAD_FLICKS} {says}".strip())

    def _narrow(self, filters: GenauFilters, *, says: str = "") -> None:
        self.filters = filters
        self._list(says)

    def _reset(self) -> None:
        self.latest = False
        self._narrow(NO_FILTER)
        self._tell(LOCK_ON)
        self._tell("SHUFFLE")

    def _flip(self) -> None:
        prompt_id = self.prompt_id_on_screen()
        if prompt_id is None:
            return
        flipped = not self.heard.flipped
        self._flipped_here[prompt_id] = flipped
        self._sources.flip(prompt_id, flipped)

    def _trash(self) -> None:
        prompt_id = self.prompt_id_on_screen()
        if prompt_id is None:
            return
        if self._sources.is_favorite(prompt_id):
            self._sources.unfavorite(prompt_id)
        else:
            self._sources.trash(prompt_id)
            self._gone.add(prompt_id)
            self._list()
        self._tell(NEXT)
