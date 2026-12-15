from __future__ import annotations

from dataclasses import dataclass

from origenerator.sites import SITE_ACTIONS
from origenerator.workflows.lora_rows import LORA_KEYS, keys_with_strengths
from origenerator.workflows.pose_transfer import SECTION_KEYS
from origenerator.workflows.wan_experts import FIRST_PASS_LORA_KEYS, SECOND_PASS_LORA_KEYS


@dataclass(frozen=True)
class Section:
    title: str
    keys: tuple[str, ...]
    collapsed: bool


WORKFLOW_TITLE = "Workflow, models & LoRAs"
PROMPTS_TITLE = "Prompts & seed"
POSE_TRANSFER_TITLE = "Pose transfer"

SECTIONS: tuple[Section, ...] = (
    Section(PROMPTS_TITLE, ("positive_prompt", "scene_frames", "scene_lines",
                            "negative_prompt", "input_image", "video", "video_start",
                            "noise_seed", "seed"),
            collapsed=False),
    Section(WORKFLOW_TITLE, (
        "checkpoint", "unet", *keys_with_strengths(LORA_KEYS), "unet_high", "unet_low", "unet_s2v",
        *keys_with_strengths(FIRST_PASS_LORA_KEYS),
        *keys_with_strengths(SECOND_PASS_LORA_KEYS),
        "upscale_model", "model", "style", *SITE_ACTIONS,
    ), collapsed=False),
    Section(POSE_TRANSFER_TITLE, SECTION_KEYS, collapsed=True),
    Section("Calibration", (
        "steps", "split_step", "cfg", "cfg_high", "cfg_low",
        "guidance", "sampler_name", "scheduler",
        "shift", "shift_high", "creativity",
    ), collapsed=True),
    Section("Size", ("width", "height", "resolution", "aspect_ratio", "quality"),
            collapsed=True),
    Section("Video", ("frame_count", "frame_rate", "duration"), collapsed=True),
    Section("Audio", (
        "enable_audio", "audio_prompt", "audio_negative_prompt", "audio_seed",
        "voice", "voice_sample", "voice_sample_text",
    ), collapsed=True),
)

OTHER_TITLE = "Other"
OTHER_COLLAPSED = True

_SECTION_INDEX = {key: i for i, s in enumerate(SECTIONS) for key in s.keys}
_WITHIN_INDEX = {key: j for s in SECTIONS for j, key in enumerate(s.keys)}


def section_title(key: str) -> str:
    i = _SECTION_INDEX.get(key)
    return SECTIONS[i].title if i is not None else OTHER_TITLE


def key_rank(key: str) -> tuple[int, int]:
    if key in _SECTION_INDEX:
        return (_SECTION_INDEX[key], _WITHIN_INDEX[key])
    return (len(SECTIONS), 0)
