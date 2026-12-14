from __future__ import annotations

import pytest
from funestra.file_channel import consume_command_file
from funestra.funestra_verbs import SCRUB_DONE, scrub_to
from funestra.osr2_beat import FlickShowing
from funestra.testing import BeatInProcess

from origenerator.gui.genau_on_screen import GenauOnScreen

_FLICK = "C:/flicks/flick one.mp4"


class _Built:
    def __init__(self, tmp_path) -> None:
        self.went: list[tuple[float, list[str]]] = []
        self.commands = tmp_path / "genau_cmd.txt"
        self.beat = BeatInProcess("origenerator")
        self.genau = GenauOnScreen(self.commands, prompt_id_of={_FLICK: "made-one"}.get,
                                   controls_go_to=self._go_to, beat=self.beat)

    def _go_to(self, phase: float) -> None:
        self.went.append((phase, self.commands.read_text(encoding="utf-8").splitlines()))

    def genau_shows(self, flick: str = _FLICK, frames: int = 8, frames_per_second: float = 4.0,
                    flipped: bool = False) -> None:
        self.beat.other_shows(FlickShowing(flick, 3, frames, frames_per_second, flipped))

    def genau_shows_nothing(self) -> None:
        self.beat.other_shows(None)



def test_genau_plays_the_item_of_the_flick_on_its_main_screen(tmp_path):
    built = _Built(tmp_path)

    built.genau_shows()

    assert (built.genau.plays("made-one"), built.genau.plays("made-two")) == (True, False)


def test_what_genau_shows_is_heard_from_its_message_each_time_origenerator_asks(tmp_path):
    built = _Built(tmp_path)
    built.genau_shows()
    asked_at_once = built.genau.plays("made-one")

    built.genau_shows_nothing()

    assert (asked_at_once, built.genau.plays("made-one")) == (True, False)


def test_a_scrub_of_genau_s_flick_is_said_to_genau_with_the_flick_it_is_aimed_at(tmp_path):
    built = _Built(tmp_path)
    built.genau_shows()
    built.genau.plays("made-one")

    built.genau.scrub_to_ms(2_500)
    built.genau.scrub_done()

    assert consume_command_file(tmp_path / "genau_cmd.txt", uppercase=False) == [
        scrub_to(2_500, _FLICK), SCRUB_DONE]


@pytest.mark.parametrize(("flipped", "phase"), [(False, 0.4375), (True, 0.9375)])
def test_let_go_of_a_scrub_origenerator_s_osr2_controls_are_there_before_genau_plays_on(
        tmp_path, flipped, phase):
    built = _Built(tmp_path)
    built.genau_shows(frames=8, frames_per_second=4.0, flipped=flipped)
    built.genau.plays("made-one")

    built.genau.scrub_to_ms(750)
    built.genau.scrub_done()

    assert built.went == [(phase, [scrub_to(750, _FLICK)])]
