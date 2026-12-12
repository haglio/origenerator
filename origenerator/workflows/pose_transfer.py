from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from origenerator.comfy_graph import follow
from origenerator.config import CUSTOM_POSES_DIR
from origenerator.workflows.base import ParamDef, ParamType

POSE_TRANSFER = "pose_transfer"
STRUCTURE_IMAGE = "structure_image"
DEPTH, POSE = "depth", "pose"
STRUCTURE_MODEL_KEYS = ("controlnet", "pose_unet_high", "pose_unet_low")
STRUCTURE_ROWS = ("control_mode", *STRUCTURE_MODEL_KEYS, "controlnet_strength", "controlnet_end")
HIDDEN_KEYS = ("depth_model", "pose_bbox_detector", "pose_estimator")
SWITCHED_KEYS = (STRUCTURE_IMAGE, *STRUCTURE_ROWS, *HIDDEN_KEYS)
SWITCHED_ROWS = (STRUCTURE_IMAGE, *STRUCTURE_ROWS)
SECTION_KEYS = (POSE_TRANSFER, *SWITCHED_ROWS)
_READ_AT_MEGAPIXELS = 1.0


@dataclass(frozen=True)
class StructureModel:
    rows: tuple[ParamDef, ...]
    from_choices: tuple[str, ...] = (DEPTH, POSE)
    left_off: tuple[str, ...] = ()
    good_strength: tuple[float, float] = (0.5, 0.9)


def pose_transfer_defaults(structure_models: dict[str, str], *, control_mode: str = DEPTH,
                           strength: float = 0.8, hold: float = 1.0) -> dict:
    return {
        POSE_TRANSFER: False,
        STRUCTURE_IMAGE: "",
        "control_mode": control_mode,
        **structure_models,
        "controlnet_strength": strength,
        "controlnet_end": hold,
        "depth_model": "depth_anything_v2_vitl_fp32.safetensors",
        "pose_bbox_detector": "yolox_l.onnx",
        "pose_estimator": "dw-ll_ucoco_384_bs5.torchscript.pt",
    }


def pose_transfer_rows(defaults: dict, model: StructureModel) -> list[ParamDef]:
    rows = [
        ParamDef(POSE_TRANSFER, "Enable pose transfer", ParamType.BOOL, defaults[POSE_TRANSFER],
                 switch=True),
        ParamDef(STRUCTURE_IMAGE, "Structure image", ParamType.IMAGE, defaults[STRUCTURE_IMAGE],
                 browse_dir=CUSTOM_POSES_DIR),
        ParamDef("control_mode", "Structure from", ParamType.DROPDOWN, defaults["control_mode"],
                 options=list(model.from_choices)),
        *model.rows,
        ParamDef("controlnet_strength", "Structure strength", ParamType.FLOAT,
                 defaults["controlnet_strength"], min_val=0.0, max_val=2.0, step=0.05,
                 good=model.good_strength),
        ParamDef("controlnet_end", "Structure hold", ParamType.FLOAT, defaults["controlnet_end"],
                 min_val=0.0, max_val=1.0, step=0.05, good=(0.6, 1.0)),
    ]
    return [row for row in rows if row.key not in model.left_off]


def is_on(params: dict) -> bool:
    return bool(params.get(POSE_TRANSFER)) and bool(params.get(STRUCTURE_IMAGE))


def settings_the_graph_ran_with(graph: dict) -> dict:
    applied = next((node["inputs"] for node in graph.values()
                    if node.get("class_type") == "ControlNetApplyAdvanced"), None)
    if applied is None:
        return {}
    map_nodes = {node["class_type"]: node["inputs"] for node in _upstream(graph, applied["image"])}
    structure = map_nodes.get("LoadImage", {}).get("image")
    if structure is None:
        return {}
    model = next((node["inputs"]["control_net_name"] for node in _upstream(graph, applied["control_net"])
                  if node["class_type"] == "ControlNetLoader"), None)
    read = {
        "controlnet": model,
        "controlnet_strength": applied.get("strength"),
        "controlnet_end": applied.get("end_percent"),
        "depth_model": map_nodes.get("DownloadAndLoadDepthAnythingV2Model", {}).get("model"),
        "pose_bbox_detector": map_nodes.get("DWPreprocessor", {}).get("bbox_detector"),
        "pose_estimator": map_nodes.get("DWPreprocessor", {}).get("pose_estimator"),
    }
    return {
        POSE_TRANSFER: True,
        STRUCTURE_IMAGE: structure,
        "control_mode": POSE if "DWPreprocessor" in map_nodes else DEPTH,
        **{key: value for key, value in read.items() if value is not None},
    }


def _upstream(graph: dict, ref: list) -> Iterator[dict]:
    node = follow(graph, ref)
    if node is None:
        return
    yield node
    for value in node["inputs"].values():
        yield from _upstream(graph, value)


def _read_size_nodes(image_ref: list) -> tuple[dict, list]:
    return {
        "pose_read_size": {
            "class_type": "ImageScaleToTotalPixels",
            "inputs": {"image": image_ref, "upscale_method": "lanczos",
                       "megapixels": _READ_AT_MEGAPIXELS, "resolution_steps": 16},
        },
    }, ["pose_read_size", 0]


def _pose_nodes(params: dict, image_ref: list) -> tuple[dict, list]:
    return {
        "pose_skeleton": {
            "class_type": "DWPreprocessor",
            "inputs": {
                "image": image_ref,
                "detect_hand": "enable",
                "detect_body": "enable",
                "detect_face": "enable",
                "resolution": 1024,
                "bbox_detector": params["pose_bbox_detector"],
                "pose_estimator": params["pose_estimator"],
                # xinsir's SDXL ControlNets (ComfyUI loads them) are trained on thicker skeleton sticks.
                "scale_stick_for_xinsr_cn": (
                    "enable" if "xinsir" in params.get("controlnet", "").lower() else "disable"),
            },
        },
    }, ["pose_skeleton", 0]


def _depth_nodes(params: dict, image_ref: list) -> tuple[dict, list]:
    return {
        "pose_depth_model": {
            "class_type": "DownloadAndLoadDepthAnythingV2Model",
            "inputs": {"model": params["depth_model"]},
        },
        "pose_depth": {
            "class_type": "DepthAnything_V2",
            "inputs": {"da_model": ["pose_depth_model", 0], "images": image_ref},
        },
    }, ["pose_depth", 0]


def structure_map_nodes(params: dict, width, height) -> tuple[dict, list]:
    read, read_ref = _read_size_nodes(["pose_structure_image", 0])
    reader = _pose_nodes if params["control_mode"] == POSE else _depth_nodes
    mapped, map_ref = reader(params, read_ref)
    return {
        "pose_structure_image": {
            "class_type": "LoadImage",
            "inputs": {"image": params[STRUCTURE_IMAGE]},
        },
        **read,
        **mapped,
        "pose_fitted": {
            "class_type": "ResizeAndPadImage",
            "inputs": {"image": map_ref, "target_width": width, "target_height": height,
                       "padding_color": "black", "interpolation": "lanczos"},
        },
    }, ["pose_fitted", 0]
