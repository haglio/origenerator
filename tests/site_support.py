from __future__ import annotations

import json

from app_support import haglio_settings

from origenerator import sites
from origenerator.media import MediaType

OPTIONS = {
    "models": {"Alpha": {"sizes": "new", "styles": "plain"},
               "Beta": {"sizes": "new"},
               "Gamma": {"sizes": "first", "styles": "aged"}},
    "quality": ["Low", "Top"],
    "creativity": ["Tight", "Loose"],
    "renamed_models": {"Alpha": "Gamma"},
    "sizes": {"new": {"Low": {"7:9": "70x90", "1:1": "80x80", "9:7": "90x70"},
                      "Top": {"7:9": "700x900", "1:1": "800x800", "9:7": "900x700"}},
              "first": {"Low": {"2:3": "20x30", "1:1": "25x25", "16:9": "48x27"},
                        "Top": {"2:3": "200x300", "1:1": "250x250", "16:9": "480x270"}}},
    "styles": {"plain": ["Default", "Neon"], "aged": ["Default", "Sepia"]},
}

VIDEO_PAGE = "https://example.com/video"
VIDEO_OPTIONS = {
    "models": {"Swift": {"sizes": "swift"}, "Grand": {"sizes": "grand"}},
    "quality": ["Small", "Mid", "Big"],
    "renamed_models": {"First Video": "Swift"},
    "sizes": {"swift": {"Small": {"9:16": "90x160", "16:9": "160x90"},
                        "Mid": {"9:16": "180x320", "16:9": "320x180"}},
              "grand": {"Mid": {"9:16": "180x320", "16:9": "320x180"},
                        "Big": {"9:16": "360x640", "16:9": "640x360"}}},
    "durations": {"Swift": ["5 seconds"], "Grand": ["5 seconds", "10 seconds"]},
    "actions": {"Swift": ["Jump", "Spin"], "Grand": ["Spin", "Bow"]},
    "renamed_actions": {"Leap": "Jump", "Plain": ""},
}

VIDEO_FROM_AN_IMAGE_PAGE = "https://example.com/video?from={image}"
VIDEO_FROM_AN_IMAGE_OPTIONS = {
    "models": {"Swift": {"sizes": "swift"}, "Grand": {"sizes": "grand"}},
    "quality": ["Rough", "Fine", "Mid", "Big"],
    "renamed_models": {"First Video": "Swift"},
    "sizes": {"swift": {"Rough": {}, "Fine": {}}, "grand": {"Mid": {}, "Big": {}}},
    "renamed_qualities": {"swift": {"Big": "Fine"}},
    "durations": {"Swift": ["5 seconds", "10 seconds"], "Grand": ["5 seconds", "10 seconds"]},
    "actions": {"Swift": ["Jump", "Spin"], "Grand": ["Spin", "Bow"]},
    "renamed_actions": {"Leap": "Jump", "Plain": ""},
}


def write_a_site_that_makes_videos_from_images(monkeypatch, tmp_path, site: str = "a-site") -> None:
    write_a_site(monkeypatch, tmp_path, site, video=VIDEO_PAGE, **{
        sites.options_setting(MediaType.VIDEO): VIDEO_OPTIONS,
        sites.VIDEO_FROM_AN_IMAGE: VIDEO_FROM_AN_IMAGE_PAGE,
        sites.options_setting(MediaType.VIDEO, from_an_image=True): VIDEO_FROM_AN_IMAGE_OPTIONS})


def write_a_site_that_makes_videos(monkeypatch, tmp_path, site: str = "a-site") -> None:
    write_a_site(monkeypatch, tmp_path, site, video=VIDEO_PAGE,
                 **{sites.options_setting(MediaType.VIDEO): VIDEO_OPTIONS})


def write_a_site(monkeypatch, tmp_path, site: str = "a-site", **pages) -> None:
    written = tmp_path / "haglio_settings.json"
    told = {"image": "https://example.com/create", sites.options_setting(MediaType.IMAGE): OPTIONS,
            **pages}
    written.write_text(json.dumps({**haglio_settings.example_inside(tmp_path),
                                   sites.SETTING: {site: told}}), encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(written))
