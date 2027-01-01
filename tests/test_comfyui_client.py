from __future__ import annotations

import json
import logging
import struct

from app_support.threading_utils import wait_until
from PySide6.QtWidgets import QApplication

from origenerator import comfyui_client
from origenerator.comfyui_api import ComfyUIApi
from origenerator.comfyui_client import ComfyUIClient
from origenerator.comfyui_inputs import ComfyFolders
from origenerator.gui.off_the_machine import a_port_nothing_answers_on
from tests.comfyui_folders import SUITE_FOLDERS
from tests.moving_previews import jpeg_of, moving_frame, sent_at_a_moment
from tests.places_support import places_in


def test_stop_interrupts_reconnect_sleep_promptly(qtbot):
    client = ComfyUIClient(host="127.0.0.1", port=59999, folders=SUITE_FOLDERS)
    cold_start_under_load_ms = 15000
    with qtbot.waitSignal(client.disconnected, timeout=cold_start_under_load_ms):
        client.start()
    client.stop()
    # Windows swallows a quick relaunch while the closing instance still owns the taskbar identity.
    assert client.wait(1000), "stop() did not end the thread within 1s"


def test_a_comfyui_not_up_yet_is_said_once_and_never_warned_of(qtbot, caplog, monkeypatch):
    monkeypatch.setattr(comfyui_client, "RECONNECT_S", 0.01)
    client = ComfyUIClient(host="127.0.0.1", port=a_port_nothing_answers_on(), folders=SUITE_FOLDERS)
    refusals = []
    client.disconnected.connect(lambda: refusals.append(1))
    with caplog.at_level(logging.INFO, logger=comfyui_client.__name__):
        client.start()
        wait_until(lambda: len(refusals) >= 2, pump=QApplication.processEvents)
        client.stop()
        client.wait()

    said = [(r.levelno, r.getMessage()) for r in caplog.records if r.name == comfyui_client.__name__]
    assert [level for level, _ in said] == [logging.INFO]
    assert "not answering" in said[0][1]

def test_a_comfyui_too_busy_to_answer_a_ping_keeps_its_connection(qtbot, monkeypatch):
    import websockets  # noqa: PLC0415
    monkeypatch.setattr(comfyui_client, "RECONNECT_S", 0.01)
    asked = []

    def connect(url, **options):
        asked.append(options)
        raise OSError("refused")

    monkeypatch.setattr(websockets, "connect", connect)
    client = ComfyUIClient(host="127.0.0.1", port=a_port_nothing_answers_on(), folders=SUITE_FOLDERS)
    client.start()
    wait_until(lambda: asked, pump=QApplication.processEvents)
    client.stop()
    client.wait()

    assert asked[0].get("ping_interval", "pinged") is None

def test_parse_ws_executing_none_signals_completion():
    client = ComfyUIClient.__new__(ComfyUIClient)
    messages = []
    client._on_job_finished = lambda pid: messages.append(("finished", pid))
    client._on_node_executing = lambda pid, nid: messages.append(("exec", pid, nid))

    client._handle_ws_message(json.dumps({
        "type": "executing",
        "data": {"node": "5", "prompt_id": "p1"},
    }))
    client._handle_ws_message(json.dumps({
        "type": "executing",
        "data": {"node": None, "prompt_id": "p1"},
    }))

    assert messages == [("exec", "p1", "5"), ("finished", "p1")]

def test_executing_message_tracks_then_clears_current_prompt():
    client = ComfyUIClient.__new__(ComfyUIClient)
    client._executing_prompt_id = None
    client._on_job_finished = lambda pid: None
    client._on_node_executing = lambda pid, nid: None

    client._handle_ws_message(json.dumps({
        "type": "executing", "data": {"node": "5", "prompt_id": "p1"},
    }))
    assert client._executing_prompt_id == "p1"

    client._handle_ws_message(json.dumps({
        "type": "executing", "data": {"node": None, "prompt_id": "p1"},
    }))
    assert client._executing_prompt_id is None

def test_progress_event_tags_the_executing_prompt_for_previews(qtbot):
    client = ComfyUIClient(folders=SUITE_FOLDERS)
    left_by_a_reconnect = ""
    client._executing_prompt_id = left_by_a_reconnect

    client._handle_ws_message(json.dumps({
        "type": "progress", "data": {"prompt_id": "job1", "value": 3, "max": 10},
    }))

    assert client._executing_prompt_id == "job1"

def test_progress_carries_the_node_that_took_the_step(qtbot):
    client = ComfyUIClient(folders=SUITE_FOLDERS)
    seen = []
    client.progress.connect(lambda *args: seen.append(args))

    client._handle_ws_message(json.dumps({
        "type": "progress",
        "data": {"prompt_id": "job1", "node": "24", "value": 3, "max": 50},
    }))
    client._handle_ws_message(json.dumps({
        "type": "progress", "data": {"prompt_id": "job1", "value": 4, "max": 50},
    }))

    assert seen == [("job1", "24", 3, 50), ("job1", "", 4, 50)]

def test_a_failed_run_arrives_saying_what_threw_and_nothing_its_node_was_given(qtbot):
    client = ComfyUIClient(folders=SUITE_FOLDERS)
    seen = []
    client.job_error.connect(lambda pid, message: seen.append((pid, json.loads(message))))

    client._handle_ws_message(json.dumps({"type": "execution_error", "data": {
        "prompt_id": "job1", "node_id": "6", "node_type": "CLIPTextEncode",
        "executed": ["4"], "exception_message": "example failure",
        "exception_type": "RuntimeError", "traceback": ['  File "nodes.py", line 1'],
        "current_inputs": {"text": ["gamma form, an example scene unfolds"]},
        "current_outputs": ["4"],
    }}))

    assert seen == [("job1", {
        "node_id": "6", "node_type": "CLIPTextEncode",
        "exception_message": "example failure", "exception_type": "RuntimeError",
        "traceback": ['  File "nodes.py", line 1'],
    })]

def test_reuses_a_supplied_client_id(qtbot):
    client = ComfyUIClient(client_id="stable-id", folders=SUITE_FOLDERS)

    assert client.client_id == "stable-id"
    assert "clientId=stable-id" in client.ws_url

def test_mints_a_distinct_client_id_when_none_supplied(qtbot):
    assert ComfyUIClient(folders=SUITE_FOLDERS).client_id
    assert ComfyUIClient(folders=SUITE_FOLDERS).client_id != ComfyUIClient(folders=SUITE_FOLDERS).client_id

def test_binary_preview_emits_image_tagged_with_current_prompt(qtbot):
    client = ComfyUIClient(folders=SUITE_FOLDERS)
    client._executing_prompt_id = "p1"
    received = []
    client.preview_image.connect(lambda pid, data: received.append((pid, data)))

    msg = struct.pack(">I", 1) + struct.pack(">I", 2) + b"PNG-BYTES"
    client._handle_ws_binary(msg)

    assert received == [("p1", b"PNG-BYTES")]

def test_binary_non_preview_event_is_ignored(qtbot):
    client = ComfyUIClient(folders=SUITE_FOLDERS)
    client._executing_prompt_id = "p1"
    received = []
    client.preview_image.connect(lambda pid, data: received.append((pid, data)))

    client._handle_ws_binary(struct.pack(">I", 3) + b"not-an-image")

    assert received == []


def test_a_binary_frame_too_short_to_hold_a_preview_is_ignored(qtbot):
    client = ComfyUIClient(folders=SUITE_FOLDERS)
    client._executing_prompt_id = "p1"
    received = []
    client.preview_image.connect(lambda pid, data: received.append((pid, data)))

    client._handle_ws_binary(struct.pack(">I", 1) + b"abc")

    assert received == []


def test_the_client_hands_its_folders_to_the_api(qtbot, tmp_path):
    folders = ComfyFolders(input=tmp_path / "input", places=places_in(tmp_path / "output"),
                           temp=tmp_path / "temp")

    client = ComfyUIClient(folders=folders)

    assert client.api.folders == folders


def test_the_client_forwards_every_rest_call():
    rest_calls = {name for name, attr in vars(ComfyUIApi).items()
                  if callable(attr) and not name.startswith("_")}

    assert rest_calls <= set(vars(ComfyUIClient)), (
        "every caller that holds a client already makes these calls on it")


def _says(client, kind: str, **data) -> None:
    client._handle_ws_message(json.dumps({"type": kind, "data": data}))


def test_the_moments_of_a_step_arrive_as_one_moving_preview_once_the_step_is_done(qtbot):
    client = ComfyUIClient(folders=SUITE_FOLDERS)
    client._executing_prompt_id = "p1"
    received = []
    client.preview_image.connect(lambda pid, data: received.append((pid, data)))

    _says(client, "VHS_latentpreview", length=2, rate=4, id="12")
    client._handle_ws_binary(sent_at_a_moment(0, jpeg_of((200, 0, 0))))
    client._handle_ws_binary(sent_at_a_moment(1, jpeg_of((0, 0, 200))))
    assert received == [], "a loop missing half its moments is no preview of the video"
    _says(client, "progress", prompt_id="p1", node="12", value=1, max=8)
    _says(client, "progress", prompt_id="p1", node="12", value=2, max=8)

    assert received == [("p1", moving_frame([(200, 0, 0), (0, 0, 200)]))]


def test_the_second_part_of_a_long_video_plays_after_its_first(qtbot):
    client = ComfyUIClient(folders=SUITE_FOLDERS)
    received = []
    client.preview_image.connect(lambda _pid, data: received.append(data))
    red, green, blue = (200, 0, 0), (0, 200, 0), (0, 0, 200)

    for node, colors in (("16", [red, green]), ("s1_low", [green, blue])):
        _says(client, "executing", prompt_id="p1", node=node)
        _says(client, "VHS_latentpreview", length=2, rate=4, id=node)
        for moment, color in enumerate(colors):
            client._handle_ws_binary(sent_at_a_moment(moment, jpeg_of(color)))
        _says(client, "progress", prompt_id="p1", node=node, value=1, max=8)

    assert received[-1] == moving_frame([red, green, blue])
