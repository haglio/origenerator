from __future__ import annotations

import json
import logging
from collections import namedtuple
from typing import NamedTuple, Protocol

from app_support.comfy_file_refs import frame_name
from shared_ui.message_shape import ERROR, INFO, WARNING

from origenerator import (
    alert,
    config,
    content,
    enhance_presets,
    fix_switches,
    fix_training,
    gallery,
    lora_training,
    starting_frames,
)
from origenerator.gallery.enhance import rows_an_enhance_run_targets
from origenerator.gallery.enhance_settings import IMAGE_MADE_BY, basic_enhance_settings
from origenerator.generation_config import randomize_seeds
from origenerator.generation_state import GenerationSource
from origenerator.gui.enhance_pane import EnhancePane
from origenerator.gui.enhancements import RunningEnhancement
from origenerator.gui.generation_job import display_status
from origenerator.gui.inflight import RunReading
from origenerator.gui.training_run import TrainingRun
from origenerator.library_views import KeptUntilTheLibraryChanges
from origenerator.media import MediaType
from origenerator.timing import typical_run_seconds
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.detail_parts import (
    detail_fixes_of,
    detector_folder,
    name_parts,
    part_named,
)
from origenerator.workflows.topaz_enhancement import TOPAZ_ENHANCEMENT

logger = logging.getLogger(__name__)

def settings_are_for_images() -> str:
    return (f"These settings are for images. A video or {content.genau_flick_word()} is enhanced "
            "the way Evolver enhanced it, with nothing to set")
NO_VIDEO_TO_ENHANCE = "Each one is enhanced already, or was made by no model"
ALREADY_AT_THESE_SETTINGS = (
    "Already enhanced at these settings — change one to make another"
)
_WHAT_AN_ENHANCE_DOES = "(upscale + light redraw)"


def _workflow_for(params: dict):
    return TOPAZ_ENHANCEMENT if "video_file" in params else WORKFLOW_REGISTRY[gallery.ENHANCE_WORKFLOW]


def _folder_of(workflow, params: dict, image_index: dict) -> str:
    return gallery.settings_folder_key(
        {"workflow_name": workflow.name, "workflow_version": workflow.version,
         "params_json": json.dumps(params)},
        image_index,
    )


def launch_enhancements(jobs, db, asks, image_index, *, source=GenerationSource.GENERATED,
                        seeds_as_asked: bool = False, even_if_made: bool = False,
                        ) -> list[tuple[dict, dict, str, str | None]]:
    by_folder: dict[str, tuple[object, list[tuple[dict, dict]]]] = {}
    made_by = starting_frames.workflows_that_made([row for row, _params in asks], db.get_generations)
    for (row, asked), workflow_name in zip(asks, made_by, strict=True):
        if _made_or_on_its_way(jobs, row, asked, even_if_made=even_if_made):
            logger.info("Not enhancing %s again: it has, or has on its way, an enhancement "
                        "at these settings", row.get("prompt_id"))
            continue
        workflow = _workflow_for(asked)
        params = asked if workflow is TOPAZ_ENHANCEMENT else {**asked, IMAGE_MADE_BY: workflow_name}
        by_folder.setdefault(_folder_of(workflow, params, image_index), (workflow, []))[1].append(
            (row, params))
    launched = []
    for key, (workflow, entries) in by_folder.items():
        batch = [params if seeds_as_asked else randomize_seeds(params, workflow.seed_keys())
                 for _row, params in entries]
        for (row, params), prompt_id in zip(entries, jobs.start_batch(key, workflow, batch,
                                                                      source=source), strict=True):
            if prompt_id:
                db.set_enhance_target(prompt_id, row.get("prompt_id"))
            launched.append((row, params, key, prompt_id))
    return launched


def _made_or_on_its_way(jobs, row: dict, params: dict, *, even_if_made: bool = False) -> bool:
    if not even_if_made and gallery.version_matching_params(row, params) is not None:
        return True
    if "video_file" in params:
        return any(job.params.get("video_file") == params["video_file"] for job in jobs.all_jobs)
    image = frame_name(params.get("input_image"))
    return any(job.workflow.name == gallery.ENHANCE_WORKFLOW
               and frame_name(job.params.get("input_image")) == image
               and gallery.same_enhancement(job.params, params)
               for job in jobs.all_jobs)


class Offer(NamedTuple):
    available: bool
    tip: str


NOTHING_LEFT_TO_ENHANCE = ("No items without this enhancement selected, and no remaining items "
                           "in this folder with no enhancement")


class EnhanceHost(Protocol):
    def current_group(self): ...

    def enhance_offer_changed(self) -> None: ...


EnhanceParts = namedtuple("EnhanceParts", "jobs gallery_pane slideshows info_tabs_of")


class EnhanceController:
    def __init__(self, host: EnhanceHost, parts: EnhanceParts, *, db, library):
        self._host = host
        self._db = db
        self._library = library
        self._enhance_runs = KeptUntilTheLibraryChanges(
            db, lambda: db.rows_made_by(*gallery.ENHANCING_WORKFLOWS))
        (self._jobs, self._gallery_pane, self._slideshows,
         self._generate_pane_of) = parts
        self._settings = gallery.EnhanceSettings()
        self._targets: dict[str, str | None] = {}
        self._by_prompt: dict[str, object] = {}
        self._signature: tuple = ()
        self._typical_seconds: dict[str, float | None] = {}
        self.pane = EnhancePane(self._on_settings_changed)
        self.pane.enhance_requested.connect(self.enhance_the_selection)
        self.pane.fix_training_requested.connect(self._train_fix)
        self.pane.show_settings(self._settings)
        self.pane.show_presets(enhance_presets.load(self._db.list_generations))
        self.pane.preset_saved.connect(lambda name: self.pane.show_presets(
            enhance_presets.save(name, self._settings.params)))
        self.pane.preset_renamed.connect(lambda index, name: self.pane.show_presets(
            enhance_presets.rename(index, name)))
        self._training: TrainingRun | None = None
        self._after_restoring: list = []

    def _train_fix(self, name: str) -> None:
        if self._training is not None:
            return
        part = part_named(name)
        refusal = lora_training.why_it_cannot_train(
            (config.LORA_TRAINING_PYTHON, config.LORA_TRAINING_SCRIPTS),
            ("lora_training_python", "lora_training_scripts"), name,
            fix_training.images_folder(part), bool(fix_training.training_images(part)))
        if refusal is not None:
            refusal.tell()
            return
        job = fix_training.training_job(part,
                                        fix_training.model_to_train_for(self._settings.params))
        self._watch(job).begin()

    def take_up_trainings(self) -> None:
        lora_training.take_up(fix_training, adopt=self._adopt, take=self._take)

    def _adopt(self, job: dict, trainer) -> None:
        if self._training is None:
            self._watch(job).adopt(trainer)

    def _watch(self, job: dict) -> TrainingRun:
        name = job["part"]
        self._training = TrainingRun(job, self._jobs, fix_training,
                                     reveal=lambda: self.pane.open_fix_prompts(name),
                                     parent=self.pane)
        self._training.progress.connect(lambda text: self.pane.show_fix_training(name, text))
        self._training.finished.connect(lambda lora: self._training_ended(job, lora))
        self._training.failed.connect(lambda why: self._training_ended(job, None, why))
        self._training.canceled.connect(lambda: self._training_ended(job, None))
        return self._training

    def _training_ended(self, job: dict, lora: str | None, why: str = "") -> None:
        self._training = None
        self.pane.show_fix_training(job["part"], None)
        if lora:
            self._take(job, lora)
        elif why:
            alert.error("Train", why, a_session_can_work_on=True)

    def _take(self, job: dict, lora: str) -> None:
        self.pane.use_fix_lora(job["part"], lora)
        trainer = lora_training.trainer_of(job)
        if trainer is not None:
            fix_training.note_duration(lora_training.time_taken(job, trainer))
        lora_training.mark_taken(job)

    @property
    def settings(self):
        return self._settings

    def settings_json(self) -> str:
        return self._settings.to_json()

    def restore_settings(self, raw: str | None) -> None:
        self._settings = gallery.EnhanceSettings.parse(raw)
        self.pane.show_settings(self._settings)
        self._push_settings()
        for restored in self._after_restoring:
            restored()

    def after_restoring(self, callback) -> None:
        self._after_restoring.append(callback)

    def _push_settings(self) -> None:
        for pane in self._generate_pane_of().generate_tabs():
            pane.set_enhance_settings(self._settings)

    def _on_settings_changed(self, settings) -> None:
        self._settings = settings
        self._push_settings()
        self._host.enhance_offer_changed()
        self._gallery_pane.refresh_corners()

    def sync_pane(self, offer: Offer) -> None:
        ids = self._gallery_pane.selected_prompt_ids()
        found = self._db.get_generations(ids)
        picked = [row for pid in ids
                  if (row := found.get(pid) or self._library.row_for(pid)) is not None]
        folder = None if picked or self._gallery_pane.selected_ids else self._host.current_group()
        in_front = picked or list(getattr(folder, "rows", []) or [])
        self.pane.set_applicable(not all_video(in_front), settings_are_for_images())
        self.pane.show_offer(offer.available, offer.tip)
        self.pane.show_images_in_front(picked, folder)

    def offer(self) -> Offer:
        if self._gallery_pane.selected_ids:
            picked = self._picked_rows()
            enhanceable = [row for row in picked if self.would_enhance(row)]
            if enhanceable:
                return Offer(True, _enhance_tip(gallery.counted(enhanceable), enhanceable))
            return Offer(False, NO_VIDEO_TO_ENHANCE if all_video(picked)
                         else ALREADY_AT_THESE_SETTINGS)
        group = self._host.current_group()
        awaiting = (
            self._awaiting(group.rows) if isinstance(group, gallery.SettingsGroup) else []
        )
        if not awaiting:
            return Offer(False, NOTHING_LEFT_TO_ENHANCE)
        return Offer(True, _enhance_tip(
            f"{gallery.counted(awaiting).replace(' ', ' not-yet-enhanced ', 1)} in this folder",
            awaiting))

    def _awaiting(self, rows) -> list[dict]:
        return gallery.rows_awaiting_enhancement(rows, self._enhance_runs())

    def _picked_rows(self) -> list[dict]:
        ids = self._gallery_pane.selected_prompt_ids()
        found = self._db.get_generations(ids)
        return [found[pid] for pid in ids if pid in found]

    def _enhanceable_among(self, rows) -> list[str]:
        return [row["prompt_id"] for row in rows if self.would_enhance(row)]

    def enhanceable_selection(self) -> list[str]:
        return self._enhanceable_among(self._picked_rows())

    def would_enhance(self, row: dict, settings: gallery.EnhanceSettings | None = None) -> bool:
        return (gallery.is_enhanceable_row(row)
                and gallery.version_matching_settings(row, settings or self._settings) is None)

    def enhance_the_selection(self) -> None:
        if self._gallery_pane.selected_ids:
            ids = self.enhanceable_selection()
            if ids:
                self.enhance_items(ids)
                self._host.enhance_offer_changed()
            return
        self._enhance_all()

    def _enhance_all(self) -> None:
        group = self._host.current_group()
        if isinstance(group, gallery.SettingsGroup):
            self.enhance_what_awaits(group.rows)

    def enhance_what_awaits(self, rows: list[dict],
                            settings: gallery.EnhanceSettings | None = None) -> None:
        self._enqueue(self._awaiting(rows), settings or self._settings)
        self._host.enhance_offer_changed()

    def enhance_items(self, prompt_ids: list[str]) -> None:
        found = self._db.get_generations(prompt_ids)
        self.enhance_rows([found[pid] for pid in prompt_ids if pid in found])

    def enhance_rows(self, rows: list[dict],
                     settings: gallery.EnhanceSettings | None = None) -> None:
        self._enqueue(rows, settings or self._settings)

    def enhance_again(self, prompt_id: str, filename: str) -> None:
        row = self._db.get_generation(prompt_id) or {}
        version = next((version for version in gallery.enhancement_versions(row)
                        if version.file.get("filename") == filename), None)
        if version is None:
            return
        settings = dict(version.params)
        left_out = fix_switches.left_out_of_a_re_enhance(version.file)
        settings["enhance_detail_fixes"] = {
            name: amount for name, amount in detail_fixes_of(settings).items()
            if name not in left_out}
        params = gallery.enhance_params_for(
            row, gallery.EnhanceSettings(params=gallery.full_settings(settings)))
        if params is None:
            return
        seed = version.seed if version.seed is not None else gallery.seed_written_in(
            gallery.output_file_path(version.file, config.OUTPUT_PLACES))
        if seed is not None:
            params["seed"] = seed
        for launched in launch_enhancements(
                self._jobs, self._db, [(row, params)], self._library.reading.image_index,
                seeds_as_asked=seed is not None, even_if_made=True):
            self._note_launch(*launched)

    def enhance_a_videos_start_image(self, row: dict) -> None:
        self._enqueue([row], basic_enhance_settings())

    def _enqueue(self, rows: list[dict], settings: gallery.EnhanceSettings) -> None:
        asks = []
        for row in rows:
            params = gallery.enhance_params_for(row, settings)
            if params is None:
                logger.warning("Enhance skipped for %s: no output file to enhance",
                               row.get("prompt_id"))
                continue
            asks.append((row, params))
        for launched in launch_enhancements(self._jobs, self._db, asks,
                                            self._library.reading.image_index):
            self._note_launch(*launched)

    def _launch(self, row: dict, params: dict) -> bool:
        launched = launch_enhancements(self._jobs, self._db, [(row, params)],
                                       self._library.reading.image_index)
        return bool(launched) and self._note_launch(*launched[0])

    def _note_launch(self, row: dict, params: dict, key: str, prompt_id: str | None) -> bool:
        if prompt_id:
            self._targets[prompt_id] = row.get("prompt_id")
            self.put_what_is_locked_first()
            self.reconcile()
            logger.info("Enhance launched for %s on %s at %s, under %s",
                        row.get("prompt_id"), params.get("input_image"),
                        gallery.describe_enhance_params(params), key)
            return True
        logger.warning("Enhance of %s dropped: could not launch under %s",
                       params.get("input_image"), key)
        return False

    def enhance_when_wanted(self, row: dict | None) -> None:
        if row is not None and self._settings.auto and not all_video([row]) \
                and self.would_enhance(row):
            self._enqueue([row], self._settings)

    def enhance_it(self, prompt_id: str | None) -> tuple[str | None, str, str]:
        return self._enhance_one(prompt_id, self._settings)

    def _enhance_one(self, prompt_id: str | None,
                     settings: gallery.EnhanceSettings) -> tuple[str | None, str, str]:
        row = self._db.get_generation(prompt_id) if prompt_id else None
        if row is not None and gallery.has_an_enhanced_copy(row):
            return None, "this one is enhanced already", WARNING
        if row is None or not gallery.is_enhanceable_row(row):
            return None, "only a finished item a model made can be enhanced", WARNING
        if gallery.is_enhanced_row(row):
            return None, "this one is enhanced already", WARNING
        params = gallery.enhance_params_for(row, settings)
        if params is None:
            return None, "this one has no file to enhance", WARNING
        return self._launch_spoken(row, params, "enhance", "enhancing…")

    def fix_parts(self, prompt_id: str | None, parts) -> tuple[str | None, str, str]:
        asked = name_parts(parts)
        row = self._db.get_generation(prompt_id) if prompt_id else None
        if row is None or all_video([row]) or not gallery.is_enhanceable_row(row):
            return None, f"only a finished image can get a {asked} fix", WARNING
        params = gallery.fix_params_for(row, parts, self._settings)
        if params is None:
            folders = " or ".join(sorted({detector_folder(part) for part in parts}))
            return None, f"no {asked} detector installed (ComfyUI {folders})", WARNING
        if gallery.version_matching_params(row, params) is not None:
            return None, f"{asked} already fixed as hard as a fix goes", WARNING
        fixing = name_parts(
            [part for part in parts if part.name in params["enhance_detail_fixes"]])
        return self._launch_spoken(row, params, f"{fixing} fix", f"fixing {fixing}…")

    def _launch_spoken(self, row: dict, params: dict, what: str,
                       doing: str) -> tuple[str | None, str, str]:
        if self.run_of(row) is not None:
            return None, "an enhance of this one is already running", WARNING
        logger.info("Voice %s on %s at %s", what, row.get("prompt_id"),
                    gallery.describe_enhance_params(params))
        if not self._launch(row, params):
            return None, f"couldn't launch the {what} — see the log", ERROR
        return row["prompt_id"], doing, INFO

    def enhance_from_slideshow(self, prompt_id: str) -> bool:
        row = self._db.get_generation(prompt_id)
        if (row is not None and not all_video([row])
                and self._enhance_one(prompt_id, basic_enhance_settings())[0] is not None):
            return True
        self.put_what_is_locked_first()
        self.reconcile()
        return False

    def put_what_is_locked_first(self) -> None:
        locked = [row for prompt_id in self._slideshows.locked_prompt_ids()
                  if (row := self._library.row_for(prompt_id)) is not None]
        self._jobs.put_first(job.prompt_id for job in self.jobs_targeting(locked))

    def _enhances_in_flight(self) -> list:
        return [job for job in self._jobs.all_jobs
                if job.workflow.name in gallery.ENHANCING_WORKFLOWS]

    def _target_of(self, job) -> str | None:
        if job.prompt_id not in self._targets:
            row = self._db.get_generation(job.prompt_id)
            self._targets[job.prompt_id] = (row or {}).get("enhance_of")
        return self._targets[job.prompt_id]

    def _of_row(self, job, row: dict) -> bool:
        return gallery.enhance_run_targets_row(
            self._target_of(job), job.params.get("input_image"), row)

    def _job_for(self, row: dict, running=None):
        for job in (self._enhances_in_flight() if running is None else running):
            if self._of_row(job, row):
                return job
        return None

    def run_of(self, row: dict) -> RunReading | None:
        job = self._job_for(row)
        return self._as_run(job) if job is not None else None

    def _as_run(self, job) -> RunReading:
        return RunReading(
            status=display_status(job.state),
            frame=job.last_preview,
            progress=job.last_progress,
            pass_progress=job.last_pass_progress,
            stage=job.last_stage,
            started_at=job.started_at,
            typical_seconds=self._typical_seconds_of(job),
        )

    def _typical_seconds_of(self, job) -> float | None:
        name = job.workflow.name
        if name not in self._typical_seconds:
            self._typical_seconds[name] = typical_run_seconds(self._library.reading.rows, job)
        return self._typical_seconds[name]

    def show_the_frame_of(self, prompt_id: str) -> None:
        enhanced = {target: job for target, job in self._by_prompt.items()
                    if job.prompt_id == prompt_id}
        if not enhanced:
            return
        self._gallery_pane.show_enhancing_of(
            {target: self._as_run(job) for target, job in enhanced.items()})
        for pane in self._generate_pane_of().generate_tabs():
            row = pane.displayed_row()
            if row is not None and row["prompt_id"] in enhanced:
                pane.set_pending_enhancement(self._pending_for(row, list(enhanced.values())))
        self.tell_the_slideshows()

    def reconcile(self) -> None:
        self._typical_seconds = {}
        running = self._enhances_in_flight()
        for pane in self._generate_pane_of().generate_tabs():
            row = pane.displayed_row()
            pane.set_pending_enhancement(
                self._pending_for(row, running) if row else None
            )
        self._reconcile_tiles(running)
        self.tell_the_slideshows()

    def tell_the_slideshows(self) -> None:
        self._slideshows.note_enhancing(
            {prompt_id: "running" if job.state == "running" else "queued"
             for prompt_id, job in self._by_prompt.items()},
            {prompt_id: job.last_preview for prompt_id, job in self._by_prompt.items()
             if job.state == "running" and job.last_preview})

    def _reconcile_tiles(self, running) -> None:
        live = {job.prompt_id for job in running}
        self._targets = {pid: target for pid, target in self._targets.items()
                         if pid in live}
        signature = tuple(sorted(
            (job.prompt_id, self._target_of(job) or job.params.get("input_image") or "")
            for job in running
        ))
        if signature != self._signature:
            self._signature = signature
            self._by_prompt = {
                row["prompt_id"]: job
                for job in running
                for row in rows_an_enhance_run_targets(
                    self._target_of(job), job.params.get("input_image"),
                    self._library.reading.rows)
            }
        self._show_the_runs_on_their_tiles()

    def show_where_each_run_is(self) -> None:
        self._show_the_runs_on_their_tiles()
        self.tell_the_slideshows()

    def _show_the_runs_on_their_tiles(self) -> None:
        self._gallery_pane.show_enhancing({
            prompt_id: self._as_run(job)
            for prompt_id, job in self._by_prompt.items()
        })

    def _pending_for(self, row: dict, running) -> RunningEnhancement | None:
        job = self._job_for(row, running)
        if job is None:
            return None
        run = self._as_run(job)
        return RunningEnhancement(run.status, run.frame, job.params)

    def jobs_targeting(self, rows) -> list:
        running = self._enhances_in_flight()
        return [job for job in running
                if any(self._job_for(row, [job]) is not None for row in rows if row)]

    def cancel_for_delete(self, rows) -> None:
        for job in self.jobs_targeting(rows):
            logger.info("Canceling the enhance of %s: its image is being deleted",
                        job.params.get("input_image"))
            self._jobs.cancel_job(job.prompt_id)

    def cancel_for(self, rows) -> None:
        jobs = self.jobs_targeting(rows)
        for job in jobs:
            logger.info("Canceling the enhance of %s: asked to, from its tile",
                        job.params.get("input_image"))
            self._jobs.cancel_job(job.prompt_id)
        if jobs:
            self.reconcile()


def _enhance_tip(what: str, rows) -> str:
    if all_video(rows):
        return f"Enhance {what}"
    return f"Enhance {what} {_WHAT_AN_ENHANCE_DOES}"


def all_video(rows) -> bool:
    rows = list(rows)
    return bool(rows) and all(gallery.media_type_of_row(row) == MediaType.VIDEO for row in rows)
