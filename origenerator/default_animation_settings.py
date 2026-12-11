# ruff: noqa: PLC0415 -- inside the functions, so naming this module costs nothing
from __future__ import annotations

import json


def _launcher(db, client):
    from origenerator import gallery
    from origenerator.gallery.enhance_settings import basic_enhance_settings
    from origenerator.generation_config import randomize_seeds
    from origenerator.gui.enhance_controller import launch_enhancements
    from origenerator.gui.job_queue import JobQueue
    from origenerator.media import MediaType
    from origenerator.workflows import WORKFLOW_REGISTRY

    jobs = JobQueue(db, client)

    def image_index():
        return gallery.build_image_config_index(
            [row for row in db.list_generations()
             if gallery.media_type_of_row(row) == MediaType.IMAGE])

    def enhance(image: dict) -> None:
        params = gallery.enhance_params_for(image, basic_enhance_settings())
        if params is not None:
            launch_enhancements(jobs, db, [(image, params)], image_index())

    def fold(_key: str, prompt_id: str, _origin: str) -> None:
        row = db.get_generation(prompt_id)
        if row is not None and row.get("workflow_name") == gallery.ENHANCE_WORKFLOW:
            gallery.fold_enhancement(db, row)

    jobs.enhance_images_with(enhance)
    jobs.finished.connect(fold)

    def submit(sample: dict, positive: str, negative: str) -> str:
        workflow = WORKFLOW_REGISTRY.get(sample.get("workflow_name") or "")
        if workflow is None:
            return "That video's workflow is not one this app still has."
        params = dict(gallery.parse_params(sample.get("params_json")))
        params.update(positive_prompt=positive, negative_prompt=negative)
        params = randomize_seeds(params, workflow.seed_keys())
        index = image_index()
        key = gallery.settings_folder_key(
            {"workflow_name": workflow.name, "params_json": json.dumps(params),
             "workflow_version": workflow.version}, index)
        started = jobs.start_prepared(key, workflow, params)
        if not started:
            return "ComfyUI would not take it — see the log."
        return "Queued. Come back to this one once it has finished."

    return submit


def the_default_animation_settings_window(*, pause_or_play=None):
    from origenerator import action_settings, animation_samples, gallery
    from origenerator.animation_settings import AcceptedSettings
    from origenerator.comfyui_client import ComfyUIClient
    from origenerator.comfyui_folders import COMFYUI_FOLDERS
    from origenerator.config import (
        COMFYUI_HOST,
        COMFYUI_PORT,
        DB_PATH,
        OUTPUT_PLACES,
        THUMB_DIR,
    )
    from origenerator.content import load_content
    from origenerator.db import Database
    from origenerator.default_animation_settings_session import DefaultAnimationSettingsSession
    from origenerator.gui import omnipause
    from origenerator.gui.default_animation_settings_window import DefaultAnimationSettingsWindow
    from origenerator.media import MediaType

    db = Database(DB_PATH)
    rows = db.list_generations()
    images = [row for row in rows
              if gallery.media_type_of_row(row) == MediaType.IMAGE]

    def look(sample: dict):
        source = gallery.find_source_image_id(sample, images)
        row = db.get_generation(source) if source else None
        still = gallery.resolve_preview(row, OUTPUT_PLACES) if row else None
        return (str(still[0]) if still and still[1] == MediaType.IMAGE else None,
                gallery.animated_preview_if_made(sample, OUTPUT_PLACES, THUMB_DIR))

    content = load_content()
    samples = animation_samples.samples_by_path(rows, content=content)
    return DefaultAnimationSettingsWindow(
        DefaultAnimationSettingsSession(
            list(animation_samples.paths_in_order(samples, content=content)),
            samples,
            AcceptedSettings(),
            pinned=action_settings.pinned_settings),
        look,
        _launcher(db, ComfyUIClient(host=COMFYUI_HOST, port=COMFYUI_PORT, folders=COMFYUI_FOLDERS,
                                    job_name="default animation settings samples")),
        make_loop=lambda sample: gallery.make_animated_preview(sample, OUTPUT_PLACES, THUMB_DIR),
        pause_or_play=pause_or_play or omnipause.pause_or_play,
    )


def main() -> int:
    from origenerator.own_window import open_on_its_own

    return open_on_its_own("Default animation settings", the_default_animation_settings_window,
                           launcher="default_animation_settings.vbs")


if __name__ == "__main__":
    raise SystemExit(main())
