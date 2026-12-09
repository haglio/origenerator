from __future__ import annotations

from types import SimpleNamespace

from origenerator import gallery
from origenerator.gui.folder_switches import FolderSwitches
from tests.real_db import database_of


class _Screen:
    def __init__(self):
        self.favorite: list = []

    def open_leaf_folder(self):
        return None

    def set_items_favorite(self, prompt_ids, favorite):
        self.favorite.append((list(prompt_ids), favorite))


class _Library:
    def __init__(self):
        self.folder_meta: dict[str, dict] = {}
        self.reading = SimpleNamespace(highest_id=41)

    def leaf_folders(self, keys):
        held = {"leaf": [{"prompt_id": "a"}, {"prompt_id": "b", "favorite": 1}]}
        return {key: rows for key, rows in held.items() if key in keys}


_KEPT = gallery.EnhanceSettings(params={**gallery.EnhanceSettings().params,
                                          "enhance_steps": 11}).to_json()


class _Enhance:
    settings = gallery.EnhanceSettings.parse(_KEPT)

    def enhance_what_awaits(self, rows, settings):
        pass


def _switches():
    library, db = _Library(), database_of()
    return FolderSwitches(_Screen(), db, _Enhance(), library=library), library, db


def test_favoriting_a_folder_saves_it_and_writes_its_record_from_the_newest_item_on():
    switches, library, db = _switches()

    assert switches.set_favorite("leaf", True) is True

    assert db.folder_meta_map()["leaf"] == {"custom_name": None, "favorite": True,
                                            "favorite_after_id": 41, "enhance_after_id": None,
                                            "enhance_settings": None}
    assert library.folder_meta["leaf"] == {"custom_name": None, "favorite": True, "favorite_after_id": 41}


def test_a_folder_already_favorited_is_left_as_it_is():
    switches, _library, db = _switches()
    switches.set_favorite("leaf", True)
    version = db.library_version()

    assert switches.set_favorite("leaf", True) is False
    assert db.library_version() == version


def test_unfavoriting_keeps_the_rest_of_the_folders_record():
    switches, library, db = _switches()
    switches.set_enhancing("leaf", True)
    switches.set_favorite("leaf", True)

    switches.set_favorite("leaf", False)

    assert library.folder_meta["leaf"] == {"custom_name": None, "favorite": False,
                                 "enhance_after_id": 41, "enhance_settings": _KEPT,
                                 "favorite_after_id": None}
    assert db.folder_meta_map()["leaf"] == {"custom_name": None, "favorite": False,
                                            "favorite_after_id": None, "enhance_after_id": 41,
                                            "enhance_settings": _KEPT}
