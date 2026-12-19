from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import astuple, dataclass
from pathlib import Path

from app_support import library_layout
from app_support.json_store import locked_update, read_json_or_empty
from app_support.video_names import UPSCALE_SUFFIX
from shared_ui.geometry import geometry_of_size

from origenerator.media import MediaType, image_size, media_type_from_filename, video_frame_size

IMAGES_KIND = "image"
VIDEOS_KIND = "video"
MADE_HERE = "origenerator"
_GEOMETRY_OF_WHAT_CANNOT_BE_MEASURED = "landscape"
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
        named = locked_update(self.kept_in, lambda folders: {workflow_name: _folder_named(shown_as), **folders})
        return named[workflow_name]


def _folder_named(shown_as: str) -> str:
    return _NOT_ALLOWED_IN_A_FOLDER_NAME.sub("_", shown_as)


def geometry_of_a_saved_file(saved: Path) -> str | None:
    size = video_frame_size(saved) if media_type_from_filename(saved.name) == MediaType.VIDEO else image_size(saved)
    return None if size is None else geometry_of_size(*size)


def home_of_what_a_workflow_makes(*, workflow_name: str, shown_as: str, videos_are_kept_among: str,
                                  folders: WorkflowFolders,
                                  geometry_of: Callable[[Path], str | None],
                                  stage: str = library_layout.ORIGINALS,
                                  enhanced_from: Path | None = None) -> Callable[[str, Path], str]:
    return _home_among({IMAGES_KIND: library_layout.IMAGES, VIDEOS_KIND: videos_are_kept_among},
                       MADE_HERE, lambda: folders.of(workflow_name, shown_as=shown_as),
                       geometry_of=geometry_of, stage=stage, enhanced_from=enhanced_from)


def home_of_a_sites_items(site: str, *, geometry_of: Callable[[Path], str | None],
                          stage: str = library_layout.ORIGINALS,
                          enhanced_from: Path | None = None) -> Callable[[str, Path], str]:
    return _home_among({IMAGES_KIND: library_layout.IMAGES, VIDEOS_KIND: library_layout.VIDEOS},
                       library_layout.EXTERNAL_SITE, lambda: site,
                       geometry_of=geometry_of, stage=stage, enhanced_from=enhanced_from)


def _home_among(kept_among: dict[str, str], category: str, subcategory: Callable[[], str], *,
                geometry_of: Callable[[Path], str | None], stage: str,
                enhanced_from: Path | None) -> Callable[[str, Path], str]:
    def home_of(kind: str, saved: Path) -> str:
        if kind not in kept_among:
            return kind
        return _as_a_subfolder(_enhanced_place_of(enhanced_from) or _made_by_a_model(
            stage, kept_among[kind], geometry_of(saved), category, subcategory()))
    return home_of


def _made_by_a_model(stage: str, kept_among: str, geometry: str | None, category: str,
                     subcategory: str) -> library_layout.Place:
    return library_layout.Place(stage, kept_among, library_layout.FLAT, geometry or _GEOMETRY_OF_WHAT_CANNOT_BE_MEASURED,
                                library_layout.AI, category, subcategory)


def _as_a_subfolder(filed: library_layout.Place) -> str:
    return "/".join((library_layout.ITEMS, *astuple(filed)))


def is_an_enhanced_version(video: Path) -> bool:
    filed = library_layout.place_filed_at(video)
    return filed is not None and filed.stage == library_layout.ENHANCED


def originals_made_by_a_model(library: Path, category: str) -> list[Path]:
    originals = Path(library, library_layout.ITEMS, library_layout.ORIGINALS)
    return sorted(originals.glob(f"*/{library_layout.FLAT}/*/{library_layout.AI}/{category}/*/*"))


def enhanced_copy_of(video: Path) -> Path | None:
    filed = library_layout.filed_again(video, stage=library_layout.ENHANCED)
    return None if filed is None else filed.with_name(f"{video.stem}{UPSCALE_SUFFIX}.mp4")


def _enhanced_place_of(enhanced_from: Path | None) -> library_layout.Place | None:
    filed = None if enhanced_from is None else library_layout.place_filed_at(enhanced_from)
    return None if filed is None else filed.enhanced()
