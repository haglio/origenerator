from __future__ import annotations

import os

from app_support.osr2_hold import PARK, RESUME
from funestra.funscript import Funscript

from origenerator import script_on_the_funestra
from origenerator.funscript import funscript_path_for
from origenerator.output_places import OutputPlaces
from origenerator.script_on_the_funestra import DriveScripts, ScriptOnTheFunestra, drive_script
from tests.funscript_files import write_funscript


class FakePlayer:
    def __init__(self, pos=0):
        self._pos = pos
        self.told = []

    def position(self):
        return self._pos

    def let_the_script_drive(self, drives):
        self.told.append(("drives", drives))

    def set_max_intensity(self, level):
        self.told.append(("max intensity", level))


ACTIONS = [{"at": 0, "pos": 0}, {"at": 500, "pos": 100}, {"at": 1000, "pos": 0}]
SCRIPT = drive_script(ACTIONS)


def _on_the_funestra():
    asked = []
    return ScriptOnTheFunestra(ask_the_broker=asked.append), asked


def _drives(player):
    return [drives for what, drives in player.told if what == "drives"]


def test_a_script_taking_the_osr2_lets_the_funestra_drive_it_and_asks_the_broker_to_resume():
    script, asked = _on_the_funestra()
    player = FakePlayer()

    script.start(player, SCRIPT)

    assert _drives(player) == [True]
    assert asked == [RESUME]


def test_the_funestra_is_told_the_max_intensity_before_it_drives():
    script, _asked = _on_the_funestra()
    script.max_intensity = 30
    player = FakePlayer()

    script.start(player, SCRIPT)

    assert player.told == [("max intensity", 30), ("drives", True)]


def test_a_max_intensity_moved_while_it_drives_reaches_the_funestra():
    script, _asked = _on_the_funestra()
    player = FakePlayer()
    script.start(player, SCRIPT)

    script.max_intensity = 45

    assert player.told[-1] == ("max intensity", 45)


def test_stop_stops_the_funestras_drive_and_parks_the_device():
    script, asked = _on_the_funestra()
    player = FakePlayer()
    script.start(player, SCRIPT)

    script.stop()

    assert _drives(player) == [True, False]
    assert asked == [RESUME, PARK]


def test_handing_over_stops_the_funestras_drive_and_leaves_the_device_to_the_robot_hand():
    script, asked = _on_the_funestra()
    player = FakePlayer()
    script.start(player, SCRIPT)

    assert script.hand_over() is True

    assert _drives(player) == [True, False]
    assert asked == [RESUME]


def test_a_second_video_taking_over_stops_the_first_funestras_drive_first():
    script, _asked = _on_the_funestra()
    first, second = FakePlayer(), FakePlayer()
    script.start(first, SCRIPT)

    script.start(second, SCRIPT)

    assert (_drives(first), _drives(second)) == ([True, False], [True])


def test_a_funscript_with_no_actions_gives_the_device_nothing_to_drive():
    assert drive_script([]) is None


def test_a_funscript_out_of_order_is_driven_in_the_order_of_its_times():
    assert drive_script(list(reversed(ACTIONS))) == SCRIPT


def test_it_says_whether_it_has_the_device():
    script, _asked = _on_the_funestra()
    assert script.active is False

    script.start(FakePlayer(pos=0), SCRIPT)
    assert script.active is True

    script.stop()
    assert script.active is False


def test_the_line_it_draws_is_the_script_from_the_playhead_forward():
    script, _asked = _on_the_funestra()
    script.start(FakePlayer(pos=0), SCRIPT)

    heights = script.trace(5, 1.0)

    assert len(heights) == 5
    assert heights[0] == 0.0
    assert heights[2] == 1.0
    assert heights[4] == 0.0


def test_the_line_it_draws_gives_up_the_depth_the_max_intensity_takes():
    script, _asked = _on_the_funestra()
    script.max_intensity = 30
    script.start(FakePlayer(pos=0), SCRIPT)

    heights = script.trace(5, 1.0)

    played = Funscript(actions=[(a["at"], a["pos"]) for a in ACTIONS])
    assert heights[2] == played.paced_position_at(500, 1.0, max_intensity=30) / 100


def test_the_line_folds_onto_a_looping_video():
    script, _asked = _on_the_funestra()
    script.start(FakePlayer(pos=750), SCRIPT)

    assert script.trace(3, 1.0) == (0.5, 0.5, 0.5)


def test_with_nothing_to_follow_it_draws_nothing():
    script, _asked = _on_the_funestra()
    assert script.trace(8, 1.0) == ()


def test_a_frozen_room_stops_the_funestras_drive_at_once_and_asks_the_broker_to_park():
    script, asked = _on_the_funestra()
    player = FakePlayer()
    script.start(player, SCRIPT)

    script.set_frozen(True)

    assert _drives(player) == [True, False]
    assert asked == [RESUME, PARK]
    assert script.active
    assert script.parked_by_the_pause


def test_playing_again_lets_the_funestra_drive_again():
    script, asked = _on_the_funestra()
    player = FakePlayer()
    script.start(player, SCRIPT)

    script.set_frozen(True)
    script.set_frozen(False)

    assert _drives(player) == [True, False, True]
    assert asked == [RESUME, PARK, RESUME]


def test_a_script_started_in_a_frozen_room_waits_for_it_to_play():
    script, asked = _on_the_funestra()
    player = FakePlayer()
    script.set_frozen(True)

    script.start(player, SCRIPT)
    assert (_drives(player), asked) == ([], [PARK])

    script.set_frozen(False)
    assert (_drives(player), asked) == ([True], [PARK, RESUME])


def test_a_script_let_go_of_in_a_frozen_room_is_parked_once():
    script, asked = _on_the_funestra()
    script.start(FakePlayer(), SCRIPT)
    script.set_frozen(True)

    script.stop()

    assert asked.count(PARK) == 1


def test_a_room_frozen_with_nothing_driving_tells_nobody():
    script, asked = _on_the_funestra()

    script.set_frozen(True)

    assert asked == []


def _scripted(monkeypatch, tmp_path, name="video one.mp4", actions=ACTIONS):
    places = OutputPlaces.in_one_folder(tmp_path)
    monkeypatch.setattr(script_on_the_funestra, "OUTPUT_PLACES", places)
    video = tmp_path / "video" / name
    script = funscript_path_for(video, places=places)
    script.parent.mkdir(parents=True, exist_ok=True)
    write_funscript(script, actions)
    return str(video), script


LONG_AFTER_ANY_STAMP_NS = 2**62


def _counting_reads(kept: int = 4):
    read = []

    def reading(path):
        read.append(path.name)
        return script_on_the_funestra.read_actions(path)

    return DriveScripts(read=reading, kept=kept, now_ns=lambda: LONG_AFTER_ANY_STAMP_NS), read


def test_a_funscript_unchanged_since_it_was_read_is_not_read_again(monkeypatch, tmp_path):
    video, _script = _scripted(monkeypatch, tmp_path)
    scripts, read = _counting_reads()

    first, again = scripts.script_of(video), scripts.script_of(video)

    assert (first, again, read) == (SCRIPT, SCRIPT, ["video one.mp4.funscript"])


def test_a_funscript_written_again_is_read_again(monkeypatch, tmp_path):
    video, script = _scripted(monkeypatch, tmp_path)
    scripts, _read = _counting_reads()
    scripts.script_of(video)

    rewritten = [{"at": 0, "pos": 100}, {"at": 400, "pos": 0}]
    write_funscript(script, rewritten)
    stat = script.stat()
    os.utime(script, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    assert scripts.script_of(video) == drive_script(rewritten)


def test_a_funscript_read_ahead_is_not_read_again_when_its_video_comes_on(monkeypatch, tmp_path):
    video, _script = _scripted(monkeypatch, tmp_path)
    scripts, read = _counting_reads()

    scripts.keep(scripts.read_ahead(video))

    assert (scripts.script_of(video), read) == (SCRIPT, ["video one.mp4.funscript"])


def test_a_video_with_no_funscript_is_read_as_none_and_kept_as_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(script_on_the_funestra, "OUTPUT_PLACES", OutputPlaces.in_one_folder(tmp_path))
    scripts, read = _counting_reads()

    scripts.keep(scripts.read_ahead(str(tmp_path / "video" / "unscripted.mp4")))

    assert (scripts.script_of(str(tmp_path / "video" / "unscripted.mp4")), read) == (None, [])


def test_only_the_last_few_funscripts_read_are_kept(monkeypatch, tmp_path):
    videos = [_scripted(monkeypatch, tmp_path, f"video {n}.mp4")[0] for n in range(3)]
    scripts, read = _counting_reads(kept=2)

    for video in [*videos, videos[0]]:
        scripts.script_of(video)

    assert read == ["video 0.mp4.funscript", "video 1.mp4.funscript", "video 2.mp4.funscript",
                    "video 0.mp4.funscript"]


def test_a_funscript_already_kept_is_not_read_ahead_again(monkeypatch, tmp_path):
    video, _script = _scripted(monkeypatch, tmp_path)
    scripts, read = _counting_reads()
    scripts.script_of(video)

    assert (scripts.read_ahead(video), read) == (None, ["video one.mp4.funscript"])
