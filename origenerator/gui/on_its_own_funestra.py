from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial

from funestra.dashboard import ALREADY_DONE
from funestra.funestra_verbs import (
    LOCK_PRESSED,
    SET_MAX_INTENSITY,
    SET_TCODE_ENABLED,
    SHOW,
    SPEED_DOWN,
    SPEED_UP,
    playback_rate,
    set_volume,
)
from funestra.genau_buttons import NEXT_FLICK, PREV_FLICK, TRASH_FLICK
from funestra.genaumacher_save import LOGGED_ALREADY_WITH_NOTHING_TO_FLASH, save_a_stroke
from funestra.hud_kinds import MODE_BUTTONS, minimize_funestra_button
from funestra.hud_place import WORN, HudPlace
from funestra.hud_placement import HudCorner
from funestra.messages import MessageReader
from funestra.modes import MainMode
from funestra.osr2_visualizer import DriveHud, DrivePublisher, HeardDrive
from funestra.pointer import OMNIPAUSE_TOGGLE
from funestra.program.asks import FOCUSED, KEY
from funestra.said_to_either_app import KINO, SAVE_FLICK
from funestra.session_quit import SESSION_QUIT
from funestra.status import parse_status
from funestra.volume import SOUND_CHANGES, VolumeHud, changed_by, sound_message
from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QWidget
from shared_ui.message_shape import HEARD_MARK, INFO, time_to_read_ms
from shared_ui.message_window import MessageWindow

from origenerator.fun_time_mode import Rect
from origenerator.genau_flicks import AS_GENAU_STARTS, GenauLeft
from origenerator.gui.hud_queue import QueueFoot
from origenerator.gui.key_meaning import KEYS_BY_THE_NAME_A_FUNESTRA_GIVES, meaning_of
from origenerator.gui.motion_hud import apply_motion
from origenerator.gui.on_a_sessions_funestra import HudOnFile
from origenerator.gui.request_notes import RequestNotes
from origenerator.gui.slideshow_hud import (
    COLLAPSES,
    OPENS_IN,
    THE_SLIDESHOWS_OWN,
    HudPlacement,
)
from origenerator.osr2_controls_commands import orientation_press
from origenerator.slideshow_buttons import PRESSES_ON_THE_QUEUE, answer, answer_pressed_over

logger = logging.getLogger(__name__)


def _log_the_key(name: str, answered: bool) -> None:
    logger.info("Key %s: %s", name, "answered" if answered else "not answered")


_CORNERS = {f"hud_{corner}": corner for corner in HudCorner}
_MODES_PICKED = {**{command: mode for command, _label, mode in MODE_BUTTONS}, KINO: MainMode.KINO}
_GENAUS_STEPS = {"prev": PREV_FLICK, "next": NEXT_FLICK, "trash": TRASH_FLICK, "lock": "lock"}
_ANSWERED_AS_SAID = frozenset({"prev_fix", "next_fix", "cycle_version", "cycle_version_back"})


@dataclass(frozen=True)
class OwnWiring:
    motion: object = None
    radio: object = None
    volume: VolumeHud | None = None
    clock: Callable[[], float] = time.monotonic


USUAL_WIRING = OwnWiring()


@dataclass(frozen=True)
class HudWear:
    place: HudPlace = field(default_factory=HudPlace)
    collapse: object = None
    open_at: object = None
    put_in: object = None


NO_WEAR = HudWear()


def device_rect_of(screen) -> Rect:
    # Qt 6 on Windows: a screen's top-left is in device pixels and its size is in logical ones.
    area, scale = screen.geometry(), screen.devicePixelRatio()
    return Rect(area.x(), area.y(), round(area.width() * scale), round(area.height() * scale))


class _ReadoutOfTheFunestra:
    def __init__(self, program, clock: Callable[[], float]) -> None:
        self._off_the_loop = program.off_the_loop()
        self._clock = clock
        self._hands = DrivePublisher(program.robot_hands_drive_file, publish=self._off_the_loop.publish)
        self._heard = HeardDrive(program.osr2_readout_file, self._off_the_loop.follow)

    def given(self, hand: DriveHud) -> DriveHud:
        self._hands.publish(hand, self._clock())
        return self._heard.latest() or hand

    def close(self) -> None:
        self._off_the_loop.close()


class PlayerOnItsOwnFunestra:
    def __init__(self, *, send: Callable[[str], object],
                 readout: Callable[[DriveHud], DriveHud]) -> None:
        self._send = send
        self.readout = readout
        self.playhead = None
        self.script_drives = False

    def heard(self, fields: dict) -> None:
        self.script_drives = (fields.get("has_funscript") == "1"
                              and fields.get("funscript_resting") != "1")

    def position(self) -> int:
        return self.playhead.position()

    def let_the_script_drive(self, drives: bool) -> None:
        self._send(f"{SET_TCODE_ENABLED} {int(drives)}")

    def set_max_intensity(self, level: int) -> None:
        self._send(f"{SET_MAX_INTENSITY} {level}")


class _FollowedChannel(QObject):
    heard = Signal(dict, dict)

    def __init__(self, channel, parent: QObject, genau=None) -> None:
        super().__init__(parent)
        self._channel = channel
        self._genau = genau
        self.waits_on_the_disk = channel.waits_on_the_disk
        self.write_playlist = channel.write_playlist
        self.send = channel.send
        self.send_all = channel.send_all
        self.status_written = channel.status_written

    def status(self) -> dict[str, str]:
        fields = self._channel.status()
        self.heard.emit(fields, {} if self._genau is None else self._genau.read_status())
        return fields


class _WhereTheFunestraIs(QWidget):
    # Qt asks a question or opens a menu over a QWidget, and the Funestra is another program's
    # window; this one is never shown and only stands where the Funestra is.
    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setGeometry(QRect())


class OnItsOwnFunestra(QObject):
    _stroke_saved = Signal(str)

    def __init__(self, program, orientation: str, actions, wiring: OwnWiring = USUAL_WIRING, *,
                 asks=None, message=None, genau=None, parent=None) -> None:
        super().__init__(parent)
        self._program = program
        self._genau = genau
        self.window = 0
        self._mode = MainMode.KINO
        self._actions = actions
        self._motion = wiring.motion
        self._clock = wiring.clock
        self._hud_orientation = orientation
        self._place = HudPlace()
        self._collapse = self._open_at = self._put_in = None
        self._slideshow = None
        self._paused = False
        self._up = True
        self._over: QRect | None = None
        self.over_the_funestra = _WhereTheFunestraIs()
        self.queue_foot = QueueFoot(actions, beside=lambda: self.over_the_funestra)
        self._hud = HudOnFile(program.channel.hud_file, orientation, self.queue_foot)
        self._readout = _ReadoutOfTheFunestra(program, wiring.clock)
        self._player = PlayerOnItsOwnFunestra(send=program.channel.send, readout=self._readout.given)
        self.channel = _FollowedChannel(program.channel, self, genau)
        self.channel.heard.connect(self._heard_from_the_funestra)
        self._funestras_own = MessageReader(program.funestras_messages_file)
        self._tuner = None if wiring.radio is None else wiring.radio.held_by_a_slideshow()
        opens_at = wiring.volume if wiring.volume is not None else VolumeHud()
        self._volume_told: VolumeHud | None = opens_at
        self._volume_heard: VolumeHud | None = None
        program.channel.send(set_volume(opens_at.volume, muted=opens_at.muted))
        self._note = message if message is not None else MessageWindow()
        self._request_notes = RequestNotes()
        self._note_timer = QTimer(self)
        self._note_timer.setSingleShot(True)
        self._note_timer.timeout.connect(self._refresh_note)
        self._stroke_saved.connect(self._say_the_stroke_saved)
        self._asks = asks
        if asks is not None:
            asks.asked.connect(self.asked)

    def shown_for(self, slideshow) -> OnItsOwnFunestra:
        self._slideshow = slideshow
        self._player.playhead = slideshow.playhead
        return self

    def show_on(self, screen) -> None:
        place = device_rect_of(screen)
        if place == self._program.place and not self._program.minimized:
            return
        if self._program.minimized:
            logger.info("Showing the slideshow's Funestra again after it was minimized")
        self._over = QRect(screen.geometry())
        self.over_the_funestra.setGeometry(self._over)
        self._program.show_on(place)
        self._note.reposition_over(self._over)

    def where_it_shows(self) -> QRect | None:
        if not self._up or self._program.minimized:
            return None
        return self._over

    def wear_the_hud(self, orientation: str, wear: HudWear = NO_WEAR) -> None:
        self._hud_orientation = orientation
        self._hud.wear(orientation)
        self._place = wear.place
        self._collapse, self._open_at, self._put_in = wear.collapse, wear.open_at, wear.put_in
        self.hud_changed()

    @property
    def hud_orientation(self) -> str:
        return self._hud_orientation

    def set_hud_place(self, place: HudPlace) -> None:
        if place != self._place:
            self._place = place
            self.hud_changed()

    @property
    def mode(self) -> MainMode:
        return self._mode

    def genau_left(self) -> GenauLeft:
        if self._genau is None:
            return AS_GENAU_STARTS
        return self._genau.left(showing=self._mode is MainMode.GENAU)

    def genau_playing(self, prompt_id: str):
        if self._genau is None or self._mode is not MainMode.GENAU:
            return None
        return self._genau.on_screen if self._genau.on_screen.plays(prompt_id) else None

    @property
    def plays_the_slideshow(self) -> bool:
        return self._mode is MainMode.KINO

    @property
    def player(self) -> PlayerOnItsOwnFunestra | None:
        return self._player if self.plays_the_slideshow else None

    def show_kino(self) -> None:
        self._show(MainMode.KINO)

    def show_genau(self, path=None) -> bool:
        if self._genau is None:
            return False
        self._genau.show(path)
        self._show(MainMode.GENAU)
        return True

    def _show(self, mode: MainMode) -> None:
        if mode is self._mode:
            return
        self._mode = mode
        self._program.channel.send(f"{SHOW} {mode}")
        self._pause_what_does_not_show()
        self.hud_changed()
        self._slideshow.media_changed.emit()

    def _pick(self, mode: MainMode) -> None:
        if mode is MainMode.GENAU:
            self.show_genau()
            return
        self.show_kino()
        start = self._actions.start_slideshow
        if start is not None and not self._slideshow.whole_set():
            start()

    def _pause_what_does_not_show(self) -> None:
        genau_shows = self._mode is MainMode.GENAU
        self._program.set_paused(self._paused or genau_shows)
        if self._genau is not None:
            self._genau.set_paused(self._paused or not genau_shows)

    def hud_changed(self) -> None:
        if self._slideshow is None or not self._up or not self._hud_orientation:
            return
        placed = {**self._place.saved(WORN), "active": True}
        if self._mode is MainMode.GENAU:
            self._hud.publish_built(partial(self._genau.hud_model, self._hud_orientation), **placed)
            return
        self._hud.publish(
            self._slideshow,
            HudPlacement(hosted=False, drives_the_osr2=self._motion is not None), **placed)

    def asked(self, line: str, at: float) -> None:
        if not self._up:
            return
        command, done, _pressed_at = line.partition(ALREADY_DONE)
        verb, _, rest = command.partition("|")
        if verb == KEY:
            name, _, held = rest.partition("|")
            self._key_by_name(name, held.split("+"), at)
        elif command == SESSION_QUIT:
            self._slideshow.close()
        elif command != FOCUSED and not done:
            self.press(command, at)

    def press(self, command: str, said_at: float | None = None) -> bool:
        answered = self._route(command, said_at)
        logger.info("HUD press %s while %s: %s", command.partition("|")[0],
                    "paused" if self._paused else "playing",
                    "answered" if answered else "not answered")
        if not answered:
            return False
        self._answered()
        return True

    def _route(self, command: str, said_at: float | None) -> bool:
        verb, _, payload = command.partition("|")
        action, path = orientation_press(self._hud_orientation, verb, payload)
        if action in PRESSES_ON_THE_QUEUE:
            self.queue_foot.press(action, path)
        elif action in _MODES_PICKED:
            self._pick(_MODES_PICKED[action])
        elif self._answered_by_what_shows(action):
            pass
        elif verb == OMNIPAUSE_TOGGLE:
            self._toggle_pause()
        elif action in COLLAPSES or action == OPENS_IN:
            self._place_the_hud(action, path)
        elif action in THE_SLIDESHOWS_OWN:
            answer_pressed_over(self._slideshow, action, path, said_at)
        elif action in _CORNERS:
            if self._put_in is not None:
                self._put_in(_CORNERS[action])
        elif action in SOUND_CHANGES:
            self._change_the_sound(action)
        elif (rate := playback_rate(action)) is not None:
            self.channel.send(rate)
        elif command == minimize_funestra_button(self._hud_orientation).command:
            self._program.minimize()
        else:
            return answer_pressed_over(self._slideshow, action, "", said_at)
        return True

    def _answered_by_what_shows(self, action: str) -> bool:
        if self._mode is MainMode.GENAU:
            return self._genau.press(action)
        if action == SAVE_FLICK:
            self._save_a_stroke()
            return True
        return False

    def _place_the_hud(self, action: str, word: str) -> None:
        if action == OPENS_IN:
            if self._open_at is not None:
                self._open_at(word)
        elif self._collapse is not None:
            self._collapse(COLLAPSES[action])

    def set_queue(self, items, foreign: tuple[str | None, ...] = ()) -> None:
        self.queue_foot.set(items, foreign)
        self.hud_changed()

    def press_the_queue(self, verb: str, payload: str) -> None:
        self.queue_foot.press(verb, payload)
        self.hud_changed()

    def _heard_from_the_funestra(self, fields: dict, genaus: dict) -> None:
        if (said := self._funestras_own.take_new()) is not None and said.message:
            self.flash(said.message, kind=said.kind, mark=said.mark)
        if self._genau is not None:
            self._hear_genau(genaus)
        if not fields:
            return
        script_drove = self._player.script_drives
        self._player.heard(fields)
        if self._player.script_drives != script_drove and self._slideshow is not None:
            self._slideshow.script_turn_changed.emit()
        if fields.get("window"):
            self.window = int(fields["window"])
            self._note.stay_above(self.window)
        status = parse_status(fields)
        volume = VolumeHud(volume=int(fields.get("volume") or 0), muted=fields.get("muted") == "1")
        if self._tuner is not None:
            video = bool(status.video) and fields.get("idle") != "1"
            self._tuner.tick(image=True if status.image else (False if video else None),
                             level=None if volume.muted else volume.volume, paused=status.paused)
        self._mind_the_volume(volume)

    def _hear_genau(self, fields: dict) -> None:
        genau_shows = self._mode is MainMode.GENAU
        self._genau.follow_the_speed()
        if self._genau.heard_from(fields) and genau_shows:
            self.hud_changed()

    def _change_the_sound(self, change: str) -> None:
        sound = changed_by(self._volume_told or self._volume_heard or VolumeHud(), change)
        self._volume_told = sound
        self.channel.send(set_volume(sound.volume, muted=sound.muted))
        if self._actions.volume_moved is not None:
            self._actions.volume_moved(sound)
        self.flash(sound_message(sound))

    def _mind_the_volume(self, volume: VolumeHud) -> None:
        heard, self._volume_heard = self._volume_heard, volume
        if self._volume_told is not None:
            if volume == self._volume_told:
                self._volume_told = None
            return
        if heard is not None and volume != heard and self._actions.volume_moved is not None:
            self._actions.volume_moved(volume)

    def room_paused(self, paused: bool) -> None:
        self._paused = paused
        self._pause_what_does_not_show()

    def _toggle_pause(self) -> None:
        if self._actions.omnipause is not None:
            self._actions.omnipause()
        else:
            self.room_paused(not self._paused)

    def _relieve(self) -> None:
        if self._actions.relief is not None:
            self._actions.relief()

    def flash(self, text: str, *, kind: str = INFO, mark: str = "") -> None:
        self._say(text, kind=kind, mark=mark)
        self._note_timer.start(time_to_read_ms(text))

    def dictating(self, note: str) -> None:
        if note:
            self._note_timer.stop()
        self._request_notes.dictating(note)
        self._refresh_note()

    def request_message(self, message: str, request=None, *, working: bool = False,
                     kind: str = INFO) -> None:
        if not self._up:
            return
        if working:
            self._request_notes.working(message, request)
            self._note_timer.stop()
            self._refresh_note()
            return
        self._request_notes.answered(request)
        self.flash(message, kind=kind, mark=HEARD_MARK)

    def _say(self, text: str, *, kind: str, mark: str) -> None:
        if self._over is not None:
            self._note.say_over(self._over, text, kind=kind, mark=mark)

    def _refresh_note(self) -> None:
        if self._request_notes.staying:
            self._say(self._request_notes.staying, kind=INFO, mark=HEARD_MARK)
        else:
            self._note.hide()

    def take_key(self, event) -> None:
        answered = self._key(
            event.key(), shifted=bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier),
            ctrl=bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier),
            alt=bool(event.modifiers() & Qt.KeyboardModifier.AltModifier))
        _log_the_key(QKeySequence(event.key()).toString().lower(), answered)

    def _key_by_name(self, name: str, held: list[str], at: float) -> None:
        key = KEYS_BY_THE_NAME_A_FUNESTRA_GIVES.get(name)
        answered = key is not None and self._key(key, shifted="shift" in held, ctrl="ctrl" in held,
                                                 alt="alt" in held, said_at=at)
        _log_the_key(name, answered or self._press_the_apps_own_shortcut(name, held))

    def _press_the_apps_own_shortcut(self, name: str, held: list[str]) -> bool:
        core = self._actions.core_window() if self._actions.core_window is not None else None
        if core is None:
            return False
        pressed = QKeySequence("+".join([*(part for part in held if part), name]))
        for shortcut in core.findChildren(QShortcut):
            if (shortcut.context() == Qt.ShortcutContext.ApplicationShortcut
                    and shortcut.isEnabled() and shortcut.key() == pressed):
                shortcut.activated.emit()
                return True
        return False

    def _key(self, key, *, shifted: bool, ctrl: bool, alt: bool = False,
             said_at: float | None = None) -> bool:
        action = meaning_of(key, shifted=shifted, ctrl=ctrl, alt=alt)
        if action == "pause_or_cancel_startup":
            self._toggle_pause()
        elif action == "relief_omnipause":
            self._relieve()
        elif self._paused:
            return not (ctrl and alt)
        elif action == "voice_accept":
            if self._actions.accept is None or not self._actions.accept():
                return False
        elif not self._do(action, said_at):
            return False
        self._answered()
        return True

    def _do(self, action: str | None, said_at: float | None) -> bool:
        if action is None:
            return False
        if action == "lock":
            self.channel.send(f"{LOCK_PRESSED} {self._clock() if said_at is None else said_at}")
        if action.startswith(("nav_", "hud_")):
            return self._moves(action)
        if self._mode is MainMode.GENAU:
            if action in _GENAUS_STEPS:
                return self._genau.press(_GENAUS_STEPS[action])
        elif self._kinos(action, said_at):
            return True
        return self._motions(action)

    def _moves(self, action: str) -> bool:
        kind, _, direction = action.partition("_")
        if kind == "nav" and self._mode is not MainMode.GENAU:
            self._slideshow.slideshow_nav(direction)
        elif kind == "hud" and self._actions.move_hud is not None:
            self._actions.move_hud(direction)
        else:
            return False
        return True

    def _kinos(self, action: str, said_at: float | None) -> bool:
        slideshow = self._slideshow
        if action in _ANSWERED_AS_SAID:
            answer(slideshow, action)
        elif action in ("prev", "next"):
            answer_pressed_over(slideshow, action, "", said_at)
        elif action == "trash":
            self._on_the_slide_it_was_pressed_over(slideshow.slideshow_cull, said_at)
        elif action == "lock":
            self._on_the_slide_it_was_pressed_over(slideshow.slideshow_toggle_lock, said_at)
        elif action == "loop":
            slideshow.slideshow_loop_cycle()
        elif action == "favorites_toggle":
            answer(slideshow, "favorites")
        elif action == SAVE_FLICK:
            self._save_a_stroke()
        else:
            return False
        return True

    def _save_a_stroke(self) -> None:
        video = self._slideshow.video_file_on_screen()
        if video is None:
            return
        position_ms = self._player.position()
        threading.Thread(target=lambda: self._stroke_saved.emit(save_a_stroke(video, position_ms)),
                         name="genaumacher save", daemon=True).start()

    def _say_the_stroke_saved(self, message: str) -> None:
        if message != LOGGED_ALREADY_WITH_NOTHING_TO_FLASH and self._up:
            self.flash(message)

    def _motions(self, action: str) -> bool:
        return apply_motion(self._motion, action,
                            robot_hand_drives=self._actions.robot_hand_drives,
                            playback_speed=self.step_the_playback_speed)

    def step_the_playback_speed(self, faster: bool) -> None:
        self.channel.send(SPEED_UP if faster else SPEED_DOWN)

    def _on_the_slide_it_was_pressed_over(self, answer_it, said_at: float | None) -> None:
        if said_at is not None:
            self._slideshow.back_to_what_was_said_over(said_at)
        answer_it()

    def _answered(self) -> None:
        if self._up:
            self._slideshow.tick()
            self.hud_changed()

    def gone(self) -> None:
        if not self._up:
            return
        self._up = False
        self._note_timer.stop()
        self._note.shutdown()
        self.over_the_funestra.deleteLater()
        if self._tuner is not None:
            self._tuner.close()
        if self._genau is not None:
            self._genau.close()
        if self._asks is not None:
            self._asks.stop()
        self._hud.blank()
        self._readout.close()
        self._program.end()
        self._slideshow.deleteLater()
