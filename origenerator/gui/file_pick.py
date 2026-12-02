from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QWidget

from origenerator.config import COMFYUI_INPUT_DIR
from origenerator.media import MediaType

FILE_FILTERS = {
    MediaType.IMAGE: "Images (*.png *.jpg *.jpeg *.webp);;All Files (*)",
    MediaType.VIDEO: "Videos (*.mp4 *.webm *.mkv *.mov);;All Files (*)",
}
AUDIO_FILE_FILTER = "Audio (*.wav *.mp3 *.flac *.m4a *.ogg);;All Files (*)"


def pick_a_file(parent: QWidget | None, what: str, file_filter: str,
                start: str = "") -> str | None:
    path, _ = QFileDialog.getOpenFileName(parent, f"Select {what}", start, file_filter)
    return path or None


def where_to_start(current: str, home: Path | None = None) -> str:
    if current:
        full = Path(current)
        if full.is_file():
            return str(full)
        in_input = COMFYUI_INPUT_DIR / current
        if in_input.is_file():
            return str(in_input)
    # Qt: a file dialog pointed at a path that is missing opens wherever it likes.
    if home is not None and home.is_dir():
        return str(home)
    return str(COMFYUI_INPUT_DIR)
