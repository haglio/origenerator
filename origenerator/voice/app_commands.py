from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from funestra import said_to_either_app as either
from funestra.omnipause import VoiceHold
from funestra.robot_hand import AMPLITUDE_STEP, CENTER_STEP, SPEED_STEP
from funestra.said_to_a_funestra import SAID_TO_A_FUNESTRA
from funestra.said_to_either_app import FUNSCRIPTS_SAID, SAID_TO_EITHER_APP, level_said
from funestra.said_to_the_osr2 import SAID_TO_THE_OSR2
from funestra.speeds_said import ASKED_FASTER, ASKED_SLOWER, speed_percent
from voice_core.spelling import run_together

from origenerator.gallery.collection import collection, spoken_collections


class AppCommand(Enum):
    BACK = "back"
    FORWARD = "forward"
    PAUSE = "pause"
    PLAY = "play"
    STOP = "stop"
    QUIT = "quit"
    REFERENCE = "reference"
    REFERENCE_CLOSE = "reference_close"

    CULL = "trash"
    LOCK = "lock"
    UNLOCK = "unlock"
    FAVORITE = "favorite"
    UNDO = "undo"
    REDO = "redo"
    GROUP = "group"

    POPULATE = "populate"
    POPULATE_ON = "populate_on"
    POPULATE_OFF = "populate_off"
    RADIO = "radio"
    RADIO_ON = "radio_on"
    RADIO_OFF = "radio_off"
    DRIVE = "drive"
    DRIVE_ON = "drive_on"
    DRIVE_OFF = "drive_off"
    FUNSCRIPTS_ON = "funscripts_on"
    FUNSCRIPTS_OFF = "funscripts_off"
    MIC_OFF = "mic_off"
    SWITCH = "switch"

    ENHANCED_ON = "enhanced_on"
    ENHANCED_OFF = "enhanced_off"
    FAVORITES_OFF = "favorites_off"
    FILTER_OFF = "filter_off"

    SPEED_UP = "speed_up"
    SPEED_DOWN = "speed_down"
    AMP_UP = "amp_up"
    AMP_DOWN = "amp_down"
    CENTER_UP = "center_up"
    CENTER_DOWN = "center_down"
    NEXT_SHAPE = "next_shape"
    PREVIOUS_SHAPE = "previous_shape"
    LEARNED = "learned"
    LEARNED_ON = "learned_on"
    LEARNED_OFF = "learned_off"


@dataclass(frozen=True)
class BarSetting:
    bar: str
    value: int


@dataclass(frozen=True)
class GoToCollection:
    key: str


_PHRASES: dict[str, AppCommand | BarSetting | GoToCollection] = {}


def _say(command: AppCommand | BarSetting | GoToCollection, *phrases: str, said: dict | None = None) -> None:
    said = _PHRASES if said is None else said
    for phrase in phrases:
        taken = said.get(phrase)
        if taken is not None and taken != command:
            raise RuntimeError(
                f"“{phrase}” already means {taken}, cannot also mean {command}"
            )
        said[phrase] = command


_COLLECTION_VERBS = ("go to", "open", "show")


def say_collections(collections, said: dict | None = None) -> None:
    for spoken in collections:
        for name in spoken.voice.names:
            _say(GoToCollection(spoken.key), *((name,) if spoken.voice.said_bare else ()),
                 f"{name} collection", *(f"{verb} {name}" for verb in _COLLECTION_VERBS),
                 said=said)


say_collections(spoken_collections())

_FROM_EITHER_APP = {
    either.PAUSE: AppCommand.PAUSE,
    either.PLAY: AppCommand.PLAY,
    either.RELIEF: AppCommand.STOP,
    either.QUIT: AppCommand.QUIT,
    either.REFERENCE: AppCommand.REFERENCE,
    either.REFERENCE_CLOSE: AppCommand.REFERENCE_CLOSE,
    either.MIC_OFF: AppCommand.MIC_OFF,
    either.PARK: AppCommand.DRIVE_OFF,
    either.UNPARK: AppCommand.DRIVE_ON,
    either.FUNSCRIPTS_ON: AppCommand.FUNSCRIPTS_ON,
    either.FUNSCRIPTS_OFF: AppCommand.FUNSCRIPTS_OFF,
    either.AMP_UP: AppCommand.AMP_UP,
    either.AMP_DOWN: AppCommand.AMP_DOWN,
    either.CENTER_UP: AppCommand.CENTER_UP,
    either.CENTER_DOWN: AppCommand.CENTER_DOWN,
    either.NEXT_SHAPE: AppCommand.NEXT_SHAPE,
    either.PREVIOUS_SHAPE: AppCommand.PREVIOUS_SHAPE,
    either.HUMAN_INSPIRED: AppCommand.LEARNED,
    either.HUMAN_INSPIRED_ON: AppCommand.LEARNED_ON,
    either.HUMAN_INSPIRED_OFF: AppCommand.LEARNED_OFF,
}
for _said, _verb in {**SAID_TO_EITHER_APP, **FUNSCRIPTS_SAID}.items():
    _level = level_said(_verb)
    if _level is not None:
        _say(BarSetting(*_level), _said)
    elif _verb in _FROM_EITHER_APP:
        _say(_FROM_EITHER_APP[_verb], _said)

_FROM_A_FUNESTRA = {
    "prev": AppCommand.BACK,
    "next": AppCommand.FORWARD,
    "trash": AppCommand.CULL,
    "lock_on": AppCommand.LOCK,
    "lock_off": AppCommand.UNLOCK,
    "enhanced_on": AppCommand.ENHANCED_ON,
    "enhanced_off": AppCommand.ENHANCED_OFF,
    "favorites_off": AppCommand.FAVORITES_OFF,
    "no_filter": AppCommand.FILTER_OFF,
}
for _said, _verb in SAID_TO_A_FUNESTRA.items():
    if _verb in _FROM_A_FUNESTRA:
        _say(_FROM_A_FUNESTRA[_verb], _said)

_say(AppCommand.LOCK, "hold")
_say(AppCommand.UNLOCK, "release")
_say(AppCommand.ENHANCED_ON, "filter enhanced", "enhanced filter", "filter enhanced only",
     "enhanced only", "enhancements", "enhancements only", "filter enhancements")
_say(AppCommand.FAVORITE, "favorite", "favorite it", "favorite this")
_say(AppCommand.UNDO, "undo")
_say(AppCommand.REDO, "redo")
_say(AppCommand.GROUP, "group", "group folders")

for _words, (_toggle, _on, _off) in (
    (("populate",), (AppCommand.POPULATE, AppCommand.POPULATE_ON, AppCommand.POPULATE_OFF)),
    (("radio",), (AppCommand.RADIO, AppCommand.RADIO_ON, AppCommand.RADIO_OFF)),
    (("drive", "motion"), (AppCommand.DRIVE, AppCommand.DRIVE_ON, AppCommand.DRIVE_OFF)),
):
    for _word in _words:
        _say(_toggle, _word)
        _say(_on, f"{_word} on")
        _say(_off, f"{_word} off")
_say(AppCommand.SWITCH, "switch")

MOTION_MOVES: dict[AppCommand, tuple[str, int | bool | None]] = {
    AppCommand.SPEED_UP: ("adjust_speed", SPEED_STEP),
    AppCommand.SPEED_DOWN: ("adjust_speed", -SPEED_STEP),
    AppCommand.AMP_UP: ("adjust_amplitude", AMPLITUDE_STEP),
    AppCommand.AMP_DOWN: ("adjust_amplitude", -AMPLITUDE_STEP),
    AppCommand.CENTER_UP: ("adjust_center", CENTER_STEP),
    AppCommand.CENTER_DOWN: ("adjust_center", -CENTER_STEP),
    AppCommand.NEXT_SHAPE: ("cycle_shape", 1),
    AppCommand.PREVIOUS_SHAPE: ("cycle_shape", -1),
    AppCommand.LEARNED: ("toggle_learned", None),
    AppCommand.LEARNED_ON: ("set_learned", True),
    AppCommand.LEARNED_OFF: ("set_learned", False),
}

POPULATE_SWITCH, RADIO_SWITCH, DRIVE_SWITCH, FUNSCRIPTS_SWITCH, MIC_SWITCH = (
    "populate", "radio", "drive", "funscripts", "mic")
SWITCHES: dict[AppCommand, tuple[str, bool | None, str]] = {
    AppCommand.POPULATE: (POPULATE_SWITCH, None, "Populate"),
    AppCommand.POPULATE_ON: (POPULATE_SWITCH, True, "Populate"),
    AppCommand.POPULATE_OFF: (POPULATE_SWITCH, False, "Populate"),
    AppCommand.RADIO: (RADIO_SWITCH, None, "Origenerator Radio"),
    AppCommand.RADIO_ON: (RADIO_SWITCH, True, "Origenerator Radio"),
    AppCommand.RADIO_OFF: (RADIO_SWITCH, False, "Origenerator Radio"),
    AppCommand.DRIVE: (DRIVE_SWITCH, None, "OSR2"),
    AppCommand.DRIVE_ON: (DRIVE_SWITCH, True, "OSR2"),
    AppCommand.DRIVE_OFF: (DRIVE_SWITCH, False, "OSR2"),
    AppCommand.FUNSCRIPTS_ON: (FUNSCRIPTS_SWITCH, True, "FunScripts"),
    AppCommand.FUNSCRIPTS_OFF: (FUNSCRIPTS_SWITCH, False, "FunScripts"),
    AppCommand.MIC_OFF: (MIC_SWITCH, False, "mic"),
}
SWITCHES_A_HOST_HOLDS = (RADIO_SWITCH, DRIVE_SWITCH, FUNSCRIPTS_SWITCH, MIC_SWITCH)
_STANDALONES_ALONE = frozenset({AppCommand.SWITCH, *_FROM_EITHER_APP.values()})

SPEED_BAR = "speed"

_SPEED_STEPS = {ASKED_FASTER: AppCommand.SPEED_UP, ASKED_SLOWER: AppCommand.SPEED_DOWN}
for _said, _verb in SAID_TO_THE_OSR2.items():
    _percent = speed_percent(_verb)
    _say(_SPEED_STEPS[_verb] if _percent is None else BarSetting(SPEED_BAR, _percent), _said)


def sets_the_osr2s_speed(command: AppCommand | BarSetting) -> bool:
    if isinstance(command, BarSetting):
        return command.bar == SPEED_BAR
    return command in (AppCommand.SPEED_UP, AppCommand.SPEED_DOWN)


def phrases_heard_only_outright() -> frozenset[str]:
    return phrases_for(AppCommand.MIC_OFF, AppCommand.CULL)


def phrases_for(*commands: AppCommand | GoToCollection) -> frozenset[str]:
    return frozenset(phrase for command in commands for phrase in said_as(command))


def said_as(command: AppCommand | GoToCollection) -> tuple[str, ...]:
    return tuple(phrase for phrase, meant in _PHRASES.items() if meant == command)


def answered_during(hold: VoiceHold) -> frozenset[AppCommand]:
    return frozenset(_FROM_EITHER_APP[verb] for verb in hold.heard if verb in _FROM_EITHER_APP)


def spoken_phrases() -> frozenset[str]:
    return frozenset(_PHRASES)


def _answered_when_hosted(command: AppCommand | BarSetting | GoToCollection) -> bool:
    if isinstance(command, GoToCollection):
        return collection(command.key).voice.answered_when_hosted
    if isinstance(command, BarSetting) or command in MOTION_MOVES or command in _STANDALONES_ALONE:
        return False
    return command not in SWITCHES or SWITCHES[command][0] not in SWITCHES_A_HOST_HOLDS


def phrases_answered_when_hosted() -> frozenset[str]:
    return frozenset(phrase for phrase in spoken_phrases()
                     if _answered_when_hosted(_PHRASES[phrase]))


def match_app_command(text: str) -> AppCommand | BarSetting | GoToCollection | None:
    return _PHRASES.get(app_command_spelling(text))


def app_command_spelling(text: str) -> str | None:
    return _PHRASES_RUN_TOGETHER.get(run_together(text))


_PHRASES_RUN_TOGETHER = {run_together(phrase): phrase for phrase in _PHRASES}
