from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from funestra.funestra_verbs import (
    CLEAR_FRAME,
    FORGET_VERSIONS,
    HOLD_IMAGE,
    HOLD_OFF,
    HOLD_ON,
    LOCK_OFF,
    LOCK_ON,
    NEXT,
    NEXT_FIX,
    PREV,
    PREV_FIX,
    RELOAD_PLAYLIST,
    SCRUB_DONE,
    SET_PACE,
    SHOW_FRAME,
    TRASH,
    play_file,
    scrub_to,
    step_version,
)
from funestra.hud_title import SHUFFLE_LABEL
from funestra.inclusion_pair import (
    Included,
    InclusionPair,
    answer_to_a_narrowing,
    geometry_pair,
    media_pair,
)
from funestra.loop_cycle import ACTION, LOCK, SEED
from funestra.on_screen_history import OnScreenHistory
from funestra.playlist import PlaylistItem
from funestra.status import STATUS_INTERVAL_S, parse_status
from PySide6.QtCore import QObject, QTimer, Signal
from shared_ui import press_timing
from shared_ui.message_shape import (
    HEARD_MARK,
    INFO,
    WARNING,
    mark_of_a_message_said_now,
    shows_beside_his_words,
)

from origenerator.deferred import defer
from origenerator.gui.action_presses import ActionPresses
from origenerator.gui.funestra_outbox import FunestraOutbox
from origenerator.gui.funestra_playhead import FunestraPlayhead
from origenerator.gui.funestra_transport import FunestraTransport
from origenerator.gui.off_thread import run_off_thread
from origenerator.gui.on_a_sessions_funestra import OnASessionsFunestra
from origenerator.gui.slideshow_clip_seconds import STEP_S as CLIP_SECONDS_STEP_S
from origenerator.gui.slideshow_clip_seconds import SlideshowClipSeconds
from origenerator.gui.slideshow_pass import (
    playlist_entry,
    playlist_item,
    playlist_items,
    rotated_onto,
)
from origenerator.gui.slideshow_playing import NO_HOSTING, Hosting, Playing, Seat
from origenerator.gui.slideshow_set import (
    SetDeal,
    SlideshowSet,
    item_note,
    looping_note,
)
from origenerator.gui.slideshow_wiring import SlideshowActions
from origenerator.library_views import Version
from origenerator.media import MediaType
from origenerator.one_look import looking_once
from origenerator.slideshow import Slide, SlideshowFilters, SlideshowState

logger = logging.getLogger(__name__)

_POLL_MS = round(STATUS_INTERVAL_S * 1000)
_NOT_HEARD_YET = object()


def _on_disk_or_not(video: str) -> str:
    return "on disk" if video and Path(video).is_file() else "not on disk"


@dataclass(frozen=True)
class OnTheFunestra:
    item: str = ""
    file: str = ""


def _heard(fields: dict) -> OnTheFunestra:
    status = parse_status(fields)
    return OnTheFunestra(status.video, fields.get("showing", status.video))


_CYCLES_TOWARD = {SEED: "right", ACTION: "down"}


class FunestraSlideshow(QObject):
    genau = None
    open_requested = Signal(str)
    closed = Signal(object)
    media_changed = Signal()
    osr2_turn_heard = Signal()

    def __init__(self, playing: Playing, seat: Seat, hosting: Hosting = NO_HOSTING, parent=None):
        super().__init__(parent)
        start, versions, opening = playing.start, playing.versions, playing.opening
        self._clock = hosting.clock
        self._elsewhere = hosting.elsewhere or (lambda _slide: False)
        self._on_screen = OnScreenHistory()
        self.playhead = FunestraPlayhead(self._clock)
        self._geometry, self._frames, self.channel = seat.geometry, seat.frames, seat.channel
        self._outbox = FunestraOutbox(seat.channel, run=self._off_the_window,
                                      lost=self._dropped)
        self._actions = playing.actions if playing.actions is not None else SlideshowActions()
        self.shown = hosting.shown(self) if hosting.shown is not None else OnASessionsFunestra(
            self, seat.geometry, seat.channel, hosting.messages, actions=self._actions)
        self._scripts_on_opening = opening.scripts if opening is not None else {}
        self._request_holds_it = False
        self._held_short = False
        self._frame_on_funestra: Path | None = None
        self._clip_seconds = hosting.clip_seconds if hosting.clip_seconds is not None else SlideshowClipSeconds(parent=self)
        self._clip_seconds.changed.connect(self._on_clip_seconds_changed)
        self._take_set(playing)
        self._open = True
        self._reading_the_status = False
        self._on_funestra = OnTheFunestra()
        self._asked_load_heard: object = _NOT_HEARD_YET
        def at_defaults() -> bool:
            at_base = self._actions.at_base
            return (not self.locked and not self._comparing
                    and self._set.filters == SlideshowFilters()
                    and self._set.order_label == SHUFFLE_LABEL
                    and (at_base is None or at_base(self)))

        self.transport = FunestraTransport(send=self._send, publish=self._publish,
                                           refuse=partial(self._flash, kind=WARNING),
                                           at_defaults=at_defaults)
        self.action_presses = ActionPresses(lambda: self._set, lambda: self._actions,
                                            flash=self._flash, jump_to=self._jump_to,
                                            loop=self.slideshow_loop)
        self._locked = False
        self._hold_told = False
        self._gesture_owed_on: str | None = None
        self._the_session_leads = False
        self._refusal_checked = False
        self._loads_seen: str | None = None
        self._versions: dict[str, list[Version]] = {}
        self._comparing = False
        self._take_versions(versions or {})
        opened_on_a_slide = start is not None
        if opened_on_a_slide:
            self._on_funestra = _heard(self.channel.status())
        self._publish()
        self._hand_over(land=opened_on_a_slide)
        self._lock(playing.locked)
        defer(self, self._look_for_scripts_from_now_on)
        self._status_written = self.channel.status_written()
        self._timer = QTimer(self)
        self._timer.setInterval(_POLL_MS)
        self._timer.timeout.connect(self.tick)
        self._timer.start()
        self.tick()

    def _look_for_scripts_from_now_on(self) -> None:
        self._scripts_on_opening = {}

    def _take_set(self, playing: Playing) -> None:
        self._following = None
        self._set = SlideshowSet(playing.items, actions=self._actions,
                                 deal=SetDeal(shuffle=playing.shuffle, start=playing.start, opening=playing.opening),
                                 hud=playing.hud, on_pass_change=self._pass_changed)

    def play(self, playing: Playing) -> None:
        if playing.actions is not None:
            self._actions = playing.actions
        self._take_set(replace(playing, opening=None))
        self._versions = {}
        self._take_versions(playing.versions or {})
        with self._outbox.gathered():
            self._hand_over(land=True)
            self._lock(playing.locked)

    @looking_once
    def _hand_over(self, *, land: bool = False) -> None:
        with self._outbox.gathered():
            self._hand_over_gathered(land=land)

    def _hand_over_gathered(self, *, land: bool) -> None:
        current = self._set.playlist.current()
        if current is None:
            return
        rotated = rotated_onto(self._set.playlist.in_play_order(), current)
        self._outbox.write_playlist(partial(playlist_items, [self._entry(item) for item in rotated],
                                            loop=self._set.playlist.loop,
                                            scripts=self._scripts_on_opening))
        lands = land and current is not None and self._file_of(current) != self._on_funestra.item
        if lands and self._comparing:
            self._comparing = False
            self._send(FORGET_VERSIONS)
        self._tell_the_clip_seconds()
        self._tell_the_hold()
        if lands:
            self._send(play_file(self._funestra_item(current)))
        self._send(RELOAD_PLAYLIST)

    def _tell_the_clip_seconds(self) -> None:
        self._send(f"{SET_PACE} {self._clip_seconds_for_the_funestra()}")
        self._hold_what_is_being_made_for_half()

    def _clip_seconds_for_the_funestra(self) -> int:
        return 0 if self._comparing else self._clip_seconds.seconds

    def _tell_the_hold(self) -> None:
        holds = self._holds()
        if holds != self._hold_told:
            self._hold_told = holds
            self._send(HOLD_ON if holds else HOLD_OFF)

    def _lock_on_the_current(self) -> str:
        current = self._set.playlist.current()
        if current is None or current.is_live:
            return LOCK_ON
        return f"{LOCK_ON} {self._file_of(current)}"

    def _holds(self) -> bool:
        return self._request_holds_it or self._on_the_run()

    def _on_the_run(self) -> bool:
        current = self._set.playlist.current()
        return (current is not None and current.is_live
                and current.prompt_id == self._following)

    def _file_of(self, slide) -> str:
        if slide.is_live:
            return str(self._frames.first_of(slide.prompt_id))
        return str(slide.path)

    def _entry(self, slide) -> tuple[str, str, tuple, bool]:
        if slide.is_live:
            return self._file_of(slide), MediaType.IMAGE, (), False
        return playlist_entry(slide, versions=self._versions,
                              plays_in_genau=self._actions.plays_in_genau)

    def _funestra_item(self, slide) -> PlaylistItem:
        *entry, in_genau = self._entry(slide)
        return playlist_item(*entry, scripts=self._scripts_on_opening, in_genau=in_genau)

    def _off_the_window(self, work, done, *, owner) -> None:
        if self.channel.waits_on_the_disk:
            run_off_thread(work, done, owner=owner)
        else:
            done(work())

    def _send(self, verb: str) -> None:
        self._outbox.send(verb)

    def _dropped(self, verb: str) -> None:
        logger.warning("Dropped %s for the %s Funestra (command file locked)", verb, self._geometry)

    @property
    def clip_seconds(self) -> int:
        return self._clip_seconds.seconds

    def step_clip_seconds(self, steps: int) -> None:
        self._clip_seconds.step(steps * CLIP_SECONDS_STEP_S)

    def wear_the_clip_seconds(self, clip_seconds: SlideshowClipSeconds) -> None:
        if clip_seconds is self._clip_seconds:
            return
        self._clip_seconds.changed.disconnect(self._on_clip_seconds_changed)
        self._clip_seconds = clip_seconds
        clip_seconds.changed.connect(self._on_clip_seconds_changed)
        self._on_clip_seconds_changed(clip_seconds.seconds)

    def press_the_queue(self, verb: str, payload: str) -> None:
        self.shown.press_the_queue(verb, payload)

    def _on_clip_seconds_changed(self, _seconds: int) -> None:
        self._tell_the_clip_seconds()
        self._publish()

    def _pass_changed(self, kept: bool) -> None:
        if self._set.playlist.loop:
            self._lock(False)
        self._hand_over(land=not kept)
        self._publish()

    def tick(self) -> None:
        if not self._open:
            return
        if self._reading_the_status or not self._status_written():
            self._publish()
            return
        self._reading_the_status = True
        self._off_the_window(self.channel.status, self._heard_the_funestra, owner=self)

    def _heard_the_funestra(self, fields: dict | None) -> None:
        self._reading_the_status = False
        if not self._open:
            return
        if fields:
            self._follow_the_funestra(fields)
        self._publish()

    def _follow_the_funestra(self, fields: dict) -> None:
        status = parse_status(fields)
        self.transport.heard(status, fields)
        self.playhead.heard(fields)
        locked_on_before = self._on_funestra.item if self._locked else None
        self._locked = status.locked
        asked_for = self._a_step_was_asked_for(fields)
        if asked_for and fields.get("asked_load") == fields.get("loads"):
            self._on_screen.a_change_was_asked_for()
        self._on_screen.observe(
            status.video, now=self._clock(),
            playing_for=None if status.image else status.position_ms / 1000)
        moved = status.video and status.video != self._on_funestra.item
        self._on_funestra = _heard(fields)
        if moved:
            self._follow(status.video)
            self._held_short = False
            self._frame_on_funestra = None
            self._show_what_is_being_made()
            self._hold_what_is_being_made_for_half()
        if asked_for and self._mind_a_step(asked_for):
            self._send(NEXT)
        self._step_past_a_file_that_would_not_open(fields, status)
        self._tell_the_hold()
        self._give_the_lock_its_gesture(locked_on_before=locked_on_before)

    def _hold_what_is_being_made_for_half(self) -> None:
        current, seconds = self._set.playlist.current(), self._clip_seconds_for_the_funestra()
        held_for = self._set.clip_seconds_for(current, seconds) if current is not None else seconds
        if held_for < seconds:
            self._send(f"{HOLD_IMAGE} {held_for:g}")
            self._held_short = True
        elif self._held_short:
            self._send(f"{HOLD_IMAGE} 0")
            self._held_short = False

    def _step_past_a_file_that_would_not_open(self, fields: dict, status) -> None:
        if fields.get("loads") != self._loads_seen:
            self._loads_seen, self._refusal_checked = fields.get("loads"), False
        if self._refusal_checked or fields.get("idle") != "1" or status.paused:
            return
        self._refusal_checked = True
        logger.warning("The %s Funestra would not open a file; stepping past it: %s, which is %s",
                       self._geometry, status.video, _on_disk_or_not(status.video))
        self._lock(False)
        self._send(NEXT)

    def _show_what_is_being_made(self) -> None:
        current = self._set.playlist.current()
        frame = None
        if (current is not None and self._file_of(current) == self._on_funestra.item
                and not self._comparing):
            frame = self._set.frame_being_made_of(current)
        path = None if frame is None else self._frames.write(current.prompt_id, frame)
        if path == self._frame_on_funestra:
            return
        self._frame_on_funestra = path
        self._send(CLEAR_FRAME if path is None else f"{SHOW_FRAME} {path}")

    def set_versions(self, versions_by_path: dict) -> None:
        self._versions = {}
        if self._take_versions(versions_by_path):
            self._hand_over()
        self._publish()

    def add_versions(self, versions_by_path: dict) -> None:
        if self._take_versions(versions_by_path):
            self._hand_over()
        self._publish()

    def _take_versions(self, versions_by_path: dict) -> bool:
        before = self._places()
        self._versions.update({str(path): [Version(*version) for version in versions]
                               for path, versions in versions_by_path.items()})
        return self._places() != before

    def _places(self) -> dict[str, tuple]:
        return {path: versions[0].points_of_interest
                for path, versions in self._versions.items()
                if versions and versions[0].points_of_interest}

    def _versions_of_the_slide(self) -> list[Version]:
        return self._versions.get(self.current_file, [])

    def _version_index(self) -> int:
        versions = self._versions_of_the_slide()
        return next((index for index, version in enumerate(versions)
                     if str(version.path) == self._on_funestra.file), 0)

    @property
    def other_versions(self) -> int:
        return max(0, len(self._versions_of_the_slide()) - 1)

    def slideshow_step_version(self, delta: int) -> None:
        versions = self._versions_of_the_slide()
        if len(versions) <= 1:
            return
        if not self._comparing:
            self._comparing = True
            self._tell_the_clip_seconds()
        self._send(step_version(delta, [self._version_item(version) for version in versions]))
        self.media_changed.emit()

    def slideshow_step_fix(self, steps: int) -> None:
        self._send(NEXT_FIX if steps > 0 else PREV_FIX)

    def _version_item(self, version: Version):
        return playlist_item(version.path, version.media_type, version.points_of_interest,
                             scripts=self._scripts_on_opening)

    def _step_off_a_doomed_version(self, showing: str, doomed: set[str]):
        versions = self._versions_of_the_slide()
        at = next((index for index, version in enumerate(versions)
                   if str(version.path) == showing), None)
        if at is None:
            return None
        below = versions[at + 1:] + versions[:at]
        staying = next((version for version in below if str(version.path) not in doomed), None)
        return None if staying is None else (versions[at], staying)

    def _leave_the_versions(self) -> None:
        if self._comparing:
            self._comparing = False
            self._send(FORGET_VERSIONS)
            self._tell_the_clip_seconds()

    @property
    def current_file(self) -> str:
        item = self._set.playlist.current()
        return "" if item is None else self._file_of(item)

    def _follow(self, video: str) -> None:
        showing = self._item_showing(video)
        if showing is None:
            return
        index, item = showing
        if item is not self._set.playlist.current():
            self._leave_the_versions()
        self._set.come_to(index)
        self.media_changed.emit()

    def _item_showing(self, video: str):
        return next(((index, item) for index, item in enumerate(self._set.playlist.items)
                     if video and self._file_of(item) == video), None)

    def _publish(self) -> None:
        self.shown.hud_changed()

    @property
    def locked(self) -> bool:
        return self._locked

    @property
    def locked_on(self) -> str | None:
        return self._set.current_prompt_id() if self.locked else None

    def slideshow_step(self, delta: int, *, verb: str | None = None) -> None:
        self._on_screen.a_change_was_asked_for()
        self._mind_a_step(delta)
        self._send(verb or (NEXT if delta > 0 else PREV))

    def _a_step_was_asked_for(self, fields: dict) -> int:
        asked = fields.get("asked_load")
        heard_before, self._asked_load_heard = self._asked_load_heard, asked
        if heard_before is _NOT_HEARD_YET or asked in (None, heard_before):
            return 0
        return int(fields.get("asked_step") or 0)

    def _mind_a_step(self, delta: int) -> bool:
        self._lock(False)
        played_on = delta > 0 and self._play_on_past_a_pass_of_one()
        self._leave_the_versions()
        return played_on

    def _play_on_past_a_pass_of_one(self) -> bool:
        self._set.end_a_loop_of_one()
        return self.pass_size() <= 1 and self._browse_it_all()

    def slideshow_toggle_lock(self) -> None:
        self.set_locked(not self.locked)

    def set_locked(self, locked: bool, *, the_session_leads: bool = False) -> bool:
        changes = locked != self.locked
        self._lock(locked, by_him=True)
        current = self._set.playlist.current()
        if locked and current is not None:
            self._gesture_owed_on = self._file_of(current)
            self._the_session_leads = the_session_leads
        return changes

    def _give_the_lock_its_gesture(self, *, locked_on_before: str | None) -> None:
        owed_on, locked_on = self._gesture_owed_on, self._on_funestra.item
        if owed_on is None or not self._locked:
            return
        if locked_on == locked_on_before:
            if locked_on == owed_on:
                self._gesture_owed_on = None
            return
        self._gesture_owed_on = None
        press_timing.pressed("a lock in a slideshow's Funestra")
        self.favorite()
        self._enhance_current()
        press_timing.result_drawn()
        prompt_id = self._set.current_prompt_id()
        if self._actions.lock is not None and prompt_id is not None and not self._the_session_leads:
            self._actions.lock(prompt_id)

    def _lock(self, on: bool, *, by_him: bool = False) -> None:
        if on:
            self._set.end_loop()
            self._send(self._lock_on_the_current() if by_him else LOCK_ON)
        else:
            self._gesture_owed_on = None
            self._send(LOCK_OFF)
        self._publish()

    def slideshow_cull(self) -> None:
        item = self._set.playlist.current()
        if item is None:
            return
        self._leave_the_versions()
        if self._set.unfavorite_current(self._actions.unfavorite):
            self._lock(False)
            self._flash("Unfavorited")
            self._send(NEXT)
        elif item.prompt_id is not None and not item.is_live and self._actions.delete is not None:
            self._condemn(item.prompt_id)
        else:
            self._the_item_on_screen_left(item)

    def _the_item_on_screen_left(self, item) -> None:
        self._lock(False)
        self._send(f"{TRASH} {self._file_of(item)}")
        self._on_funestra = OnTheFunestra()
        self._set.forget_current()
        self._frames.forget(item.prompt_id)
        if self._set.playlist.is_empty():
            self._nothing_is_left()
        elif self._set.end_a_loop_of_one():
            self._lock_what_the_cull_left()
        else:
            self._hand_over()

    def _lock_what_the_cull_left(self) -> None:
        self._lock(True)
        self._flash("Locked")

    def _condemn(self, prompt_id: str) -> None:
        try:
            self._actions.delete(prompt_id)
        except OSError:
            logger.exception("The %s Funestra kept a condemned generation open", self._geometry)
            self._flash("couldn't delete that one — the Funestra still has it open",
                        kind=WARNING, mark="trash")

    def cull(self) -> None:
        self.slideshow_cull()

    def favorite(self) -> bool:
        prompt_id = self._set.current_prompt_id()
        if self._actions.favorite is None or prompt_id is None:
            return False
        self._actions.favorite(prompt_id)
        return True

    def slideshow_reset(self) -> None:
        self._leave_the_versions()
        if self._actions.reset is not None:
            self._actions.reset(self)
            return
        self.reset_in_place()

    def slideshow_order(self, *, latest: bool) -> None:
        if self._actions.reorder is not None:
            self._actions.reorder(self, latest)

    def reset_in_place(self) -> None:
        self._lock(False)
        if self._set.drop_the_filters() or self._set.playlist.is_empty():
            return
        self._set.playlist.restart()
        self._hand_over(land=True)

    def retune(self, items) -> None:
        self._lock(False)
        self._set.retune(items)

    def reorder(self, items, *, order_label: str, keep_slide: bool = False) -> None:
        self._lock(False)
        self._set.reorder(items, order_label=order_label, keep_slide=keep_slide)

    def take_in(self, items, filters: SlideshowFilters, *, order_label: str) -> bool:
        taken = self._set.take_in(items, filters, order_label=order_label)
        if taken:
            self._lock(False)
        return taken

    def show_item(self, path, *, lock: bool = False) -> bool:
        slide = self._set.slide_for_path(path)
        if slide is None:
            return False
        if not (lock and self._is_the_slide_on_show(slide)) and not self._jump_to(slide):
            return False
        if lock:
            self.set_locked(True)
        return True

    def play_from_beside(self, prompt_id: str) -> bool:
        shown = self._set.map()
        slide = next((cell for cell in (() if shown is None else shown.cells())
                      if cell.prompt_id == prompt_id), None)
        if slide is None or not (self._set.loops(prompt_id) or self._actions.plays_in_genau(prompt_id)):
            return False
        return self._jump_to(slide)

    def leave_the_loop(self) -> None:
        self._set.end_loop()

    def leave_a_loop_of_genaus_items_alone(self) -> None:
        if all(self._actions.plays_in_genau(item.prompt_id) for item in self._set.playlist.items):
            self.leave_the_loop()

    def _is_the_slide_on_show(self, slide) -> bool:
        current = self._set.playlist.current()
        return current is not None and str(current.path) == str(slide.path)

    def switch_to(self, path) -> None:
        if self.show_item(path):
            self._flash("Switched")

    def show_locked(self, path) -> None:
        self.show_item(path, lock=True)

    def _jump_to(self, slide) -> bool:
        if self._elsewhere(slide):
            return False
        self._lock(False)
        self._set.jump_to(slide)
        self._leave_the_versions()
        self._send(play_file(self._funestra_item(slide)))
        self._publish()
        return True

    def hud_map(self):
        return self._set.map()

    def pass_size(self) -> int:
        return len(self._set.playlist)

    def slideshow_loop(self, axis: str) -> None:
        if not axis:
            if self._set.end_loop(self._browse_it_all):
                self._flash("Loop off")
            return
        if self._set.start_loop(axis):
            self._flash(looping_note(self._set))
        else:
            self._lock_what_is_on_screen()

    def _lock_what_is_on_screen(self) -> None:
        self.set_locked(True)
        self._flash("Locked")

    def _browse_it_all(self) -> bool:
        if self._actions.browse_all is None:
            return False
        return bool(self._actions.browse_all(self))

    def slideshow_loop_cycle(self) -> None:
        stop = self._set.step_loop(self.locked, self._browse_it_all)
        if stop == LOCK:
            self._lock_what_is_on_screen()
        elif stop:
            self._flash(looping_note(self._set))
        else:
            self._flash("Unlocked" if self.locked else "Loop off")
            self._lock(False)

    def slideshow_more_seeds(self) -> None:
        if self._set.more_seeds():
            self._flash("More seeds")
        else:
            self._flash("Widening net failed", kind=WARNING)

    def slideshow_nav(self, direction: str) -> None:
        target = self._set.nav_target(direction)
        if target is None:
            self._flash("Nothing that way", kind=WARNING)
            return
        self._jump_to(target)

    def slideshow_cycle(self, axis: str) -> None:
        target = self._set.nav_target(_CYCLES_TOWARD[axis])
        if target is None:
            self._flash(f"No other {axis}s", kind=WARNING)
            return
        self._jump_to(target)
        said = "Next seed" if axis == SEED else self._action_now_on_screen()
        if said:
            self._flash(said)

    def _action_now_on_screen(self) -> str:
        action = self._set.action_on_screen()
        return f"Action: {action}" if action else ""

    @property
    def hud_prompt_id(self) -> str:
        return self._set.current_prompt_id() or ""

    @property
    def hud_is_favorite(self) -> bool:
        return self._set.is_favorite

    @property
    def hud_item_name(self) -> str:
        return self.hud_name_of(self.hud_prompt_id)

    def hud_name_of(self, prompt_id: str | None) -> str:
        name_of = self._actions.name_of
        if name_of is None or not prompt_id:
            return ""
        try:
            return name_of(prompt_id) or ""
        except Exception:
            return ""

    @property
    def hud_item_note(self) -> str:
        return item_note(self._set, versions=self._versions_of_the_slide(),
                         version_index=self._version_index())

    @property
    def hud_favorites_filter(self) -> bool:
        return self._set.filters.favorites

    @property
    def hud_enhanced_filter(self) -> bool:
        return self._set.filters.enhanced

    @property
    def hud_action_filter(self) -> str:
        return self._set.filters.action

    @property
    def hud_order_label(self) -> str:
        return self._set.order_label

    def toggle_favorites_filter(self) -> bool:
        return self.set_favorites_filter(not self._set.filters.favorites)

    def set_favorites_filter(self, on: bool) -> bool:
        return self._set.set_filters(replace(self._set.filters, favorites=bool(on)))

    def toggle_enhanced_filter(self) -> bool:
        return self.set_enhanced_filter(not self._set.filters.enhanced)

    def set_enhanced_filter(self, on: bool) -> bool:
        return self._set.set_filters(replace(self._set.filters, enhanced=bool(on)))

    @property
    def hud_media(self) -> Included:
        filters = self._set.filters
        return (filters.images, filters.videos)

    def set_media(self, included: Included) -> bool:
        images, videos = included
        return self._include(media_pair(""), included,
                             replace(self._set.filters, images=images, videos=videos))

    @property
    def hud_geometries(self) -> Included:
        filters = self._set.filters
        return (filters.portrait, filters.landscape)

    def set_geometries(self, included: Included) -> bool:
        portrait, landscape = included
        filters = replace(self._set.filters, portrait=portrait, landscape=landscape)
        if self._actions.geometries_chosen is not None:
            self._actions.geometries_chosen(self, filters)
            self._set.library_moved()
        return self._include(geometry_pair(""), included, filters)

    def _include(self, pair: InclusionPair, included: Included,
                 filters: SlideshowFilters) -> bool:
        if filters == self._set.filters:
            return False
        answer = answer_to_a_narrowing(
            pair.flash(included), nothing_left=not self._set.leaves_something(filters),
            things="items")
        if answer.holds_what_is_on_screen:
            self._set.hold_the_slide_under(filters)
            self.set_locked(True)
        else:
            self._set.set_filters(filters)
        self._flash(answer.says, kind=WARNING if answer.warns else INFO)
        return True

    def voice_target(self):
        return self._set.current_prompt_id()

    def back_to_what_was_said_over(self, said_at: float | None) -> str | None:
        said_over = self._said_over(said_at)
        if said_over is None:
            return self.voice_target()
        if said_over is not self._set.playlist.current():
            self._jump_to(said_over)
        return said_over.prompt_id

    def moved_on_by_itself_since(self, said_at: float) -> bool:
        said_over = self._on_screen.path_at(said_at)
        return bool(said_over) and said_over != self._on_screen.path_at(float("inf"))

    def _said_over(self, said_at: float | None):
        showing = (self._item_showing(self._on_screen.path_at(said_at))
                   if said_at is not None else None)
        return showing[1] if showing else None

    def holds(self, prompt_id: str) -> bool:
        return self._set.holds(prompt_id)

    def note_added(self, slide: Slide) -> None:
        prompt_id = slide.prompt_id
        self._set.remember(slide)
        if self._set.playlist.replace_live(prompt_id, slide.path, slide.media_type, slide.still):
            self._hand_over(land=True)
            self._frames.forget(prompt_id)
        elif self._set.join(slide) or (
                self._set.passes(slide)
                and self._set.playlist.replace_file(prompt_id, slide.path, slide.media_type,
                                                    slide.still)):
            self._set.a_row_played_whole_is_its_loop()
            self._hand_over()

    def note_enhanced(self, prompt_id: str, path, media_type: str = MediaType.IMAGE,
                      still=None) -> None:
        self._set.note_enhancement_landed(prompt_id)
        upgraded = self._set.upgrade(prompt_id, path, media_type, still)
        if self._set.playlist.replace_item(prompt_id, path, media_type, still):
            if self._set.current_prompt_id() == prompt_id:
                self._frame_on_funestra = None
                self._send(f"{SHOW_FRAME} {path}")
                self._take_the_whole_clip_seconds_unless_being_made()
            self._hand_over()
        elif upgraded is not None and self._set.join(upgraded):
            self._hand_over()
        self._publish()

    def note_versions_deleted(self, prompt_id: str, path, media_type: str = MediaType.IMAGE,
                              still=None, *, versions: dict) -> None:
        for slide in self._set.playlist.items:
            if slide.prompt_id == prompt_id:
                self._versions.pop(self._file_of(slide), None)
        self._take_versions(versions)
        self._set.upgrade(prompt_id, path, media_type, still)
        if self._set.playlist.replace_item(prompt_id, path, media_type, still):
            self._hand_over()
        self._publish()

    def show_again(self, path) -> None:
        if str(path) in (self._on_funestra.file, self._on_funestra.item):
            self._send(f"{SHOW_FRAME} {path}")

    def _enhance_current(self) -> None:
        current = self._set.playlist.current()
        if self._actions.enhance is None or current is None or current.is_live:
            return
        prompt_id = current.prompt_id
        if prompt_id is None:
            return
        if self._actions.enhance(prompt_id):
            self._set.note_enhancement_asked(prompt_id)
            self._publish()

    def note_generating(self, prompt_id: str, frame: bytes) -> None:
        if self._set.playlist.update_live(prompt_id, frame):
            self._show_what_is_being_made()
        elif (self._set.first_offer_of(prompt_id) and self._frames.write(prompt_id, frame)
              and self._set.join_live(prompt_id, frame)):
            self._hand_over()

    def note_in_flight(self, prompt_ids) -> None:
        gone = [prompt_id for prompt_id in self._set.live_ids()
                if prompt_id not in prompt_ids]
        if not gone:
            return
        for prompt_id in gone:
            self._set.forget_id(prompt_id)
        if self._set.playlist.is_empty():
            self.close()
        else:
            self._hand_over(land=True)
        for prompt_id in gone:
            self._frames.forget(prompt_id)

    def note_enhancing(self, statuses: dict, frames=None) -> None:
        self._set.note_enhancing(statuses, frames)
        self._show_what_is_being_made()
        self._take_the_whole_clip_seconds_unless_being_made()
        self._publish()

    def _take_the_whole_clip_seconds_unless_being_made(self) -> None:
        current = self._set.playlist.current()
        if self._held_short and current is not None and not self._set.being_made(current):
            self._send(f"{HOLD_IMAGE} 0")
            self._held_short = False

    def lead_with_what_is_being_made(self) -> None:
        if not self.locked and self._set.lead_with_what_is_being_made():
            self._hand_over(land=True)
            self._publish()

    def watch(self, prompt_id: str) -> None:
        self._set.watched = prompt_id

    def follow_what_is_being_made(self) -> None:
        self._set.lead_with_what_is_being_made()
        self._following = self._set.current_prompt_id()
        self._hand_over(land=True)
        self._publish()

    def osr2_seat(self):
        return self.shown.osr2_seat()

    @property
    def following(self):
        in_play = rotated_onto(self._set.playlist.in_play_order(), self._set.playlist.current())
        return in_play[1] if len(in_play) > 1 else None

    def video_on_screen(self) -> str | None:
        if self.shown.player is None or self._video_on_screen() is None:
            return None
        return self._set.current_prompt_id()

    def video_file_on_screen(self) -> str | None:
        return self._video_on_screen()

    def plays(self, prompt_id: str) -> bool:
        video = self._video_on_screen()
        return (video is not None and self.shown.plays_the_slideshow
                and self._set.current_prompt_id() == prompt_id
                and self._on_funestra.file == video)

    def scrub_to_ms(self, ms: int) -> None:
        self.playhead.scrub_to_ms(ms)
        self._send(scrub_to(ms, self._on_funestra.file))

    def scrub_done(self) -> None:
        self.playhead.scrub_done()
        self._send(SCRUB_DONE)

    def _video_on_screen(self) -> str | None:
        current = self._set.playlist.current()
        if current is None or current.is_live or self._frame_on_funestra is not None:
            return None
        versions = self._versions_of_the_slide()
        shown = versions[self._version_index()] if self._comparing and versions else current
        return str(shown.path) if shown.media_type == MediaType.VIDEO else None

    def set_paused(self, paused: bool) -> None:
        self.shown.room_paused(paused)

    def pause_for_request(self, paused: bool, note: str = "") -> None:
        self._request_holds_it = paused
        self._tell_the_hold()
        self.shown.dictating(note if paused else "")

    def note_request(self, message: str, request=None, *, working: bool = False,
                     kind: str = INFO) -> None:
        self.shown.request_message(message, request, working=working, kind=kind)

    def show_his_words(self, words: str) -> None:
        self.shown.flash(words, mark=HEARD_MARK)

    def note_voice_command(self, message: str, *, kind: str = INFO) -> None:
        self._flash(message, kind=kind, mark=HEARD_MARK)

    def note_voice_run(self, prompt_id, message: str, *, kind: str = INFO) -> None:
        if prompt_id is not None:
            self._set.note_enhancement_asked(prompt_id)
            self._publish()
        self.note_voice_command(message, kind=kind)

    def say(self, message: str) -> None:
        self._flash(message)

    def _flash(self, message: str, *, kind: str = INFO, mark: str = "") -> None:
        if shows_beside_his_words(kind):
            self.shown.flash(message, kind=kind, mark=mark_of_a_message_said_now(mark))

    def release_media(self, paths, *, the_item_stays: bool = False) -> None:
        doomed = {str(path) for path in paths}
        current = self._set.playlist.current()
        showing = self._on_funestra.file or self._on_funestra.item
        on_screen = {showing, self._on_funestra.item,
                     None if current is None else self._file_of(current)}
        if not doomed & on_screen:
            return
        step = (self._step_off_a_doomed_version(showing, doomed)
                if the_item_stays and showing else None)
        if step is not None:
            self._send(step_version(1, [self._version_item(version) for version in step]))
            return
        self._leave_the_versions()
        if current is not None:
            self._the_item_on_screen_left(current)

    def let_go_of(self, prompt_ids: set[str]) -> None:
        current = self._set.playlist.current()
        if current is not None and current.prompt_id in prompt_ids:
            self._leave_the_versions()
            self._the_item_on_screen_left(current)

    def _nothing_is_left(self) -> None:
        if self._actions.reset is not None:
            self._actions.reset(self)
        if self._set.playlist.is_empty():
            self.close()

    def state(self) -> SlideshowState:
        return self._set.state(locked=self.locked, version_index=self._version_index())

    def resume(self, state: SlideshowState, *, opened_on_it: bool = False) -> bool:
        if not self._set.resume(state, lead=not opened_on_it):
            return False
        self._hand_over(land=not opened_on_it)
        if state.version_index and self._set.current_prompt_id() == state.current:
            self.slideshow_step_version(state.version_index)
        if state.locked:
            self._lock(True)
        return True

    def whole_set(self) -> list[Slide]:
        return self._set.whole_set()

    @property
    def filters(self) -> SlideshowFilters:
        return self._set.filters

    def take_up(self, filters: SlideshowFilters, *, keep_the_slide: bool = False) -> None:
        self._set.take_up(filters, keep_the_slide=keep_the_slide)

    def is_showing(self) -> bool:
        return self._open

    def close(self) -> None:
        if not self._open:
            return
        self._open = False
        if self._comparing:
            self._send(f"{SET_PACE} {self._clip_seconds.seconds}")
        if self._hold_told:
            self._send(HOLD_OFF)
        slide = self._set.playlist.current()
        self._timer.stop()
        self._status_written.close()
        self.shown.gone()
        self._frames.forget_all()
        self.closed.emit(self)
        if slide is not None:
            self.open_requested.emit(slide[2])
