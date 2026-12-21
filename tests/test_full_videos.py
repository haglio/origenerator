from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from origenerator.db import Database
from origenerator.frame_hashes import SAMPLE_HEIGHT, SAMPLE_WIDTH
from origenerator.full_videos import find_full_videos
from origenerator.generation_state import GenerationSource, GenerationStatus
from origenerator.hashed_videos import HashedVideos
from origenerator.workflows.non_ai import non_ai_workflow

NORA = "Nora Quill"


def _frames(count: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, size=(count, SAMPLE_HEIGHT, SAMPLE_WIDTH), dtype=np.uint8)


class _Records:
    def __init__(self) -> None:
        self.by_name: dict[str, dict] = {}

    def record_of(self, video: Path) -> dict:
        return self.by_name.get(video.name, {})


def _item(db, tmp_path: Path, folder: str, *names: str, size: int = 10, group: str | None = None,
          cut_from: str | None = None) -> str:
    prompt_id = f"{folder}/{names[0]}"
    files = []
    for name in names:
        video = tmp_path / folder / name
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"x" * size)
        files.append({"filename": name, "library_path": str(video)})
    params = {"folder": folder, "version_group": group or Path(names[0]).stem}
    db.insert_rows([{
        "prompt_id": prompt_id, "source": GenerationSource.NON_AI, "workflow_name": non_ai_workflow(folder),
        "workflow_version": 1, "status": GenerationStatus.COMPLETED, "workflow_json": "{}",
        "params_json": json.dumps(params), "created_at": "2026-12-14T00:00:00+00:00",
        "output_files": json.dumps(files),
    }])
    if cut_from is not None:
        db.set_cut_from(prompt_id, cut_from)
    return prompt_id


def _cut(db, tmp_path, records: _Records, name: str, performer: str = NORA, **kwargs) -> str:
    records.by_name[name] = {"clip": {"compilation": "Vol1", "index": 9, "performer": performer}}
    return _item(db, tmp_path, "cuts", name, **kwargs)


def _links(db) -> dict[str, tuple[str | None, float | None]]:
    return {row["prompt_id"]: (row.get("trimmed_from"), json.loads(row["params_json"]).get("seconds_into_full_video"))
            for row in db.list_generations() if row["prompt_id"].startswith("cuts/")}


def _videos(tmp_path: Path, whole_video, out_of_time=lambda: False) -> HashedVideos:
    decoded: dict[Path, np.ndarray] = {}

    def piece(video: Path, fps: float, start: float, seconds: float) -> np.ndarray:
        if video not in decoded:
            decoded[video] = whole_video(video, fps)
        first = round(start * fps)
        return decoded[video][first:first + round(seconds * fps)]

    return HashedVideos(tmp_path / "hashes", out_of_time, piece, 8.0,
                        seconds_of=lambda video: len(decoded[video]) / 8.0)


def _sampler(frames_by_name: dict[str, np.ndarray]):
    def sampler(video: Path, _fps: float) -> np.ndarray:
        return frames_by_name[video.name]

    return sampler


def test_of_two_videos_naming_the_full_videos_performer_only_the_one_in_its_frames_is_cut_from_it(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    full = _item(db, tmp_path, "full", "Nora-Quill_540-izb4ykfa.mp4")
    inside = _cut(db, tmp_path, records, "Nora Quill - Nights of Nonsense 8.mp4")
    elsewhere = _cut(db, tmp_path, records, "Nora Quill - Scene Three 3.mp4")
    full_frames = _frames(400, seed=1)

    matched = find_full_videos(db, records, _videos(tmp_path, _sampler({
        "Nora-Quill_540-izb4ykfa.mp4": full_frames,
        "Nora Quill - Nights of Nonsense 8.mp4": full_frames[80:120],
        "Nora Quill - Scene Three 3.mp4": _frames(40, seed=2)})))

    assert matched == 1
    assert _links(db) == {inside: (full, 10.0), elsewhere: (None, None)}


def test_every_video_cut_from_one_full_video_is_linked_to_it_at_its_own_place(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    full = _item(db, tmp_path, "full", "Nora-Quill_540-izb4ykfa.mp4")
    early = _cut(db, tmp_path, records, "Nora Quill - Nights of Nonsense 8.mp4")
    late = _cut(db, tmp_path, records, "Nora Quill - Scene Three 3.mp4")
    full_frames = _frames(400, seed=1)

    find_full_videos(db, records, _videos(tmp_path, _sampler({
        "Nora-Quill_540-izb4ykfa.mp4": full_frames,
        "Nora Quill - Nights of Nonsense 8.mp4": full_frames[80:120],
        "Nora Quill - Scene Three 3.mp4": full_frames[200:230]})))

    assert _links(db) == {early: (full, 10.0), late: (full, 25.0)}


def test_of_a_full_videos_versions_only_the_smallest_file_is_decoded(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    _item(db, tmp_path, "full", "Nora-Quill_540-izb4ykfa.mp4", size=100, group="nora")
    small = _item(db, tmp_path, "full", "Nora-Quill_540-izb4ykfa_small.mp4", size=10, group="nora")
    cut = _cut(db, tmp_path, records, "Nora Quill - Brink.mp4")
    full_frames, decoded = _frames(400, seed=3), []

    def sampler(video: Path, _fps: float) -> np.ndarray:
        decoded.append(video.name)
        return full_frames[40:80] if video.name == "Nora Quill - Brink.mp4" else full_frames

    find_full_videos(db, records, _videos(tmp_path, sampler))

    assert sorted(decoded) == ["Nora Quill - Brink.mp4", "Nora-Quill_540-izb4ykfa_small.mp4"]
    assert _links(db) == {cut: (small, 5.0)}


def test_a_flick_cut_from_a_full_video_and_named_like_it_is_never_taken_for_the_full_video(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    full = _item(db, tmp_path, "full", "Nora Quill.mp4", size=100, group="nora")
    _item(db, tmp_path, "genaumacher", "Nora Quill_topaz.mp4", size=10, group="nora", cut_from=full)
    cut = _cut(db, tmp_path, records, "Nora Quill - Brink.mp4")
    full_frames = _frames(400, seed=41)

    find_full_videos(db, records, _videos(tmp_path, _sampler({
        "Nora Quill.mp4": full_frames,
        "Nora Quill_topaz.mp4": full_frames[300:320],
        "Nora Quill - Brink.mp4": full_frames[40:80]})))

    assert _links(db) == {cut: (full, 5.0)}


def test_a_full_video_not_naming_the_performer_is_never_decoded(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    _item(db, tmp_path, "full", "Ada-Roe_540-k2m4n6p8.mp4")
    cut = _cut(db, tmp_path, records, "Nora Quill - Brink.mp4")

    assert _decoded_looking_for_full_videos(db, records, tmp_path) == []
    assert _links(db) == {cut: (None, None)}


def test_a_performer_spelled_with_other_doubled_letters_is_the_same_performer(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    _item(db, tmp_path, "full", "Norra-Quil_540-k2m4n6p8.mp4")
    _cut(db, tmp_path, records, "Nora Quill - Brink.mp4", performer="Nora Quill")

    assert _decoded_looking_for_full_videos(db, records, tmp_path) == ["Norra-Quil_540-k2m4n6p8.mp4", "Nora Quill - Brink.mp4"]


def test_a_cut_whose_record_names_no_performer_is_looked_for_in_no_full_video(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    _item(db, tmp_path, "full", "Nora-Quill_540-k2m4n6p8.mp4")
    _cut(db, tmp_path, records, "Nora Quill - Brink.mp4", performer="")

    assert _decoded_looking_for_full_videos(db, records, tmp_path) == []


def _decoded_looking_for_full_videos(db, records, tmp_path: Path) -> list[str]:
    decoded = []

    def sampler(video: Path, _fps: float) -> np.ndarray:
        decoded.append(video.name)
        return _frames(40, seed=4)

    find_full_videos(db, records, _videos(tmp_path, sampler))
    return decoded


def test_a_cut_found_in_two_full_videos_is_linked_to_the_one_it_matches_best(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    _item(db, tmp_path, "full", "Petra-Vance_540-paci21ck.mp4")
    better = _item(db, tmp_path, "full", "Petra Vance Beta Cut.mp4")
    cut = _cut(db, tmp_path, records, "Petra Vance - Scene Three 8.mp4", performer="Petra Vance")
    shown = _frames(400, seed=5)
    partly = shown.copy()
    partly[100:110] = _frames(10, seed=6)

    find_full_videos(db, records, _videos(tmp_path, _sampler({
        "Petra-Vance_540-paci21ck.mp4": partly,
        "Petra Vance Beta Cut.mp4": shown,
        "Petra Vance - Scene Three 8.mp4": shown[80:120]})))

    assert _links(db) == {cut: (better, 10.0)}


def test_a_version_of_a_found_cut_not_shown_in_that_full_video_loses_its_link_to_it(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    first = _item(db, tmp_path, "full", "Nora-Quill_540-izb4ykfa.mp4")
    second = _item(db, tmp_path, "full", "Nora-Quill-2_720-qq7mnbet.mp4")
    found = _cut(db, tmp_path, records, "Nora Quill - Brink.mp4", group="brink")
    linked_there = _cut(db, tmp_path, records, "Nora Quill - Brink 2.mp4", group="brink", cut_from=first)
    linked_elsewhere = _cut(db, tmp_path, records, "Nora Quill - Brink 3.mp4", group="brink",
                            cut_from=second)
    first_frames = _frames(400, seed=21)

    find_full_videos(db, records, _videos(tmp_path, _sampler({
        "Nora-Quill_540-izb4ykfa.mp4": first_frames,
        "Nora-Quill-2_720-qq7mnbet.mp4": _frames(400, seed=22),
        "Nora Quill - Brink.mp4": first_frames[80:120],
        "Nora Quill - Brink 2.mp4": _frames(40, seed=23),
        "Nora Quill - Brink 3.mp4": _frames(40, seed=24)})))

    assert _links(db) == {found: (first, 10.0), linked_there: (None, None),
                          linked_elsewhere: (second, None)}


def test_a_version_of_a_found_cut_that_could_not_be_read_keeps_its_link(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    full = _item(db, tmp_path, "full", "Nora-Quill_540-izb4ykfa.mp4")
    found = _cut(db, tmp_path, records, "Nora Quill - Brink.mp4", group="brink")
    unread = _cut(db, tmp_path, records, "Nora Quill - Brink 2.mp4", group="brink", cut_from=full)
    full_frames = _frames(400, seed=51)

    find_full_videos(db, records, _videos(tmp_path, _sampler({
        "Nora-Quill_540-izb4ykfa.mp4": full_frames,
        "Nora Quill - Brink.mp4": full_frames[80:120],
        "Nora Quill - Brink 2.mp4": full_frames[:0]})))

    assert _links(db) == {found: (full, 10.0), unread: (full, None)}


def test_a_cut_already_linked_to_its_full_video_is_not_looked_for_again(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    full = _item(db, tmp_path, "full", "Nora-Quill_540-izb4ykfa.mp4")
    cut = _cut(db, tmp_path, records, "Nora Quill - Brink.mp4", cut_from=full)
    decoded = []

    def sampler(video: Path, _fps: float) -> np.ndarray:
        decoded.append(video.name)
        return _frames(40, seed=7)

    find_full_videos(db, records, _videos(tmp_path, sampler))

    assert (decoded, _links(db)) == ([], {cut: (full, None)})


def test_a_pass_decodes_no_more_full_videos_than_its_time_allows(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    for number in range(3):
        _item(db, tmp_path, "full", f"Nora-Quill_540-take{number}.mp4")
    _cut(db, tmp_path, records, "Nora Quill - Brink.mp4")
    decoded = []

    def sampler(video: Path, _fps: float) -> np.ndarray:
        decoded.append(video.name)
        return _frames(40, seed=len(decoded) + 10)

    find_full_videos(db, records, _videos(tmp_path, sampler, out_of_time=lambda: len(decoded) >= 3))

    assert len([name for name in decoded if "take" in name]) == 2


def test_the_next_pass_looks_in_the_full_videos_the_last_one_left(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    for number in range(3):
        _item(db, tmp_path, "full", f"Nora-Quill_540-take{number}.mp4")
    _cut(db, tmp_path, records, "Nora Quill - Brink.mp4")
    decoded = []

    def sampler(video: Path, _fps: float) -> np.ndarray:
        decoded.append(video.name)
        return _frames(40, seed=len(decoded) + 10)

    for allowed in (2, 3, 4):
        find_full_videos(db, records, _videos(tmp_path, sampler, out_of_time=lambda allowed=allowed: len(decoded) >= allowed))

    assert sorted(name for name in decoded if "take" in name) == [
        "Nora-Quill_540-take0.mp4", "Nora-Quill_540-take1.mp4", "Nora-Quill_540-take2.mp4"]


def test_a_cut_is_looked_for_in_a_full_video_the_last_pass_ran_out_of_time_decoding(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    full = _item(db, tmp_path, "full", "Nora-Quill_540-izb4ykfa.mp4")
    cut = _cut(db, tmp_path, records, "Nora Quill - Brink.mp4")
    full_frames = _frames(800, seed=31)
    sampler = _sampler({"Nora-Quill_540-izb4ykfa.mp4": full_frames,
                        "Nora Quill - Brink.mp4": full_frames[600:640]})
    pieces = []

    def out_of_time() -> bool:
        pieces.append(None)
        return len(pieces) > 2

    find_full_videos(db, records, _videos(tmp_path, sampler, out_of_time=out_of_time))
    find_full_videos(db, records, _videos(tmp_path, sampler))

    assert _links(db) == {cut: (full, 75.0)}


def test_a_full_video_that_could_not_be_decoded_is_looked_in_again_at_the_next_pass(tmp_path):
    db, records = Database(tmp_path / "test.db"), _Records()
    full = _item(db, tmp_path, "full", "Nora-Quill_540-izb4ykfa.mp4")
    inside = _cut(db, tmp_path, records, "Nora Quill - Nights of Nonsense 8.mp4")
    full_frames = _frames(400, seed=1)
    frames = {"Nora-Quill_540-izb4ykfa.mp4": full_frames[:0],
              "Nora Quill - Nights of Nonsense 8.mp4": full_frames[80:120]}
    find_full_videos(db, records, _videos(tmp_path, _sampler(frames)))
    frames["Nora-Quill_540-izb4ykfa.mp4"] = full_frames

    find_full_videos(db, records, _videos(tmp_path, _sampler(frames)))

    assert _links(db) == {inside: (full, 10.0)}


@pytest.mark.parametrize("compared", ["full_videos_looked_in", "full_videos_compared"])
def test_a_cut_compared_before_a_failed_decode_was_told_apart_is_compared_again(tmp_path, compared):
    db, records = Database(tmp_path / "test.db"), _Records()
    full = _item(db, tmp_path, "full", "Nora-Quill_540-izb4ykfa.mp4")
    inside = _cut(db, tmp_path, records, "Nora Quill - Nights of Nonsense 8.mp4")
    [row] = [row for row in db.list_generations() if row["prompt_id"] == inside]
    db.set_params_json(inside, json.dumps({**json.loads(row["params_json"]), compared: [full]}))
    full_frames = _frames(400, seed=1)

    find_full_videos(db, records, _videos(tmp_path, _sampler({
        "Nora-Quill_540-izb4ykfa.mp4": full_frames,
        "Nora Quill - Nights of Nonsense 8.mp4": full_frames[80:120]})))

    assert _links(db) == {inside: (full, 10.0)}
    assert compared not in json.loads(
        next(row for row in db.list_generations() if row["prompt_id"] == inside)["params_json"])
