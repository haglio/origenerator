from __future__ import annotations

import json

from app_support import haglio_settings

from origenerator import sites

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


def write_a_site(monkeypatch, tmp_path, site: str = "a-site", **pages) -> None:
    written = tmp_path / "haglio_settings.json"
    told = {"image": "https://example.com/create", sites.IMAGE_OPTIONS: OPTIONS, **pages}
    written.write_text(json.dumps({**haglio_settings.example_inside(tmp_path),
                                   sites.SETTING: {site: told}}), encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(written))
