from __future__ import annotations

from app_support.funscript import read_actions
from funestra.funscript import Funscript
from funestra.heatmap import build_heatmap

from origenerator.funscript import (
    funscript_of,
    heatmap_colors,
)
from tests.funscript_files import back_and_forth_actions, script_a_video, write_funscript
from tests.library_items import item_place


def test_an_item_has_its_script_among_the_librarys_funscripts_and_its_enhanced_version_shares_it(tmp_path):
    made, enhanced = (item_place(tmp_path, "originals", "video one.mp4"),
                      item_place(tmp_path, "enhanced", "video one_topaz.mp4"))
    before = funscript_of(made)

    script = script_a_video(made)

    assert script == (tmp_path / "funscripts/non_trash/videos/2D/portrait/AI/origenerator/sample/video one.funscript")
    assert (before, funscript_of(made), funscript_of(enhanced)) == (None, script, script)


def test_two_videos_with_one_name_each_have_a_script_of_their_own(tmp_path):
    lengths = {item_place(tmp_path, "originals", "video one.mp4", subcategory=workflow): seconds
               for workflow, seconds in (("alpha", 2.0), ("beta", 5.0))}

    for video, seconds in lengths.items():
        script_a_video(video, back_and_forth_actions(seconds, hz=1.0))

    for video, seconds in lengths.items():
        assert read_actions(funscript_of(video)) == back_and_forth_actions(seconds, hz=1.0)


def test_a_video_outside_the_library_has_no_script_even_with_one_beside_it(tmp_path):
    video = tmp_path / "video one.mp4"
    write_funscript(video.with_suffix(".funscript"), back_and_forth_actions(2.0, hz=1.0))

    assert funscript_of(video) is None


def test_read_actions_passes_a_missing_script_through():
    assert read_actions(None) == []


def test_a_script_that_is_missing_or_will_not_read_holds_no_actions(tmp_path):
    assert read_actions(tmp_path / "nope.funscript") == []
    bad = tmp_path / "bad.funscript"
    bad.write_text("not json", encoding="utf-8")
    assert read_actions(bad) == []


def test_heatmap_colors_empty_without_actions_or_buckets_or_a_span():
    assert heatmap_colors([], 10) == []
    assert heatmap_colors([{"at": 0, "pos": 50}], 10) == []
    assert heatmap_colors(back_and_forth_actions(2.0, hz=1.0), 0) == []


def test_the_heatmap_has_one_color_for_every_bucket_it_draws():
    colors = heatmap_colors(back_and_forth_actions(2.0, hz=1.0), 8)
    assert len(colors) == 8
    for c in colors:
        assert len(c) == 3
        assert all(0 <= ch <= 255 for ch in c)


def test_the_heatmap_is_the_one_the_funestras_scrubber_paints():
    actions = [{"at": 0, "pos": 0}, {"at": 250, "pos": 90}, {"at": 1000, "pos": 10}]

    assert heatmap_colors(actions, 4) == build_heatmap(
        Funscript(actions=[(a["at"], a["pos"]) for a in actions]), 4, start_ms=0, end_ms=1000)


def test_heatmap_colors_run_hotter_with_travel_speed():
    fast = heatmap_colors([{"at": 0, "pos": 0}, {"at": 100, "pos": 100}], 1)[0]
    slow = heatmap_colors([{"at": 0, "pos": 0}, {"at": 1000, "pos": 100}], 1)[0]
    assert fast[0] > fast[2]
    assert slow[2] > slow[0]
