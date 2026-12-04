from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime

from PIL import Image

from origenerator import library_homes
from origenerator.completion import mark_generation_completed
from origenerator.gallery.output import output_file_path
from origenerator.gallery.signatures import parse_params
from origenerator.generation_state import GenerationSource, GenerationStatus
from origenerator.library_filing import file_into_library
from origenerator.media import MediaType
from origenerator.output_places import OutputFolders
from origenerator.outside_videos import Made as Recorded
from origenerator.outside_videos import made_at, recorded_fields
from origenerator.site_generation import Made
from origenerator.thumbnail import animate_if_video, generate_thumbnail
from origenerator.workflows.outside import outside_parts

KINDS = {"WEBP": ".webp", "PNG": ".png", "JPEG": ".jpg"}
KEPT_AMONG = {MediaType.IMAGE: library_homes.IMAGES_KIND, MediaType.VIDEO: library_homes.VIDEOS_KIND}
_MP4_SAYS_SO_AT = slice(4, 8)


def begin(db, workflow_name: str, params: dict, *, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    prompt_id = str(uuid.uuid4())
    recorded = recorded_fields(GenerationSource.OUTSIDE, workflow_name, params,
                               (made_at(Recorded(), now), now), action=None)
    db.insert_rows([{**recorded, "completed_at": None, "prompt_id": prompt_id,
                     "workflow_version": "outside", "workflow_json": "{}",
                     "status": GenerationStatus.RUNNING}])
    return prompt_id


def take_in(db, prompt_id: str, made: Made, sent: bytes, folders: OutputFolders, *,
            now: datetime | None = None) -> bool:
    row = db.get_generation(prompt_id)
    if row is None:
        return False
    now = now or datetime.now(UTC)
    places, thumb_dir = folders
    site, made_type, _kind = outside_parts(row["workflow_name"])
    waiting = places.run(prompt_id) / KEPT_AMONG[made_type]
    waiting.mkdir(parents=True, exist_ok=True)
    name = f"{site}_{made_type}_00001_{kind_of(sent)}"
    (waiting / name).write_bytes(sent)
    files = file_into_library(
        [{"filename": name, "subfolder": waiting.relative_to(places.comfyui).as_posix(),
          "type": "output"}], places, prompt_id,
        home_of=library_homes.home_of_a_sites_items(
            site, geometry_of=library_homes.geometry_of_a_saved_file))
    thumb_dir.mkdir(parents=True, exist_ok=True)
    filed = output_file_path(files[0], places)
    thumbnail = generate_thumbnail(filed, made_type, thumb_dir, name=prompt_id)
    animate_if_video(filed, thumb_dir, name=prompt_id)
    params = {**parse_params(row.get("params_json")), **({"seed": made.seed} if made.seed else {})}
    db.set_recorded_fields([{"prompt_id": prompt_id, **recorded_fields(
        GenerationSource.OUTSIDE, row["workflow_name"], params, (row["created_at"], now),
        action=row.get("action"))}])
    mark_generation_completed(db, prompt_id, files, str(thumbnail), None, places=places)
    return True


def give_up(db, prompt_id: str, why: str) -> None:
    if db.get_generation(prompt_id) is not None:
        db.update_generation(prompt_id, status=GenerationStatus.ERROR, error_message=why)


def kind_of(sent: bytes) -> str:
    if sent[_MP4_SAYS_SO_AT] == b"ftyp":
        return ".mp4"
    try:
        with Image.open(io.BytesIO(sent)) as read:
            kind = KINDS.get(read.format)
    except OSError as unread:
        raise OSError("a site sent a file that is no image or video kept here") from unread
    if kind is None:
        raise OSError(f"a site sent a {read.format} file, which is no kind of image kept here")
    return kind
