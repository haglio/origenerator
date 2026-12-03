from __future__ import annotations

import os
import time
from dataclasses import replace

from app_support import kino_folder

from origenerator.config import EVOLVER_SOURCE
from origenerator.evolver_upscales import EvolverUpscales, original_stem
from origenerator.output_places import OutputPlaces

_LONG_AGO = (1_000_000, 1_000_000)


def _file(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


def _video(tmp_path):
    return _file(tmp_path / "output" / "video" / "clip_00001_.mp4")


def _upscale(tmp_path, shape="landscape"):
    return _file(kino_folder.upscale_in(tmp_path / "kino", shape, EVOLVER_SOURCE, "clip_00001_"))


def _upscales(tmp_path):
    return EvolverUpscales.scan(kino_folder.upscales_in(tmp_path / "kino"), EVOLVER_SOURCE)


def test_a_video_is_matched_to_the_upscale_evolver_filed_for_it(tmp_path):
    video = _video(tmp_path)
    os.utime(video, _LONG_AGO)
    upscale = _upscale(tmp_path)

    assert _upscales(tmp_path).upscale_of(video) == upscale, (
        "an upscale is found where app_support's kino_folder.upscale_in files it, the path "
        "Evolver writes each Kino upscale to")


def test_a_portrait_video_is_found_under_its_own_shape(tmp_path):
    video = _video(tmp_path)
    os.utime(video, _LONG_AGO)
    upscale = _upscale(tmp_path, "portrait")

    assert _upscales(tmp_path).upscale_of(video) == upscale


def test_a_later_video_that_reuses_an_older_ones_name_is_not_given_its_upscale(tmp_path):
    _upscale(tmp_path)
    video = _video(tmp_path)
    an_hour_on = time.time() + 3600
    os.utime(video, (an_hour_on, an_hour_on))

    assert _upscales(tmp_path).upscale_of(video) is None


def test_an_upscale_left_with_a_1970_file_date_is_still_matched(tmp_path):
    video = _video(tmp_path)
    os.utime(video, _LONG_AGO)
    upscale = _upscale(tmp_path)
    os.utime(upscale, (2_000, 2_000))

    assert _upscales(tmp_path).upscale_of(video) == upscale


def test_only_a_video_has_an_upscale(tmp_path):
    still = _file(tmp_path / "output" / "image" / "clip_00001_.png")
    os.utime(still, _LONG_AGO)
    _upscale(tmp_path)

    assert _upscales(tmp_path).upscale_of(still) is None


def test_an_upscale_moved_away_since_the_library_was_read_is_no_upscale(tmp_path):
    video = _video(tmp_path)
    os.utime(video, _LONG_AGO)
    upscale = _upscale(tmp_path)
    upscales = _upscales(tmp_path)
    upscale.unlink()

    assert upscales.upscale_of(video) is None


FILED = "videos/2D/{}/AI/{}/example_workflow"


def _filed(library, stage, name, shape="portrait", made_by=EVOLVER_SOURCE):
    return _file(library / "items" / stage / FILED.format(shape, made_by) / name)


def test_in_a_reorganized_library_a_video_s_enhanced_version_is_the_one_filed_among_the_enhanced(tmp_path):
    video = _filed(tmp_path, "originals", "clip_00001_.mp4")
    os.utime(video, _LONG_AGO)
    enhanced = _filed(tmp_path, "enhanced", "clip_00001__topaz.mp4")

    upscales = EvolverUpscales.among_the_enhanced(tmp_path, EVOLVER_SOURCE)

    assert upscales.upscale_of(video) == enhanced
    assert original_stem(enhanced) == "clip_00001_"


def test_an_enhanced_version_of_what_another_made_is_no_version_of_origenerator_s_video(tmp_path):
    video = _filed(tmp_path, "originals", "clip_00001_.mp4")
    os.utime(video, _LONG_AGO)
    _filed(tmp_path, "enhanced", "clip_00001__topaz.mp4", made_by="external_site")

    assert EvolverUpscales.among_the_enhanced(tmp_path, EVOLVER_SOURCE).upscale_of(video) is None


def test_an_original_is_no_enhanced_version_whatever_its_name_ends_with(tmp_path):
    assert original_stem(_filed(tmp_path, "originals", "clip_00001__topaz.mp4")) is None


def test_the_library_s_enhanced_versions_are_read_from_whichever_layout_it_has(tmp_path):
    today = OutputPlaces.in_one_folder(tmp_path / "output")
    reorganized = replace(today, reorganized_library=tmp_path / "library")
    in_kino = _upscale(tmp_path)
    among_the_enhanced = _filed(tmp_path / "library", "enhanced", "clip_00002__topaz.mp4")
    kinos = kino_folder.upscales_in(tmp_path / "kino")

    assert EvolverUpscales.of_the_library(today, kinos, EVOLVER_SOURCE).by_stem == {"clip_00001_": in_kino}
    assert EvolverUpscales.of_the_library(reorganized, kinos, EVOLVER_SOURCE).by_stem == {
        "clip_00002_": among_the_enhanced}
