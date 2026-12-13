from __future__ import annotations

import json
import logging

from origenerator import gallery
from origenerator.generation_state import GenerationSource, GenerationStatus

logger = logging.getLogger(__name__)

TARGET_KEY = "_base_render_of"


def attach_base(db, target_id: str, files: list[dict]) -> bool:
    target = db.get_generation(target_id) if target_id else None
    if not files or target is None or gallery.original_files_of(target):
        return False
    base = [dict(f, role="original") for f in files]
    db.update_generation(
        target_id,
        output_files=json.dumps(gallery.row_output_files(target) + base),
        original_files=json.dumps(base),
    )
    logger.info("Folded a re-derived base render into %s", target_id)
    return True


def fold_base_render(db, render_row: dict) -> str | None:
    target_id = gallery.parse_params(render_row.get("params_json")).get(TARGET_KEY)
    if not attach_base(db, target_id, gallery.row_output_files(render_row)):
        return None
    db.delete_generation(render_row["prompt_id"])
    return target_id


def fold_completed_base_renders(db) -> int:
    folded = 0
    for row in db.list_generations():
        if (row.get("source") != GenerationSource.BASE_RENDER
                or row.get("status") != GenerationStatus.COMPLETED):
            continue
        if fold_base_render(db, row) is not None:
            folded += 1
    return folded
