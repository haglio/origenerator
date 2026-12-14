from __future__ import annotations

from funestra.file_channel import consume_command_file
from funestra.funestra_verbs import SCRUB_DONE, scrub_to
from funestra.osr2_beat import FlickShowing
from funestra.testing import BeatInProcess

from origenerator.gui.genau_on_screen import GenauOnScreen

_FLICK = "C:/flicks/flick one.mp4"


class _Built:
    def __init__(self, tmp_path) -> None:
        self.commands = tmp_path / "genau_cmd.txt"
        self.beat = BeatInProcess("origenerator")
        self.genau = GenauOnScreen(self.commands, prompt_id_of={_FLICK: "made-one"}.get,
                                   beat=self.beat)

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
