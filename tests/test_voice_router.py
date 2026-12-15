from __future__ import annotations

import logging

import pytest
from funestra.main_hud import OSR2_RETRACTED
from funestra.missed_words import NOT_SURE_ENOUGH, Miss
from funestra.osr2_visualizer import DRIVEN_BY_FUNSCRIPT, DRIVEN_BY_ROBOT_HAND
from funestra.said_to_either_app import said_in
from PySide6.QtWidgets import QWidget
from shared_ui.message_shape import ERROR, INFO, WARNING, shows_beside_his_words

from origenerator import gallery
from origenerator.action_settings import GENAU, VIDEO
from origenerator.animate_command import AnimateRequest
from origenerator.gallery.collection import ALL_ITEMS_KEY
from origenerator.gui import voice_router as module
from origenerator.gui.gallery_pane_buttons import GROUP_TIP
from origenerator.gui.picking import Picks
from origenerator.gui.starting_rows import StartingRows
from origenerator.gui.voice_router import REQUEST_KIND, VoiceRouter, VoiceSources, VoiceSwitches
from origenerator.prompt_edit import TOO_BUSY, unanswered
from origenerator.setter_voice import setter_phrases
from origenerator.voice import said_actions
from origenerator.voice.app_commands import (
    AppCommand,
    BarSetting,
    GoToCollection,
    phrases_heard_only_outright,
)
from origenerator.voice.commands import (
    CollectionCommand,
    SlideshowControl,
    SurfaceCommand,
    app_command_with_geometry,
    spoken_phrases,
)
from origenerator.voice.dictation import CANCELED, COMPLETED
from origenerator.voice.said_actions import NarrowToAction, action_phrases
from origenerator.voice.slideshow_commands import SlideshowCommand
from tests.real_db import database_in

_A_CLIENT = object()


class FakeSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class FakeListener:
    def __init__(self, **kwargs):
        self.built_with = kwargs
        self.heard = FakeSignal()
        self.missed = FakeSignal()
        self.not_caught = FakeSignal()
        self.unsure = FakeSignal()
        self.error = FakeSignal()
        self.accepts = 0
        self.request = FakeSignal()
        self.commands_on = False
        self.closed = False
        self.bare = None
        self.dictated = None
        self.dictation_fed = []
        self.on_command = None

    def start_commands(self, handler):
        self.commands_on = True
        self.on_command = handler

    def stop_commands(self):
        self.commands_on = False

    def close(self):
        self.stop_commands()
        self.closed = True

    def bare_command(self, text):
        return self.bare

    def accept(self):
        self.accepts += 1
        return True

    def push_dictation(self, text, spoken_at=None):
        self.dictation_fed.append((text, spoken_at))
        return self.dictated


class FakeButton:
    def __init__(self, *, tip="", checked=False, enabled=True, hidden=False,
                 source=DRIVEN_BY_ROBOT_HAND):
        self._tip = tip
        self._source = source
        self._checked = checked
        self._enabled = enabled
        self._hidden = hidden
        self.set_to = []

    def toolTip(self):
        return self._tip

    def isChecked(self):
        return self._checked

    def isEnabled(self):
        return self._enabled

    def isHidden(self):
        return self._hidden

    def source(self):
        return self._source

    def setChecked(self, on):
        self._checked = on
        self.set_to.append(on)

    def set_state(self, state):
        self.set_to.append(state)


class FakeSlideshow:
    def __init__(self, target="g1", said_over=None):
        self.target = target
        self.said_over = said_over or {}
        self.went_back_for = []
        self.said = []
        self.runs = []
        self.pauses = []
        self.requests = []

    def back_to_what_was_said_over(self, said_at):
        self.went_back_for.append(said_at)
        return self.said_over.get(said_at, self.target)

    def note_voice_command(self, message, *, kind=INFO):
        self.said.append(message)

    def note_voice_run(self, prompt_id, message, *, kind):
        self.runs.append((prompt_id, message, kind))

    def pause_for_request(self, paused, note):
        self.pauses.append((paused, note))

    def note_request(self, message, spoken, *, working=False, kind=INFO):
        self.requests.append((message, working, kind))


class FakeSlideshows:
    def __init__(self, showing=None, by_geometry=None):
        self.showing = showing
        self.by_geometry = by_geometry or {}
        self.said = []
        self.kinds = []
        self.heard = []
        self.answered_as_his_command = []
        self.collections_played = []
        self.slideshow_commands = []
        self.filters = []
        self.slide_words = []
        self.sides_switched = 0
        self.presses = []
        self.room_asked = []

    def switch_sides(self):
        self.sides_switched += 1

    def press_on_the_slideshow(self, verb, geometry, said_at=None):
        self.presses.append((verb, geometry))
        return self.showing is not None

    def surface_for(self, geometry):
        return self.by_geometry.get(geometry) if geometry is not None else self.showing

    def note_voice_command(self, message, *, kind=INFO):
        self.said.append(message)
        self.kinds.append(kind)

    def show_his_words(self, words):
        self.heard.append(words)

    def play_collection(self, command):
        self.collections_played.append(command)

    def run_slideshow_command(self, command, geometry):
        self.slideshow_commands.append((command, geometry))
        self.answered_as_his_command.append(not shows_beside_his_words(INFO))

    def set_the_room_paused(self, paused):
        self.room_asked.append(paused)

    def set_enhanced_filter(self, geometry, on):
        self.filters.append(("enhanced" if on else "enhanced off", geometry))

    def set_favorites_filter(self, geometry, on):
        self.filters.append(("favorites" if on else "favorites off", geometry))

    def clear_action_filter(self, geometry):
        self.filters.append(("action filter off", geometry))

    def narrow_to_action(self, action):
        self.filters.append(("action", action))

    def run_on_slide(self, command, said_at=None, *, words=""):
        self.slide_words.append((command, said_at))


class FakeMotion:
    def __init__(self):
        self.speed = 40
        self.amplitude = 50
        self.center = 50
        self.learned = False
        self.geometry_steps = []

    def adjust_speed(self, by):
        self.speed += by

    def adjust_amplitude(self, by):
        self.amplitude += by

    def adjust_center(self, by):
        self.center += by

    def cycle_shape(self, by):
        self.geometry_steps.append(by)

    def toggle_learned(self):
        self.learned = not self.learned

    def set_learned(self, on):
        self.learned = on

    def set_speed(self, value):
        self.speed = value

    def set_amplitude(self, value):
        self.amplitude = value

    def set_center(self, value):
        self.center = value



class FakeHost:
    def __init__(self, *, collections=("__recents__",), selected=None):
        self.collections = set(collections)
        self.selected = selected
        self.picked = Picks()
        self.stood_in = []
        self.enhanced = []
        self.fixed = []
        self.animated = []
        self.queued = []

    def stand_in_collection(self, key, geometry):
        self.stood_in.append((key, geometry))
        return key in self.collections

    def selected_generation(self):
        return self.selected

    def picks(self):
        return self.picked

    def pick_again(self, picks):
        self.picked = picks

    def enhance_it(self, prompt_id):
        self.enhanced.append(prompt_id)
        return prompt_id, "enhancing…", INFO

    def fix_parts(self, prompt_id, parts):
        self.fixed.append((prompt_id, parts))
        return prompt_id, "fixing hands…", INFO

    def animate_it(self, image_id, asked):
        self.animated.append((image_id, asked))
        return image_id, f"animating as “{asked.action}”…", INFO

    def queue_request(self, row, workflow, params, spoken, revision):
        self.queued.append((row["prompt_id"], revision))
        return "queued it", INFO


class AnswererThatAsksNoLocalModel:

    def __init__(self):
        self.asked = []
        self.then = None

    def ask(self, about, pair, words, *, owner, then, **told):
        self.asked.append((about, *pair, words))
        self.told = told
        self.then = then


class Spoken:
    def __init__(self, text="no hat", *, listening=False, state=COMPLETED,
                 heard="Request, no hat, submit.", opened_at=None):
        self.text = text
        self.listening = listening
        self.state = state
        self.heard = heard
        self.opened_at = opened_at


@pytest.fixture
def starting(qtbot):
    return StartingRows()


@pytest.fixture
def router(qtbot, monkeypatch, starting, tmp_path):
    monkeypatch.setattr(module, "CommandAndRequestListener", FakeListener)
    # Once Python collects a QObject's parent, PyQt deletes the QObject with it, timers and all.
    built = []

    def build(host=None, *, slideshows=None, rows=(), buttons=None, setters=None, **parts):
        host = host or FakeHost()
        slideshows = slideshows or FakeSlideshows()
        parent = QWidget()
        qtbot.addWidget(parent)
        router = VoiceRouter(
            host, VoiceSources(db=database_in(tmp_path, rows), slideshows=slideshows,
                               client=parts.get("client", _A_CLIENT), starting=starting,
                               requests=parts.get("requests") or AnswererThatAsksNoLocalModel(),
                               setters=setters, toc=host, pane=host, enhance=host,
                               combine=host),
            parent=parent, motion=parts.get("motion"))
        built.append((parent, router))
        buttons = dict(buttons or {})
        router.bind_the_buttons(
            VoiceSwitches(
                populate=buttons.get("populate", FakeButton(tip="Populate")),
                radio=buttons.get("radio", FakeButton(tip="Origenerator Radio")),
                drive=buttons.get("drive", FakeButton(tip="Drive the OSR2")),
                funscripts=buttons.get("funscripts", FakeButton()),
                mic=buttons.get("mic", FakeButton(tip="Listen", checked=True)),
                reference=buttons.get("reference", FakeButton(tip="Hotkeys & voice commands"))),
            enhance=buttons.get("enhance",
                                (FakeButton(tip="Enhance 2 images"), lambda: None)),
            actions=buttons.get("actions", {}),
            quit=buttons.get("quit", lambda: None),
        )
        return router, host, slideshows

    return build


def _row(prompt_id="g1", *, workflow_name="sdxl_t2i"):
    return {"prompt_id": prompt_id, "workflow_name": workflow_name}



def test_the_microphone_is_given_the_whole_vocabulary_to_listen_for(router):
    voice, _host, _slideshows = router()

    built_with = voice.listener.built_with
    phrases = built_with["phrases"]
    assert phrases.heard == spoken_phrases() | setter_phrases() | action_phrases()
    assert phrases.never_repaired == phrases_heard_only_outright()
    assert phrases.said_in is said_in
    assert "transcribe_bias" not in built_with


class FakeSetters:
    def __init__(self, knows=()):
        self.known = set(knows)
        self.heard = []

    def knows(self, text):
        return text in self.known

    def hear(self, text):
        if text not in self.known:
            return False
        self.heard.append(text)
        return True


def test_a_word_the_setter_tool_in_front_knows_goes_to_it_before_any_command(router):
    setters = FakeSetters(knows={"trash"})
    voice, _host, slideshows = router(setters=setters)
    matched = voice.listener.built_with["bare_matcher"]("trash")

    voice.on_command(matched)

    assert (setters.heard, slideshows.slide_words) == (["trash"], [])


def test_a_word_the_setter_tool_does_not_know_is_matched_as_before(router):
    voice, _host, _slideshows = router(setters=FakeSetters())

    assert voice.listener.built_with["bare_matcher"]("go to all") == app_command_with_geometry(
        "go to all")


def test_an_actions_name_said_narrows_the_slideshow_to_that_action_as_in_fun_time(
        router, monkeypatch):
    monkeypatch.setattr(said_actions, "actions_heard_as",
                        lambda: {"alpha": ("alpha", "the first one")})
    voice, _host, slideshows = router()

    voice.on_command(voice.listener.built_with["bare_matcher"]("The first one"))

    assert slideshows.filters == [("action", "alpha")]


def test_an_actions_name_goes_to_the_setter_tool_in_front_first(router, monkeypatch):
    monkeypatch.setattr(said_actions, "actions_heard_as", lambda: {"alpha": ("alpha",)})
    setters = FakeSetters(knows={"alpha"})
    voice, _host, slideshows = router(setters=setters)

    voice.on_command(voice.listener.built_with["bare_matcher"]("alpha"))

    assert (setters.heard, slideshows.filters) == (["alpha"], [])


def test_words_from_the_session_reach_the_setter_tool_in_front_first(router):
    setters = FakeSetters(knows={"undo"})
    voice, _host, slideshows = router(setters=setters)

    assert voice.run_spoken_command("undo") is True
    assert (setters.heard, slideshows.slide_words) == (["undo"], [])


def test_the_mic_button_is_the_only_thing_that_opens_the_mic(router):
    voice, _host, _slideshows = router(buttons={"mic": FakeButton(tip="Listen", checked=False)})

    voice.sync()

    assert voice.listener.commands_on is False
    voice.bind_the_buttons(
        VoiceSwitches(populate=None, radio=None, drive=None, funscripts=None,
                      mic=FakeButton(checked=True)),
        enhance=None, actions={}, quit=lambda: None)
    voice.sync()
    assert voice.listener.commands_on is True



def test_closing_shuts_the_mic_and_waits_for_the_microphone_to_close(router):
    voice, _host, _slideshows = router(buttons={"mic": FakeButton(checked=True)})
    voice.sync()

    voice.close()

    assert voice.listener.commands_on is False
    assert voice.listener.closed is True


def test_only_the_words_heard_show_at_the_center_top_of_the_slideshow(router):
    slideshow = FakeSlideshow()
    voice, _host, slideshows = router(slideshows=FakeSlideshows(showing=slideshow))

    voice.listener.heard.emit("start slideshow")

    assert slideshows.heard == ["start slideshow"]


def test_what_was_heard_is_spelled_the_way_the_app_knows_the_command(router):
    voice, _host, slideshows = router(slideshows=FakeSlideshows(showing=FakeSlideshow()))

    voice.listener.heard.emit("Enhanced it.")
    voice.listener.heard.emit("give her a wider hat")

    assert slideshows.heard == ["enhance it", "give her a wider hat"]


def test_words_that_are_no_command_show_for_a_moment_and_are_logged_nowhere(router, caplog):
    voice, _host, slideshows = router(slideshows=FakeSlideshows(showing=FakeSlideshow()))
    voice.sync()

    with caplog.at_level(logging.DEBUG):
        voice.listener.heard.emit("put the kettle on")

    assert slideshows.heard == ["put the kettle on"]
    assert caplog.messages == []


@pytest.mark.parametrize(("heard", "shown"), [("h i on", "H I on"), ("Hi on.", "H I on"), ("un park", "unpark"),
                                             ("Enhanced off.", "enhanced off")])
def test_a_heard_command_is_shown_in_the_spelling_the_help_gives_it(router, heard, shown):
    voice, _host, slideshows = router(slideshows=FakeSlideshows(showing=FakeSlideshow()))

    voice.listener.heard.emit(heard)

    assert slideshows.heard == [shown]


def test_a_sound_with_no_words_says_it_was_not_caught_as_a_warning(router):
    voice, _host, slideshows = router()

    voice.listener.not_caught.emit()

    assert (slideshows.said, slideshows.kinds) == (["couldn't catch what you said"], [WARNING])


def test_a_phrase_it_is_not_sure_of_is_shown_as_a_warning(router):
    voice, _host, slideshows = router()

    voice.listener.unsure.emit(Miss(NOT_SURE_ENOUGH, "undo", "undo", "undo"))

    assert (slideshows.said, slideshows.kinds) == (
        ["not sure enough of: undo (press Enter to accept)"], [WARNING])


def test_enter_accepts_what_the_mic_was_not_sure_of(router):
    voice, _host, _slideshows = router()

    assert voice.accept()
    assert voice.listener.accepts == 1


def test_an_action_heard_by_another_spelling_is_shown_as_the_action_setter_tool_names_it(
        router, monkeypatch):
    monkeypatch.setattr("origenerator.action_vocabulary.load_content", lambda: {"image_actions": {
        "buttons": {"Alpha": ["alpha"]}, "heard_as": {"Alpha": ["al fa"]}}})
    voice, _host, slideshows = router(slideshows=FakeSlideshows(showing=FakeSlideshow()))

    voice.listener.heard.emit("Al fa.")

    assert slideshows.heard == ["Alpha"]


def test_a_transcription_with_no_letters_in_it_says_nothing(router):
    voice, _host, slideshows = router()

    voice.listener.heard.emit("...")

    assert slideshows.heard == []



def test_a_collection_name_stands_you_in_that_collection(router):
    voice, host, slideshows = router()

    voice.on_command(GoToCollection(ALL_ITEMS_KEY))

    assert host.stood_in == [(ALL_ITEMS_KEY, None)]
    assert slideshows.said == []


def test_a_collection_the_tree_has_not_got_says_so_rather_than_doing_nothing(router):
    voice, _host, slideshows = router(FakeHost(collections=()))

    voice.on_command(GoToCollection(ALL_ITEMS_KEY))

    assert slideshows.said == ["no All collection yet"]
    assert slideshows.kinds == [WARNING]


def test_a_named_side_picks_that_sides_copy_of_the_collection(router):
    voice, host, _slideshows = router()

    voice.on_command(SurfaceCommand(GoToCollection(ALL_ITEMS_KEY), "portrait"))

    assert host.stood_in == [(ALL_ITEMS_KEY, "portrait")]


def test_a_spoken_switch_flips_the_bank_switch_itself(router):
    radio = FakeButton(tip="Origenerator Radio")
    voice, _host, slideshows = router(buttons={"radio": radio})

    voice.on_command(AppCommand.RADIO_ON)

    assert radio.set_to == [True]
    assert slideshows.said == []


@pytest.mark.parametrize(("said", "pressed"), [
    ("minimize HUD", ("hud_minimize", None)),
    ("restore portrait HUD", ("hud_restore", "portrait")),
    ("landscape half speed", ("speed_50", "landscape")),
    ("louder", ("volume_up", None)),
    ("change seed", ("cycle_seed", None)),
])
def test_a_command_fun_time_takes_for_a_satellite_is_pressed_on_the_slideshow(
        router, said, pressed):
    voice, _host, slideshows = router(slideshows=FakeSlideshows(showing=FakeSlideshow()))

    assert voice.run_spoken_command(said)

    assert slideshows.presses == [pressed]
    assert slideshows.said == []


@pytest.mark.parametrize(("command", "paused"), [(AppCommand.PAUSE, True), (AppCommand.PLAY, False)])
def test_pause_and_play_pause_and_play_the_whole_room_as_in_fun_time(router, command, paused):
    voice, _host, slideshows = router()

    voice.on_command(command)

    assert slideshows.room_asked == [paused]


def test_a_command_for_the_slideshow_with_none_showing_says_so(router):
    voice, _host, slideshows = router()

    voice.run_spoken_command("portrait mute")

    assert slideshows.said == ["No portrait slideshow showing"]
    assert slideshows.kinds == [WARNING]


def test_a_switch_this_window_does_not_have_says_the_session_owns_it(router):
    voice, _host, slideshows = router(buttons={"radio": None})

    voice.on_command(AppCommand.RADIO)

    assert slideshows.said == ["Origenerator Radio is the session's here"]
    assert slideshows.kinds == [WARNING]


def test_a_switch_that_cannot_be_flipped_here_says_so(router):
    voice, _host, slideshows = router(
        buttons={"drive": FakeButton(tip="Drive", enabled=False)})

    voice.on_command(AppCommand.DRIVE_ON)

    assert slideshows.said == ["OSR2 can't be switched here"]
    assert slideshows.kinds == [WARNING]


def test_funscripts_off_turns_the_funscript_switch_off(router):
    funscripts = FakeButton(checked=True)
    voice, _host, _slideshows = router(buttons={"funscripts": funscripts})

    voice.on_command(AppCommand.FUNSCRIPTS_OFF)

    assert funscripts.set_to == [False]


def test_a_bar_word_moves_its_bar_the_way_its_key_does(router):
    motion = FakeMotion()
    voice, _host, slideshows = router(motion=motion)

    voice.on_command(AppCommand.SPEED_UP)

    assert motion.speed == 45
    assert slideshows.said == []


@pytest.mark.parametrize("source", [DRIVEN_BY_FUNSCRIPT, None])
def test_the_osr2s_speed_is_set_only_while_the_robot_hand_drives_it(router, source):
    motion = FakeMotion()
    voice, _host, slideshows = router(motion=motion, buttons={"drive": FakeButton(source=source)})

    for heard, command in (("faster", AppCommand.SPEED_UP), ("speed seventy", BarSetting("speed", 70)),
                           ("amp seventy", BarSetting("amp", 70))):
        voice.listener.heard.emit(heard)
        voice.on_command(command)

    refused = [(said, kind) for said, kind in zip(slideshows.said, slideshows.kinds, strict=True)
               if said.startswith("ignored")]
    assert (motion.speed, motion.amplitude) == (40, 70)
    assert refused == [
        ("ignored while the Robot Hand isn't driving the OSR2: faster", WARNING),
        ("ignored while the Robot Hand isn't driving the OSR2: speed seventy", WARNING),
    ]


def test_a_command_said_during_omnipause_is_ignored_in_his_words(router):
    voice, _host, slideshows = router(slideshows=FakeSlideshows(showing=FakeSlideshow()))
    voice.room_paused(True, at=5.0)

    voice.listener.heard.emit("next")
    voice.on_command(AppCommand.FORWARD, said_at=6.0)

    assert (slideshows.said[-1], slideshows.kinds[-1]) == ("ignored during OmniPause: next", WARNING)
    assert slideshows.slide_words == []


@pytest.mark.parametrize("command", [AppCommand.PLAY, AppCommand.STOP, AppCommand.QUIT])
def test_play_stop_and_quit_are_heard_during_omnipause(router, command):
    quits = []
    voice, _host, slideshows = router(buttons={"quit": lambda: quits.append(True)})
    voice.room_paused(True, at=5.0)

    voice.on_command(command, said_at=6.0)

    assert not any(said.startswith("ignored") for said in slideshows.said)
    assert (slideshows.room_asked, quits) == {
        AppCommand.PLAY: ([False], []), AppCommand.STOP: ([True], []),
        AppCommand.QUIT: ([], [True])}[command]


def test_play_slideshow_is_heard_during_omnipause_as_play(router):
    voice, _host, slideshows = router()
    voice.room_paused(True, at=5.0)

    voice.on_command(SlideshowControl(SlideshowCommand.START, None), said_at=6.0)

    assert slideshows.slideshow_commands == [(SlideshowCommand.START, None)]


def test_in_a_session_the_session_holds_the_voice_during_omnipause(router):
    voice, _host, slideshows = router(slideshows=FakeSlideshows(showing=FakeSlideshow()))
    voice.room_paused(True, at=5.0)

    voice.become_hosted()
    voice.on_command(AppCommand.FORWARD, said_at=6.0)

    assert slideshows.slide_words == [(AppCommand.FORWARD, 6.0)]


def test_a_command_said_before_the_pause_is_answered_however_late(router):
    slideshow = FakeSlideshow()
    voice, _host, slideshows = router(slideshows=FakeSlideshows(showing=slideshow))
    voice.room_paused(True, at=5.0)

    voice.on_command(AppCommand.FORWARD, said_at=4.0)

    assert slideshows.slide_words == [(AppCommand.FORWARD, 4.0)]


def test_mic_off_turns_the_mic_off_and_adds_nothing_to_his_words(router):
    mic = FakeButton(checked=True)
    voice, _host, slideshows = router(buttons={"mic": mic})

    voice.on_command(AppCommand.MIC_OFF)

    assert (mic.isChecked(), slideshows.said) == (False, [])


def test_a_spoken_number_puts_a_bar_where_it_says(router):
    motion = FakeMotion()
    voice, _host, _slideshows = router(motion=motion)

    voice.on_command(BarSetting("amp", 70))

    assert motion.amplitude == 70


def test_a_router_taken_into_a_session_leaves_the_motion_to_the_session(router):
    motion = FakeMotion()
    voice, _host, slideshows = router(motion=motion)

    voice.become_hosted()
    voice.on_command(AppCommand.SPEED_UP)
    voice.on_command(BarSetting("amp", 70))

    assert (motion.speed, motion.amplitude) == (40, 50)
    assert slideshows.said == ["the motion is the session's here"] * 2
    assert slideshows.kinds == [WARNING] * 2


def test_a_router_handed_back_from_a_session_holds_the_motion_and_switches_again(router):
    motion = FakeMotion()
    radio = FakeButton(tip="Origenerator Radio")
    voice, _host, _slideshows = router(motion=motion, buttons={"radio": radio})
    voice.become_hosted()

    voice.become_standalone(motion, radio=radio, drive=FakeButton(), funscripts=FakeButton(),
                            mic=FakeButton(checked=True))
    voice.on_command(AppCommand.SPEED_UP)
    voice.on_command(AppCommand.RADIO_ON)

    assert motion.speed == 45
    assert radio.set_to == [True]


def test_a_bank_word_presses_its_button_and_adds_nothing_to_his_words(router):
    pressed = []
    undo = FakeButton(tip="Undo: delete of 2 items")
    voice, _host, slideshows = router(
        buttons={"actions": {AppCommand.UNDO: (undo, lambda: pressed.append(1))}})

    voice.on_command(AppCommand.UNDO)

    assert pressed == [1]
    assert slideshows.said == []


def test_a_bank_word_whose_button_is_dead_says_why(router):
    voice, _host, slideshows = router(
        buttons={"actions": {AppCommand.GROUP: (
            FakeButton(tip=GROUP_TIP, enabled=False), lambda: None)}})

    voice.on_command(AppCommand.GROUP)

    assert slideshows.said == ["pick some folders first"], (
        "Group's tooltip explains the button rather than refusing it, so read back it would not "
        "say why the button cannot run")
    assert slideshows.kinds == [WARNING]


def test_a_slideshows_word_with_none_up_says_it_is_a_slideshows(router):
    voice, _host, slideshows = router()

    voice.on_command(AppCommand.LOCK)

    assert slideshows.said == ["No slideshow to lock"]
    assert slideshows.kinds == [WARNING]


def test_a_transport_word_goes_to_the_slide_while_a_slideshow_is_up(router):
    voice, _host, slideshows = router(slideshows=FakeSlideshows(showing=FakeSlideshow()))

    voice.on_command(AppCommand.FORWARD)

    assert slideshows.slide_words == [(AppCommand.FORWARD, None)]


def test_a_word_about_the_slide_goes_with_when_it_was_said(router):
    voice, _host, slideshows = router(slideshows=FakeSlideshows(showing=FakeSlideshow()))

    voice.on_command(AppCommand.LOCK, said_at=7.5)

    assert slideshows.slide_words == [(AppCommand.LOCK, 7.5)]


@pytest.mark.parametrize("command", [AppCommand.CULL, AppCommand.FAVORITE])
def test_a_word_said_over_one_tile_picks_it_again_before_the_gallery_acts_on_it(router, command):
    host, acted_on = FakeHost(), []
    voice, _host, _slideshows = router(host, buttons={"actions": {
        command: (FakeButton(tip="Trash"), lambda: acted_on.append(host.picked))}})
    said_over, picked_since = Picks(frozenset({"g1", "g3"}), "g1"), Picks(frozenset({"g2"}), "g2")
    voice.note_picks(said_over, now=10.0)
    voice.note_picks(picked_since, now=12.0)
    host.picked = picked_since

    voice.on_command(command, said_at=11.0)

    assert acted_on == [said_over]


def test_a_word_said_with_no_tiles_picked_leaves_the_tiles_picked_since_alone(router):
    host = FakeHost()
    voice, _host, _slideshows = router(host, buttons={"actions": {
        AppCommand.CULL: (FakeButton(tip="Trash"), lambda: None)}})
    voice.note_picks(Picks(), now=10.0)
    picked_since = Picks(frozenset({"g2"}), "g2")
    voice.note_picks(picked_since, now=12.0)
    host.picked = picked_since

    voice.on_command(AppCommand.CULL, said_at=11.0)

    assert host.picked == picked_since


def test_a_word_said_with_the_same_tiles_picked_leaves_the_picks_alone(router):
    host = FakeHost()
    voice, _host, _slideshows = router(host, buttons={"actions": {
        AppCommand.CULL: (FakeButton(tip="Trash"), lambda: None)}})
    picked = Picks(frozenset({"g1"}), "g1")
    voice.note_picks(picked, now=10.0)
    host.picked, host.pick_again = picked, None

    voice.on_command(AppCommand.CULL, said_at=11.0)


def test_undo_stays_the_gallerys_even_under_a_slideshow(router):
    pressed = []
    voice, _host, slideshows = router(
        slideshows=FakeSlideshows(showing=FakeSlideshow()),
        buttons={"actions": {AppCommand.UNDO: (FakeButton(tip="Undo"),
                                            lambda: pressed.append(1))}})

    voice.on_command(AppCommand.UNDO)

    assert pressed == [1], (
        "undoing a cull that is regretted is exactly a thing to do in the middle of a slideshow")
    assert slideshows.slide_words == []


def test_a_collection_to_play_and_a_slideshow_command_go_to_the_slideshows(router):
    voice, _host, slideshows = router()

    voice.on_command(CollectionCommand(ALL_ITEMS_KEY, "portrait"))
    voice.on_command(SlideshowControl(SlideshowCommand.STOP, "landscape"))

    assert len(slideshows.collections_played) == 1
    assert slideshows.slideshow_commands == [(SlideshowCommand.STOP, "landscape")], (
        "the words about a slideshow are its director's, since a router that carried them "
        "would only have to hand every one of them straight back")


def test_a_filter_word_narrows_the_slideshow_rather_than_the_gallery(router):
    voice, _host, slideshows = router()

    voice.on_command(AppCommand.ENHANCED_ON)

    assert slideshows.filters == [("enhanced", None)]


def test_enhanced_off_and_favorites_off_reach_the_side_they_are_said_of(router):
    voice, _host, slideshows = router()

    voice.on_command(SurfaceCommand(AppCommand.ENHANCED_OFF, "portrait"))
    voice.on_command(SurfaceCommand(AppCommand.FAVORITES_OFF, "landscape"))

    assert slideshows.filters == [("enhanced off", "portrait"), ("favorites off", "landscape")]


def test_no_filter_said_of_a_side_lifts_only_that_sides_action_filter(router):
    voice, _host, slideshows = router()

    voice.on_command(SurfaceCommand(AppCommand.FILTER_OFF, "portrait"))

    assert slideshows.filters == [("action filter off", "portrait")]


def test_a_matched_kind_nobody_wired_through_is_logged_not_dropped(router, caplog):
    voice, _host, _slideshows = router()

    with caplog.at_level("WARNING"):
        voice.on_command(object())

    assert "no arm for a matched" in caplog.text



def test_enhanced_only_heard_by_the_session_narrows_the_slideshow_and_enhances_nothing(router):
    slideshows = FakeSlideshows(showing=FakeSlideshow(target="g7"))
    voice, host, _slideshows = router(slideshows=slideshows)
    voice.listener.bare = voice.listener.built_with["bare_matcher"]("enhanced only")

    assert voice.run_spoken_command("enhanced only") is True

    assert (host.enhanced, slideshows.filters) == ([], [("enhanced", None)]), (
        "the words are asked as a command of their own before the looser matcher, which reads "
        "enhanced only as enhance with a word after it and spends a generation on it")


@pytest.mark.parametrize("said", ["enhancements", "enhancements only", "filter enhancements"])
def test_enhancements_heard_by_the_session_narrows_the_slideshow_and_enhances_nothing(router, said):
    slideshows = FakeSlideshows(showing=FakeSlideshow(target="g7"))
    voice, host, _slideshows = router(slideshows=slideshows)
    voice.listener.bare = voice.listener.built_with["bare_matcher"](said)

    assert voice.run_spoken_command(said) is True

    assert (host.enhanced, slideshows.filters) == ([], [("enhanced", None)])


def test_an_order_about_the_image_goes_to_the_slide_filling_the_screen(router):
    slideshow = FakeSlideshow(target="g7")
    voice, host, _slideshows = router(slideshows=FakeSlideshows(showing=slideshow))

    voice.on_command(SurfaceCommand(gallery.ENHANCE_COMMAND, None))

    assert host.enhanced == ["g7"]
    assert slideshow.runs == [("g7", "enhancing…", INFO)]


def test_an_order_naming_a_geometry_goes_to_that_regions_slideshow_over_the_one_showing(router):
    portrait, landscape = FakeSlideshow(target="g3"), FakeSlideshow(target="g9")
    voice, host, _slideshows = router(slideshows=FakeSlideshows(
        showing=landscape, by_geometry={"portrait": portrait, "landscape": landscape}))

    voice.on_command(SurfaceCommand(gallery.ENHANCE_COMMAND, "portrait"))

    assert host.enhanced == ["g3"], (
        "hosted, two slideshows run at once and neither is the active window, so naming one is "
        "the only way to say which image is meant")
    assert portrait.runs == [("g3", "enhancing…", INFO)]


def test_an_order_said_over_an_image_since_left_is_about_that_image_put_back(router):
    slideshow = FakeSlideshow(target="g7", said_over={7.5: "g6"})
    voice, host, _slideshows = router(slideshows=FakeSlideshows(showing=slideshow))

    voice.on_command(SurfaceCommand(gallery.ENHANCE_COMMAND, None), said_at=7.5)

    assert host.enhanced == ["g6"]
    assert slideshow.went_back_for == [7.5]


def test_enhance_with_no_slideshow_up_falls_to_the_bank_button_of_that_name(router):
    pressed = []
    voice, host, slideshows = router(
        buttons={"enhance": (FakeButton(tip="Enhance 2 images"),
                          lambda: pressed.append(1))})

    voice.on_command(SurfaceCommand(gallery.ENHANCE_COMMAND, None))

    assert pressed == [1]
    assert host.enhanced == []
    assert slideshows.said == []


def test_an_animation_goes_to_the_image_on_screen_with_the_lane_and_action_said(router):
    slideshow = FakeSlideshow(target="g7")
    voice, host, _slideshows = router(slideshows=FakeSlideshows(showing=slideshow))
    asked = AnimateRequest(GENAU, "alpha")

    voice.on_command(SurfaceCommand(asked, None))

    assert host.animated == [("g7", asked)]
    assert slideshow.runs == [("g7", "animating as “alpha”…", INFO)]


def test_an_animation_asked_for_with_no_image_on_screen_animates_nothing(router):
    voice, host, _slideshows = router()

    voice.on_command(SurfaceCommand(AnimateRequest(VIDEO, "alpha"), None))

    assert host.animated == []



def test_an_opening_request_pauses_the_slideshow_and_says_so(router):
    slideshow = FakeSlideshow()
    voice, _host, _slideshows = router(slideshows=FakeSlideshows(showing=slideshow))

    voice.on_spoken_request(Spoken("no hat", listening=True))

    assert slideshow.pauses == [(True, "Request: no hat… — or say “submit”/“retry”/“cancel”")]


def test_a_request_said_to_a_named_region_is_about_that_regions_slide(router):
    portrait, landscape = FakeSlideshow(target="g3"), FakeSlideshow(target="g9")
    voice, _host, _slideshows = router(slideshows=FakeSlideshows(
        showing=landscape, by_geometry={"portrait": portrait, "landscape": landscape}))

    voice.on_spoken_request(Spoken("no hat", listening=True, opened_at=4.0), "portrait")

    assert (portrait.went_back_for, landscape.went_back_for) == ([4.0], []), (
        "the region named, not the slideshow showing, says which image the request is about")
    assert portrait.pauses == [(True, "Request: no hat… — or say “submit”/“retry”/“cancel”")]


def test_the_target_is_taken_at_the_opening_step_and_kept(router):
    slideshow = FakeSlideshow(target="g1")
    voice, _host, _slideshows = router(slideshows=FakeSlideshows(showing=slideshow),
                                       rows=[_row("g1")])
    begun = []
    voice._begin_request = lambda prompt_id, spoken, geometry=None: begun.append(prompt_id)
    voice.on_spoken_request(Spoken("no hat", listening=True))
    slideshow.target = "g2"

    voice.on_spoken_request(Spoken("no hat"))

    assert begun == ["g1"], (
        "the working-out itself goes to a pool thread, whose answer would land whenever it landed; "
        "what this is about is which image it is begun on")
    assert voice._request_target is None


def test_a_request_is_about_the_image_it_was_opened_over_and_puts_it_back(router):
    slideshow = FakeSlideshow(target="g2", said_over={7.5: "g1"})
    voice, _host, _slideshows = router(slideshows=FakeSlideshows(showing=slideshow),
                                       rows=[_row("g1"), _row("g2")])
    begun = []
    voice._begin_request = lambda prompt_id, spoken, geometry=None: begun.append(prompt_id)

    voice.on_spoken_request(Spoken("no hat", opened_at=7.5))

    assert begun == ["g1"]
    assert slideshow.went_back_for == [7.5]


def test_words_in_a_request_are_a_request_even_when_they_name_a_fix(router):
    slideshow = FakeSlideshow(target="g1")
    voice, host, _slideshows = router(slideshows=FakeSlideshows(showing=slideshow),
                                      rows=[_row("g1")])
    begun = []
    voice._begin_request = lambda prompt_id, spoken, geometry=None: begun.append(prompt_id)
    voice.on_spoken_request(Spoken("fix hands", listening=True))

    voice.on_spoken_request(Spoken("fix hands", heard="Request, fix hands, submit."))

    assert begun == ["g1"]
    assert host.fixed == []


def test_a_request_with_no_slideshow_up_is_about_the_picked_generation(router):
    voice, _host, _slideshows = router(FakeHost(selected="g5"))

    voice.on_spoken_request(Spoken("no hat", listening=True))

    assert voice._request_target == "g5"


def test_a_request_whose_terminator_never_came_is_dropped_and_says_so(router):
    slideshow = FakeSlideshow()
    voice, _host, _slideshows = router(slideshows=FakeSlideshows(showing=slideshow))
    voice.on_spoken_request(Spoken("no hat", listening=True))

    voice.on_spoken_request(Spoken("no hat", state="never got there"))

    assert slideshow.requests == [("request dropped — never heard “submit”", False, INFO)]


def test_a_canceled_request_lets_the_slideshow_go_on_and_says_so(router):
    slideshow = FakeSlideshow(target="g1")
    voice, _host, _slideshows = router(slideshows=FakeSlideshows(showing=slideshow),
                                       rows=[_row("g1")])
    begun = []
    voice._begin_request = lambda prompt_id, spoken, geometry=None: begun.append(prompt_id)
    voice.on_spoken_request(Spoken("no hat", listening=True))

    voice.on_spoken_request(Spoken("", state=CANCELED))

    assert (begun, slideshow.requests) == ([], [("request canceled", False, INFO)])
    assert slideshow.pauses[-1] == (False, "")
    assert voice._request_target is None


def test_a_request_over_nothing_is_answered_rather_than_queued(router):
    slideshow = FakeSlideshow()
    voice, host, _slideshows = router(rows=[], slideshows=FakeSlideshows(showing=slideshow))

    voice._begin_request(None, Spoken("no hat"))

    assert host.queued == []
    assert slideshow.requests == [("nothing on screen to request a change to", False, INFO)]


def test_a_video_this_app_cannot_rebuild_is_answered_here(router):
    slideshow = FakeSlideshow()
    voice, host, _slideshows = router(rows=[_row("g1", workflow_name="a_stranger")],
                                      slideshows=FakeSlideshows(showing=slideshow))

    voice._begin_request("g1", Spoken("no hat"))

    assert host.queued == []
    assert slideshow.requests == [
        ("this one can't be re-made, so there's nothing to revise", False, INFO)]


def test_a_request_being_worked_out_stands_in_the_job_queue_at_once(router, starting):
    voice, _host, _slideshows = router(rows=[_row("g1")])

    voice._begin_request("g1", Spoken("no hat"))

    (standing,) = starting.rows()
    assert standing.requested
    assert standing.starting


def test_a_requests_row_in_the_job_queue_goes_whatever_its_answer(router, starting):
    voice, _host, _slideshows = router(rows=[_row("g1")])
    voice._begin_request("g1", Spoken("no hat"))
    (standing,) = starting.rows()

    voice._on_revised((_row("g1"), object(), {}, Spoken("no hat"), None, standing.key), None)

    assert starting.rows() == []


def test_a_spoken_request_is_kept_until_it_has_its_answer(router):
    requests = AnswererThatAsksNoLocalModel()
    voice, _host, _slideshows = router(rows=[_row("g1")], requests=requests)

    voice._begin_request("g1", Spoken("no hat", heard="Request, no hat, submit."), "portrait")

    assert [asked for _number, asked in voice._db.unstarted(REQUEST_KIND)] == [
        {"prompt_id": "g1", "text": "no hat", "heard": "Request, no hat, submit.",
         "shape": "portrait"}]
    requests.then(None)
    assert voice._db.unstarted(REQUEST_KIND) == []


def test_a_spoken_request_a_close_cut_off_is_asked_again(router):
    requests = AnswererThatAsksNoLocalModel()
    voice, _host, _slideshows = router(rows=[_row("g1")], requests=requests)
    voice._db.record_unstarted(REQUEST_KIND, {"prompt_id": "g1", "text": "no hat",
                                              "heard": "Request, no hat, submit.",
                                              "shape": None})

    voice.ask_again_what_a_close_cut_off()

    ((about, _positive, _negative, asked),) = requests.asked
    assert (about, asked) == ("g1", "no hat")
    requests.then(None)
    assert voice._db.unstarted(REQUEST_KIND) == []


def test_a_finished_request_is_asked_of_the_model_about_the_image_it_was_said_over(router):
    requests = AnswererThatAsksNoLocalModel()
    slideshow = FakeSlideshow()
    voice, _host, _slideshows = router(rows=[_row("g1")], requests=requests,
                                       slideshows=FakeSlideshows(showing=slideshow))

    voice._begin_request("g1", Spoken("no hat"))

    ((about, _positive, _negative, asked),) = requests.asked
    assert (about, asked) == ("g1", "no hat")
    assert slideshow.requests == [("working out “no hat”…", True, INFO)]


def test_a_spoken_request_whose_model_is_loading_says_so_over_the_slideshow(router):
    requests = AnswererThatAsksNoLocalModel()
    slideshow = FakeSlideshow()
    voice, _host, _slideshows = router(rows=[_row("g1")], requests=requests,
                                       slideshows=FakeSlideshows(showing=slideshow))
    voice._begin_request("g1", Spoken("no hat"))

    requests.told["loading"]()

    assert slideshow.requests[-1] == ("loading the model to work out “no hat”…", True, INFO)


def test_a_spoken_request_the_model_never_answered_is_said_as_a_warning(router):
    requests = AnswererThatAsksNoLocalModel()
    slideshow = FakeSlideshow()
    voice, _host, _slideshows = router(rows=[_row("g1")], requests=requests,
                                       slideshows=FakeSlideshows(showing=slideshow))
    voice._begin_request("g1", Spoken("no hat"))

    requests.then(unanswered("a woman, a hat", "", "no hat", TOO_BUSY))

    assert slideshow.requests[-1] == (TOO_BUSY, False, WARNING)


def test_a_spoken_request_tells_the_model_whether_the_items_prompts_take_weights(router):
    requests = AnswererThatAsksNoLocalModel()
    voice, _host, _slideshows = router(
        rows=[_row("g1"), _row("k1", workflow_name="krea2_t2i")], requests=requests)

    voice._begin_request("g1", Spoken("no hat"))
    with_weights = requests.told["weights"]
    voice._begin_request("k1", Spoken("no hat"))

    assert (with_weights, requests.told["weights"]) == (True, False)


def test_a_revision_that_changed_nothing_says_so_rather_than_generating(router):
    class Revision:
        changed = False
        term = "hat"
        answer = ""

    slideshow = FakeSlideshow()
    voice, host, _slideshows = router(slideshows=FakeSlideshows(showing=slideshow))

    voice._on_revised((_row("g1"), object(), {}, Spoken("no hat"), None, None), Revision())

    assert host.queued == []
    assert slideshow.requests == [("“hat” is already how you asked for it", False, WARNING)]


def test_a_revision_that_changed_nothing_but_was_answered_says_the_models_sentence(router):
    class Revision:
        changed = False
        term = "freckles"
        answer = "The freckles are already there."

    slideshow = FakeSlideshow()
    voice, host, _slideshows = router(slideshows=FakeSlideshows(showing=slideshow))

    voice._on_revised((_row("g1"), object(), {}, Spoken("more freckles"), None, None), Revision())

    assert host.queued == []
    assert slideshow.requests == [("The freckles are already there.", False, INFO)]


def test_a_real_revision_is_queued_and_answered_where_it_was_said(router):
    class Revision:
        changed = True
        term = "hat"

    slideshow = FakeSlideshow()
    voice, host, _slideshows = router(slideshows=FakeSlideshows(by_geometry={"portrait": slideshow}))

    voice._on_revised(
        (_row("g1"), object(), {}, Spoken("no hat"), "portrait", None), Revision())

    assert [pid for pid, _rev in host.queued] == ["g1"]
    assert slideshow.requests[-1] == ("queued it", False, INFO)


def test_a_request_with_nothing_to_act_on_is_answered_as_a_warning(router):
    slideshow = FakeSlideshow()
    voice, host, _slideshows = router(slideshows=FakeSlideshows(by_geometry={"portrait": slideshow}))

    voice._on_revised((_row("g1"), object(), {}, Spoken("no hat"), "portrait", None), None)

    assert host.queued == []
    assert slideshow.requests[-1] == (
        "didn't catch what to change in “no hat”", False, WARNING)


def test_a_microphone_that_fails_says_so_as_an_error(router):
    voice, _host, slideshows = router()

    voice.listener.error.emit("mic unavailable")

    assert slideshows.said == ["mic unavailable"]
    assert slideshows.kinds == [ERROR]


def test_what_the_listener_answers_with_is_left_to_the_listener_to_log(router, caplog):
    voice, _host, _slideshows = router()

    with caplog.at_level(logging.DEBUG):
        voice.listener.error.emit("mic unavailable")
        voice.listener.not_caught.emit()

    assert caplog.messages == []



def test_a_whole_utterance_command_from_the_session_outranks_the_rest(router):
    voice, host, _slideshows = router()
    voice.listener.bare = GoToCollection(ALL_ITEMS_KEY)

    assert voice.run_spoken_command("all") is True
    assert host.stood_in == [(ALL_ITEMS_KEY, None)]


def test_the_sessions_words_go_to_an_open_request_before_any_command(router):
    voice, _host, slideshows = router()
    voice.listener.bare = GoToCollection(ALL_ITEMS_KEY)
    voice.listener.dictated = Spoken("all", listening=True)

    assert voice.run_spoken_command("portrait all") is True
    assert slideshows.said == []
    assert [text for text, _said_at in voice.listener.dictation_fed] == ["all"]


def test_a_requests_own_words_from_the_session_go_to_the_dictation(router):
    voice, _host, _slideshows = router()
    voice.listener.dictated = Spoken("no hat", listening=True)

    assert voice.run_spoken_command("portrait request no hat") is True
    assert [text for text, _said_at in voice.listener.dictation_fed] == ["request no hat"], (
        "the geometry is split off a spoken request too, so the dictation is not fed the geometry word"
        " as if it were the request's first word")


def test_the_sessions_words_reach_the_dictation_with_when_they_were_said(router):
    voice, _host, _slideshows = router()
    voice.listener.dictated = Spoken("no hat", listening=True)

    voice.run_spoken_command("portrait request no hat", said_at=7.5)

    assert [said_at for _text, said_at in voice.listener.dictation_fed] == [7.5]


def test_words_that_match_nothing_here_are_handed_back_and_logged_only_by_count(
        router, caplog):
    voice, _host, _slideshows = router()

    with caplog.at_level(logging.DEBUG):
        assert voice.run_spoken_command("put the kettle on") is False

    assert caplog.messages == ["Voice (from the session): a 4-word utterance matched no command"]


def test_the_word_switch_trades_the_monitors_core_and_the_slideshow_are_on(router):
    voice, _host, slideshows = router()

    voice.on_command(AppCommand.SWITCH)

    assert slideshows.sides_switched == 1


def test_words_the_mic_heard_that_mean_nothing_are_shown_in_yellow_as_fun_time_shows_them(router):
    voice, _host, slideshows = router()

    voice.listener.missed.emit("put the kettle on")

    assert slideshows.said == ["unrecognized voice command: put the kettle on"]
    assert slideshows.kinds == [WARNING]


def test_stop_pauses_everything_and_pulls_the_device_back_as_in_fun_time(router):
    drive = FakeButton(tip="Drive the OSR2", checked=True)
    voice, _host, slideshows = router(buttons={"drive": drive})

    voice.on_command(AppCommand.STOP)

    assert slideshows.room_asked == [True]
    assert drive.set_to == [OSR2_RETRACTED]


@pytest.mark.parametrize(("command", "shown"), [
    (AppCommand.REFERENCE, True), (AppCommand.REFERENCE_CLOSE, False)])
def test_help_opens_and_closes_the_reference_the_question_mark_button_opens(router, command, shown):
    reference = FakeButton(tip="Hotkeys & voice commands", checked=not shown)
    voice, _host, _slideshows = router(buttons={"reference": reference})

    voice.on_command(command)

    assert reference.set_to == [shown]


def test_help_said_while_the_reference_is_open_shuts_it_as_fun_time_does(router):
    reference = FakeButton(tip="Hotkeys & voice commands", checked=True)
    voice, _host, _slideshows = router(buttons={"reference": reference})

    voice.on_command(AppCommand.REFERENCE)

    assert reference.set_to == [False]


def test_quit_closes_origenerator_as_ctrl_alt_q_does(router):
    quits = []
    voice, _host, _slideshows = router(buttons={"quit": lambda: quits.append("closed")})

    voice.on_command(AppCommand.QUIT)

    assert quits == ["closed"]


def test_a_command_is_answered_as_his_command_so_only_his_words_show(router):
    voice, _host, slideshows = router()

    voice.on_command(SlideshowControl(SlideshowCommand.STOP, None))

    assert slideshows.answered_as_his_command == [True]


def test_a_command_passed_on_during_omnipause_is_ignored_by_its_action_setter_tool_name(
        router, monkeypatch):
    monkeypatch.setattr("origenerator.action_vocabulary.load_content", lambda: {"image_actions": {
        "buttons": {"Alpha": ["alpha"]}, "heard_as": {"Alpha": ["al fa"]}}})
    voice, _host, slideshows = router(slideshows=FakeSlideshows(showing=FakeSlideshow()))
    voice.listener.bare = NarrowToAction("Alpha")
    voice.room_paused(True, at=5.0)

    voice.run_spoken_command("al fa", said_at=6.0)

    assert slideshows.said[-1] == "ignored during OmniPause: Alpha"


def test_a_spoken_command_is_timed_by_its_name_like_a_press(router, monkeypatch):
    pressed = []
    monkeypatch.setattr(module.press_timing, "pressed", pressed.append)
    voice, _host, _slideshows = router()

    voice.on_command(AppCommand.PAUSE)
    voice.on_command(GoToCollection(ALL_ITEMS_KEY))

    assert pressed == ["the spoken command PAUSE", "the spoken command GoToCollection"]
