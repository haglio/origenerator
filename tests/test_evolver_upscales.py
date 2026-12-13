from __future__ import annotations

import os

from origenerator.evolver_upscales import EvolverUpscales, filed_at, original_stem
from tests.library_items import file_an_item

_LONG_AFTER = (4_000_000_000, 4_000_000_000)


def _video(library, name="clip_00001_.mp4", **where):
    return file_an_item(library, "originals", name, **where)


def _upscale(library, **where):
    return file_an_item(library, "enhanced", "clip_00001__topaz.mp4", **where)


def test_a_video_is_matched_to_the_upscale_evolver_filed_for_it(tmp_path):
    video = _video(tmp_path)
    upscale = _upscale(tmp_path)

    assert EvolverUpscales.scan(tmp_path).upscale_of(video) == upscale
    assert original_stem(upscale) == "clip_00001_"


def test_a_video_whose_file_was_rewritten_after_it_was_enhanced_keeps_its_enhanced_version(tmp_path):
    upscale = _upscale(tmp_path)
    video = _video(tmp_path)
    os.utime(video, _LONG_AFTER)

    assert EvolverUpscales.scan(tmp_path).upscale_of(video) == upscale


def test_an_upscale_left_with_a_1970_file_date_was_still_filed_when_it_was_made(tmp_path):
    upscale = _upscale(tmp_path)
    before = filed_at(upscale)

    os.utime(upscale, (2_000, 2_000))

    assert filed_at(upscale) == before


def test_only_a_video_has_an_upscale(tmp_path):
    still = _video(tmp_path, "clip_00001_.png", item_type="images")
    _upscale(tmp_path)

    assert EvolverUpscales.scan(tmp_path).upscale_of(still) is None


def test_an_upscale_moved_away_since_the_library_was_read_is_no_upscale(tmp_path):
    video = _video(tmp_path)
    upscale = _upscale(tmp_path)
    upscales = EvolverUpscales.scan(tmp_path)
    upscale.unlink()

    assert upscales.upscale_of(video) is None


def test_an_enhanced_version_of_what_another_made_is_no_version_of_origenerator_s_video(tmp_path):
    video = _video(tmp_path)
    _upscale(tmp_path, category="external_site")

    assert EvolverUpscales.scan(tmp_path).upscale_of(video) is None


def test_an_original_is_no_enhanced_version_whatever_its_name_ends_with(tmp_path):
    assert original_stem(_video(tmp_path, "clip_00001__topaz.mp4")) is None


def test_a_numbered_copy_never_answers_with_the_enhanced_version_of_the_video_it_copies(tmp_path):
    copy = _video(tmp_path, "clip_00001_ (2).mp4")
    _upscale(tmp_path)

    assert EvolverUpscales.scan(tmp_path).upscales_with_or_without_sound(copy) == []
