from __future__ import annotations

import json
import logging
import types
from dataclasses import dataclass
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import qInstallMessageHandler, qWarning

from origenerator import collection_notes, downtime, flick_finales, gallery, lora_training
from origenerator.comfyui_client import ComfyUIClient
from origenerator.comfyui_inputs import ComfyFolders
from origenerator.db import Database
from origenerator.gui.job_queue import JobQueue
from origenerator.workflows import WORKFLOW_REGISTRY, detail_parts
from tests.comfyui_folders import SUITE_FOLDERS
from tests.places_support import places_in
from tests.test_flick_finales import a_flick, is_enhanced
from tests.unsent_jobs import leave_every_job_unsent


@dataclass
class _Machine:
    app_open: bool = False
    notes_due: bool = False
    noted: int = 0
    training: bool = False
    comfyui_busy: bool = False
    batches_due: bool = False
    queued: int = 0
    tidied: int = 0
    opens_meanwhile: bool = False

    def turn(self) -> downtime.Turn:
        return downtime.take_a_turn(downtime.Machine(
            app_open=lambda: self.app_open, keep_up_the_library=self._keep_up, training_running=lambda: self.training,
            comfyui_busy=lambda: self.comfyui_busy, batches_due=lambda: self.batches_due,
            queue_batches=self._queue, notes_due=lambda: self.notes_due,
            take_notes=self._take_notes))

    def _keep_up(self) -> int:
        self.app_open = self.opens_meanwhile
        return self.tidied

    def _take_notes(self) -> None:
        self.noted += 1
        self.notes_due = False

    def _queue(self) -> None:
        self.queued += 1
        self.batches_due = False


def test_nothing_is_started_while_origenerator_is_open():
    machine = _Machine(app_open=True, batches_due=True)

    turn = machine.turn()

    assert machine.queued == 0
    assert turn.holds_the_graphics_card is False


@pytest.mark.parametrize(("machine", "said"), [
    (_Machine(app_open=True), "nothing to do while Origenerator is open"),
    (_Machine(training=True), "nothing to do while a fix is training"),
    (_Machine(comfyui_busy=True), "nothing to do while ComfyUI is still working"),
])
def test_a_turn_that_starts_nothing_says_why_in_a_sentence_evolver_can_show(machine, said):
    assert machine.turn().did == said


@pytest.mark.parametrize(("machine", "said"), [
    (_Machine(tidied=3), "tidied the library; nothing to do"),
    (_Machine(tidied=3, training=True), "tidied the library; nothing to do while a fix is training"),
    (_Machine(tidied=3, comfyui_busy=True),
     "tidied the library; nothing to do while ComfyUI is still working"),
    (_Machine(tidied=3, opens_meanwhile=True, batches_due=True),
     "tidied the library; nothing more to do now that Origenerator is open"),
])
def test_the_library_is_tidied_whoever_has_the_graphics_card(machine, said):
    assert (machine.turn().did, machine.queued) == (said, 0)


def test_the_library_is_left_alone_while_origenerator_is_open():
    assert _Machine(app_open=True, tidied=3).turn().did == "nothing to do while Origenerator is open"


def test_the_work_origenerator_left_as_it_closed_is_handed_over_before_any_notes():
    machine = _Machine(batches_due=True, notes_due=True)

    machine.turn()

    assert (machine.queued, machine.noted) == (1, 0)


def test_nothing_new_starts_while_a_training_or_comfyui_still_has_the_graphics_card():
    training = _Machine(training=True, batches_due=True)
    busy = _Machine(comfyui_busy=True, batches_due=True)

    assert training.turn().holds_the_graphics_card is True
    assert busy.turn().holds_the_graphics_card is False
    assert [m.queued for m in (training, busy)] == [0, 0]


def test_closing_leaves_work_for_while_closed_and_the_next_launch_takes_it_back(
        monkeypatch, tmp_path):
    monkeypatch.setattr(downtime.config, "LIBRARY_STATE_DIR", tmp_path)
    assert downtime.work_left() is False

    downtime.leave_work_for_while_closed()
    assert downtime.work_left() is True

    downtime.forget_work_left()
    assert downtime.work_left() is False


class _Proposing:
    def __init__(self, proposals):
        self.proposals = list(proposals)
        self.asked = 0

    def propose(self, rows):
        self.asked += 1
        return self.proposals.pop(0) if self.proposals else None


def test_the_work_left_tries_experiments_from_the_policy_handed_in_only_while_they_are_on(
        qtbot, tmp_path, monkeypatch):
    leave_every_job_unsent(monkeypatch)
    db = Database(tmp_path / "t.db")
    jobs = JobQueue(db, ComfyUIClient(folders=SUITE_FOLDERS))
    workflow = WORKFLOW_REGISTRY["sdxl_t2i"]
    proposal = types.SimpleNamespace(workflow=workflow, params=workflow.default_params(),
                                     base_prompt_id="p0", mutated_keys=["steps"])
    off, on = _Proposing([proposal]), _Proposing([proposal])

    assert downtime.queue_the_work_left(jobs, db, [], experiments_on=False, finales_on=False,
                                        policy=off) == 0
    assert downtime.queue_the_work_left(jobs, db, [], experiments_on=True, finales_on=False,
                                        policy=on) == 1

    assert off.asked == 0
    (tried,) = [row for row in db.list_generations() if row.get("source") == "experiment"]
    assert jobs.job_for(gallery.settings_folder_key(tried, {})).prompt_id == tried["prompt_id"]


def test_the_work_left_queues_a_video_for_each_enhanced_flick_only_while_those_are_on(
        qtbot, tmp_path, monkeypatch):
    leave_every_job_unsent(monkeypatch)
    db = Database(tmp_path / "t.db")
    jobs = JobQueue(db, ComfyUIClient(folders=SUITE_FOLDERS))
    a_flick(db)
    monkeypatch.setattr(flick_finales, "LibrarySnapshot", lambda rows: types.SimpleNamespace(is_enhanced=is_enhanced))

    for finales_on, queued in ((False, 0), (True, 1)):
        assert downtime.queue_the_work_left(jobs, db, db.list_generations(), experiments_on=False,
                                            finales_on=finales_on, policy=_Proposing([])) == queued


def test_the_videos_for_genaus_flicks_stay_off_until_his_actions_and_settings_are_ready():
    assert flick_finales.SWITCHED_ON is False


def _say_nothing(_kind, _context, _message):
    pass


@pytest.fixture(autouse=True)
def _qt_messages_go_back_where_they_went():
    in_force = qInstallMessageHandler(_say_nothing)
    qInstallMessageHandler(in_force)
    yield
    qInstallMessageHandler(in_force)


def _the_command_on_a_scratch_library(monkeypatch, tmp_path):
    for name, path in (("LIBRARY_STATE_DIR", tmp_path), ("STATE_DIR", tmp_path),
                       ("UI_STATE_PATH", tmp_path / "ui_state.json"),
                       ("FIX_TRAINING_DIR", tmp_path / "fix training")):
        monkeypatch.setattr(downtime.config, name, path)
    monkeypatch.setattr(downtime, "configure_logging", lambda *args: None)


@dataclass(frozen=True)
class _Copies:
    open_now: bool

    def one_holds_the_library(self):
        return self.open_now

    def one_is_closing(self):
        return False


def _the_app_is(monkeypatch, *, open_now):
    monkeypatch.setattr(downtime.library_upkeep, "keep_up", lambda library, app_open, tell_of_changes: 0)
    monkeypatch.setattr(downtime, "Copies", lambda path: _Copies(open_now))


def test_the_command_evolver_runs_says_what_it_did_and_whether_it_holds_the_tile(
        monkeypatch, tmp_path, capsys):
    _the_command_on_a_scratch_library(monkeypatch, tmp_path)
    _the_app_is(monkeypatch, open_now=True)

    assert downtime.main() == 0

    assert json.loads(capsys.readouterr().out) == {
        "did": "nothing to do while Origenerator is open", "holds_the_graphics_card": False,
        "unexpected_library_changes": [], "origenerator_open": True}


def test_the_command_evolver_runs_writes_what_qt_says_into_origenerators_log(
        monkeypatch, tmp_path, caplog):
    _the_command_on_a_scratch_library(monkeypatch, tmp_path)
    _the_app_is(monkeypatch, open_now=True)

    with caplog.at_level(logging.WARNING, logger="qt"):
        downtime.main()
        qWarning("QThread: Destroyed while an example thread is still running")

    assert "Destroyed while an example thread is still running" in caplog.text


def test_the_command_evolver_runs_keeps_up_the_library_it_was_started_on(monkeypatch, tmp_path, capsys):
    _the_command_on_a_scratch_library(monkeypatch, tmp_path)
    _the_app_is(monkeypatch, open_now=False)
    monkeypatch.setattr(downtime, "_comfyui_busy", lambda client: True)
    kept = []
    monkeypatch.setattr(downtime.library_upkeep, "keep_up",
                        lambda library, app_open, tell_of_changes: kept.append((library.db.path, app_open())) or 4)

    assert downtime.main() == 0

    assert kept == [(tmp_path / "origenerator.db", False)]
    said = json.loads(capsys.readouterr().out)
    assert (said["did"], said["origenerator_open"]) == (
        "tidied the library; nothing to do while ComfyUI is still working", False)


def test_the_command_evolver_runs_hands_evolver_the_library_changes_it_did_not_mean(
        monkeypatch, tmp_path, capsys):
    _the_command_on_a_scratch_library(monkeypatch, tmp_path)
    _the_app_is(monkeypatch, open_now=False)
    monkeypatch.setattr(downtime, "_comfyui_busy", lambda client: True)
    monkeypatch.setattr(downtime.library_upkeep, "keep_up",
                        lambda library, app_open, tell_of_changes: tell_of_changes("video one.mp4 was moved"))

    assert downtime.main() == 0

    assert json.loads(capsys.readouterr().out)["unexpected_library_changes"] == ["video one.mp4 was moved"]


def _out_of_time_as_told(monkeypatch, tmp_path, *arguments: str):
    _the_command_on_a_scratch_library(monkeypatch, tmp_path)
    _the_app_is(monkeypatch, open_now=False)
    monkeypatch.setattr(downtime, "_comfyui_busy", lambda client: True)
    clock = [1000.0]
    monkeypatch.setattr(downtime.time, "monotonic", lambda: clock[0])
    handed = []
    monkeypatch.setattr(downtime.library_upkeep, "keep_up",
                        lambda library, app_open, tell_of_changes: handed.append(library.videos.out_of_time) or 0)
    downtime.main(list(arguments))

    def out_of_time_after(seconds: float) -> bool:
        clock[0] = 1000.0 + seconds
        return handed[0]()

    return out_of_time_after


def test_the_command_evolver_runs_stops_its_slow_work_in_time_to_answer_within_the_time_it_was_given(
        monkeypatch, tmp_path):
    out_of_time_after = _out_of_time_as_told(monkeypatch, tmp_path, "--within", "480")

    assert [out_of_time_after(480 - downtime.RESERVED_SECONDS - 1),
            out_of_time_after(480 - downtime.RESERVED_SECONDS)] == [False, True]


def test_the_command_run_with_no_time_given_never_runs_out_of_time(monkeypatch, tmp_path):
    assert _out_of_time_as_told(monkeypatch, tmp_path)(10 ** 6) is False


def _answered(request, timeout):
    response = MagicMock()
    response.read.return_value = json.dumps({"prompt_id": "our-id"}).encode()
    response.__enter__ = lambda answer: answer
    response.__exit__ = MagicMock(return_value=False)
    return response


def test_the_command_evolver_runs_hands_comfyui_each_file_a_run_reads_as_a_copy_it_can_open(
        monkeypatch, tmp_path):
    folders = ComfyFolders(input=tmp_path / "input", temp=tmp_path / "temp",
                           places=places_in(tmp_path / "output"))
    for name, value in (("LIBRARY_STATE_DIR", tmp_path), ("STATE_DIR", tmp_path),
                        ("UI_STATE_PATH", tmp_path / "ui_state.json"),
                        ("FIX_TRAINING_DIR", tmp_path / "fix training")):
        monkeypatch.setattr(downtime.config, name, value)
    monkeypatch.setattr(downtime.comfyui_folders, "COMFYUI_FOLDERS", folders)
    monkeypatch.setattr(downtime, "configure_logging", lambda *args: None)
    _the_app_is(monkeypatch, open_now=False)
    handed = []
    monkeypatch.setattr(downtime, "hand_comfyui_the_work_left",
                        lambda db, client, ui: handed.append(client))
    downtime.leave_work_for_while_closed()
    image = tmp_path / "elsewhere" / "jane_doe.png"
    image.parent.mkdir()
    image.write_bytes(b"fabricated image bytes")

    downtime.main()
    (client,) = handed
    with patch("urllib.request.urlopen", side_effect=_answered) as urlopen:
        client.submit_job({"1": {"class_type": "LoadImage", "inputs": {"image": str(image)}}},
                          "our-id")

    posted = json.loads(urlopen.call_args.args[0].data)["prompt"]
    assert posted["1"]["inputs"]["image"].endswith("/jane_doe.png [temp]")


def test_the_command_evolver_runs_holds_the_tile_while_a_look_lora_trains(monkeypatch, tmp_path, capsys):
    _the_command_on_a_scratch_library(monkeypatch, tmp_path)
    _the_app_is(monkeypatch, open_now=True)
    monkeypatch.setattr(downtime, "running_trainings", lambda: [{"base": "Example Look"}])

    assert downtime.main() == 0

    assert json.loads(capsys.readouterr().out)["holds_the_graphics_card"] is True


def test_the_command_evolver_runs_leaves_a_fix_whose_images_changed_for_him_to_train_by_hand(
        monkeypatch, tmp_path, capsys):
    _the_command_on_a_scratch_library(monkeypatch, tmp_path)
    monkeypatch.setattr(downtime.config, "FIX_IMAGES_DIR", tmp_path / "fixes")
    monkeypatch.setattr(detail_parts, "list_detector_files", lambda: ["hand_yolov8s.pt"])
    (tmp_path / "fixes" / "hands").mkdir(parents=True)
    (tmp_path / "fixes" / "hands" / "one.jpg").write_bytes(b"fabricated image bytes")
    _the_app_is(monkeypatch, open_now=False)
    monkeypatch.setattr(downtime, "_comfyui_busy", lambda client: False)
    monkeypatch.setattr(collection_notes, "are_due", lambda db, path: False)
    started = []
    monkeypatch.setattr(lora_training, "start", lambda job, *args, **kwargs: started.append(job))

    assert downtime.main() == 0

    assert started == []
    assert json.loads(capsys.readouterr().out) == {
        "did": "nothing to do", "holds_the_graphics_card": False, "unexpected_library_changes": [],
        "origenerator_open": False}


def test_the_command_evolver_runs_takes_notes_on_the_collection_while_closed_and_idle(
        monkeypatch, tmp_path, capsys):
    _the_command_on_a_scratch_library(monkeypatch, tmp_path)
    _the_app_is(monkeypatch, open_now=False)
    monkeypatch.setattr(downtime, "_comfyui_busy", lambda client: False)
    monkeypatch.setattr(collection_notes, "are_due", lambda db, path: True)
    taken = []
    monkeypatch.setattr(collection_notes, "take_a_sitting",
                        lambda db, client, path: taken.append(db.path))

    assert downtime.main() == 0

    assert taken == [tmp_path / "origenerator.db"]
    assert json.loads(capsys.readouterr().out) == {
        "did": "took notes on the collection", "holds_the_graphics_card": False,
        "unexpected_library_changes": [], "origenerator_open": False}
