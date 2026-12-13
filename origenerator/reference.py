from __future__ import annotations

from funestra.as_he_reads_it import as_he_reads_it
from funestra.hud_placement import HudCorner
from funestra.said_to_a_funestra import SAID_TO_A_FUNESTRA, SPEEDS_SET
from funestra.said_to_either_app import AMP, CENTER, level_words_shown
from shared_ui.reference import CommandRef, ReferenceGroup, ReferenceSection

from origenerator.gallery.collection import spoken_collections
from origenerator.gallery.voice_commands import ENHANCE_COMMAND
from origenerator.voice.app_commands import AppCommand, GoToCollection, said_as
from origenerator.voice.commands import match_voice_command
from origenerator.voice.dictation import CANCEL_WORD, LEAD_WORDS, RETRY_WORD, SUBMIT_WORD
from origenerator.voice.said_to_a_funestra import ToTheSlideshow
from origenerator.voice.slideshow_commands import SlideshowCommand, said_to_the_slideshow
from origenerator.workflows.detail_parts import published_fix_phrases

_DETAIL_DASH = " — "


def _row(description: str, keys: tuple[str, ...] = (), *, said: tuple[str, ...] = ()) -> CommandRef:
    action, _, detail = description.partition(_DETAIL_DASH)
    return CommandRef(action, said, key_columns=(keys,), detail=detail)


def _said(*commands: AppCommand | GoToCollection) -> tuple[str, ...]:
    return tuple(dict.fromkeys(as_he_reads_it(phrase) for command in commands
                               for phrase in said_as(command)))


def _heard_as(*verbs: str) -> tuple[str, ...]:
    return tuple(as_he_reads_it(phrase) for phrase, verb in SAID_TO_A_FUNESTRA.items()
                 if verb in verbs and isinstance(match_voice_command(phrase), ToTheSlideshow))


def _core() -> ReferenceSection:
    return ReferenceSection("Core", (
        ReferenceGroup("", (
            _row("quit", ("Ctrl+Alt+Q",), said=_said(AppCommand.QUIT)),
            _row("pause / play everything — stops and starts the audio and the animations; "
                 "the play/pause button does the same; Space only pauses", ("Esc", "Space"),
                 said=_said(AppCommand.PAUSE, AppCommand.PLAY)
                 + said_to_the_slideshow(SlideshowCommand.PAUSE)),
            _row("pause everything and turn the OSR2 control off", ("Shift+Esc",),
                 said=_said(AppCommand.STOP)),
            _row("open / close this reference — the question-mark button does the same",
                 said=_said(AppCommand.REFERENCE, AppCommand.REFERENCE_CLOSE)),
            _row("open the slideshow", said=said_to_the_slideshow(SlideshowCommand.START)),
            _row("find", ("Ctrl+F",)),
            _row("back / forward", said=_said(AppCommand.BACK, AppCommand.FORWARD)),
            _row("undo / redo", ("Ctrl+Z", "Ctrl+Shift+Z"),
                 said=_said(AppCommand.UNDO, AppCommand.REDO)),
            _row("delete", ("Delete",), said=_said(AppCommand.CULL)),
            _row("copy the names of what is picked", ("Ctrl+C",)),
            _row("favorite", said=_said(AppCommand.FAVORITE)),
            _row("group the picked folders into a collection of your own",
                 said=_said(AppCommand.GROUP)),
        )),
        ReferenceGroup("Collections", tuple(
            _row(spoken.label, said=_said(GoToCollection(spoken.key)))
            for spoken in spoken_collections())),
        ReferenceGroup("Switches", (
            _row("Populate on / off",
                 said=_said(AppCommand.POPULATE, AppCommand.POPULATE_ON, AppCommand.POPULATE_OFF)),
            _row("Origenerator Radio on / off",
                 said=_said(AppCommand.RADIO, AppCommand.RADIO_ON, AppCommand.RADIO_OFF)),
        )),
        ReferenceGroup("Voice control", (
            _row("stop listening", said=_said(AppCommand.MIC_OFF)),
            _row("switch Core and the slideshow", said=_said(AppCommand.SWITCH)),
            _row(f"Request — say what to change about the image on screen, and end with "
                 f"“{SUBMIT_WORD}”, or with “{RETRY_WORD}” to say it again or “{CANCEL_WORD}” "
                 "to drop it",
                 said=LEAD_WORDS[:1]),
        )),
    ))


def _the_image() -> ReferenceSection:
    return ReferenceSection("The image on screen", (
        ReferenceGroup("", (
            _row("enhance it", said=(ENHANCE_COMMAND, f"{ENHANCE_COMMAND} it")),
            _row("fix a part of it", said=published_fix_phrases()),
            _row("animate it — name the action after “animate as”, as the Action list "
                 "shows it", said=("animate as",)),
        )),
    ))


def _osr2() -> ReferenceSection:
    return ReferenceSection("OSR2", (
        ReferenceGroup("", (
            _row("control on / off",
                 said=_said(AppCommand.DRIVE, AppCommand.DRIVE_ON, AppCommand.DRIVE_OFF)),
            _row("funscripts on / off — off, the Robot Hand drives the OSR2 through every video",
                 said=_said(AppCommand.FUNSCRIPTS_ON, AppCommand.FUNSCRIPTS_OFF)),
        )),
        ReferenceGroup("Robot Hand", (
            _row("speed up / down — spoken with OSR2 or Robot Hand first, and only while the "
                 "Robot Hand drives the OSR2", ("L", "J"),
                 said=_said(AppCommand.SPEED_UP, AppCommand.SPEED_DOWN)),
            _row("set speed — only while the Robot Hand drives the OSR2",
                 said=("OSR2 min speed", "OSR2 max speed", "OSR2 speed 0–100",
                       "Robot Hand min speed", "Robot Hand max speed", "Robot Hand speed 0–100")),
            _row("amplitude up / down", ("9", "7"), said=_said(AppCommand.AMP_UP, AppCommand.AMP_DOWN)),
            _row("set amplitude", said=level_words_shown(AMP)),
            _row("center up / down", ("O", "U"),
                 said=_said(AppCommand.CENTER_UP, AppCommand.CENTER_DOWN)),
            _row("set center", said=level_words_shown(CENTER)),
            _row("previous waveform shape", said=_said(AppCommand.PREVIOUS_SHAPE)),
            _row("next waveform shape", ("I",), said=_said(AppCommand.NEXT_SHAPE)),
            _row("enable / disable human-inspired motion",
                 said=_said(AppCommand.LEARNED, AppCommand.LEARNED_ON, AppCommand.LEARNED_OFF)),
        )),
    ))


_SLIDESHOW_NOTE = ("Add “portrait” or “landscape” before a phrase to aim it at that slideshow, "
                   "for example “portrait next”.")


def _slideshow() -> ReferenceSection:
    return ReferenceSection("Slideshow", (
        ReferenceGroup("", (
            _row("go to its item in Core",
                 said=said_to_the_slideshow(SlideshowCommand.STOP)),
        )),
        ReferenceGroup("Navigation", (
            _row("previous", ("Left", "A"), said=_said(AppCommand.BACK)),
            _row("next", ("Right", "D"), said=_said(AppCommand.FORWARD)),
            _row("previous version", ("Shift+Down", "Shift+S")),
            _row("next version", ("Shift+Up", "Shift+W")),
            _row("previous fix", ("Shift+Left", "Shift+A")),
            _row("next fix", ("Shift+Right", "Shift+D")),
            _row("left the nav map, to the previous seed", ("Alt+Left", "Alt+A")),
            _row("right the nav map, to the next seed", ("Alt+Right", "Alt+D")),
            _row("up the nav map, to the previous action", ("Alt+Up", "Alt+W")),
            _row("down the nav map, to the next action", ("Alt+Down", "Alt+S")),
            _row("cycle loop mode", ("E", "Home")),
            _row("previous / next video", said=_heard_as("prev", "next")),
            _row("cycle action — same seed or initial image, another action",
                 said=_heard_as("cycle_action")),
            _row("cycle seed — same settings, another seed", said=_heard_as("cycle_seed")),
            _row("cycle enhancement — the evolved version, the original it was made from, "
                 "or an enhancement", said=_heard_as("cycle_version")),
            _row("jump back / ahead 10 seconds", said=_heard_as("nudge_prev", "nudge_next")),
            _row("jump to funscript — skips ahead to where the scripting starts up again",
                 said=_heard_as("funscript_jump")),
            _row("next funscripted — the next scripted video, landing where its action begins",
                 said=_heard_as("next_funscripted")),
        )),
        ReferenceGroup("Loops", (
            _row("more seeds — widen the net to include seeds from very similar settings",
                 said=_heard_as("more_seeds")),
            _row("loop actions — same seed or initial image, all of its actions",
                 said=_heard_as("action_loop")),
            _row("loop seeds — same settings, all of their seeds", said=_heard_as("seed_loop")),
            _row("stop looping — back to browsing, keeping the filter", said=_heard_as("no_loop")),
        )),
        ReferenceGroup("What is on screen", (
            _row("delete it and move on", ("Up", "W"),
                 said=_said(AppCommand.CULL) + _heard_as("trash")),
            _row("lock / unlock it", ("Down", "S"),
                 said=_said(AppCommand.LOCK, AppCommand.UNLOCK) + _heard_as("lock_on", "lock_off")),
            _row("favorite it", said=_said(AppCommand.FAVORITE)),
            _row("wrong action — the item's actions are wrong; send it back to the action "
                 "setter tool to be set again", said=_heard_as("wrong_action")),
        )),
        ReferenceGroup("Filter", (
            _row("Enhanceds — show only the enhanced ones",
                 said=_said(AppCommand.ENHANCED_ON, AppCommand.ENHANCED_OFF)),
            _row("Favorites off — show the favorites and the rest",
                 said=_said(AppCommand.FAVORITES_OFF)),
            _row("Favorites on / off", ("F",), said=_heard_as("favorites_on")),
            _row("filter to the action on screen", said=_heard_as("lock_action")),
            _row("drop the filter", said=_said(AppCommand.FILTER_OFF) + _heard_as("no_filter")),
        )),
        ReferenceGroup("Playlist", (
            _row("latest — reload what it plays newest-first", said=_heard_as("latest")),
            _row("shuffle — reshuffle what it plays", said=_heard_as("shuffle")),
            _row("reset — back to every default: no filter, no lock, no loop, the favorites "
                 "and enhanced filters off, normal speed, shuffled from the top", said=_heard_as("reset")),
        )),
        ReferenceGroup("Audio", (
            _row("volume down / up, in tenths", said=_heard_as("volume_down", "volume_up")),
            _row("mute / unmute", said=_heard_as("mute", "unmute")),
        )),
        ReferenceGroup("Playback speed", (
            _row("playback speed up / down", said=_heard_as("speed_up", "speed_down")),
            _row("set playback speed — 0.25× to 2×; speed 0–100 is that percent of normal",
                 said=_heard_as(*SPEEDS_SET)),
        )),
        ReferenceGroup("HUD", (
            *(_row(f"HUD {direction}", (f"Ctrl+{arrow}", f"Ctrl+{letter}"))
              for direction, arrow, letter in (("left", "Left", "A"), ("right", "Right", "D"),
                                               ("up", "Up", "W"), ("down", "Down", "S"))),
            _row("move HUD to a corner", said=_heard_as(*(f"hud_{corner}" for corner in HudCorner))),
            _row("minimize HUD — it collapses to a square with a plus on it, "
                 "and the plus brings it back", said=_heard_as("hud_minimize", "hud_restore")),
        )),
    ), note=_SLIDESHOW_NOTE)


def reference_sections() -> tuple[ReferenceSection, ...]:
    return (_core(), _the_image(), _osr2(), _slideshow())
