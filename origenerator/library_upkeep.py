from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from app_support import library_changes

from origenerator import (
    config,
    fixes_kept,
    former_actions,
    full_videos,
    gallery,
    importer,
    item_geometry,
    log_backfill,
    non_ai_videos,
    provenance,
    published_actions,
    records_copy,
    relocate,
    renamed_model_files,
    scene_versions,
    starting_frames,
    trash_collection,
    video_lengths,
)
from origenerator.base_render_fold import fold_completed_base_renders
from origenerator.deleter import Deleter
from origenerator.export_lane import EXPORT_LANES_BY_KEY
from origenerator.favorite_reconcile import reconcile_favorites
from origenerator.gallery_edits import GalleryEdits
from origenerator.hashed_videos import HashedVideos
from origenerator.output_places import OutputPlaces
from origenerator.trash import Trash, nothing_noted

logger = logging.getLogger(__name__)

LONG_ENOUGH_TO_HAVE_LANDED_S = 5 * 60


@dataclass(frozen=True)
class KeptLibrary:
    db: object
    places: OutputPlaces
    thumb_dir: Path
    log_dir: Path
    inbox: object
    root: Path
    videos: HashedVideos
    worked_on: Callable[..., None] = nothing_noted


@dataclass(frozen=True)
class UpkeepPass:
    run: Callable[[KeptLibrary], int]
    counted: str
    failure: str


def the_library_here(db, inbox, out_of_time: Callable[[], bool]) -> KeptLibrary:
    return KeptLibrary(db=db, places=config.OUTPUT_PLACES, thumb_dir=config.THUMB_DIR,
                       log_dir=config.COMFYUI_LOG_DIR, inbox=inbox, root=config.LIBRARY_ROOT,
                       videos=HashedVideos(config.LIBRARY_STATE_DIR / "frame hashes", out_of_time))


UPKEEP_JOB = "Origenerator's work on the library while closed"
def keep_up(library: KeptLibrary, *, app_open: Callable[[], bool], tell_of_changes: Callable[[str], None],
            passes=None) -> int:
    with library_changes.checked(UPKEEP_JOB, library=library.root, tell=tell_of_changes) as checking:
        return _every_pass(replace(library, worked_on=checking.worked_on), app_open,
                           UPKEEP if passes is None else passes)


def _every_pass(library: KeptLibrary, app_open: Callable[[], bool], passes) -> int:
    changed = 0
    for upkeep in passes:
        if app_open():
            logger.info("Origenerator was opened; the rest of the library's upkeep waits until it is closed")
            break
        try:
            count = upkeep.run(library)
        except Exception as e:
            logger.warning(upkeep.failure, e)
            continue
        if count:
            logger.info(upkeep.counted, count)
            changed += count
    return changed


def _scrap(library: KeptLibrary, rows: list[dict]) -> int:
    GalleryEdits(library.db, library.places, Trash.of(library.places),
                 deleter=Deleter.ORIGENERATOR).delete_rows(rows)
    return len(rows)


def _copy_the_records_for_backup(library: KeptLibrary) -> int:
    return len(records_copy.copy_the_records(
        library.db.path, config.LIBRARY_OVERLAY_PATH, config.RECORDS_DIR))


def _tend_the_trash(library: KeptLibrary) -> int:
    return trash_collection.tend_the_trash(library.db, library.places, worked_on=library.worked_on)


def _follow_moved_files(library: KeptLibrary) -> int:
    return relocate.relocate_moved_outputs(library.db, library.places)


def _import_new_files(library: KeptLibrary) -> int:
    return importer.import_comfyui_output(
        library.places, library.db, library.thumb_dir,
        saved_before=time.time() - LONG_ENOUGH_TO_HAVE_LANDED_S)


def _tidy_video_previews(library: KeptLibrary) -> int:
    merged = importer.merge_video_sidecar_rows(library.db)
    return merged + _scrap(library, importer.first_frames_filed_apart_from_their_videos(
        library.db.list_generations()))


def _merge_silent_copies(library: KeptLibrary) -> int:
    def send_down(video: dict, lane_key: str) -> None:
        EXPORT_LANES_BY_KEY[lane_key].send_video_of(
            video, db=library.db, inbox=library.inbox, places=library.places)

    return (importer.merge_silent_copy_rows(library.db, send_down=send_down)
            + importer.fold_audio_versions_into_their_videos(library.db))


def _backfill_workflow_labels(library: KeptLibrary) -> int:
    return (importer.backfill_import_workflows(library.db)
            + importer.refile_enhancements_another_workflow_made(library.db))


def _backfill_import_params(library: KeptLibrary) -> int:
    return importer.backfill_import_params(library.db, library.places)


def _say_geometry_in_every_import(library: KeptLibrary) -> int:
    return importer.say_geometry_in_every_import(library.db)


def _backfill_imported_video_seeds(library: KeptLibrary) -> int:
    return importer.backfill_imported_video_seeds(library.db)


def _fold_enhancements(library: KeptLibrary) -> int:
    gallery.fold_completed_enhancements(library.db)
    return _scrap(library, gallery.enhancements_of_images_gone(
        library.db.list_generations(), places=library.places, input_dir=config.COMFYUI_INPUT_DIR))


def _fold_base_renders(library: KeptLibrary) -> int:
    return fold_completed_base_renders(library.db)


def _disown_foreign_runs(library: KeptLibrary) -> int:
    return gallery.disown_foreign_runs(library.db)


def _forget_fixes_of_enhancements_gone(library: KeptLibrary) -> int:
    return gallery.forget_fixes_of_enhancements_gone(
        library.db, fixes_kept.folder_beside(library.thumb_dir), now=time.time())


def _finish_fix_switches_cut_short(library: KeptLibrary) -> int:
    return gallery.finish_fix_switches_cut_short(
        library.db, fixes_kept.folder_beside(library.thumb_dir), library.places)


def _repair_thumbnails(library: KeptLibrary) -> int:
    return importer.backfill_shared_thumbnails(library.db, library.places, library.thumb_dir)


def _recover_generation_times(library: KeptLibrary) -> int:
    return log_backfill.backfill_durations_from_logs(
        library.db, sorted(library.log_dir.glob("comfyui*.log")))


def _record_workflow_versions(library: KeptLibrary) -> int:
    return provenance.stamp_unstamped(library.db)


def _record_geometries(library: KeptLibrary) -> int:
    return item_geometry.record_geometries(library.db)


def _record_video_lengths(library: KeptLibrary) -> int:
    return video_lengths.record_video_lengths(library.db, library.places)


def _join_versions_by_footage(library: KeptLibrary) -> int:
    return scene_versions.join_versions_by_footage(library.db)


def _find_full_videos(library: KeptLibrary) -> int:
    return full_videos.find_full_videos(library.db, non_ai_videos.places_here(), library.videos)


def _give_starting_frames(library: KeptLibrary) -> int:
    return starting_frames.give_starting_frames(
        library.db, library.places,
        starting_frames.FrameFolders(config.STARTING_FRAMES_DIR, library.thumb_dir))


def _read_actions_off_earlier_answers(library: KeptLibrary) -> int:
    return former_actions.fill_in_actions(library.db)


def _publish_actions(library: KeptLibrary) -> int:
    return published_actions.publish(library.db)


def _follow_renamed_model_files(library: KeptLibrary) -> int:
    return renamed_model_files.follow(library.db)


def _reconcile_favorites(library: KeptLibrary) -> int:
    followed = reconcile_favorites(library.db)
    return followed["folder_meta"]["repointed"] + followed["custom_folders"]["repointed"]


UPKEEP = (
    UpkeepPass(_copy_the_records_for_backup, "Copied %d record file(s) for backup",
               failure="Copying the records for backup failed: %s"),
    UpkeepPass(_tend_the_trash, "Emptied %d item(s) that had been in the Trash for a day",
               failure="Tending the Trash failed: %s"),
    UpkeepPass(_follow_moved_files, "Followed %d output file(s) to where they moved",
               failure="Relocating moved output files failed: %s"),
    UpkeepPass(_import_new_files, "Imported %d existing files from ComfyUI output",
               failure="Import failed: %s"),
    UpkeepPass(_tidy_video_previews, "Consolidated %d video sidecar previews and first frames",
               failure="Sidecar consolidation failed: %s"),
    UpkeepPass(_merge_silent_copies, "Folded %d soundless copies into the videos they came from",
               failure="Folding soundless copies failed: %s"),
    UpkeepPass(_backfill_workflow_labels,
               "Refiled %d imports under the workflow that could have made them",
               failure="Workflow backfill failed: %s"),
    UpkeepPass(_say_geometry_in_every_import, "Renamed the recorded geometry of %d import(s)",
               failure="Renaming imports' recorded geometry failed: %s"),
    UpkeepPass(_backfill_import_params, "Read settings off the graph of %d imports",
               failure="Reading settings off imports failed: %s"),
    UpkeepPass(_backfill_imported_video_seeds, "Put back the seed of %d video imports",
               failure="Video-import seed repair failed: %s"),
    UpkeepPass(_fold_enhancements, "Moved %d enhancement(s) of deleted images to the Trash",
               failure="Enhancement fold failed: %s"),
    UpkeepPass(_fold_base_renders, "Put %d base render(s) on the image each was made again for",
               failure="Folding base renders failed: %s"),
    UpkeepPass(_disown_foreign_runs, "Disowned a preview's run id on %d enhanced image(s)",
               failure="Disowning foreign enhancement runs failed: %s"),
    UpkeepPass(_forget_fixes_of_enhancements_gone,
               "Forgot what the fixes of %d enhancement(s) no longer listed had kept",
               failure="Forgetting what gone enhancements' fixes kept failed: %s"),
    UpkeepPass(_finish_fix_switches_cut_short,
               "Finished %d fix switch(es) the last run was cut short in",
               failure="Finishing fix switches cut short failed: %s"),
    UpkeepPass(_repair_thumbnails, "Repaired %d colliding thumbnails",
               failure="Thumbnail repair failed: %s"),
    UpkeepPass(_recover_generation_times, "Backfilled generation time for %d imports from logs",
               failure="Duration backfill failed: %s"),
    UpkeepPass(_record_workflow_versions, "Recorded the workflow version of %d generation(s)",
               failure="Recording workflow versions failed: %s"),
    UpkeepPass(_record_geometries, "Recorded the geometry of %d item(s)",
               failure="Recording geometries failed: %s"),
    UpkeepPass(_record_video_lengths, "Recorded how long %d video(s) run",
               failure="Recording how long videos run failed: %s"),
    UpkeepPass(_join_versions_by_footage, "Found %d video(s) to be versions of another scene by their footage",
               failure="Comparing videos' footage failed: %s"),
    UpkeepPass(_find_full_videos, "Found the full video %d video(s) were cut from",
               failure="Looking for the full videos videos were cut from failed: %s"),
    UpkeepPass(_give_starting_frames,
               "Gave %d video(s) made from words alone their starting frame",
               failure="Giving videos their starting frames failed: %s"),
    UpkeepPass(_read_actions_off_earlier_answers,
               "Read the actions of %d item(s) off their earlier answers",
               failure="Reading actions off earlier answers failed: %s"),
    UpkeepPass(_publish_actions, "Published the actions of %d video(s)",
               failure="Publishing the actions of videos failed: %s"),
    UpkeepPass(_follow_renamed_model_files, "Named %d item(s)' renamed model files by their new names",
               failure="Naming renamed model files anew failed: %s"),
    UpkeepPass(_reconcile_favorites, "Moved %d favorite(s) to where their folders are now",
               failure="Moving favorites to where their folders are now failed: %s"),
)
