from __future__ import annotations

import http.client
import inspect
import io
import json
import socket
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from origenerator.comfyui_api import (
    _HTTP_TIMEOUT_S,
    _POLL_TIMEOUT_S,
    ComfyUIApi,
    Refused,
    Unnamed,
    comfyui_responding,
    format_execution_error,
    format_prompt_error,
    job_name_in,
    one_queue_read,
    with_job_name,
)
from origenerator.comfyui_inputs import ComfyFolders
from tests.comfyui_folders import SUITE_FOLDERS
from tests.places_support import places_in


def _mock_response(status: int, body: bytes):
    resp = MagicMock()
    resp.status = status
    resp.read.return_value = body
    resp.__enter__ = lambda s: s
    resp.__exit__ = MagicMock(return_value=False)
    return resp

def test_a_submitted_job_keeps_the_prompt_id_this_app_chose_for_it():
    client = ComfyUIApi(client_id="test-client", job_name="a test job", folders=SUITE_FOLDERS)

    mock_response = MagicMock()
    mock_response.read.return_value = json.dumps(
        {"prompt_id": "our-id", "number": 1}
    ).encode()
    mock_response.__enter__ = lambda s: s
    mock_response.__exit__ = MagicMock(return_value=False)

    with patch("urllib.request.urlopen", return_value=mock_response) as mock_urlopen:
        returned = client.submit_job({"1": {"class_type": "Test", "inputs": {}}}, "our-id")

    assert returned == "our-id"
    call_args = mock_urlopen.call_args[0][0]
    body = json.loads(call_args.data)
    assert body["client_id"] == "test-client"
    assert body["prompt_id"] == "our-id"
    assert "1" in body["prompt"]


def test_a_submitted_job_asks_the_video_node_to_save_no_still_beside_its_video():
    client = ComfyUIApi(client_id="test-client", job_name="a test job", folders=SUITE_FOLDERS)

    with patch("urllib.request.urlopen", return_value=_mock_response(200, b'{"prompt_id": "our-id"}')) as urlopen:
        client.submit_job({"1": {"class_type": "Test", "inputs": {}}}, "our-id")

    posted = json.loads(urlopen.call_args[0][0].data)
    assert posted["extra_data"]["extra_pnginfo"]["workflow"]["extra"]["VHS_MetadataImage"] is False


def test_submit_job_surfaces_comfyui_node_validation_detail_on_400():
    client = ComfyUIApi(client_id="test-client", job_name="a test job", folders=SUITE_FOLDERS)
    body = json.dumps({
        "error": {"message": "Prompt outputs failed validation"},
        "node_errors": {
            "12": {
                "class_type": "LoadImage",
                "errors": [{"details": "image - Invalid image file: foo.png"}],
            }
        },
    }).encode()
    err = urllib.error.HTTPError(
        "http://127.0.0.1:8188/prompt", 400, "Bad Request", {}, io.BytesIO(body)
    )
    with patch("urllib.request.urlopen", side_effect=err), \
            pytest.raises(Refused, match=r"Invalid image file: foo\.png") as excinfo:
        client.submit_job(
            {"12": {"class_type": "LoadImage", "inputs": {"image": "foo.png"}}},
            "our-id",
        )
    message = str(excinfo.value)
    assert "LoadImage" in message
    assert "Invalid image file: foo.png" in message
    assert "Bad Request" not in message

def test_a_value_comfyui_has_no_choice_for_is_said_as_what_it_cannot_find():
    body = json.dumps({
        "error": {"message": "Prompt outputs failed validation"},
        "node_errors": {"3": {"class_type": "UNETLoader", "errors": [{
            "type": "value_not_in_list", "message": "Value not in list",
            "details": "unet_name: 'example_high.safetensors' not in (list of length 38)",
            "extra_info": {"input_name": "unet_name",
                           "received_value": "example_high.safetensors"}}]}},
    })

    assert format_prompt_error(body) == "UNETLoader can't find example_high.safetensors"

def test_format_prompt_error_falls_back_when_body_is_not_the_expected_json():
    assert format_prompt_error("<html>502 Bad Gateway</html>") == "<html>502 Bad Gateway</html>"
    assert format_prompt_error("") == "Bad Request"
    assert format_prompt_error(
        json.dumps({"error": {"message": "Prompt has no outputs"}})
    ) == "Prompt has no outputs"

def test_the_queue_names_what_is_running_and_what_is_still_waiting():
    client = ComfyUIApi(folders=SUITE_FOLDERS)
    body = json.dumps({
        "queue_running": [[0, "run-1", {}, {}, []]],
        "queue_pending": [[1, "pend-1", {}, {}, []], [2, "pend-2", {}, {}, []]],
    }).encode()

    with patch("urllib.request.urlopen", return_value=_mock_response(200, body)):
        ids = client.fetch_queue()

    assert ids == {"run-1", "pend-1", "pend-2"}

def _queue_client(body: dict, client_id="ours-client"):
    client = ComfyUIApi(client_id=client_id, folders=SUITE_FOLDERS)
    return client, patch("urllib.request.urlopen",
                         return_value=_mock_response(200, json.dumps(body).encode()))

def _entry(number, prompt_id, client_id):
    return [number, prompt_id, {}, {"client_id": client_id}, []]

def _named(number, prompt_id, name):
    return [number, prompt_id, {}, {"client_id": "some-other-app", **with_job_name({}, name)}, []]


def test_foreign_backlog_counts_only_another_apps_work():
    client, urlopen = _queue_client({
        "queue_running": [_entry(0, "theirs", "some-other-app")],
        "queue_pending": [_entry(1, "also-theirs", "some-other-app"),
                          _entry(2, "ours", "ours-client")],
    })
    with urlopen:
        assert len(client.foreign_backlog("ours")) == 2

def test_our_own_queue_is_not_a_foreign_wait():
    client, urlopen = _queue_client({
        "queue_running": [_entry(0, "mine-running", "ours-client")],
        "queue_pending": [_entry(1, "mine-next", "ours-client"),
                          _entry(2, "ours", "ours-client")],
    })
    with urlopen:
        assert len(client.foreign_backlog("ours")) == 0

def test_foreign_backlog_orders_by_queue_number_not_list_position():
    client, urlopen = _queue_client({
        "queue_running": [],
        "queue_pending": [_entry(9, "later", "some-other-app"),
                          _entry(3, "ours", "ours-client"),
                          _entry(1, "sooner", "some-other-app")],
    })
    with urlopen:
        assert len(client.foreign_backlog("ours")) == 1

def test_foreign_backlog_names_the_jobs_from_other_apps_ahead_of_ours():
    client, urlopen = _queue_client({
        "queue_running": [_named(0, "running", "backfill audio")],
        "queue_pending": [_entry(2, "ours", "ours-client"),
                          _named(1, "sooner", "remake unenhanced images"),
                          _named(3, "after-ours", "Origenerator preview")],
    })
    with urlopen:
        assert client.foreign_backlog("ours") == ("backfill audio", "remake unenhanced images")

def test_foreign_backlog_is_none_once_comfyui_starts_it():
    client, urlopen = _queue_client({
        "queue_running": [_entry(0, "ours", "ours-client")],
        "queue_pending": [],
    })
    with urlopen:
        assert client.foreign_backlog("ours") is None

def test_foreign_backlog_is_none_for_a_prompt_that_has_left_the_queue():
    client, urlopen = _queue_client({"queue_running": [], "queue_pending": []})
    with urlopen:
        assert client.foreign_backlog("finished-or-never-there") is None

def test_foreign_backlog_falls_back_to_what_is_executing_when_unnumbered():
    client, urlopen = _queue_client({
        "queue_running": [_entry(0, "theirs", "some-other-app")],
        "queue_pending": [_entry("?", "ours", "ours-client")],
    })
    with urlopen:
        assert len(client.foreign_backlog("ours")) == 1

def test_an_entry_with_no_client_id_counts_as_someone_elses():
    client, urlopen = _queue_client({
        "queue_running": [[0, "mystery", {}, {}, []]],
        "queue_pending": [_entry(1, "ours", "ours-client")],
    })
    with urlopen:
        assert len(client.foreign_backlog("ours")) == 1

def test_foreign_queue_separates_theirs_running_from_theirs_pending():
    client, urlopen = _queue_client({
        "queue_running": [_entry(0, "theirs-running", "some-other-app")],
        "queue_pending": [_entry(1, "theirs-next", "some-other-app"),
                          _entry(2, "ours", "ours-client"),
                          _entry(3, "theirs-later", "some-other-app")],
    })
    with urlopen:
        foreign = client.foreign_queue()

    assert foreign.running == ["theirs-running"]
    assert foreign.pending == ["theirs-next", "theirs-later"]
    assert foreign.total == 3

def test_a_job_carries_the_name_its_program_gave_it_into_comfyuis_queue():
    client = ComfyUIApi(client_id="test-client", job_name="backfill audio", folders=SUITE_FOLDERS)

    with patch("urllib.request.urlopen", return_value=_mock_response(200, b'{"prompt_id": "our-id"}')) as urlopen:
        client.submit_job({"1": {"class_type": "Test", "inputs": {}}}, "our-id")

    posted = json.loads(urlopen.call_args[0][0].data)
    assert job_name_in(posted["extra_data"]) == "backfill audio"


def test_a_job_with_no_name_is_refused_before_it_reaches_comfyui():
    client = ComfyUIApi(client_id="test-client", folders=SUITE_FOLDERS)

    with patch("urllib.request.urlopen") as urlopen, pytest.raises(Unnamed):
        client.submit_job({"1": {"class_type": "Test", "inputs": {}}}, "our-id")

    urlopen.assert_not_called()


def test_foreign_queue_names_their_jobs_in_the_order_comfyui_runs_them():
    client, urlopen = _queue_client({
        "queue_running": [_named(0, "running", "backfill audio")],
        "queue_pending": [_named(5, "later", 'Demo for "new I2V workflow"'),
                          _entry(2, "ours", "ours-client"),
                          _entry(3, "older-program", "some-other-app")],
    })
    with urlopen:
        foreign = client.foreign_queue()

    assert foreign.names == ("backfill audio", None, 'Demo for "new I2V workflow"')


def test_foreign_queue_is_empty_when_the_queue_is_all_ours():
    client, urlopen = _queue_client({
        "queue_running": [_entry(0, "mine-running", "ours-client")],
        "queue_pending": [_entry(1, "mine-next", "ours-client")],
    })
    with urlopen:
        assert client.foreign_queue().total == 0

def test_clear_foreign_queue_drops_their_pending_and_stops_their_run_by_name():
    client = ComfyUIApi(client_id="ours-client", folders=SUITE_FOLDERS)
    queue = {
        "queue_running": [_entry(0, "theirs-running", "some-other-app")],
        "queue_pending": [_entry(1, "theirs-a", "some-other-app"),
                          _entry(2, "ours", "ours-client"),
                          _entry(3, "theirs-b", "some-other-app")],
    }
    posted = []

    def fake_urlopen(req, **kwargs):
        if not isinstance(req, str) and req.data is not None:
            posted.append((req.full_url, req.data))
            return _mock_response(200, b"{}")
        return _mock_response(200, json.dumps(queue).encode())

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        dropped = client.clear_foreign_queue()

    assert dropped == 3
    deletes = [json.loads(d) for u, d in posted if u.endswith("/queue")]
    assert deletes == [{"delete": ["theirs-a", "theirs-b"]}]
    interrupts = [json.loads(d) for u, d in posted if u.endswith("/interrupt")]
    assert interrupts == [{"prompt_id": "theirs-running"}], (
        "deleting what waits alone would leave the one mid-render holding the graphics card")

def test_clear_foreign_queue_touches_nothing_when_the_queue_is_all_ours():
    client, urlopen = _queue_client({
        "queue_running": [_entry(0, "mine", "ours-client")],
        "queue_pending": [_entry(1, "mine-next", "ours-client")],
    })
    with urlopen as m:
        assert client.clear_foreign_queue() == 0
    assert not [c for c in m.call_args_list if getattr(c[0][0], "data", None)]

def test_cancel_prompts_deletes_a_whole_backlog_in_one_call():
    client = ComfyUIApi(folders=SUITE_FOLDERS)
    with patch("urllib.request.urlopen", return_value=_mock_response(200, b"{}")) as m:
        client.cancel_prompts(["a", "b", "c"])

    assert m.call_count == 1, (
        "the caller is the window's thread and the backlog can be another app's whole batch, "
        "so it goes in one round trip")
    assert json.loads(m.call_args[0][0].data) == {"delete": ["a", "b", "c"]}

def test_the_queue_names_the_prompts_comfyui_is_making():
    client, urlopen = _queue_client({
        "queue_running": [_entry(0, "ours", "ours-client")],
        "queue_pending": [_entry(1, "ours-next", "ours-client")],
    })
    with urlopen:
        assert client.executing_prompts() == {"ours"}

def test_queue_reads_on_the_poll_path_use_the_short_timeout():
    assert _POLL_TIMEOUT_S < _HTTP_TIMEOUT_S
    client, urlopen = _queue_client({"queue_running": [], "queue_pending": []})
    for call in (client.foreign_queue, lambda: client.foreign_backlog("x"),
                 client.executing_prompts):
        with urlopen as m:
            call()
        assert m.call_args.kwargs.get("timeout") == _POLL_TIMEOUT_S

def test_a_history_asked_for_by_the_poll_waits_no_longer_than_the_polls_other_reads():
    client = ComfyUIApi(folders=SUITE_FOLDERS)
    with patch("urllib.request.urlopen", return_value=_mock_response(200, b"{}")) as m:
        with one_queue_read():
            client.fetch_history("comfy-X")
        polled = m.call_args.kwargs.get("timeout")
        client.fetch_history("comfy-X")
        asked_alone = m.call_args.kwargs.get("timeout")

    assert (polled, asked_alone) == (_POLL_TIMEOUT_S, _HTTP_TIMEOUT_S)


def test_interrupt_posts_to_interrupt_endpoint():
    client = ComfyUIApi(folders=SUITE_FOLDERS)
    with patch("urllib.request.urlopen", return_value=_mock_response(200, b"")) as m:
        client.interrupt()
    req = m.call_args[0][0]
    assert req.full_url == "http://127.0.0.1:8188/interrupt"
    assert req.data == b""

def test_interrupt_can_name_the_one_prompt_to_stop():
    client = ComfyUIApi(folders=SUITE_FOLDERS)
    with patch("urllib.request.urlopen", return_value=_mock_response(200, b"")) as m:
        client.interrupt("comfy-X")
    req = m.call_args[0][0]
    assert req.full_url == "http://127.0.0.1:8188/interrupt"
    assert json.loads(req.data) == {"prompt_id": "comfy-X"}

def test_forget_history_drops_the_servers_record_of_a_prompt():
    client = ComfyUIApi(folders=SUITE_FOLDERS)
    with patch("urllib.request.urlopen", return_value=_mock_response(200, b"")) as m:
        client.forget_history("comfy-X")
    req = m.call_args[0][0]
    assert req.full_url == "http://127.0.0.1:8188/history"
    assert json.loads(req.data) == {"delete": ["comfy-X"]}

def test_cancel_prompt_deletes_from_queue():
    client = ComfyUIApi(folders=SUITE_FOLDERS)
    with patch("urllib.request.urlopen", return_value=_mock_response(200, b"{}")) as m:
        client.cancel_prompt("comfy-X")
    req = m.call_args[0][0]
    assert req.full_url == "http://127.0.0.1:8188/queue"
    assert json.loads(req.data) == {"delete": ["comfy-X"]}

def test_every_http_call_carries_a_timeout():
    client = ComfyUIApi(client_id="test-client", job_name="a test job", folders=SUITE_FOLDERS)
    body = json.dumps({"pid": {}, "queue_running": [], "queue_pending": []}).encode()
    calls = [
        lambda: client.submit_job({"1": {"class_type": "T", "inputs": {}}}, "pid"),
        client.interrupt,
        lambda: client.cancel_prompt("pid"),
        lambda: client.fetch_history("pid"),
        lambda: client.forget_history("pid"),
        client.fetch_queue,
    ]
    for call in calls:
        with patch("urllib.request.urlopen", return_value=_mock_response(200, body)) as m:
            call()
        assert m.call_args.kwargs.get("timeout"), f"{call} passed no timeout"

def test_comfyui_responding_true_for_comfyui_system_stats():
    body = json.dumps({"system": {"os": "nt"}, "devices": []}).encode()
    with patch("urllib.request.urlopen", return_value=_mock_response(200, body)):
        assert comfyui_responding("127.0.0.1", 8188) is True

def test_comfyui_responding_false_when_endpoint_404s():
    err = urllib.error.HTTPError("http://x/system_stats", 404, "Not Found", {}, None)
    with patch("urllib.request.urlopen", side_effect=err):
        assert comfyui_responding("127.0.0.1", 8188) is False

def test_comfyui_responding_false_for_200_that_is_not_comfyui():
    body = json.dumps({"message": "hello"}).encode()
    with patch("urllib.request.urlopen", return_value=_mock_response(200, body)):
        assert comfyui_responding("127.0.0.1", 8188) is False

def test_a_server_that_hangs_up_mid_reply_is_not_comfyui():
    with patch("urllib.request.urlopen", side_effect=http.client.IncompleteRead(b"{")):
        assert comfyui_responding("127.0.0.1", 8188) is False

def test_a_reply_that_is_not_json_is_not_comfyui():
    with patch("urllib.request.urlopen",
               return_value=_mock_response(200, b"<html>a login page</html>")):
        assert comfyui_responding("127.0.0.1", 8188) is False

def test_a_mistake_in_the_probe_itself_is_not_passed_off_as_no_comfyui():
    with patch("urllib.request.urlopen", return_value=_mock_response(200, None)), \
            pytest.raises(TypeError):
        comfyui_responding("127.0.0.1", 8188)

def test_no_test_can_reach_the_comfyui_running_on_this_machine(monkeypatch):
    dialed = []

    def dial(address, *_args, **_kwargs):
        dialed.append(address)
        raise ConnectionRefusedError

    monkeypatch.setattr(socket, "create_connection", dial)

    with pytest.raises(urllib.error.URLError):
        ComfyUIApi(job_name="a test job", folders=SUITE_FOLDERS).submit_job({}, "a-prompt-id")

    assert dialed == []


def _answering(*answers):
    answers = list(answers)

    def urlopen(req, timeout=None):
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    return patch("urllib.request.urlopen", side_effect=urlopen)


def _by_url(**bodies):
    def urlopen(req, timeout=None):
        if not isinstance(req, str):
            raise TimeoutError("timed out")
        return _mock_response(200, json.dumps(bodies[req.rstrip("/").rsplit("/", 1)[-1].split("?")[0]
                                                     if "/history/" not in req else "history"]).encode())

    return patch("urllib.request.urlopen", side_effect=urlopen)


class _Clock:
    def __init__(self):
        self.now = 0.0
        self.slept = 0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept += 1
        self.now += seconds


def _client_on(clock: _Clock) -> ComfyUIApi:
    return ComfyUIApi(client_id="ours-client", job_name="a test job", clock=clock, folders=SUITE_FOLDERS)


def test_a_submit_answered_too_late_stands_once_comfyui_lists_the_prompt():
    clock = _Clock()
    listed = json.dumps({"queue_running": [_entry(1, "our-id", "ours-client")],
                         "queue_pending": []}).encode()
    with _answering(TimeoutError("timed out"), TimeoutError("timed out"),
                    _mock_response(200, listed)):
        assert _client_on(clock).submit_job({"1": {"class_type": "Test", "inputs": {}}},
                                            "our-id") == "our-id"
    assert clock.now > 0, "it waits between asks rather than hammering a stalled server"


def test_a_submit_answered_too_late_stands_once_the_prompt_is_in_history():
    with _by_url(queue={"queue_running": [], "queue_pending": []},
                 history={"our-id": {"outputs": {}, "status": {"completed": True}}}):
        assert _client_on(_Clock()).submit_job({"1": {"class_type": "Test", "inputs": {}}},
                                               "our-id") == "our-id"


def test_a_submit_whose_connection_timed_out_is_waited_on_like_a_slow_answer():
    clock = _Clock()
    connect_timed_out = urllib.error.URLError(TimeoutError("timed out"))
    listed = json.dumps({"queue_running": [_entry(1, "our-id", "ours-client")],
                         "queue_pending": []}).encode()
    with _answering(connect_timed_out, connect_timed_out, _mock_response(200, listed)):
        assert _client_on(clock).submit_job({"1": {"class_type": "Test", "inputs": {}}},
                                            "our-id") == "our-id"
    assert clock.now > 0, "it waits between asks rather than hammering a stalled server"


def test_a_submit_the_server_answers_without_the_prompt_fails_after_a_grace_period():
    clock = _Clock()
    with _by_url(queue={"queue_running": [], "queue_pending": []}, history={}), \
            pytest.raises(RuntimeError, match="never listed"):
        _client_on(clock).submit_job({"1": {"class_type": "Test", "inputs": {}}}, "our-id")
    assert 10 <= clock.now < 60, (
        "the POST the server took first gets a little longer to land, well short of the whole "
        "wait, so a submit it really refused is not a two-minute freeze")


def test_a_submit_the_server_never_answers_fails_at_the_end_of_the_wait():
    clock = _Clock()
    with _answering(TimeoutError("timed out")), pytest.raises(RuntimeError, match="never listed"):
        _client_on(clock).submit_job({"1": {"class_type": "Test", "inputs": {}}}, "our-id")
    assert 100 <= clock.now <= 130


def test_a_submit_refused_outright_is_not_waited_on():
    clock = _Clock()
    refused = urllib.error.URLError(ConnectionRefusedError(111, "refused"))
    with _answering(refused), pytest.raises(urllib.error.URLError):
        _client_on(clock).submit_job({"1": {"class_type": "Test", "inputs": {}}}, "our-id")
    assert clock.slept == 0


def test_free_memory_asks_comfyui_to_unload_its_models():
    client = ComfyUIApi(client_id="test-client", job_name="a test job", folders=SUITE_FOLDERS)
    with patch("urllib.request.urlopen", return_value=_mock_response(200, b"")) as mock_urlopen:
        client.free_memory()
    req = mock_urlopen.call_args[0][0]
    assert req.full_url.endswith("/free")
    assert json.loads(req.data) == {"unload_models": True, "free_memory": True}


def _folders(tmp_path):
    folders = ComfyFolders(input=tmp_path / "input", places=places_in(tmp_path / "output"),
                           temp=tmp_path / "temp")
    for folder in (folders.input, folders.places.comfyui, folders.temp):
        folder.mkdir()
    return folders


def _image_elsewhere(tmp_path):
    image = tmp_path / "elsewhere" / "jane_doe.png"
    image.parent.mkdir()
    image.write_bytes(b"fabricated image bytes")
    return image


def _posted_prompt(mock_urlopen) -> dict:
    return json.loads(mock_urlopen.call_args[0][0].data)["prompt"]


def test_submit_job_hands_comfyui_a_run_it_can_open(tmp_path):
    image = _image_elsewhere(tmp_path)
    client = ComfyUIApi(client_id="test-client", job_name="a test job", folders=_folders(tmp_path))
    payload = {"1": {"class_type": "LoadImage", "inputs": {"image": str(image)}}}

    with patch("urllib.request.urlopen",
               return_value=_mock_response(200, b'{"prompt_id": "our-id"}')) as mock_urlopen:
        client.submit_job(payload, "our-id")

    assert _posted_prompt(mock_urlopen)["1"]["inputs"]["image"].endswith("/jane_doe.png [temp]")
    assert payload["1"]["inputs"]["image"] == str(image), "the run keeps the name it was given"


def test_no_client_is_made_without_the_folders_comfyui_opens_files_from():
    folders = inspect.signature(ComfyUIApi).parameters["folders"]
    assert folders.kind is inspect.Parameter.KEYWORD_ONLY
    assert folders.default is inspect.Parameter.empty

    with pytest.raises(TypeError):
        ComfyUIApi(client_id="test-client")


@pytest.mark.parametrize(("message", "said"), [
    (json.dumps({"node_type": "KSampler", "exception_message": "Out of memory\nTraceback (most recent call last):\n  ..."}),
     "KSampler failed: Out of memory"),
    (json.dumps({"exception_message": "  The file is gone  "}), "The file is gone"),
    (json.dumps({"node_type": "VAEDecode"}), "VAEDecode failed."),
    (json.dumps({}), "The run failed."),
    ("the message as it came", "the message as it came"),
    ("", "The run failed."),
])
def test_a_run_that_died_partway_is_reported_as_one_readable_line(message, said):
    assert format_execution_error(message) == said, (
        "a failure that reaches the user unreadable is still better than one that never does")


def test_with_no_clock_handed_in_it_keeps_real_time_and_can_wait():
    client = ComfyUIApi(folders=SUITE_FOLDERS)
    before = client._clock()

    client._sleep(0)

    assert client._clock() >= before


def _asked_of_comfyui(payload: dict) -> dict:
    client = ComfyUIApi(client_id="test-client", job_name="a test job", folders=SUITE_FOLDERS)
    with patch("urllib.request.urlopen", return_value=_mock_response(200, b'{"prompt_id": "our-id"}')) as urlopen:
        client.submit_job(payload, "our-id")
    posted = json.loads(urlopen.call_args[0][0].data)
    return posted["extra_data"]["extra_pnginfo"]["workflow"]["extra"]


def test_a_video_is_previewed_along_its_whole_length_at_the_speed_it_will_play():
    asked = _asked_of_comfyui({"9": {"class_type": "VHS_VideoCombine", "inputs": {}}})

    assert asked["VHS_latentpreview"] is True
    assert asked["VHS_latentpreviewrate"] == 4, (
        "WAN makes sixteen frames a second and works four at a time")


def test_an_image_is_previewed_as_comfyui_does_by_itself():
    assert "VHS_latentpreview" not in _asked_of_comfyui({"1": {"class_type": "SaveImage", "inputs": {}}})
