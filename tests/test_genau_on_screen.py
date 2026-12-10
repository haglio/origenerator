from __future__ import annotations

from funestra.file_channel import consume_command_file
from funestra.funestra_verbs import SCRUB_DONE, scrub_to
from funestra.osr2_beat import FlickShowing, Osr2Beat
from funestra.testing import BeatInProcess

from origenerator.gui.genau_on_screen import GenauOnScreen


class _Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


_FLICK = "C:/flicks/flick one.mp4"


class _Built:
    def __init__(self, tmp_path) -> None:
        self.clock, self.wall = _Clock(50.0), _Clock(1000.5)
        self.went: list[float] = []
        self.beat = BeatInProcess("origenerator")
        self.genau = GenauOnScreen(tmp_path / "genau_cmd.txt",
                                   prompt_id_of={_FLICK: "made-one"}.get, clock=self.clock,
                                   wall_clock=self.wall, controls_go_to=self.went.append,
                                   beat=self.beat)

    def told_beat(self, by: str = "genau", phase: float = 0.25, at: float = 1000.0,
                  loop_seconds: float = 2.0) -> None:
        beat = Osr2Beat(by, phase, at, loop_seconds)
        if by == "origenerator":
            self.beat.told.append(beat)
        else:
            self.beat.other_tells(beat)

    def genau_shows(self, flick: str = _FLICK, frames: int = 8, frames_per_second: float = 4.0,
                    flipped: bool = False) -> None:
        self.beat.other_shows(FlickShowing(flick, frames, frames_per_second, flipped))

    def genau_shows_nothing(self) -> None:
        self.beat.other_shows(None)

    def later(self, seconds: float) -> None:
        self.clock.now += seconds
        self.wall.now += seconds


def test_genau_plays_the_item_of_the_stroke_on_its_main_screen(tmp_path):
    built = _Built(tmp_path)

    built.genau_shows()

    assert (built.genau.plays("made-one"), built.genau.plays("made-two")) == (True, False)


def test_what_genau_shows_is_heard_from_its_message_each_time_origenerator_asks(tmp_path):
    built = _Built(tmp_path)
    built.genau_shows()
    asked_at_once = built.genau.plays("made-one")

    built.genau_shows_nothing()

    assert (asked_at_once, built.genau.plays("made-one")) == (True, False)


def test_the_video_stands_where_the_beat_of_the_osr2_controls_has_got_to_and_goes_on_at_its_pace(
        tmp_path):
    built = _Built(tmp_path)
    built.told_beat(phase=0.25, at=1000.0, loop_seconds=2.0)

    built.genau_shows(frames=8, frames_per_second=4.0)
    built.genau.plays("made-one")
    at_first = built.genau.playhead.position()
    built.later(0.25)

    assert (at_first, built.genau.playhead.position(), built.genau.playhead.speed) == (
        1_000, 1_250, 1.0)


def test_with_no_osr2_controls_telling_a_beat_the_video_stands_still(tmp_path):
    built = _Built(tmp_path)

    built.genau_shows()
    built.genau.plays("made-one")
    built.later(1.0)

    assert (built.genau.playhead.speed, built.genau.playhead.position()) == (0.0, 0)


def test_a_scrub_of_genau_s_stroke_is_said_to_genau_with_the_stroke_it_is_aimed_at(tmp_path):
    built = _Built(tmp_path)
    built.genau_shows()
    built.genau.plays("made-one")

    built.genau.scrub_to(2_500)
    built.genau.scrub_done()

    assert consume_command_file(tmp_path / "genau_cmd.txt", uppercase=False) == [
        scrub_to(2_500, _FLICK), SCRUB_DONE]


def test_let_go_of_a_scrub_while_origenerator_s_osr2_controls_drive_they_go_on_from_there(
        tmp_path):
    built = _Built(tmp_path)
    built.told_beat(by="origenerator", at=1000.5)
    built.genau_shows(frames=8, frames_per_second=4.0)
    built.genau.plays("made-one")

    built.genau.scrub_to(750)
    built.genau.scrub_done()

    assert built.went == [0.4375]


def test_let_go_of_a_scrub_while_genau_s_own_osr2_controls_drive_no_other_controls_move(
        tmp_path):
    built = _Built(tmp_path)
    built.told_beat(by="genau", at=1000.5)
    built.genau_shows()
    built.genau.plays("made-one")

    built.genau.scrub_to(750)
    built.genau.scrub_done()

    assert built.went == []
