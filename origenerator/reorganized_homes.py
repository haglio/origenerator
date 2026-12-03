from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import astuple, dataclass
from pathlib import Path

from app_support import library_layout
from app_support.json_store import locked_update, read_json_or_empty
from PIL import Image
from shared_ui.orientation import orientation_of_size as shape_of_size

from origenerator.media import MediaType, media_type_from_filename, video_frame_size
from origenerator.output_places import IMAGES

VIDEOS_KIND = "video"
MADE_HERE = "origenerator"
_SHAPE_OF_WHAT_CANNOT_BE_MEASURED = "landscape"
_NOT_ALLOWED_IN_A_FOLDER_NAME = re.compile(r'[\s<>:"/\|?*]')


@dataclass(frozen=True)
class WorkflowFolders:
    kept_in: Path

    @classmethod
    def kept_beside(cls, thumb_dir: Path) -> WorkflowFolders:
        return cls(Path(thumb_dir).parent / "workflow_folders.json")

    def of(self, workflow_name: str, *, shown_as: str) -> str:
        known = read_json_or_empty(self.kept_in).get(workflow_name)
        if known:
            return known
        named = locked_update(self.kept_in, lambda folders: {
            workflow_name: _NOT_ALLOWED_IN_A_FOLDER_NAME.sub("_", shown_as), **folders})
        return named[workflow_name]


def shape_of_a_saved_file(saved: Path) -> str | None:
    size = video_frame_size(saved) if media_type_from_filename(saved.name) == MediaType.VIDEO else _image_size(saved)
    return None if size is None else shape_of_size(*size)


def _image_size(saved: Path) -> tuple[int, int] | None:
    try:
        with Image.open(saved) as image:
            return image.size
    except (OSError, ValueError):
        return None


def home_of_what_a_workflow_makes(*, workflow_name: str, shown_as: str, videos_are_kept_among: str,
                                  folders: WorkflowFolders,
                                  shape_of: Callable[[Path], str | None],
                                  stage: str = library_layout.ORIGINALS,
                                  enhanced_from: Path | None = None) -> Callable[[str, Path], str]:
    kept_among = {IMAGES: library_layout.IMAGES, VIDEOS_KIND: videos_are_kept_among}

    def home_of(kind: str, saved: Path) -> str:
        if kind not in kept_among:
            return kind
        filed = _enhanced_place_of(enhanced_from) or library_layout.Place(
            stage, kept_among[kind], library_layout.FLAT,
            shape_of(saved) or _SHAPE_OF_WHAT_CANNOT_BE_MEASURED, library_layout.AI, MADE_HERE,
            folders.of(workflow_name, shown_as=shown_as))
        return "/".join((library_layout.ITEMS, *astuple(filed)))
    return home_of


def _enhanced_place_of(enhanced_from: Path | None) -> library_layout.Place | None:
    filed = None if enhanced_from is None else library_layout.place_filed_at(enhanced_from)
    return None if filed is None else filed.enhanced()
