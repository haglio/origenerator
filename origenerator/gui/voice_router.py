from __future__ import annotations

import logging
from enum import Enum
from typing import Protocol

from funestra.main_hud import OSR2_RETRACTED
from funestra.missed_words import DID_NOT_CATCH_IT, Miss
from funestra.omnipause import DURING_OMNIPAUSE, VoiceHolds, ignored
from funestra.on_screen_history import OnScreenHistory
from funestra.osr2_visualizer import DRIVEN_BY_ROBOT_HAND
from funestra.said_to_a_funestra import missed
from funestra.said_to_either_app import said_in
from funestra.said_to_the_osr2 import WHILE_THE_ROBOT_HAND_IS_NOT_DRIVING
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QWidget
from shared_ui import press_timing
from shared_ui.message_shape import (
    ERROR,
    INFO,
    WARNING,
    answering_his_command,
    answering_what_he_said,
)

from origenerator import gallery, prompt_edit, request_settings
from origenerator.animate_command import AnimateRequest
from origenerator.gallery.collection import collection
from origenerator.generation_config import filled_params
from origenerator.gui.inflight_items import requested_of
from origenerator.gui.open_setters import ForTheSetter, OpenSetters
from origenerator.gui.picking import Picks
from origenerator.gui.request_answering import RequestAnswerer
from origenerator.gui.voice_wiring import VoiceSources, VoiceSwitches
from origenerator.setter_voice import setter_phrases
from origenerator.voice.app_commands import (
    DRIVE_SWITCH as _DRIVE,
)
from origenerator.voice.app_commands import (
    FUNSCRIPTS_SWITCH as _FUNSCRIPTS,
)
from origenerator.voice.app_commands import (
    MIC_SWITCH as _MIC,
)
from origenerator.voice.app_commands import (
    MOTION_MOVES as _MOTION,
)
from origenerator.voice.app_commands import (
    POPULATE_SWITCH as _POPULATE,
)
from origenerator.voice.app_commands import (
    RADIO_SWITCH as _RADIO,
)
from origenerator.voice.app_commands import (
    SWITCHES as _SWITCHES,
)
from origenerator.voice.app_commands import (
    SWITCHES_A_HOST_HOLDS,
    AppCommand,
    BarSetting,
    GoToCollection,
    answered_during,
    phrases_heard_only_outright,
    sets_the_osr2s_speed,
)
from origenerator.voice.commands import (
    CollectionCommand,
    SlideshowControl,
    SurfaceCommand,
    app_command_with_geometry,
    match_voice_command,
    split_geometry,
    spoken_phrases,
)
from origenerator.voice.dictation import (
    CANCEL_WORD,
    CANCELED,
    COMPLETED,
    RETRY_WORD,
    SUBMIT_WORD,
    RequestDictation,
    SpokenRequest,
)
from origenerator.voice.listener import CommandAndRequestListener, Phrases
from origenerator.voice.said_actions import NarrowToAction, action_phrases, match_an_action
from origenerator.voice.said_to_a_funestra import ToTheSlideshow
from origenerator.voice.slideshow_commands import SlideshowCommand
from origenerator.voice.written import as_the_app_writes_it
from origenerator.workflows import WORKFLOW_REGISTRY

REQUEST_KIND = "request"

logger = logging.getLogger(__name__)


_ENHANCED_SAID = {AppCommand.ENHANCED_ON: True, AppCommand.ENHANCED_OFF: False}


_BARS = {
    "speed": "set_speed",
    "amp": "set_amplitude",
    "center": "set_center",
}

_BUTTON_REFUSALS = {
    AppCommand.BACK: "nowhere back",
    AppCommand.FORWARD: "nowhere forward",
    AppCommand.CULL: None,
    AppCommand.FAVORITE: None,
    AppCommand.UNDO: None,
    AppCommand.REDO: None,
    AppCommand.GROUP: "pick some folders first",
}

_ABOUT_THE_PICKED_TILE = frozenset({AppCommand.CULL, AppCommand.FAVORITE})

_ABOUT_THE_SLIDE = frozenset({
    AppCommand.BACK, AppCommand.FORWARD, AppCommand.CULL,
    AppCommand.LOCK, AppCommand.UNLOCK, AppCommand.FAVORITE,
})


class VoiceHost(Protocol):
    def selected_generation(self) -> str | None: ...

    def queue_request(self, row, workflow, params, spoken, revision) -> tuple[str, str]: ...


def _named(picks: Picks) -> str:
    return "|".join(sorted(map(str, picks.picked))) + f"#{picks.anchor}"


def _command_in(matched):
    if isinstance(matched, SlideshowControl) and matched.command is SlideshowCommand.START:
        return AppCommand.PLAY
    return matched.command if isinstance(matched, SurfaceCommand) else matched


def _spoken_name(matched) -> str:
    command = _command_in(matched)
    return command.name if isinstance(command, Enum) else type(matched).__name__


class VoiceRouter(QObject):
    def __init__(self, host: VoiceHost, sources: VoiceSources, *, parent: QObject, motion):
        super().__init__(parent)
        self._host = host
        self._db = sources.db
        self._slideshows = sources.slideshows
        self._client = sources.client
        self._starting = sources.starting
        self._toc = sources.toc
        self._pane = sources.pane
        self._enhancing = sources.enhance
        self._combine = sources.combine
        self._setters = sources.setters if sources.setters is not None else OpenSetters()
        self.listener = CommandAndRequestListener(
            command_matcher=match_voice_command,
            bare_matcher=self._bare_command,
            dictation=RequestDictation(),
            phrases=Phrases(spoken_phrases() | setter_phrases() | action_phrases(),
                            phrases_heard_only_outright(),
                            said_in),
        )
        self.listener.heard.connect(self._on_heard)
        self.listener.missed.connect(self._on_missed)
        self.listener.error.connect(self._on_error)
        self.listener.not_caught.connect(self._on_not_caught)
        self.listener.unsure.connect(self._on_unsure)
        self.listener.request.connect(self.on_spoken_request)
        self.requests = sources.requests or RequestAnswerer(
            sources.db, sources.jobs, sources.client, parent=self)
        self._request_target: str | None = None
        self._switches: dict[str, QWidget | None] = {}
        self._buttons: dict = {}
        self._reference: QWidget | None = None
        self._quit = None
        self._picks_over_time = OnScreenHistory()
        self._picks_named: dict[str, Picks] = {}
        self._enhance = None
        self._holds = VoiceHolds()
        self._words = ""
        self._hold_the_motion(motion)

    def _hold_the_motion(self, motion) -> None:
        self._motion = motion
        self._motion_moves = {
            command: (getattr(motion, method) if motion else None, argument)
            for command, (method, argument) in _MOTION.items()
        }
        self._bar_setters = {
            bar: getattr(motion, setter) if motion else None
            for bar, setter in _BARS.items()
        }

    def become_hosted(self) -> None:
        self._hold_the_motion(None)
        self._switches.update(dict.fromkeys(SWITCHES_A_HOST_HOLDS))
        self._holds = VoiceHolds()

    def become_standalone(self, motion, *, radio, drive, funscripts, mic) -> None:
        self._hold_the_motion(motion)
        self._switches.update({_RADIO: radio, _DRIVE: drive, _FUNSCRIPTS: funscripts,
                               _MIC: mic})

    def bind_the_buttons(self, switches: VoiceSwitches, *, actions, enhance, quit) -> None:
        self._switches = {_POPULATE: switches.populate, _RADIO: switches.radio,
                          _DRIVE: switches.drive, _FUNSCRIPTS: switches.funscripts,
                          _MIC: switches.mic}
        self._buttons = dict(actions)
        self._reference = switches.reference
        self._quit = quit
        self._enhance = enhance

    def listening(self) -> bool:
        button = self._switches.get(_MIC)
        return button is not None and button.isChecked()

    def mic_toggled(self, _on: bool) -> None:
        self.sync()

    def sync(self) -> None:
        if not self.listening():
            self.shut_the_mic()
            return
        self.listener.start_commands(self.on_command)

    def shut_the_mic(self) -> None:
        self.listener.stop_commands()

    def close(self) -> None:
        self.shut_the_mic()
        self.listener.close()

    def _on_heard(self, text: str) -> None:
        if any(char.isalpha() for char in text):
            self._words = as_the_app_writes_it(text)
            self._slideshows.show_his_words(self._words)

    def room_paused(self, paused: bool, *, at: float) -> None:
        self._holds.change(DURING_OMNIPAUSE if paused else None, at=at)

    def _on_missed(self, text: str) -> None:
        self._slideshows.note_voice_command(missed(text), kind=WARNING)

    def _on_not_caught(self) -> None:
        self._slideshows.note_voice_command(DID_NOT_CATCH_IT, kind=WARNING)

    def _on_unsure(self, miss: Miss) -> None:
        self._slideshows.note_voice_command(miss.shown, kind=WARNING)

    def accept(self) -> bool:
        return self.listener.accept()

    def _on_error(self, message: str) -> None:
        self._slideshows.note_voice_command(message, kind=ERROR)

    def _bare_command(self, text: str):
        if self._setters.knows(text):
            return ForTheSetter(text)
        return app_command_with_geometry(text) or match_an_action(text)

    def run_spoken_command(self, text: str, said_at: float | None = None) -> bool:
        self._words = as_the_app_writes_it(text)
        with answering_what_he_said():
            return self._run_what_he_said(text, said_at)

    def _run_what_he_said(self, text: str, said_at: float | None) -> bool:
        geometry, rest = split_geometry(text)
        spoken = self.listener.push_dictation(rest, spoken_at=said_at)
        if spoken is not None:
            self.on_spoken_request(spoken, geometry=geometry)
            return True
        if self._setters.hear(text):
            return True
        bare = self.listener.bare_command(text)
        if bare is not None:
            self.on_command(bare, said_at)
            return True
        matched = match_voice_command(text)
        if matched is None:
            logger.info("Voice (from the session): a %d-word utterance matched no command",
                        len(text.split()))
            return False
        self.on_command(matched, said_at)
        return True

    def on_command(self, matched, said_at: float | None = None) -> None:
        press_timing.pressed(f"the spoken command {_spoken_name(matched)}")
        with answering_his_command():
            self._answer(matched, said_at)

    def _answer(self, matched, said_at: float | None) -> None:
        hold = self._holds.now if said_at is None else self._holds.when(said_at)
        if hold is not None and _command_in(matched) not in answered_during(hold):
            self._slideshows.note_voice_command(hold.ignored(self._words), kind=WARNING)
        elif isinstance(matched, ForTheSetter):
            self._setters.hear(matched.text)
        elif isinstance(matched, CollectionCommand):
            self._slideshows.play_collection(matched)
        elif isinstance(matched, SlideshowControl):
            self._slideshows.run_slideshow_command(matched.command, matched.geometry)
        elif isinstance(matched, SurfaceCommand):
            if isinstance(matched.command, (AppCommand, GoToCollection)):
                self._run_app_command(matched.command, matched.geometry, said_at)
            else:
                self._on_image_command(matched, said_at)
        elif isinstance(matched, (AppCommand, GoToCollection)):
            self._run_app_command(matched, said_at=said_at)
        elif isinstance(matched, BarSetting):
            self._set_motion_bar(matched)
        elif isinstance(matched, ToTheSlideshow):
            self._say_to_the_slideshow(matched, said_at)
        elif isinstance(matched, NarrowToAction):
            self._slideshows.narrow_to_action(matched.action)
        else:
            logger.warning("Voice: no arm for a matched %s", type(matched).__name__)

    def _run_app_command(self, command: AppCommand | GoToCollection, geometry: str | None = None,
                         said_at: float | None = None) -> None:
        if isinstance(command, GoToCollection):
            self._go_to_collection(command.key, geometry)
        elif command in _ENHANCED_SAID:
            self._slideshows.set_enhanced_filter(geometry, _ENHANCED_SAID[command])
        elif command is AppCommand.FAVORITES_OFF:
            self._slideshows.set_favorites_filter(geometry, False)
        elif command is AppCommand.FILTER_OFF:
            self._slideshows.clear_action_filter(geometry)
        elif command in _SWITCHES:
            self._flip_switch(command)
        elif (answer := self._answer_for_the_whole_app(command)) is not None:
            answer()
        elif command in _MOTION:
            self._move_the_motion(command)
        elif self._slideshows.showing is not None and command in _ABOUT_THE_SLIDE:
            self._slideshows.run_on_slide(command, said_at, words=self._words)
        else:
            self._run_in_gallery(command, said_at)

    def _answer_for_the_whole_app(self, command: AppCommand):
        return {
            AppCommand.SWITCH: self._slideshows.switch_sides,
            AppCommand.PAUSE: lambda: self._slideshows.set_the_room_paused(True),
            AppCommand.PLAY: lambda: self._slideshows.set_the_room_paused(False),
            AppCommand.STOP: self._stop_everything,
            AppCommand.QUIT: self._quit,
            AppCommand.REFERENCE: lambda: self._reference.setChecked(
                not self._reference.isChecked()),
            AppCommand.REFERENCE_CLOSE: lambda: self._reference.setChecked(False),
        }.get(command)

    def _stop_everything(self) -> None:
        self._slideshows.set_the_room_paused(True)
        drive = self._switches.get(_DRIVE)
        if drive is not None and drive.isEnabled():
            drive.set_state(OSR2_RETRACTED)

    def note_picks(self, picks: Picks, *, now: float) -> None:
        name = _named(picks)
        self._picks_named[name] = picks
        self._picks_over_time.observe(name, now=now, playing_for=0.0)

    def _go_to_collection(self, key: str, geometry: str | None = None) -> None:
        if not self._toc.stand_in_collection(key, geometry):
            self._slideshows.note_voice_command(f"no {collection(key).label} collection yet",
                                                kind=WARNING)

    def _say_to_the_slideshow(self, said: ToTheSlideshow, said_at: float | None) -> None:
        if not self._slideshows.press_on_the_slideshow(said.verb, said.geometry, said_at):
            showing = f"{said.geometry} slideshow" if said.geometry else "slideshow"
            self._slideshows.note_voice_command(f"No {showing} showing", kind=WARNING)

    def _flip_switch(self, command: AppCommand) -> None:
        switch, want, name = _SWITCHES[command]
        button = self._switches[switch]
        if button is None:
            self._slideshows.note_voice_command(f"{name} is the session's here", kind=WARNING)
            return
        if not button.isEnabled():
            self._slideshows.note_voice_command(f"{name} can't be switched here", kind=WARNING)
            return
        on = (not button.isChecked()) if want is None else want
        button.setChecked(on)

    def _move_the_motion(self, command: AppCommand) -> None:
        move, argument = self._motion_moves[command]
        if not self._the_motion_answers(command, move):
            return
        move() if argument is None else move(argument)

    def _the_motion_answers(self, command: AppCommand | BarSetting, move) -> bool:
        if move is None:
            self._say_the_motion_is_the_sessions()
            return False
        if sets_the_osr2s_speed(command) and not self._the_robot_hand_drives():
            self._slideshows.note_voice_command(
                ignored(WHILE_THE_ROBOT_HAND_IS_NOT_DRIVING, self._words), kind=WARNING)
            return False
        return True

    def _the_robot_hand_drives(self) -> bool:
        drive = self._switches.get(_DRIVE)
        return drive is not None and drive.source() == DRIVEN_BY_ROBOT_HAND

    def _say_the_motion_is_the_sessions(self) -> None:
        self._slideshows.note_voice_command("the motion is the session's here", kind=WARNING)

    def _set_motion_bar(self, setting: BarSetting) -> None:
        set_the_bar = self._bar_setters[setting.bar]
        if not self._the_motion_answers(setting, set_the_bar):
            return
        set_the_bar(setting.value)

    def _run_in_gallery(self, command: AppCommand, said_at: float | None = None) -> None:
        if command in (AppCommand.LOCK, AppCommand.UNLOCK):
            self._slideshows.note_voice_command(f"No slideshow to {command.value}",
                                    kind=WARNING)
            return
        if command in _ABOUT_THE_PICKED_TILE:
            self._pick_again_what_was_picked_at(said_at)
        button, press = self._buttons[command]
        self._press_gallery_pane_button(button, press, _BUTTON_REFUSALS[command])

    def _pick_again_what_was_picked_at(self, said_at: float | None) -> None:
        if said_at is None:
            return
        picks = self._picks_named.get(self._picks_over_time.path_at(said_at))
        if picks is not None and picks.picked and picks != self._pane.picks():
            self._pane.pick_again(picks)

    def _press_gallery_pane_button(self, button, press, refusal: str | None = None) -> None:
        if button.isHidden() or not button.isEnabled():
            self._slideshows.note_voice_command(refusal or button.toolTip(), kind=WARNING)
            return
        press()

    def _on_image_command(self, command, said_at: float | None = None) -> None:
        slideshow = self._slideshows.surface_for(command.geometry)
        if slideshow is None:
            if command.command == gallery.ENHANCE_COMMAND:
                self._press_gallery_pane_button(*self._enhance)
            return
        target = slideshow.back_to_what_was_said_over(said_at)
        if isinstance(command.command, AnimateRequest):
            prompt_id, message, kind = self._combine.animate_it(target, command.command)
        elif command.command == gallery.ENHANCE_COMMAND:
            prompt_id, message, kind = self._enhancing.enhance_it(target)
        else:
            prompt_id, message, kind = self._enhancing.fix_parts(target, command.command)
        slideshow.note_voice_run(prompt_id, message, kind=kind)

    def on_spoken_request(self, spoken, geometry: str | None = None) -> None:
        slideshow = self._slideshows.surface_for(geometry)
        if self._request_target is None:
            self._request_target = self._target_of(slideshow, spoken.opened_at)
        if spoken.listening:
            self._pause_for_request(slideshow, spoken)
            return
        target = self._request_target
        self._request_target = None
        self._pause_for_request(slideshow, spoken)
        if spoken.state is CANCELED:
            self._answer_request(slideshow, "request canceled", spoken)
            return
        if spoken.state != COMPLETED:
            self._answer_request(slideshow, f"request dropped — never heard “{SUBMIT_WORD}”",
                                 spoken)
            return
        self._begin_request(target, spoken, geometry)

    def drop_the_request(self) -> None:
        self.listener.drop_the_request()
        self._request_target = None

    def _target_of(self, slideshow, said_at: float | None) -> str | None:
        if slideshow is not None:
            return slideshow.back_to_what_was_said_over(said_at)
        return self._host.selected_generation()

    def _pause_for_request(self, slideshow, spoken) -> None:
        if slideshow is None:
            return
        note = (f"Request: {spoken.text}… — or say "
                f"“{SUBMIT_WORD}”/“{RETRY_WORD}”/“{CANCEL_WORD}”"
                if spoken.listening else "")
        slideshow.pause_for_request(spoken.listening, note)

    def _answer_request(self, slideshow, message: str, spoken, *,
                        working: bool = False, kind: str = INFO) -> None:
        if slideshow is not None:
            slideshow.note_request(message, spoken, working=working, kind=kind)

    def ask_again_what_a_close_cut_off(self) -> None:
        for kept, asked in self._db.unstarted(REQUEST_KIND):
            spoken = SpokenRequest(COMPLETED, asked["text"], asked.get("heard") or "")
            self._begin_request(asked["prompt_id"], spoken, asked.get("shape"), kept=kept)

    def _begin_request(self, prompt_id: str | None, spoken,
                       geometry: str | None = None, *, kept: int | None = None) -> None:
        row = self._db.get_generation(prompt_id) if prompt_id else None
        slideshow = self._slideshows.surface_for(geometry)
        if row is None:
            self._answer_request(
                slideshow, "nothing on screen to request a change to", spoken)
            return
        workflow = WORKFLOW_REGISTRY.get(row.get("workflow_name") or "")
        if workflow is None or self._client is None:
            self._answer_request(
                slideshow, "this one can't be re-made, so there's nothing to revise",
                spoken)
            return
        params = filled_params(row, workflow)
        if kept is None:
            kept = self._db.record_unstarted(REQUEST_KIND, {
                "prompt_id": row["prompt_id"], "text": spoken.text,
                "heard": spoken.heard, "shape": geometry})
        self._answer_request(slideshow, f"working out “{spoken.text}”…", spoken,
                             working=True)
        standing = self._starting.show(**requested_of(row, workflow, params))
        self.requests.ask(
            row["prompt_id"], (params.get("positive_prompt", ""), params.get("negative_prompt", "")),
            spoken.text,
            settings=request_settings.settings_to_tell(workflow.param_definitions(), params),
            in_scenes=workflow.tells_a_story(), weights=workflow.prompts_take_weights,
            owner=self,
            loading=lambda: self._answer_request(
                slideshow, f"loading the model to work out “{spoken.text}”…", spoken, working=True),
            then=lambda revision, context=(row, workflow, params, spoken, geometry, standing):
                self._on_revised(context, revision, kept=kept))

    def _on_revised(self, context, revision, *, kept: int | None = None) -> None:
        row, workflow, params, spoken, geometry, standing = context
        try:
            self._answer_the_revision((row, workflow, params), spoken, geometry, revision)
        finally:
            self._starting.drop(standing)
            if kept is not None:
                self._db.forget_unstarted(kept)

    def _answer_the_revision(self, asked: tuple, spoken, geometry, revision) -> None:
        slideshow = self._slideshows.surface_for(geometry)
        if revision is None:
            self._answer_request(
                slideshow, f"didn't catch what to change in “{spoken.text}”", spoken,
                kind=WARNING)
            return
        if not revision.changed:
            self._answer_request(
                slideshow, revision.answer or f"“{revision.term}” is already how you asked for it",
                spoken, kind=INFO if revision.answer and not prompt_edit.is_unanswered(revision.answer) else WARNING)
            return
        message, kind = self._host.queue_request(*asked, spoken, revision)
        self._answer_request(slideshow, message, spoken, kind=kind)
