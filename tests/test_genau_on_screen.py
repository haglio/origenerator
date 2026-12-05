from __future__ import annotations

from funestra.file_channel import consume_command_file
from funestra.funestra_verbs import SCRUB_DONE, scrub_to

from origenerator.gui.genau_on_screen import GenauOnScreen


class _Clock:
    def __init__(self) -> None:
        self.now = 50.0

    def __call__(self) -> float:
        return self.now


_FLICK = "C:/flicks/flick one.mp4"


def _told(position_ms: int = 1_000, speed: float = 1.0, read_at: float = 50.0,
          flick: str = _FLICK) -> dict[str, str]:
    return {"flick": flick, "position_ms": str(position_ms), "speed": str(speed),
            "read_at": str(read_at)}


def _genau(tmp_path, clock=None) -> GenauOnScreen:
    return GenauOnScreen(tmp_path / "genau_cmd.txt",
                         prompt_id_of={_FLICK: "made-one"}.get, clock=clock or _Clock())


def test_genau_plays_the_item_of_the_flick_it_tells_the_moment_of(tmp_path):
    genau = _genau(tmp_path)

    genau.heard(_told())

    assert (genau.plays("made-one"), genau.plays("made-two")) == (True, False)


def test_genau_that_tells_no_moment_plays_nothing(tmp_path):
    genau = _genau(tmp_path)
    genau.heard(_told())

    genau.heard({"flick": _FLICK})

    assert not genau.plays("made-one")


def _published(status_file, values: dict[str, str]) -> None:
    status_file.write_text("".join(f"{key}={value}\n" for key, value in values.items()),
                           encoding="utf-8")


def test_genau_in_another_program_is_read_from_its_status_file_when_asked(tmp_path):
    status_file = tmp_path / "genau_status.txt"
    clock = _Clock()
    genau = GenauOnScreen(tmp_path / "genau_cmd.txt", prompt_id_of={_FLICK: "made-one"}.get,
                          clock=clock, status_file=status_file)
    _published(status_file, _told())
    asked_at_once = genau.plays("made-one")

    _published(status_file, {"flick": _FLICK})
    asked_again_at_once = genau.plays("made-one")
    clock.now += 0.2

    assert (asked_at_once, asked_again_at_once, genau.plays("made-one")) == (True, True, False)


def test_where_genau_has_the_flick_is_counted_on_from_when_it_said_at_its_speed(tmp_path):
    clock = _Clock()
    genau = _genau(tmp_path, clock)
    genau.heard(_told(position_ms=1_000, speed=-1.0))
    clock.now += 0.25

    assert (genau.playhead.position(), genau.playhead.paused) == (750, True)


def test_a_scrub_of_genau_s_flick_is_said_to_genau_with_the_flick_it_is_aimed_at(tmp_path):
    genau = _genau(tmp_path)
    genau.heard(_told())

    genau.scrub_to(2_500)
    genau.scrub_done()

    assert consume_command_file(tmp_path / "genau_cmd.txt", uppercase=False) == [
        scrub_to(2_500, _FLICK), SCRUB_DONE]
