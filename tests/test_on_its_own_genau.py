from __future__ import annotations

from itertools import count
from pathlib import Path

import pytest
from funestra import said_to_either_app as either
from funestra.funestra_verbs import LOCK_OFF, LOCK_ON, NEXT
from funestra.genau_controls import FLICK_SECONDS
from funestra.hud_kinds import HudKind, hud_rows
from funestra.modes import MainMode
from funestra.satellite_hud import parse_hud

from origenerator.gui.robot_hand_on_genau import RobotHandOnGenau
from origenerator.gui.slideshow_wiring import SlideshowActions
from origenerator.gui.standalone_genau import GenauSources
from tests.genau_support import FlicksLibrary, looping_row
from tests.own_funestra_support import EachTime, standalone

GEOMETRY = "portrait"


class _Gallery:
    def __init__(self) -> None:
        self.trashed: list[str] = []

    def trash(self, prompt_id: str) -> None:
        self.trashed.append(prompt_id)


def _slides(folder: Path, names) -> list[tuple]:
    folder.mkdir(parents=True, exist_ok=True)
    slides = []
    for name in names:
        (folder / name).write_bytes(b"made up")
        slides.append((str(folder / name), "video", name, None))
    return slides


def _shown(tmp_path, *, rows=("one", "two"), items=("a.mp4", "b.mp4", "c.mp4"), actions=None, **how):
    library = FlicksLibrary([looping_row(name) for name in rows], folder=tmp_path / "flicks")
    library.folder.mkdir()
    for name in rows:
        library.file_of(name).write_bytes(b"made up")
    gallery = _Gallery()
    hand = RobotHandOnGenau()
    up = standalone(_slides(tmp_path / "slides", items), geometry=GEOMETRY, actions=actions,
                    robot_hand=hand, **how,
                    genau=GenauSources(library=lambda: library, is_favorite=lambda _id: False,
                                       unfavorite=lambda _id: None, trash=gallery.trash,
                                       flip=lambda _id, _flipped: None,
                                       name_of=lambda prompt_id: prompt_id,
                                       generation_of_file=lambda _flick: None,
                                       robot_hand=hand,
                                       flick_words=lambda: ("twirl", "twirls")))
    up.shown.wear_the_hud(GEOMETRY)
    up.tick_the_funestra()
    return up, library, gallery


def _flick_on_screen(up) -> str:
    up.tick_the_funestra()
    return up.genau.prompt_id_on_screen()


def _press(up, button: str) -> None:
    up.shown.press(button)
    up.tick_the_funestra()


def _genau_comes_up(up, flick: Path | None = None) -> None:
    up.shown.show_genau(flick)
    up.tick_the_funestra()


def _kino_comes_back(up) -> None:
    up.shown.show_kino()
    up.tick_the_funestra()


def _hud(up):
    return parse_hud(up.program.channel.hud_file.read_text(encoding="utf-8"))


def test_the_genau_selector_shows_genau_and_holds_the_slideshow_still(tmp_path):
    up, _library, _gallery = _shown(tmp_path)

    _press(up, "genau_activate")

    assert up.funestra.showing == MainMode.GENAU
    assert up.funestra.playback.is_paused
    assert up.slideshow.is_showing()


def test_the_osr2_visualizer_in_core_goes_on_drawing_the_motion_while_genau_shows(tmp_path):
    ticks = count()
    up, _library, _gallery = _shown(tmp_path, clock=lambda: next(ticks) / 100)
    hand = RobotHandOnGenau()
    hand.follow(up.program.genau, up.program.osr2_readout_file)
    _press(up, "genau_activate")
    before = hand.drawn().speed

    hand.press("robot_hand_speed_up")
    up.tick_the_funestra()

    assert (before, hand.drawn().speed) == (50, 55)


def test_while_genau_shows_the_osr2_is_told_no_video_of_the_slideshows_plays(tmp_path):
    up, _library, _gallery = _shown(tmp_path)
    told = EachTime(up.slideshow.media_changed, up.slideshow.video_on_screen)
    assert up.slideshow.video_on_screen() is not None

    _press(up, "genau_activate")

    assert told == [None]


def test_back_in_kino_the_osr2_is_told_the_slideshows_video_plays_again(tmp_path):
    up, _library, _gallery = _shown(tmp_path)
    _press(up, "genau_activate")
    told = EachTime(up.slideshow.media_changed, up.slideshow.video_on_screen)

    _press(up, "main_kino_activate")

    assert [said is not None for said in told[-1:]] == [True]


def test_the_kino_selector_brings_the_slideshow_back_where_it_was(tmp_path):
    up, _library, _gallery = _shown(tmp_path)
    _press(up, f"{GEOMETRY}_next")
    before = up.funestra.playback.current_video
    _press(up, "genau_activate")

    _press(up, "main_kino_activate")

    assert up.funestra.showing == MainMode.KINO
    assert up.funestra.playback.current_video == before
    assert not up.funestra.playback.is_paused


def test_back_in_genau_it_is_on_the_flick_it_was_on(tmp_path):
    up, library, _gallery = _shown(tmp_path)
    _genau_comes_up(up, library.file_of("two"))
    assert _flick_on_screen(up) == "two"
    _press(up, "main_kino_activate")

    _press(up, "genau_activate")

    assert _flick_on_screen(up) == "two"


def test_shown_on_a_flick_genau_plays_it(tmp_path):
    up, library, _gallery = _shown(tmp_path)

    _genau_comes_up(up, library.file_of("two"))

    assert _flick_on_screen(up) == "two"


def test_while_genau_shows_the_hud_is_genaus(tmp_path):
    up, library, _gallery = _shown(tmp_path)

    _genau_comes_up(up, library.file_of("one"))
    _flick_on_screen(up)

    hud = _hud(up)
    assert (hud.kind, hud.facts.main_mode, hud.item_name) == (
        HudKind.SLIDESHOW, MainMode.GENAU, "one")


def test_back_in_kino_the_hud_is_the_slideshows_again(tmp_path):
    up, _library, _gallery = _shown(tmp_path)
    _genau_comes_up(up)

    _kino_comes_back(up)

    assert _hud(up).facts.main_mode is MainMode.KINO


def test_every_button_genaus_hud_draws_is_answered(tmp_path):
    up, library, _gallery = _shown(tmp_path)
    _genau_comes_up(up, library.file_of("one"))
    _flick_on_screen(up)
    facts = _hud(up).facts

    drawn = [button.command for row in hud_rows(HudKind.SLIDESHOW, facts) for button in row
             if button.command and not button.dim]

    assert [command for command in drawn if not up.shown.press(command)] == []


def test_the_room_paused_while_genau_shows_pauses_genau_too(tmp_path):
    up, _library, _gallery = _shown(tmp_path)
    _genau_comes_up(up)

    up.shown.room_paused(True)

    assert up.program.genau.paused.read_text(encoding="utf-8") == "1"
    assert up.funestra.playback.is_paused


def test_with_genau_showing_the_osr2_is_told_kino_is_not_showing(tmp_path):
    up, _library, _gallery = _shown(tmp_path)

    _genau_comes_up(up)

    assert not up.shown.osr2_seat().kino_shows


def test_with_kino_showing_genau_plays_on_behind_it_to_drive_the_osr2(tmp_path):
    up, _library, _gallery = _shown(tmp_path)
    _genau_comes_up(up)

    _kino_comes_back(up)
    up.shown.room_paused(False)

    assert up.program.genau.paused.read_text(encoding="utf-8") == "0", (
        "as in Fun Time, Genau's Robot Hand drives the OSR2 under an image or a video with no "
        "funscript, and whether a funscript has it instead is the OSR2's call")


@pytest.mark.parametrize(("key", "verb"), [("right", "NEXT"), ("left", "PREV"),
                                           ("down", "TOGGLE_LOCK")])
def test_genaus_keys_are_the_slideshows_keys_for_the_same_thing(tmp_path, key, verb):
    up, _library, _gallery = _shown(tmp_path)
    _genau_comes_up(up)

    up.key(key)

    assert up.program.genau.command.read_text(encoding="utf-8").splitlines()[-1] == verb


def test_up_in_genau_sends_its_flick_to_trash(tmp_path):
    up, library, gallery = _shown(tmp_path)
    _genau_comes_up(up, library.file_of("one"))
    _flick_on_screen(up)

    up.key("up")

    assert gallery.trashed == ["one"]


def test_shift_left_in_genau_leaves_the_slideshow_alone(tmp_path):
    up, _library, _gallery = _shown(tmp_path)
    before = up.funestra.playback.current_video
    _genau_comes_up(up)

    up.key("left", "shift")
    up.tick_the_funestra()

    assert up.funestra.playback.current_video == before


def test_the_kino_selector_on_a_slideshow_with_nothing_in_it_starts_one(tmp_path):
    started: list[str] = []
    up, _library, _gallery = _shown(tmp_path, items=(), actions=SlideshowActions(
        start_slideshow=lambda: started.append("started")))
    _genau_comes_up(up)

    _press(up, "main_kino_activate")

    assert started == ["started"]


@pytest.mark.parametrize(("said", "verb"), [
    (either.NEXT_FLICK, NEXT), (either.LOCK_FLICK, LOCK_ON), (either.UNLOCK_FLICK, LOCK_OFF),
    (either.flick_seconds_verb(12), f"{FLICK_SECONDS} 12"),
])
def test_genaus_spoken_words_reach_genau_as_in_fun_time(tmp_path, said, verb):
    up, _library, _gallery = _shown(tmp_path)
    _genau_comes_up(up)

    assert up.shown.press(said)

    assert up.program.genau.command.read_text(encoding="utf-8").splitlines()[-1] == verb


def test_kino_said_in_genau_brings_the_slideshow_back(tmp_path):
    up, _library, _gallery = _shown(tmp_path)
    _genau_comes_up(up)

    _press(up, either.KINO)

    assert up.funestra.showing == MainMode.KINO
