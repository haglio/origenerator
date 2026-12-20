from __future__ import annotations

from pathlib import Path

from app_support import testing

from origenerator.topaz_settings import settings_of, settings_rows


def test_the_sentence_evolver_writes_for_a_video_no_model_made_reads_as_labeled_rows():
    assert settings_rows(
        "Processed using apo-8 for 60 fps interpolation and iris-2 in auto mode "
        "with recover original detail at 100 for upscale toward 4K") == [
        ("Interpolation", "apo-8 to 60 fps"),
        ("Upscaler", "iris-2"),
        ("Mode", "auto"),
        ("Scale", "toward 4K"),
        ("Recover original detail", "100"),
    ]


def test_the_sentence_topaz_writes_from_its_own_window_reads_as_labeled_rows():
    assert settings_rows(
        "Framerate changed to 60 using apo-8 replacing duplicate frames. Enhanced using iris-2; "
        "mode: auto; revert compression at 0; focus fix Off; and recover original detail at 100. "
        "Changed resolution to 3840x2160") == [
        ("Interpolation", "apo-8 to 60 fps, replacing duplicate frames"),
        ("Upscaler", "iris-2"),
        ("Mode", "auto"),
        ("Scale", "3840x2160"),
        ("Revert compression", "0"),
        ("Focus fix", "Off"),
        ("Recover original detail", "100"),
    ]


def test_what_evolver_adds_after_the_settings_is_no_row():
    assert settings_rows(
        "Processed using apo-8 for 60 fps interpolation and gcg-5 for 4x upscale, "
        "keeping the sound") == [
        ("Interpolation", "apo-8 to 60 fps"),
        ("Upscaler", "gcg-5"),
        ("Scale", "4x"),
    ]


def test_upscaling_before_interpolating_reads_in_the_same_rows():
    assert settings_rows(
        "Processed using rxl-1 for 4x upscale of the generated frames and apo-8 "
        "for 60 fps interpolation, keeping the sound") == [
        ("Interpolation", "apo-8 to 60 fps"),
        ("Upscaler", "rxl-1"),
        ("Scale", "4x"),
    ]


def test_a_stroke_upscaled_without_interpolating_has_no_interpolation_row():
    assert settings_rows(
        "Processed using iris-2 in auto mode with recover original detail at 100 "
        "for upscale toward a 2560 long edge, keeping every frame") == [
        ("Upscaler", "iris-2"),
        ("Mode", "auto"),
        ("Scale", "toward a 2560 long edge"),
        ("Recover original detail", "100"),
    ]


def test_a_sentence_topaz_wrote_without_changing_the_frame_rate_has_no_interpolation_row():
    assert settings_rows(
        "Enhanced using iris-2; mode: auto; sharpen at 0; and focus fix Off. "
        "Changed resolution to 1920x1080") == [
        ("Upscaler", "iris-2"),
        ("Mode", "auto"),
        ("Scale", "1920x1080"),
        ("Sharpen", "0"),
        ("Focus fix", "Off"),
    ]


def test_topazs_shorter_sentence_reads_in_the_same_rows():
    assert settings_rows(
        "Processed using apo-8 replacing duplicate frames. Enhanced using gcg-5. 4x upscale") == [
        ("Interpolation", "apo-8, replacing duplicate frames"),
        ("Upscaler", "gcg-5"),
        ("Scale", "4x"),
    ]


def test_a_note_in_parentheses_is_left_out():
    assert settings_rows(
        'Processed using apo-8 for 60 fps interpolation and prob-4 for 4x upscale '
        '(t2v provider)') == [
        ("Interpolation", "apo-8 to 60 fps"),
        ("Upscaler", "prob-4"),
        ("Scale", "4x"),
    ]


def test_a_sentence_in_no_shape_it_knows_is_shown_whole():
    assert settings_rows("Something else entirely") == [("Topaz", "Something else entirely")]


def test_a_files_sentence_holding_a_comma_is_read_as_written():
    with testing.ffprobe_answering({"format_tags=videoai": "Processed using rxl-1 for 4x upscale, keeping the sound"}) as ffprobe:
        assert settings_of(Path("x.mp4")) == [("Upscaler", "rxl-1"), ("Scale", "4x")]
    command = ffprobe.call_args_list[0].args[0]
    assert command[command.index("-of") + 1] == "default=noprint_wrappers=1:nokey=1"


def test_a_file_with_no_sentence_shows_no_rows():
    assert settings_rows("") == []
