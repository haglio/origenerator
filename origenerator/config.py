from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from typing import Any

from app_support import flick_folder, haglio_settings, kino_folder, library_layout, siblings

from origenerator.branch_session import (
    THIS_CHECKOUT,
    is_branch_session,
    production_checkout,
    the_librarys_checkout,
)
from origenerator.content import load_content
from origenerator.output_places import OutputPlaces

PROJECT_DIR = THIS_CHECKOUT
_TOLD_WHERE_STATE_IS = os.environ.get("ORIGENERATOR_STATE_DIR")
STATE_DIR = Path(_TOLD_WHERE_STATE_IS or PROJECT_DIR / "state")
UI_STATE_PATH = STATE_DIR / "ui_state.json"
FRAMES_BEING_MADE_DIR = STATE_DIR / "frames_being_made"
_BRANCH_SESSION = is_branch_session()

_CONTENT = load_content()
LIBRARY_ROOT = Path(haglio_settings.value("library_root"))


PROJECT_ROOTS = haglio_settings.project_roots()


_RADIO_KEY = "ambient_audio_dir"


def _folder_the_settings_may_name(key: str, settings: dict[str, Any] | None = None) -> Path | None:
    settings = haglio_settings.load() if settings is None else settings
    raw = settings.get(key)
    if not raw:
        return None
    path = Path(raw)
    return path if path.is_absolute() else Path(settings["library_root"]) / path


def radio_dir(settings: dict[str, Any] | None = None) -> Path | None:
    return _folder_the_settings_may_name(_RADIO_KEY, settings)


RADIO_DIR = radio_dir()


# Qwen3-TTS pins a torch and a transformers that neither this app's environment nor ComfyUI's can take.
def speech_python(content: dict[str, Any] | None = None) -> Path | None:
    return _overlay_path("speech_python", content)


def _overlay_path(key: str, content: dict[str, Any] | None = None) -> Path | None:
    content = _CONTENT if content is None else content
    raw = content.get(key)
    return Path(raw) if raw else None


SPEECH_PYTHON = speech_python()
# kohya's sd-scripts pins libraries this app's environment cannot take.
LORA_TRAINING_PYTHON = _overlay_path("lora_training_python")
LORA_TRAINING_SCRIPTS = _overlay_path("lora_training_scripts")
KREA2_TRAINING_PYTHON = _overlay_path("krea2_training_python")
KREA2_TRAINING_SCRIPTS = _overlay_path("krea2_training_scripts")
RADIO_STATIONS = 3


def project_dir(name: str, roots: tuple[Path, ...] | None = None) -> Path:
    return siblings.project_dir(name, PROJECT_ROOTS if roots is None else roots)


RECORDS_DIR = LIBRARY_ROOT / "app_data" / "origenerator"
_THE_LIBRARYS_CHECKOUT = the_librarys_checkout(PROJECT_ROOTS)
PRODUCTION_CHECKOUT = production_checkout(roots=PROJECT_ROOTS)
LIBRARY_STATE_DIR = PRODUCTION_CHECKOUT / "state" if _BRANCH_SESSION else STATE_DIR
DB_PATH = LIBRARY_STATE_DIR / "origenerator.db"
OPENS_THE_LIBRARY = (not _TOLD_WHERE_STATE_IS and LIBRARY_STATE_DIR.resolve()
                     == (_THE_LIBRARYS_CHECKOUT / "state").resolve())
_LIBRARY_FILES_DIR = RECORDS_DIR if OPENS_THE_LIBRARY else STATE_DIR
STARTS_A_LIBRARY_OF_ITS_OWN = not (OPENS_THE_LIBRARY or _TOLD_WHERE_STATE_IS)
THUMB_DIR = _LIBRARY_FILES_DIR / "thumbnails"
STARTING_FRAMES_DIR = _LIBRARY_FILES_DIR / "starting frames"
TRASH_DIR = _LIBRARY_FILES_DIR / "trash"
FIX_IMAGES_DIR = _LIBRARY_FILES_DIR / "fixes"
FIX_TRAINING_DIR = LIBRARY_STATE_DIR / "fix training"
LOOK_TRAINING_DIR = LIBRARY_STATE_DIR / "lora training"
MODEL_TITLES_PATH = _LIBRARY_FILES_DIR / "model_titles.json"
TRIGGER_WORDS_PATH = _LIBRARY_FILES_DIR / "trigger_words.json"
BASE_MODELS_PATH = _LIBRARY_FILES_DIR / "base_models.json"
MODEL_DESCRIPTIONS_PATH = _LIBRARY_FILES_DIR / "model_descriptions.json"
LORA_RECOMMENDATIONS_PATH = _LIBRARY_FILES_DIR / "lora_recommendations.json"
COLLECTION_NOTES_PATH = _LIBRARY_FILES_DIR / "collection_notes.json"
LIBRARY_OVERLAY_PATH = LIBRARY_STATE_DIR.parent / "content.local.json"


COMFYUI_DIR = LIBRARY_ROOT / "projects" / "ComfyUIApp" / "ComfyUI"


LIBRARY_VIDEOS_DIR = LIBRARY_ROOT / "videos" / "videos"

EVOLVER_AI_DIR = LIBRARY_VIDEOS_DIR / "2D" / "AI"
NON_AI_DIR = LIBRARY_VIDEOS_DIR / "2D" / "non_AI"
VIDEO_RECORDS_DIR = library_layout.Filing(LIBRARY_ROOT, haglio_settings.library_is_reorganized()).records
EVOLVER_INBOX_DIR = EVOLVER_AI_DIR / "0_inbox"
EVOLVER_SOURCE = "origenerator"
KINO_DIR = kino_folder.kino_dir()
KINO_UPSCALES_DIR = kino_folder.upscales_in(KINO_DIR)
KINO_TRASH_DIR = kino_folder.trash_folder_in(KINO_DIR)
GENAU_SOURCE = haglio_settings.value("genau_source")
GENAU_DIR = Path(haglio_settings.value("genau_dir"))
_GENAU_FLICKS = flick_folder.flicks_folder_in(GENAU_DIR)
_GENAU_VR_FLICKS = None if _GENAU_FLICKS is None else flick_folder.vr_flicks_in(_GENAU_FLICKS)
GENAU_FLICKS_NO_MODEL_MADE = () if _GENAU_FLICKS is None else (
    flick_folder.non_ai_flicks_in(_GENAU_FLICKS), _GENAU_VR_FLICKS)
VR_DIR = _folder_the_settings_may_name("vr_videos_dir")
VR_FOLDERS = tuple(folder for folder in (VR_DIR, _GENAU_VR_FLICKS) if folder is not None)

OUTPUT_PLACES = replace(
    OutputPlaces.from_settings(haglio_settings.load(), comfyui_dir=COMFYUI_DIR, trash=TRASH_DIR,
                               down_the_lanes=(EVOLVER_AI_DIR, KINO_DIR, GENAU_DIR),
                               library=LIBRARY_VIDEOS_DIR,
                               reorganized_library=haglio_settings.the_library_if_reorganized()),
    numbers_given=LIBRARY_STATE_DIR / "numbers_given.json")
COMFYUI_INPUT_DIR = COMFYUI_DIR / "input"
COMFYUI_TEMP_DIR = COMFYUI_DIR / "temp"
# ComfyUI writes its console log here (rotated as comfyui.log, .prev.log, …);
# the "Prompt executed in N seconds" lines feed duration backfill.
COMFYUI_LOG_DIR = COMFYUI_DIR / "user"

COMFYUI_HOST = "127.0.0.1"
COMFYUI_PORT = 8188


CUSTOM_POSES_DIR = LIBRARY_ROOT / "images" / "custom_poses"

VOICE_MODEL_NAME = "vosk-model-en-us-0.22-lgraph"  # the vosk model Fun Time listens with; cached under ~/.cache/vosk
# Windows has made a dead headset microphone the default input before.
VOICE_DEVICE_NAME = "Brio"
LOCAL_LLM_BASE_URL = "http://localhost:11434"
# Censored models served through Ollama refuse explicit edits.
LOCAL_LLM_MODEL = "huihui_ai/qwen3.5-abliterated:9b"
REQUEST_LLM_MODEL = "huihui_ai/Qwen3.8-abliterated:27b-q3_K"
REQUEST_MODEL_STAYS_LOADED_S = 300
LOCAL_LLM_ANSWERS_WITHIN_S = 1800.0
REQUEST_ANSWERS_WITHIN_S = 10.0
