from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app_support.comfy_file_refs import reference_basename, unannotated

from origenerator import gallery
from origenerator.file_refs import reference_path
from origenerator.gallery import frames_taken
from origenerator.gui import frame_picking
from origenerator.library_views import LibraryViews
from origenerator.media import ItemType, MediaType, media_type_from_filename, video_header
from origenerator.output_places import OutputPlaces
from origenerator.thumbnail import generate_thumbnail
from origenerator.video_lengths import length_said, length_said_of

logger = logging.getLogger(__name__)


class FilesOnly:
    def __init__(self, *, places: OutputPlaces, input_dir: Path):
        self._places = places
        self._input_dir = input_dir

    def lends(self, prompt_id: str, kind: MediaType) -> str | None:
        return None

    def item_of(self, held: str) -> str | None:
        return None

    def video_of(self, item: str) -> str | None:
        return None

    def pick_frame(self, video_id: str, held: str) -> str | None:
        return None

    def is_ai(self, held: str) -> bool:
        return False

    def named(self, name: str) -> str | None:
        return None

    def name_of(self, held: str) -> str:
        return reference_basename(unannotated(held))

    def preview(self, held: str) -> tuple[str | None, str | None]:
        path = self.path_of(held)
        if path is None or media_type_from_filename(path.name) != MediaType.IMAGE:
            return (None, None)
        return (str(path), None)

    def length_of(self, held: str) -> str:
        path = self.path_of(held)
        if path is None or media_type_from_filename(path.name) != MediaType.VIDEO:
            return ""
        header = video_header(path)
        return length_said(ItemType.VIDEO, header.seconds, None) if header is not None else ""

    def path_of(self, held: str) -> Path | None:
        return reference_path(held, places=self._places, input_dir=self._input_dir)


@dataclass(frozen=True)
class ZoneFolders:
    places: OutputPlaces
    input_dir: Path
    thumb_dir: Path


class ZoneItems(FilesOnly):
    def __init__(self, db, names, library: LibraryViews, folders: ZoneFolders, *,
                 moving_preview: Callable[[dict], str | None],
                 parent: Callable[[], object] = lambda: None):
        super().__init__(places=folders.places, input_dir=folders.input_dir)
        self._parent = parent
        self._db = db
        self._names = names
        self._library = library
        self._thumb_dir = folders.thumb_dir
        self._moving_preview = moving_preview

    def lends(self, prompt_id: str, kind: MediaType) -> str | None:
        if kind == MediaType.IMAGE:
            return gallery.input_image_reference(gallery.image_lent_by(
                prompt_id, self._db.get_generation, self._library.now().image_config_index))
        row = self._db.get_generation(prompt_id)
        if row is None or gallery.media_type_of_row(row) != kind:
            return None
        return next((str(gallery.output_file_path(file, self._places))
                     for file in gallery.row_output_files(row) if file.get("filename")), None)

    def item_of(self, held: str) -> str | None:
        row = self._row_of(held)
        return row["prompt_id"] if row is not None else None

    def is_ai(self, held: str) -> bool:
        return frames_taken.is_ai(self._row_of(held), self._db.get_generation)

    def named(self, name: str) -> str | None:
        return self._names.prompt_id_of(name)

    def name_of(self, held: str) -> str:
        row = self._row_of(held)
        return self._names.of(row["prompt_id"]) if row is not None else super().name_of(held)

    def preview(self, held: str) -> tuple[str | None, str | None]:
        row = self._row_of(held)
        if row is not None:
            return (row.get("thumbnail_path"), self._moving_preview(row))
        path = self.path_of(held)
        if path is not None and media_type_from_filename(path.name) == MediaType.VIDEO:
            return (self._still_of(path), None)
        return super().preview(held)

    def length_of(self, held: str) -> str:
        row = self._row_of(held)
        return length_said_of(row) if row is not None else super().length_of(held)

    def video_of(self, item: str) -> str | None:
        return frame_picking.video_behind(self._db.get_generation(item) or self._row_of(item),
                                          self._db.get_generation)

    def pick_frame(self, video_id: str, held: str) -> str | None:
        frame = frame_picking.pick_a_frame(
            self._parent(), self._db, video_id, self._names.of(video_id),
            at=frame_picking.frame_of(self._row_of(held), video_id), places=self._places)
        return gallery.input_image_reference(frame) if frame is not None else None

    def _row_of(self, held: str) -> dict | None:
        library = self._library.now()
        kind = media_type_from_filename(reference_basename(unannotated(held)))
        if kind == MediaType.IMAGE:
            prompt_id = gallery.source_image_id_of(held, library.image_config_index)
        else:
            path = self.path_of(held) if kind is not None else None
            prompt_id = library.videos_made.generation_of(path) if path else None
        return self._db.get_generation(prompt_id) if prompt_id else None

    def _still_of(self, path: Path) -> str | None:
        key = hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:16]
        try:
            return str(generate_thumbnail(path, MediaType.VIDEO, self._thumb_dir,
                                          name=f"file-{key}"))
        except Exception as error:
            logger.warning("No still for %s: %s", path, error)
            return None
