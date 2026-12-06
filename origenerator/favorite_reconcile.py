from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass
from functools import cached_property

from origenerator import gallery
from origenerator.folder_switch_fields import SWITCH_KEYS, switches_of
from origenerator.gallery.orientations import LANDSCAPE, PORTRAIT
from origenerator.item_orientation import row_orientation
from origenerator.media import MediaType

logger = logging.getLogger(__name__)

_NOTHING = {"refreshed": 0, "repointed": 0, "orphaned": 0}


@dataclass(frozen=True)
class Folders:
    current: dict
    rows_by_id: dict
    image_index: dict
    tree: list

    @cached_property
    def legacy_keys(self) -> dict:
        return _legacy_keys(self.tree, self.image_index)


def index_folders(db) -> Folders:
    rows_by_id = {r["prompt_id"]: r for r in db.list_generations()}
    image_index = gallery.build_image_config_index(
        [r for r in rows_by_id.values() if gallery.media_type_of_row(r) == MediaType.IMAGE]
    )
    tree = gallery.build_gallery_tree(list(rows_by_id.values()), {})
    current = {group.key: (gallery.group_level(group), folder_rows[0]["prompt_id"])
               for group, folder_rows in _folders_holding_rows(tree)}
    return Folders(current, rows_by_id, image_index, tree)


def reconcile_favorites(db) -> dict:
    if not db.folder_meta_full() and not db.folders_in_custom_collections():
        return {"folder_meta": dict(_NOTHING), "custom_folders": dict(_NOTHING),
                "custom_collection_orientations": 0}
    folders = index_folders(db)
    return {
        "folder_meta": reconcile_folder_meta(db, folders),
        "custom_folders": reconcile_custom_collections(db, folders),
        "custom_collection_orientations": stamp_custom_collection_orientations(db, folders),
    }


def reconcile_folder_meta(db, folders: Folders | None = None) -> dict:
    meta = db.folder_meta_full()
    if not meta:
        return dict(_NOTHING)
    folders = index_folders(db) if folders is None else folders
    meta_by_key = {m["folder_key"]: dict(m) for m in meta}

    def refresh(row, identity):
        level, ref = identity
        held = meta_by_key[row["folder_key"]]
        db.upsert_folder_meta(row["folder_key"], custom_name=held["custom_name"],
                              favorite=held["favorite"], level=level, ref_prompt_id=ref,
                              **switches_of(held))
        held["level"], held["ref_prompt_id"] = level, ref

    def repoint(row, target, identity):
        _move_favorite(db, row, target, identity, meta_by_key)

    summary = _reconcile_keys(meta, folders, refresh, repoint)
    logger.info("Reconciled folder favorites: %(refreshed)d refreshed, "
                "%(repointed)d re-pointed, %(orphaned)d orphaned", summary)
    return summary


def reconcile_custom_collections(db, folders: Folders | None = None) -> dict:
    gathered = [held for held in db.folders_in_custom_collections()
                if gallery.custom_folder_id(held["folder_key"]) is None]
    if not gathered:
        return dict(_NOTHING)
    folders = index_folders(db) if folders is None else folders

    def refresh(held, identity):
        level, ref = identity
        db.stamp_folder_in_custom_collection(held["folder_id"], held["folder_key"],
                                         level=level, ref_prompt_id=ref)

    def repoint(held, target, identity):
        level, ref = identity
        db.repoint_folder_in_custom_collection(held["folder_id"], held["folder_key"],
                                           target, level=level, ref_prompt_id=ref)

    summary = _reconcile_keys(gathered, folders, refresh, repoint)
    logger.info("Reconciled custom collections: %(refreshed)d refreshed, "
                "%(repointed)d re-pointed, %(orphaned)d orphaned", summary)
    return summary


def stamp_custom_collection_orientations(db, folders: Folders | None = None) -> int:
    without_an_orientation = [record for record in db.list_custom_collections() if record["side"] is None]
    if not without_an_orientation:
        return 0
    folders = index_folders(db) if folders is None else folders
    for folder in gallery.build_custom_collections(folders.tree, without_an_orientation):
        orientations = Counter(row_orientation(row) for row in gallery.rows_under(folder))
        db.set_custom_collection_orientation(
            folder.folder_id, PORTRAIT if orientations[PORTRAIT] > orientations[LANDSCAPE] else LANDSCAPE)
    logger.info("Put %d custom collection(s) on a side", len(without_an_orientation))
    return len(without_an_orientation)


def _reconcile_keys(rows, folders: Folders, refresh, repoint) -> dict:
    summary = dict(_NOTHING)
    for row in rows:
        key = row["folder_key"]
        if key in folders.current:
            identity = folders.current[key]
            if (row["level"], row["ref_prompt_id"]) != identity:
                refresh(row, identity)
                summary["refreshed"] += 1
            continue
        target = _repoint_target(row, folders)
        if target is None:
            summary["orphaned"] += 1
            continue
        repoint(row, target, folders.current[target])
        summary["repointed"] += 1
    return summary


def _folders_holding_rows(groups):
    for group in groups:
        folder_rows = gallery.rows_under(group)
        if folder_rows:
            yield group, folder_rows
        yield from _folders_holding_rows(gallery.child_groups(group))


def _legacy_keys(tree, image_index) -> dict:
    legacy_keys: dict = {}
    for group, folder_rows in _folders_holding_rows(tree):
        if isinstance(group, gallery.SettingsGroup):
            for legacy in (
                gallery.legacy_settings_folder_key(folder_rows[0]),
                gallery.legacy_preframe_settings_folder_key(folder_rows[0]),
                gallery.legacy_preversion_settings_folder_key(folder_rows[0], image_index),
                *gallery.legacy_preenhance_settings_folder_keys(folder_rows, image_index),
            ):
                if legacy != group.key:
                    legacy_keys.setdefault(legacy, group.key)
        if isinstance(group, (gallery.LoraGroup, gallery.SourceImageGroup)):
            legacy_keys.setdefault(gallery.legacy_parentless_folder_key(
                folder_rows[0], group.level, image_index), group.key)
    return legacy_keys


def _repoint_target(row, folders: Folders):
    ref, level = row["ref_prompt_id"], row["level"]
    if ref and level and ref in folders.rows_by_id:
        candidate = gallery.folder_key_at_level(
            folders.rows_by_id[ref], level, folders.image_index)
        if candidate in folders.current:
            return candidate
    return folders.legacy_keys.get(row["folder_key"])


def _move_favorite(db, row, target, identity, meta_by_key):
    level, ref = identity
    existing = meta_by_key.get(target)
    name = (existing["custom_name"] if existing else None) or row["custom_name"]
    favorite = bool((existing["favorite"] if existing else False) or row["favorite"])
    switches = {switch: (existing or {}).get(switch) or row.get(switch)
                for switch in SWITCH_KEYS}
    db.upsert_folder_meta(target, custom_name=name, favorite=favorite,
                          level=level, ref_prompt_id=ref, **switches)
    db.delete_folder_meta(row["folder_key"])
    meta_by_key[target] = {"folder_key": target, "custom_name": name, "favorite": favorite,
                           "level": level, "ref_prompt_id": ref, **switches}
    meta_by_key.pop(row["folder_key"], None)
