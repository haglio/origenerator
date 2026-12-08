from __future__ import annotations

import json
from functools import lru_cache
from types import MappingProxyType

from origenerator.workflows.derived_size import measure_derived_size
from origenerator.workflows.pose_transfer import POSE_TRANSFER, STRUCTURE_IMAGE

_POSE_TRANSFER_WORKFLOW = "sdxl_pose_transfer"
_POSE_TRANSFER_READS_AS = ("sdxl_t2i", "v004")
RETIRED_WORKFLOWS = MappingProxyType({_POSE_TRANSFER_WORKFLOW: _POSE_TRANSFER_READS_AS[0]})
_POSE_TRANSFER_MEGAPIXELS = 1.0
_MADE_BY = "made_by_retired_workflow"


@lru_cache(maxsize=256)
def _drawn_size(structure_image: str) -> tuple[int, int] | None:
    return measure_derived_size(structure_image, megapixels=_POSE_TRANSFER_MEGAPIXELS)


def _as_posed_t2i(params: dict) -> dict:
    current = {key: value for key, value in params.items() if key != "input_image"}
    structure = params.get("input_image") or ""
    current.update({POSE_TRANSFER: True, STRUCTURE_IMAGE: structure,
                    "filename_prefix": "image/sdxl_t2i"})
    if "width" not in params and (size := _drawn_size(structure)) is not None:
        current["width"], current["height"] = size
    return current


def as_current(row: dict) -> dict:
    if row.get("workflow_name") != _POSE_TRANSFER_WORKFLOW:
        return row
    try:
        params = json.loads(row.get("params_json") or "{}")
    except (TypeError, ValueError):
        params = {}
    name, version = _POSE_TRANSFER_READS_AS
    return {**row, "workflow_name": name, "workflow_version": version, _MADE_BY: _POSE_TRANSFER_WORKFLOW,
            "params_json": json.dumps(_as_posed_t2i(params if isinstance(params, dict) else {}))}


def made_by_a_retired_workflow(row: dict) -> bool:
    return _MADE_BY in row
