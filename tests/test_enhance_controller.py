from __future__ import annotations

import json
from itertools import cycle
from pathlib import Path
from types import SimpleNamespace

import pytest
from shared_ui.message_shape import ERROR, INFO, WARNING

from origenerator import config, gallery, starting_frames, timing
from origenerator.db import Database
from origenerator.enhance_presets import Preset
from origenerator.gallery import enhance as gallery_enhance
from origenerator.gallery import output as output_module
from origenerator.gallery.enhance_settings import IMAGE_MADE_BY
from origenerator.gui import enhance_controller as module
from origenerator.gui.enhance_controller import (
    ALREADY_AT_THESE_SETTINGS,
    NO_VIDEO_TO_ENHANCE,
    NOTHING_LEFT_TO_ENHANCE,
    EnhanceController,
    EnhanceParts,
    Offer,
    settings_are_for_images,
)
from origenerator.library_views import LibrarySnapshot
from origenerator.workflows import detail_parts
from origenerator.workflows.detail_parts import DetailPart
from tests.real_db import database_in, put_rows

ENHANCE = gallery.ENHANCE_WORKFLOW


class FakeSignal:
    def __init__(self):
        self._slots = []

    def connect(self, slot):
        self._slots.append(slot)

    def emit(self, *args):
        for slot in self._slots:
            slot(*args)


class FakePanel:
    def __init__(self, on_changed):
        self.on_changed = on_changed
        self.enhance_requested = FakeSignal()
        self.fix_training_requested = FakeSignal()
        self.preset_saved = FakeSignal()
        self.preset_renamed = FakeSignal()
        self.presets = None
        self.training: dict = {}
        self.used: list = []
        self.shown = None
        self.applicable = None
        self.offer = None
        self.images_in_front = None

    def show_settings(self, settings):
        self.shown = settings

    def show_presets(self, presets):
        self.presets = list(presets)

    def set_applicable(self, applicable, why):
        self.applicable = (applicable, why)

    def show_offer(self, available, tip):
        self.offer = (available, tip)

    def show_images_in_front(self, picked, folder=None):
        self.images_in_front = ([row["prompt_id"] for row in picked], folder)

    def show_fix_training(self, name, text):
        self.training[name] = text

    def use_fix_lora(self, name, lora):
        self.used.append((name, lora))

    def open_fix_prompts(self, name):
        self.opened = name


class FakeWorkflow:
    name = ENHANCE
    version = "2"

    def seed_keys(self):
        return ("seed",)

    def default_params(self):
        return {}

    def param_definitions(self):
        return []


class FakeJob:
    def __init__(self, prompt_id, *, input_image="one.png", state="running",
                 workflow=None, params=None):
        self.prompt_id = prompt_id
        self.params = params or {"input_image": input_image}
        self.workflow = workflow or FakeWorkflow()
        self.state = state
        self.last_preview = b"frame" if state == "running" else None
        self.last_progress = 0.5
        self.last_pass_progress = 0.5
        self.last_stage = "sampling"
        self.started_at = 1.0


class FakeReroll:
    def __init__(self, jobs=(), launches=("run-1",)):
        self.all_jobs = list(jobs)
        self.prepared = []
        self.asks = []
        self.cancelled = []
        self._launched_as = cycle(launches)
        self.first = set()
        self.put_first_asks = 0
        self.changed = FakeSignal()

    def put_first(self, prompt_ids):
        self.put_first_asks += 1
        self.first = set(prompt_ids)

    def start_prepared(self, key, workflow, params):
        (launched,) = self.start_batch(key, workflow, [params])
        return launched

    def start_batch(self, key, workflow, batch, *, source="generated"):
        self.asks.append((key, len(batch)))
        self.prepared.extend((key, dict(params)) for params in batch)
        launched = [next(self._launched_as) for _params in batch]
        self.all_jobs.extend(
            FakeJob(prompt_id, input_image=params.get("input_image"), state="queued", params=params)
            for prompt_id, params in zip(launched, batch, strict=True) if prompt_id)
        self.changed.emit()
        return launched

    def cancel_job(self, prompt_id):
        self.cancelled.append(prompt_id)


class SpiedDB(Database):
    def __init__(self, path):
        super().__init__(path)
        self.targets = []
        self.looked_up = []
        self.batches = []

    def get_generation(self, prompt_id):
        self.looked_up.append(prompt_id)
        return super().get_generation(prompt_id)

    def get_generations(self, prompt_ids):
        self.batches.append(list(prompt_ids))
        return super().get_generations(prompt_ids)

    def set_enhance_target(self, prompt_id, source_prompt_id):
        self.targets.append((prompt_id, source_prompt_id))
        super().set_enhance_target(prompt_id, source_prompt_id)


@pytest.fixture
def stored(tmp_path):
    def make(rows=(), kind=SpiedDB):
        return database_in(tmp_path, rows, kind=kind)
    return make


class FakeGalleryPane:
    def __init__(self, selected=()):
        self.selected_ids = set(selected)
        self._picked_in_shown_order = list(selected)
        self.enhancing = None
        self.corner_refreshes = 0

    def selected_prompt_ids(self):
        return self._picked_in_shown_order

    def show_enhancing(self, by_prompt):
        self.enhancing = dict(by_prompt)

    def show_enhancing_of(self, by_prompt):
        self.enhancing_of = dict(by_prompt)

    def refresh_corners(self):
        self.corner_refreshes += 1


class FakeSlideshows:
    def __init__(self, locked=()):
        self.times_told = 0
        self.told = None
        self.frames = None
        self.locked = set(locked)

    def locked_prompt_ids(self):
        return self.locked

    def note_enhancing(self, statuses, frames=None):
        self.times_told += 1
        self.told = dict(statuses)
        self.frames = dict(frames or {})


class FakeGenerateTab:
    def __init__(self, row=None):
        self.row = row
        self.pending = "unset"
        self.settings = None

    def displayed_row(self):
        return self.row

    def set_pending_enhancement(self, pending):
        self.pending = pending

    def set_enhance_settings(self, settings):
        self.settings = settings


class FakeTabs:
    def __init__(self, tabs=()):
        self.tabs = list(tabs)

    def generate_tabs(self):
        return self.tabs


class FakeGroup:
    def __init__(self, rows):
        self.rows = list(rows)


class FakeLibrary:
    def __init__(self, rows=()):
        self.reading = LibrarySnapshot(list(rows))
        self.row_for = self.reading.row_for


class FakeHost:
    def __init__(self, *, rows=(), group=None):
        self.library = FakeLibrary(rows)
        self.group = group
        self.offers = 0

    def current_group(self):
        return self.group

    def enhance_offer_changed(self):
        self.offers += 1


def _image(prompt_id="i1", *, files=("one.png",), enhance_of=None, params=None):
    return {
        "prompt_id": prompt_id,
        "workflow_name": "sdxl_t2i",
        "status": "completed",
        "output_files": json.dumps([{"filename": name} for name in files]),
        "params_json": json.dumps(params or {}),
        "enhance_of": enhance_of,
    }


def _stamped_run(db, run, image):
    put_rows(db, [{"prompt_id": run, "workflow_name": ENHANCE, "enhance_of": image}])


def _video(prompt_id="v1", **extra):
    return {
        "prompt_id": prompt_id,
        "workflow_name": "wan22_i2v",
        "status": "completed",
        "output_files": json.dumps([{"filename": f"{prompt_id}.mp4"}]),
        "params_json": "{}",
        **extra,
    }


@pytest.fixture
def enhance(monkeypatch, stored):
    monkeypatch.setattr(module, "EnhancePane", FakePanel)

    def build(host=None, *, db=None, jobs=None, gallery_pane=None, slideshows=None):
        parts = EnhanceParts(
            jobs=jobs or FakeReroll(), gallery_pane=gallery_pane or FakeGalleryPane(),
            slideshows=slideshows or FakeSlideshows(), info_tabs_of=FakeTabs)
        return _assembled(host, parts, db or stored())
    return build


def _assembled(host, parts, db):
    host = host or FakeHost()
    return EnhanceController(host, parts, db=db, library=host.library), host



def test_a_pick_of_many_items_reads_their_rows_in_one_query(enhance, stored):
    picked = [f"v{n}" for n in range(5)]
    db = stored([_video(pid) for pid in picked])
    controller, _host = enhance(FakeHost(), db=db,
                                gallery_pane=FakeGalleryPane(picked))

    assert controller.offer() == (True, "Enhance 5 videos")
    assert db.looked_up == []
    assert db.batches == [picked]


def test_a_pick_of_images_is_what_the_button_aims_at(enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "is_enhanceable_row", lambda row: True)
    monkeypatch.setattr(module.gallery, "version_matching_settings",
                        lambda row, settings: None)
    controller, _host = enhance(
        FakeHost(),
        db=stored([_image("i1"), _image("i2")]), gallery_pane=FakeGalleryPane(["i1", "i2"]))

    offer = controller.offer()

    assert offer.available is True, (
        "the Enhance button is aimed the way Delete is: at the picked thumbnails if any are "
        "picked, else at the folder")
    assert offer.tip == "Enhance 2 images (upscale + light redraw)"


def test_a_picked_video_already_enhanced_is_nothing_to_run(enhance, stored):
    controller, _host = enhance(
        FakeHost(), db=stored([_video("v1", evolver_upscale="v1_topaz.mp4")]),
        gallery_pane=FakeGalleryPane(["v1"]))

    assert controller.offer() == (False, NO_VIDEO_TO_ENHANCE)


def test_a_picked_video_is_enhanced_by_topaz_with_nothing_of_the_panels(enhance, stored):
    jobs = FakeReroll()
    controller, _host = enhance(FakeHost(), db=stored([_video("v1")]), jobs=jobs,
                                gallery_pane=FakeGalleryPane(["v1"]))

    controller.enhance_the_selection()

    ((_key, params),) = jobs.prepared
    assert (sorted(params), params["made_by_workflow"], params["flick"]) == (
        ["flick", "made_by_workflow", "video_file"], "wan22_i2v", False)


def test_a_video_is_not_enhanced_twice_while_its_first_enhancement_waits(enhance, stored):
    jobs = FakeReroll()
    controller, _host = enhance(FakeHost(), db=stored([_video("v1")]), jobs=jobs,
                                gallery_pane=FakeGalleryPane(["v1"]))

    controller.enhance_the_selection()
    controller.enhance_the_selection()

    assert len(jobs.prepared) == 1


def test_the_panels_switch_enhances_no_video_as_it_lands(enhance, stored):
    jobs = FakeReroll()
    controller, _host = enhance(FakeHost(), db=stored([_video("v1")]), jobs=jobs)
    controller._settings = module.gallery.EnhanceSettings(auto=True)

    controller.enhance_when_wanted(_video("v1"))

    assert jobs.prepared == []


def test_an_image_already_made_at_these_settings_says_so_rather_than_no(enhance,
                                                                        monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "is_enhanceable_row", lambda row: True)
    monkeypatch.setattr(module.gallery, "media_type_of_row", lambda row: "image")
    monkeypatch.setattr(module.gallery, "version_matching_settings",
                        lambda row, settings: {"file": "one-enhanced.png"})
    controller, _host = enhance(
        FakeHost(), db=stored([_image("i1")]), gallery_pane=FakeGalleryPane(["i1"]))

    assert controller.offer() == (False, ALREADY_AT_THESE_SETTINGS)


def test_a_folder_that_is_not_a_settings_folder_offers_nothing(enhance):
    controller, _host = enhance(FakeHost(group=FakeGroup([_image("i1")])))

    assert controller.offer() == (False, NOTHING_LEFT_TO_ENHANCE)


def test_a_collection_offers_nothing_to_enhance(enhance):
    controller, _host = enhance(FakeHost(group=None))

    assert controller.offer() == (False, NOTHING_LEFT_TO_ENHANCE)


def test_a_whole_folder_offer_says_what_the_enhance_does_in_plain_words(enhance,
                                                                       monkeypatch):
    monkeypatch.setattr(module.gallery, "rows_awaiting_enhancement",
                        lambda rows, everything: list(rows))
    folder = gallery.SettingsGroup("k", "S", [_image("i1"), _image("i2")])
    controller, _host = enhance(FakeHost(group=folder))

    assert controller.offer() == (
        True, "Enhance 2 not-yet-enhanced images in this folder (upscale + light redraw)")


def test_a_folders_offer_reads_what_the_enhance_runs_made_never_the_whole_library(enhance, stored):
    class CountsTheWholeLibrary(SpiedDB):
        reads = 0

        def list_generations(self):
            self.reads += 1
            return super().list_generations()

    in_flight = {**_image("e1"), "workflow_name": ENHANCE, "enhance_of": "i2"}
    folder = gallery.SettingsGroup("k", "S", [_image("i1"), _image("i2")])
    db = stored([_image("i1"), _image("i2"), in_flight], kind=CountsTheWholeLibrary)
    controller, _host = enhance(FakeHost(group=folder), db=db)
    read_while_building = db.reads

    offer = controller.offer()

    assert (offer, db.reads) == (
        (True, "Enhance 1 not-yet-enhanced image in this folder (upscale + light redraw)"),
        read_while_building)



class CountsTheEnhanceRuns(SpiedDB):
    reads = 0

    def rows_made_by(self, *workflow_names):
        self.reads += 1
        return super().rows_made_by(*workflow_names)


def test_a_folders_offer_asked_again_of_an_unchanged_library_reads_the_enhance_runs_once(
        enhance, stored):
    folder = gallery.SettingsGroup("k", "S", [_image("i1"), _image("i2")])
    db = stored([_image("i1"), _image("i2")], kind=CountsTheEnhanceRuns)
    controller, _host = enhance(FakeHost(group=folder), db=db)

    offers = [controller.offer() for _ in range(3)]

    assert (offers[-1], db.reads) == (
        (True, "Enhance 2 not-yet-enhanced images in this folder (upscale + light redraw)"), 1)


def test_a_folders_offer_counts_an_enhance_run_made_since_it_was_last_asked(enhance, stored):
    folder = gallery.SettingsGroup("k", "S", [_image("i1"), _image("i2")])
    db = stored([_image("i1"), _image("i2")])
    controller, _host = enhance(FakeHost(group=folder), db=db)
    controller.offer()

    put_rows(db, [{**_image("e1"), "workflow_name": ENHANCE, "enhance_of": "i2"}])

    assert controller.offer() == (
        True, "Enhance 1 not-yet-enhanced image in this folder (upscale + light redraw)")


def test_a_batch_lands_under_the_folder_its_settings_shape(enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "enhance_params_for",
                        lambda row, settings: {"input_image": "one.png", "seed": 1})
    monkeypatch.setattr(module.gallery, "settings_folder_key",
                        lambda row, index: "image/image_enhance/abc")
    monkeypatch.setitem(module.WORKFLOW_REGISTRY, ENHANCE, FakeWorkflow())
    monkeypatch.setattr(module, "randomize_seeds", lambda params, keys: params)
    db = stored([_image("i1"), _image("i2")])
    jobs = FakeReroll()
    controller, _host = enhance(db=db, jobs=jobs)

    controller.enhance_items(["i1", "i2"])

    assert [key for key, _params in jobs.prepared] == [
        "image/image_enhance/abc", "image/image_enhance/abc"]
    assert db.targets == [("run-1", "i1"), ("run-1", "i2")]


def test_each_enhance_launched_rolls_its_own_seed(enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "enhance_params_for",
                        lambda row, settings: {"input_image": f"{row['prompt_id']}.png",
                                               "seed": 1})
    monkeypatch.setattr(module.gallery, "settings_folder_key",
                        lambda row, index: "image/image_enhance/abc")
    monkeypatch.setitem(module.WORKFLOW_REGISTRY, ENHANCE, FakeWorkflow())
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_image("i1"), _image("i2")]), jobs=jobs)

    controller.enhance_items(["i1", "i2"])

    seeds = [params["seed"] for _key, params in jobs.prepared]
    assert (1 in seeds, len(set(seeds))) == (False, 2), (
        "the seed is neither the image's nor a folder setting: each launch rolls a fresh one, "
        "like any variation")


def test_a_batch_is_asked_for_once_per_folder_it_lands_in(enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "enhance_params_for",
                        lambda row, settings: {"input_image": f"{row['prompt_id']}.png"})
    monkeypatch.setattr(module.gallery, "settings_folder_key",
                        lambda row, index: "here" if "i3" not in row["params_json"] else "there")
    monkeypatch.setitem(module.WORKFLOW_REGISTRY, ENHANCE, FakeWorkflow())
    monkeypatch.setattr(module, "randomize_seeds", lambda params, keys: params)
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_image("i1"), _image("i2"), _image("i3")]),
                                jobs=jobs)

    controller.enhance_items(["i1", "i2", "i3"])

    assert jobs.asks == [("here", 2), ("there", 1)]


def test_an_image_with_no_file_to_enhance_is_skipped_not_launched(enhance,
                                                                  monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "enhance_params_for",
                        lambda row, settings: None)
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_image("i1")]), jobs=jobs)

    controller.enhance_items(["i1"])

    assert jobs.prepared == []


def test_a_launch_the_server_refused_is_logged_rather_than_dropped(enhance,
                                                                   monkeypatch,
                                                                   caplog, stored):
    monkeypatch.setattr(module.gallery, "enhance_params_for",
                        lambda row, settings: {"input_image": "one.png"})
    monkeypatch.setattr(module.gallery, "settings_folder_key", lambda row, index: "k")
    monkeypatch.setitem(module.WORKFLOW_REGISTRY, ENHANCE, FakeWorkflow())
    monkeypatch.setattr(module, "randomize_seeds", lambda params, keys: params)
    controller, _host = enhance(db=stored([_image("i1")]),
                                jobs=FakeReroll(launches=(None,)))

    with caplog.at_level("WARNING"):
        controller.enhance_items(["i1"])

    assert "could not launch" in caplog.text, (
        "a request the user made and never saw run is the one failure they cannot work out from the screen")


def test_an_image_already_holding_an_enhancement_at_these_settings_is_not_enhanced_again(
        enhance, monkeypatch, stored):
    params = {"input_image": "one.png"}
    monkeypatch.setattr(module.gallery, "enhance_params_for", lambda row, settings: params)
    asked = []
    monkeypatch.setattr(module.gallery, "version_matching_params",
                        lambda row, wanted: asked.append((row["prompt_id"], wanted)) or 0)
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_image("i1")]), jobs=jobs)

    controller.enhance_items(["i1"])

    assert jobs.prepared == []
    assert asked == [("i1", params)]


def test_an_image_with_an_enhancement_at_these_settings_on_its_way_is_not_enhanced_again(
        enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "enhance_params_for",
                        lambda row, settings: {"input_image": "one.png"})
    jobs = FakeReroll(jobs=[FakeJob("run-0", input_image="one.png", state="queued")])
    controller, _host = enhance(db=stored([_image("i1")]), jobs=jobs)

    controller.enhance_items(["i1"])

    assert jobs.prepared == []


def test_the_auto_tick_enhances_what_just_landed(enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "version_matching_settings", lambda row, settings: None)
    monkeypatch.setattr(module.gallery, "enhance_params_for",
                        lambda row, settings: {"input_image": "one.png"})
    monkeypatch.setattr(module.gallery, "settings_folder_key", lambda row, index: "k")
    monkeypatch.setitem(module.WORKFLOW_REGISTRY, ENHANCE, FakeWorkflow())
    monkeypatch.setattr(module, "randomize_seeds", lambda params, keys: params)
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_image("i1")]), jobs=jobs)
    controller.restore_settings(json.dumps({"auto": True}))

    controller.enhance_when_wanted(_image("i1"))

    assert len(jobs.prepared) == 1


def test_the_auto_tick_leaves_an_image_that_has_a_version_at_its_settings(
        enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "version_matching_settings", lambda row, settings: 0)
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_image("i1")]), jobs=jobs)
    controller.restore_settings(json.dumps({"auto": True}))

    controller.enhance_when_wanted(_image("i1"))

    assert jobs.prepared == []


def test_pressing_the_panels_enhance_enhances_what_the_bank_button_would(enhance,
                                                                         monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "is_enhanceable_row", lambda row: True)
    monkeypatch.setattr(module.gallery, "version_matching_settings",
                        lambda row, settings: None)
    monkeypatch.setattr(module.gallery, "enhance_params_for",
                        lambda row, settings: {"input_image": "one.png"})
    monkeypatch.setattr(module.gallery, "settings_folder_key", lambda row, index: "k")
    monkeypatch.setitem(module.WORKFLOW_REGISTRY, ENHANCE, FakeWorkflow())
    monkeypatch.setattr(module, "randomize_seeds", lambda params, keys: params)
    jobs = FakeReroll()
    controller, _host = enhance(FakeHost(), db=stored([_image("i1")]),
                                gallery_pane=FakeGalleryPane(["i1"]), jobs=jobs)

    controller.pane.enhance_requested.emit()

    assert [params["input_image"] for _key, params in jobs.prepared] == ["one.png"]


def test_with_the_auto_tick_off_a_landing_enhances_nothing(enhance):
    jobs = FakeReroll()
    controller, _host = enhance(jobs=jobs)

    controller.enhance_when_wanted(_image("i1"))

    assert jobs.prepared == []



def test_an_edit_reaches_every_tab_and_re_aims_the_button(enhance, stored):
    tab = FakeGenerateTab()
    gallery_pane = FakeGalleryPane()
    parts = EnhanceParts(jobs=FakeReroll(), gallery_pane=gallery_pane,
                         slideshows=FakeSlideshows(), info_tabs_of=lambda: FakeTabs([tab]))
    controller, host = _assembled(None, parts, stored())

    settings = gallery.EnhanceSettings()
    controller.pane.on_changed(settings)

    assert tab.settings is settings, (
        "the pane holds the settings and the tabs hold the images, so only once the two meet can a "
        "row know whether it would make a version it already has")
    assert host.offers == 1
    assert gallery_pane.corner_refreshes == 1


def test_the_settings_survive_a_restart(enhance):
    controller, _host = enhance()

    controller.restore_settings(json.dumps({"auto": True}))

    assert controller.settings.auto is True
    assert controller.settings_json() == controller.settings.to_json()


def test_the_panel_lists_the_presets_a_library_starts_with(enhance, stored):
    enhanced = dict(_image("i1"), params_json=json.dumps({"enhance": True, "enhance_steps": 30}))

    controller, _host = enhance(db=stored([enhanced]))

    assert [preset.name for preset in controller.pane.presets] == ["2x · 30 steps · 0.15 redraw"]


def _edited(enhance_steps):
    return gallery.EnhanceSettings(params={**gallery.default_enhance_params(),
                                           "enhance_steps": enhance_steps})


def test_a_preset_named_on_the_panel_holds_the_settings_on_it_and_is_listed_last(enhance):
    controller, _host = enhance()
    controller.pane.on_changed(_edited(44))

    controller.pane.preset_saved.emit("Crisp")

    assert controller.pane.presets == [Preset("Crisp", _edited(44).params)]


def test_a_preset_renamed_on_the_panel_keeps_its_settings_under_the_new_name(enhance):
    controller, _host = enhance()
    controller.pane.on_changed(_edited(44))
    controller.pane.preset_saved.emit("Crisp")

    controller.pane.preset_renamed.emit(0, "Bright")

    assert controller.pane.presets == [Preset("Bright", _edited(44).params)]


def test_the_panel_greys_out_where_nothing_it_says_could_run(enhance, monkeypatch):
    monkeypatch.setattr(module.gallery, "media_type_of_row", lambda row: "video")
    rows = [_video("v1")]
    controller, _host = enhance(FakeHost(rows=rows),
                                gallery_pane=FakeGalleryPane(["v1"]))

    controller.sync_pane(Offer(False, settings_are_for_images()))

    assert controller.pane.applicable == (False, settings_are_for_images())


def test_why_the_settings_are_out_names_a_flick_by_the_word_the_shared_settings_give_it(monkeypatch):
    monkeypatch.setattr(module.content, "genau_flick_words", lambda: ("made-up one", "made-up many"))

    assert settings_are_for_images() == ("These settings are for images. A video or made-up one is "
                                         "enhanced the way Evolver enhanced it, with nothing to set")


def test_a_mixed_folder_keeps_its_settings_live(enhance):
    rows = [_video("v1"), _image("i1")]
    controller, _host = enhance(FakeHost(rows=rows),
                                gallery_pane=FakeGalleryPane(["v1", "i1"]))

    controller.sync_pane(Offer(True, "Enhance 1 image"))

    assert controller.pane.applicable == (True, settings_are_for_images())


def test_the_panels_enhance_button_is_aimed_with_the_offer_the_bank_button_is(enhance):
    controller, _host = enhance()

    controller.sync_pane(Offer(False, NOTHING_LEFT_TO_ENHANCE))

    assert controller.pane.offer == (False, NOTHING_LEFT_TO_ENHANCE)


def test_the_panel_hears_which_picked_thumbnails_are_in_front(enhance):
    rows = [_image("i1"), _image("i2"), _video("v1")]
    controller, _host = enhance(FakeHost(rows=rows),
                                gallery_pane=FakeGalleryPane(["i1", "v1"]))

    controller.sync_pane(Offer(True, "Enhance 1 image"))

    assert controller.pane.images_in_front == (["i1", "v1"], None)


def test_with_nothing_picked_the_panel_hears_the_folder_on_screen_is_in_front(enhance):
    folder = gallery.SettingsGroup("k", "S", [_image("i1"), _image("i2")])
    controller, _host = enhance(FakeHost(group=folder))

    controller.sync_pane(Offer(True, "Enhance 2 not-yet-enhanced images in this folder"))

    assert controller.pane.images_in_front == ([], folder)



def test_every_live_job_is_searched_not_each_folders_leading_one(enhance,
                                                                 monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "enhance_run_targets_row",
                        lambda target, input_image, row: target == row["prompt_id"])
    jobs = [FakeJob("run-a"), FakeJob("run-b")]
    db = stored([_image("i1"), _image("i2")])
    _stamped_run(db, "run-a", "i1")
    _stamped_run(db, "run-b", "i2")
    controller, _host = enhance(db=db, jobs=FakeReroll(jobs))

    assert controller.run_of(_image("i2")) is not None


def test_a_queued_job_shows_as_queued_rather_than_borrowing_a_frame(enhance,
                                                                    monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "enhance_run_targets_row",
                        lambda target, image, row: True)
    an_earlier_run = {"prompt_id": "earlier", "workflow_name": ENHANCE, "status": "completed",
                      "duration_seconds": 42.0}
    controller, _host = enhance(FakeHost(rows=[an_earlier_run]), db=stored([an_earlier_run]),
                                jobs=FakeReroll([FakeJob("run-a", state="queued")]))

    run = controller.run_of(_image("i1"))

    assert run.status == "queued"
    assert run.frame is None
    assert run.typical_seconds == 42.0


def test_the_tile_the_version_list_and_the_slideshow_all_learn_of_a_run(enhance,
                                                                        monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "enhance_run_targets_row",
                        lambda target, image, row: True)
    row = _image("i1")
    tab = FakeGenerateTab(row)
    gallery_pane, slideshows = FakeGalleryPane(), FakeSlideshows()
    parts = EnhanceParts(jobs=FakeReroll([FakeJob("run-a")]), gallery_pane=gallery_pane,
                         slideshows=slideshows, info_tabs_of=lambda: FakeTabs([tab]))
    controller, _host = _assembled(FakeHost(rows=[row]), parts, stored())

    controller.reconcile()

    assert tab.pending == ("running", b"frame", {"input_image": "one.png"}), (
        "a tab holds none of the gallery's jobs, so the controller makes the match and tells "
        "the tab what is being made of its image")
    assert set(gallery_pane.enhancing) == {"i1"}
    assert slideshows.told == {"i1": "running"}
    assert slideshows.frames == {"i1": b"frame"}


def test_a_slideshow_hears_of_a_run_on_an_image_outside_the_open_folder(enhance):
    outside, inside = _image("i1", files=("one.png",)), _image("i2", files=("two.png",))
    slideshows = FakeSlideshows()
    controller, _host = enhance(FakeHost(rows=[outside, inside], group=FakeGroup([inside])),
                                jobs=FakeReroll([FakeJob("run-a", input_image="one.png")]),
                                slideshows=slideshows)

    controller.reconcile()

    assert slideshows.told == {"i1": "running"}, (
        "a slideshow of a collection plays items from anywhere, so the slideshows hear of runs "
        "on every image in the library, not only the open folder's")


def test_a_run_from_before_the_stamp_is_matched_by_the_file_it_reads(enhance, stored):
    read, other = _image("i1", files=("one.png",)), _image("i2", files=("two.png",))
    db = stored([read, other])
    controller, _host = enhance(db=db, jobs=FakeReroll([FakeJob("run-old", input_image="one.png")]))

    assert controller.run_of(read) is not None
    assert controller.run_of(other) is None


def test_finding_the_images_of_the_runs_again_reads_no_images_files_a_second_time(
        enhance, monkeypatch):
    images = [_image(f"i{n}", files=(f"made-up-{n}.png",)) for n in range(5)]
    jobs = FakeReroll([FakeJob("run-old", input_image="made-up-3.png")])
    gallery_pane = FakeGalleryPane()
    controller, _host = enhance(FakeHost(rows=images), jobs=jobs, gallery_pane=gallery_pane)
    controller.reconcile()
    read = []
    real = output_module.parse_file_list
    monkeypatch.setattr(output_module, "parse_file_list",
                        lambda raw: read.append(raw) or real(raw))

    jobs.all_jobs.append(FakeJob("run-new", input_image="made-up-1.png"))
    controller.reconcile()

    assert set(gallery_pane.enhancing) == {"i3", "i1"}
    assert read == [], "an image's files are read once, however often the runs change"


def test_a_run_over_is_nobody_s_enhance_any_more(enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "enhance_run_targets_row",
                        lambda target, image, row: True)
    db = stored([_image("i1")])
    _stamped_run(db, "run-a", "i1")
    jobs = FakeReroll([FakeJob("run-a")])
    controller, _host = enhance(db=db, jobs=jobs)
    controller.run_of(_image("i1"))
    assert "run-a" in controller._targets, "asking reads the stamp and keeps it, or nothing is here to let go"

    jobs.all_jobs.clear()
    controller.reconcile()

    assert "run-a" not in controller._targets


def test_a_runs_stamp_is_read_once_however_many_frames_stream_in(enhance, stored):
    db = stored([_image("i1")])
    _stamped_run(db, "run-a", "i1")
    controller, _host = enhance(FakeHost(rows=[_image("i1")]), db=db,
                                jobs=FakeReroll([FakeJob("run-a")]))

    for _frame in range(5):
        controller.reconcile()

    assert db.looked_up.count("run-a") == 1, (
        "frames stream in several times a second, so a run's stamp is read once and kept")


def test_which_item_a_run_is_of_is_worked_out_once_while_the_runs_stay_the_same(
        enhance, stored, monkeypatch):
    host = FakeHost(rows=[_image("i1"), _image("i2")])
    controller, _host = enhance(host, db=stored([_image("i1"), _image("i2")]),
                                jobs=FakeReroll([FakeJob("run-a")]))
    walks = []
    monkeypatch.setattr(module, "rows_an_enhance_run_targets",
                        lambda *asked: walks.append(asked) or [_image("i1")])

    for _frame in range(5):
        controller.reconcile()

    assert len(walks) == 1, (
        "the match walks every item and frames come several times a second, so it is "
        "worked out again only when the set of runs changes")


def test_an_enhancement_that_says_its_item_is_matched_to_it_without_walking_the_library(
        enhance, stored, monkeypatch):
    db = stored([_image("i1"), _image("i2")])
    _stamped_run(db, "run-a", "i2")
    gallery_pane = FakeGalleryPane()
    controller, _host = enhance(FakeHost(rows=[_image("i1"), _image("i2")]), db=db,
                                jobs=FakeReroll([FakeJob("run-a")]), gallery_pane=gallery_pane)
    monkeypatch.setattr(gallery_enhance, "holds_the_file",
                        lambda *_asked: pytest.fail("walked every item to find the one it names"))

    controller.reconcile()

    assert set(gallery_pane.enhancing) == {"i2"}


def _enhancing_one_of_two(enhance, stored, *, kind=SpiedDB):
    rows = [_image("i1", files=("one.png",)), _image("i2", files=("two.png",))]
    db = stored(rows, kind=kind)
    tab, gallery_pane, slideshows = FakeGenerateTab(rows[0]), FakeGalleryPane(), FakeSlideshows()
    parts = EnhanceParts(jobs=FakeReroll([FakeJob("run-a", input_image="one.png")]),
                         gallery_pane=gallery_pane, slideshows=slideshows,
                         info_tabs_of=lambda: FakeTabs([tab]))
    controller, _host = _assembled(FakeHost(rows=rows), parts, db)
    controller.reconcile()
    gallery_pane.enhancing = tab.pending = slideshows.told = "untouched"
    return controller, db, tab, gallery_pane, slideshows


def test_a_frame_of_a_job_that_enhances_nothing_touches_no_tile_tab_or_slideshow(
        enhance, stored):
    controller, _db, tab, gallery_pane, slideshows = _enhancing_one_of_two(enhance, stored)

    controller.show_the_frame_of("an-image-being-made")

    assert (gallery_pane.enhancing, tab.pending, slideshows.told) == ("untouched",) * 3
    assert not hasattr(gallery_pane, "enhancing_of")


def test_a_frame_of_an_enhancement_redraws_only_the_tile_and_tab_of_its_image(enhance, stored):
    controller, _db, tab, gallery_pane, slideshows = _enhancing_one_of_two(enhance, stored)

    controller.show_the_frame_of("run-a")

    assert set(gallery_pane.enhancing_of) == {"i1"}
    assert gallery_pane.enhancing == "untouched"
    assert tab.pending.frame == b"frame"
    assert slideshows.frames == {"i1": b"frame"}


def test_the_typical_seconds_of_an_enhancement_are_worked_out_once_for_each_reading_of_the_library(
        enhance, stored, monkeypatch):
    worked_out = []
    real = timing.recent_durations_among
    monkeypatch.setattr(timing, "recent_durations_among",
                        lambda rows, name, *more: worked_out.append(name) or real(rows, name, *more))
    controller, _db, _tab, _pane, _slideshows = _enhancing_one_of_two(enhance, stored)

    for _frame in range(5):
        controller.show_the_frame_of("run-a")
        controller.reconcile()

    assert worked_out == [ENHANCE], (
        "how long an enhancement takes changes only when one finishes, and working it out walks every "
        "item; frames come several times a second and a lock asks again at once")


def test_a_run_launched_again_on_the_same_image_is_read_afresh(enhance, stored):
    db = stored([_image("i1")])
    _stamped_run(db, "run-a", "i1")
    _stamped_run(db, "run-b", "i1")
    jobs, gallery_pane = FakeReroll([FakeJob("run-a")]), FakeGalleryPane()
    controller, _host = enhance(FakeHost(rows=[_image("i1")]), db=db, jobs=jobs,
                                gallery_pane=gallery_pane)
    controller.reconcile()

    jobs.all_jobs = [FakeJob("run-b", state="queued")]
    controller.reconcile()

    assert gallery_pane.enhancing["i1"].status == "queued", (
        "the set of runs is told by the runs themselves, so a run cancelled and launched "
        "again on the same image is read afresh rather than off the job that is gone")


class _StampingDB(SpiedDB):
    def set_enhance_target(self, prompt_id, source_prompt_id):
        super().set_enhance_target(prompt_id, source_prompt_id)
        _stamped_run(self, prompt_id, source_prompt_id)


def test_a_launch_records_its_image_though_the_line_was_read_before_the_stamp(enhance,
                                                                               monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "enhance_params_for",
                        lambda row, settings: {"input_image": "one.png", "seed": 1})
    monkeypatch.setattr(module.gallery, "settings_folder_key",
                        lambda row, index: "image/image_enhance/abc")
    monkeypatch.setitem(module.WORKFLOW_REGISTRY, ENHANCE, FakeWorkflow())
    monkeypatch.setattr(module, "randomize_seeds", lambda params, keys: params)
    first, second = _image("i1", files=("one.png",)), _image("i2", files=("one.png",))
    db, jobs, gallery_pane = stored([first, second], kind=_StampingDB), FakeReroll(), FakeGalleryPane()
    controller, _host = enhance(FakeHost(rows=[first, second]), db=db, jobs=jobs,
                                gallery_pane=gallery_pane)
    line_up = jobs.start_batch

    def lines_up_and_tells_the_queue(*args, **kwargs):
        launched = line_up(*args, **kwargs)
        controller.reconcile()
        return launched
    jobs.start_batch = lines_up_and_tells_the_queue

    controller.enhance_items(["i2"])

    assert set(gallery_pane.enhancing) == {"i2"}, (
        "the redraw the launch itself sets off reads the run's row before its stamp is "
        "written, so the launch records which image the run is of")


def test_a_delete_takes_the_runs_being_made_of_what_it_deletes(enhance,
                                                               monkeypatch):
    monkeypatch.setattr(module.gallery, "enhance_run_targets_row",
                        lambda target, image, row: row["prompt_id"] == "i1")
    jobs = FakeReroll()
    controller, _host = enhance(jobs=jobs)
    controller.reconcile()
    jobs.all_jobs.append(FakeJob("run-a"))

    controller.cancel_for_delete([_image("i1"), _image("i2")])

    assert jobs.cancelled == ["run-a"], (
        "a delete reads the jobs in flight afresh rather than a listing a redraw already holds, "
        "so it cancels a run no redraw has seen")


def test_cancelling_from_a_tile_leaves_the_image_exactly_as_it_was(enhance,
                                                                   monkeypatch):
    monkeypatch.setattr(module.gallery, "enhance_run_targets_row",
                        lambda target, image, row: True)
    gallery_pane = FakeGalleryPane()
    jobs = FakeReroll([FakeJob("run-a")])
    controller, _host = enhance(jobs=jobs, gallery_pane=gallery_pane)

    controller.cancel_for([_image("i1")])

    assert jobs.cancelled == ["run-a"]
    assert gallery_pane.enhancing == {}


def test_cancelling_with_nothing_in_flight_redraws_nothing(enhance):
    gallery_pane = FakeGalleryPane()
    controller, _host = enhance(gallery_pane=gallery_pane)

    controller.cancel_for([_image("i1")])

    assert gallery_pane.enhancing is None



def test_a_spoken_enhance_refuses_an_image_that_already_has_one(enhance,
                                                                monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "is_enhanceable_row", lambda row: True)
    monkeypatch.setattr(module.gallery, "is_enhanced_row", lambda row: True)
    controller, _host = enhance(db=stored([_image("i1")]))

    assert controller.enhance_it("i1") == (None, "this one is enhanced already", WARNING), (
        "spoken over a slideshow with no view of the Enhance pane, it must not make again, at "
        "whatever the settings say now, an enhancement someone chose")


def test_a_spoken_enhance_over_a_video_no_model_made_says_there_is_nothing_to_enhance(
        enhance, stored):
    controller, _host = enhance(db=stored([_video("v1", source="non_ai")]))

    assert controller.enhance_it("v1") == (
        None, "only a finished item a model made can be enhanced", WARNING)


def test_a_spoken_enhance_over_an_enhanced_video_says_it_is_enhanced_already(enhance, stored):
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_video("v1", evolver_upscale="v1_topaz.mp4")]),
                                jobs=jobs)

    assert controller.enhance_it("v1") == (None, "this one is enhanced already", WARNING)
    assert jobs.prepared == []


def test_a_spoken_enhance_over_a_video_a_model_made_starts_its_enhancement(enhance, stored):
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_video("v1")]), jobs=jobs)

    assert controller.enhance_it("v1") == ("v1", "enhancing…", INFO)
    ((_key, params),) = jobs.prepared
    assert "video_file" in params


def test_a_spoken_fix_names_the_parts_it_is_actually_redrawing(enhance,
                                                               monkeypatch, stored):
    class Part:
        def __init__(self, name):
            self.name = name

    hands, teeth = Part("hands"), Part("teeth")
    monkeypatch.setattr(module.gallery, "is_enhanceable_row", lambda row: True)
    monkeypatch.setattr(module.gallery, "fix_params_for",
                        lambda row, parts, settings: {
                            "input_image": "one.png",
                            "enhance_detail_fixes": {"hands": 1}})
    monkeypatch.setattr(module.gallery, "version_matching_params",
                        lambda row, params: None)
    monkeypatch.setattr(module.gallery, "settings_folder_key", lambda row, index: "k")
    monkeypatch.setattr(module.gallery, "describe_enhance_params", lambda p: "fix")
    monkeypatch.setattr(module.gallery, "enhance_run_targets_row",
                        lambda target, image, row: False)
    monkeypatch.setitem(module.WORKFLOW_REGISTRY, ENHANCE, FakeWorkflow())
    monkeypatch.setattr(module, "randomize_seeds", lambda params, keys: params)
    monkeypatch.setattr(module, "name_parts",
                        lambda parts: ", ".join(p.name for p in parts))
    controller, _host = enhance(db=stored([_image("i1")]))

    prompt_id, message, kind = controller.fix_parts("i1", [hands, teeth])

    assert prompt_id == "i1"
    assert message == "fixing hands…"
    assert kind == INFO


def test_a_fix_already_as_hard_as_it_goes_says_so(enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "is_enhanceable_row", lambda row: True)
    monkeypatch.setattr(module.gallery, "fix_params_for",
                        lambda row, parts, settings: {"enhance_detail_fixes": {"hands": 1.0}})
    monkeypatch.setattr(module.gallery, "version_matching_params", lambda row, params: 0)
    controller, _host = enhance(db=stored([_image("i1")]))

    assert controller.fix_parts("i1", [DetailPart("hands", ("hands",), ("hands",))]) == (
        None, "hands already fixed as hard as a fix goes", WARNING)


@pytest.mark.parametrize(("part", "folder"), [
    (DetailPart("teeth", ("teeth",), ("teeth",)), "bbox"),
    (DetailPart("skin", ("skin",), ("skin",), outline=True), "segm"),
])
def test_a_fix_with_no_detector_installed_says_which_one(enhance, monkeypatch, part, folder, stored):
    monkeypatch.setattr(module.gallery, "is_enhanceable_row", lambda row: True)
    monkeypatch.setattr(module.gallery, "fix_params_for",
                        lambda row, parts, settings: None)
    controller, _host = enhance(db=stored([_image("i1")]))

    _prompt_id, message, kind = controller.fix_parts("i1", [part])

    assert message == (f"no {part.name} detector installed "
                       f"(ComfyUI models/ultralytics/{folder})")
    assert kind == WARNING


def test_a_spoken_enhance_over_an_image_that_has_one_in_flight_is_refused(enhance,
                                                                        monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "is_enhanceable_row", lambda row: True)
    monkeypatch.setattr(module.gallery, "is_enhanced_row", lambda row: False)
    monkeypatch.setattr(module.gallery, "enhance_params_for",
                        lambda row, settings: {"input_image": "one.png"})
    monkeypatch.setattr(module.gallery, "enhance_run_targets_row",
                        lambda target, image, row: True)
    controller, _host = enhance(db=stored([_image("i1")]),
                                jobs=FakeReroll([FakeJob("run-a")]))

    assert controller.enhance_it("i1") == (
        None, "an enhance of this one is already running", WARNING)


def test_a_spoken_enhance_that_cannot_launch_says_so_as_an_error(enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "is_enhanceable_row", lambda row: True)
    monkeypatch.setattr(module.gallery, "is_enhanced_row", lambda row: False)
    monkeypatch.setattr(module.gallery, "enhance_params_for",
                        lambda row, settings: {"input_image": "one.png"})
    monkeypatch.setattr(module.gallery, "describe_enhance_params", lambda p: "enhance")
    controller, _host = enhance(db=stored([_image("i1")]), jobs=FakeReroll(launches=(None,)))

    assert controller.enhance_it("i1") == (
        None, "couldn't launch the enhance — see the log", ERROR)


def test_a_locked_slide_asking_for_one_gets_a_yes_or_no(enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "is_enhanceable_row", lambda row: False)
    controller, _host = enhance(db=stored([_image("i1")]))

    assert controller.enhance_from_slideshow("i1") is False, (
        "the decision is the gallery's rather than the slideshow's, because the gallery holds "
        "the versions, and a video has none to receive")


def test_a_lock_puts_the_enhancement_of_the_locked_image_first(enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "is_enhanceable_row", lambda row: True)
    monkeypatch.setattr(module.gallery, "is_enhanced_row", lambda row: False)
    monkeypatch.setattr(module.gallery, "enhance_params_for",
                        lambda row, settings: {"input_image": "one.png"})
    db = stored([_image("i1"), _image("i2")])
    _stamped_run(db, "run-a", "i1")
    _stamped_run(db, "run-b", "i2")
    jobs = FakeReroll([FakeJob("run-b", state="queued"), FakeJob("run-a", state="queued")])
    controller, _host = enhance(FakeHost(rows=[_image("i1"), _image("i2")]), db=db,
                                jobs=jobs, slideshows=FakeSlideshows(locked={"i1"}))

    assert controller.enhance_from_slideshow("i1") is False
    assert jobs.first == {"run-a"}


def test_an_enhancement_launched_for_what_a_slideshow_is_locked_on_is_put_first(enhance,
                                                                                monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "enhance_params_for",
                        lambda row, settings: {"input_image": "one.png"})
    monkeypatch.setattr(module.gallery, "settings_folder_key", lambda row, index: "k")
    monkeypatch.setitem(module.WORKFLOW_REGISTRY, ENHANCE, FakeWorkflow())
    monkeypatch.setattr(module, "randomize_seeds", lambda params, keys: params)
    jobs = FakeReroll()
    controller, _host = enhance(FakeHost(rows=[_image("i1")]), db=stored([_image("i1")]),
                                jobs=jobs, slideshows=FakeSlideshows(locked={"i1"}))

    controller.enhance_items(["i1"])

    assert jobs.first == {"run-1"}, (
        "it comes about two ways: the Auto switch enhancing an image a slideshow stayed locked "
        "on while it was made, or a batch that takes in the locked one")



_training_runs: list = []


class FakeTrainingRun:
    def __init__(self, job, queue, kind, *, reveal, parent=None):
        self.job, self.queue, self.kind, self.reveal = job, queue, kind, reveal
        self.progress, self.finished, self.failed = FakeSignal(), FakeSignal(), FakeSignal()
        self.canceled = FakeSignal()
        self.began = False
        self.adopted = None
        _training_runs.append(self)

    def begin(self):
        self.began = True

    def adopt(self, trainer):
        self.adopted = trainer


@pytest.fixture
def images(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "FIX_IMAGES_DIR", tmp_path)
    monkeypatch.setattr(config, "FIX_TRAINING_DIR", tmp_path / "fix training")
    monkeypatch.setattr(config, "LORA_TRAINING_PYTHON", tmp_path / "python.exe")
    monkeypatch.setattr(config, "LORA_TRAINING_SCRIPTS", tmp_path / "sd-scripts")
    monkeypatch.setattr(detail_parts, "list_detector_files", lambda: ["hand_yolov8s.pt"])
    monkeypatch.setattr(module, "TrainingRun", FakeTrainingRun)
    _training_runs.clear()
    return tmp_path


def test_train_with_no_images_makes_the_fixs_folder_and_says_to_put_them_there(
        enhance, images, alerts_answered_by):
    told = []
    alerts_answered_by(lambda title, text, **_how: told.append(text))
    controller, _host = enhance()

    controller.pane.fix_training_requested.emit("hands")

    assert (images / "hands").is_dir()
    assert str(images / "hands") in told[0]
    assert _training_runs == []


def test_train_with_no_training_program_says_so_first_as_a_generating_loras_train_does(
        enhance, images, monkeypatch, alerts_answered_by):
    monkeypatch.setattr(config, "LORA_TRAINING_PYTHON", None)
    told = []
    alerts_answered_by(lambda title, text, **_how: told.append(text))
    controller, _host = enhance()

    controller.pane.fix_training_requested.emit("hands")

    assert told == ["No training program is set up: content.local.json names no "
                    "lora_training_python and lora_training_scripts."]
    assert _training_runs == []


def test_train_with_images_in_the_shared_folder_alone_trains_that_fix(enhance, images):
    (images / "shared").mkdir()
    (images / "shared" / "everyone.jpg").write_bytes(b"")
    controller, _host = enhance()

    controller.pane.fix_training_requested.emit("hands")

    (run,) = _training_runs
    assert run.job["images"] == [str(images / "shared" / "everyone.jpg")]


def test_train_with_images_trains_that_fix_for_the_enhancements_model(enhance, images):
    (images / "hands").mkdir()
    (images / "hands" / "one.jpg").write_bytes(b"")
    controller, _host = enhance()
    controller.restore_settings(json.dumps({"params": {"checkpoint": "sample_xl.safetensors"}}))

    controller.pane.fix_training_requested.emit("hands")

    (run,) = _training_runs
    assert run.began
    assert run.job["part"] == "hands"
    assert run.job["base_model"].endswith("sample_xl.safetensors")


def test_a_finished_training_puts_its_lora_on_that_fix(enhance, images):
    (images / "hands").mkdir()
    (images / "hands" / "one.jpg").write_bytes(b"")
    controller, _host = enhance()
    controller.pane.fix_training_requested.emit("hands")
    (run,) = _training_runs

    run.progress.emit("Training 40%")
    assert controller.pane.training["hands"] == "Training 40%"
    Path(run.job["work"]).mkdir(parents=True)
    Path(run.job["status"]).write_text(json.dumps(
        {"state": "done", "lora": "fixes\\hands 2026-10-19 0130.safetensors"}), encoding="utf-8")
    run.finished.emit("fixes\\hands 2026-10-19 0130.safetensors")

    assert controller.pane.used == [("hands", "fixes\\hands 2026-10-19 0130.safetensors")]
    assert controller.pane.training["hands"] is None
    assert module.lora_training.untaken_lora(run.job) is None


def test_a_canceled_training_puts_train_back_says_nothing_and_lets_another_start(
        enhance, images, alerts_answered_by):
    told = []
    alerts_answered_by(lambda *args, **_how: told.append(args))
    (images / "hands").mkdir()
    (images / "hands" / "one.jpg").write_bytes(b"")
    controller, _host = enhance()
    controller.pane.fix_training_requested.emit("hands")
    (run,) = _training_runs

    run.canceled.emit()
    controller.pane.fix_training_requested.emit("hands")

    assert controller.pane.training["hands"] is None
    assert told == []
    assert len(_training_runs) == 2


def test_going_to_a_training_from_the_queue_opens_its_fixs_prompts(enhance, images):
    (images / "hands").mkdir()
    (images / "hands" / "one.jpg").write_bytes(b"")
    controller, _host = enhance()
    controller.pane.fix_training_requested.emit("hands")
    (run,) = _training_runs

    run.reveal()

    assert controller.pane.opened == "hands"


class _KeptTrainer:
    def __init__(self, alive):
        self.alive = alive
        self.began = 0.0

    def running(self):
        return self.alive


def _kept_training(images, part="hands", **status) -> dict:
    work = images / "fix training" / part
    work.mkdir(parents=True)
    job = {"part": part, "display_name": f"{part.capitalize()} fix 1.0", "work": str(work),
           "status": str(work / "status.json"), "job_file": str(work / "job.json"),
           "process": str(work / "process.json")}
    Path(job["job_file"]).write_text(json.dumps(job), encoding="utf-8")
    if status:
        Path(job["status"]).write_text(json.dumps(status), encoding="utf-8")
    return job


def test_a_training_an_earlier_launch_left_running_is_taken_up_and_watched(
        enhance, images, monkeypatch):
    _kept_training(images)
    trainer = _KeptTrainer(alive=True)
    monkeypatch.setattr(module.lora_training, "trainer_of", lambda job: trainer)
    controller, _host = enhance()

    controller.take_up_trainings()

    (run,) = _training_runs
    assert run.adopted is trainer
    assert run.job["part"] == "hands"


def test_a_lora_a_training_made_while_the_app_was_closed_goes_on_its_fix_once(
        enhance, images, monkeypatch):
    _kept_training(images, state="done", lora="fixes\\hands 2026-10-21 1500.safetensors")
    monkeypatch.setattr(module.lora_training, "trainer_of", lambda job: _KeptTrainer(alive=False))
    controller, _host = enhance()

    controller.take_up_trainings()
    controller.take_up_trainings()

    assert controller.pane.used == [("hands", "fixes\\hands 2026-10-21 1500.safetensors")]
    assert _training_runs == []


def test_a_training_that_ended_while_the_app_was_closed_still_counts_toward_the_next_countdown(
        enhance, images, monkeypatch):
    job = _kept_training(images, state="done", lora="fixes\\hands 2026-10-21 1500.safetensors")
    ended = Path(job["status"]).stat().st_mtime
    monkeypatch.setattr(module.lora_training, "trainer_of",
                        lambda kept: SimpleNamespace(running=lambda: False, began=ended - 2580.0))
    controller, _host = enhance()

    controller.take_up_trainings()

    assert module.fix_training.typical_seconds() == pytest.approx(2580.0)


def test_a_lora_from_a_training_before_its_program_was_recorded_is_left_where_it_was_put(
        enhance, images, monkeypatch):
    _kept_training(images, state="done", lora="fixes\\hands 2026-10-19 1444.safetensors")
    monkeypatch.setattr(module.lora_training, "trainer_of", lambda job: None)
    controller, _host = enhance()

    controller.take_up_trainings()

    assert controller.pane.used == []


def _pane_set_to(controller, **params):
    controller.pane.on_changed(
        gallery.EnhanceSettings(params={**gallery.default_enhance_params(), **params}))


def _basic_enhancement_was_asked_for(jobs):
    defaults = module.WORKFLOW_REGISTRY[ENHANCE].default_params()
    ((_key, params),) = jobs.prepared
    assert {key: params[key] for key in gallery.ENHANCE_SETTING_KEYS} == {
        "checkpoint": defaults["checkpoint"], "upscale_model": defaults["upscale_model"],
        "enhance_scale": 2.0, "enhance_steps": 20, "enhance_denoise": 0.0,
        "enhance_detail_fixes": {}, "enhance_fix_prompts": {}}
    return True


def _launching_for_real(monkeypatch):
    monkeypatch.setattr(module.gallery, "settings_folder_key", lambda row, index: "k")
    monkeypatch.setattr(module, "randomize_seeds", lambda params, keys: params)


def test_a_videos_start_image_is_enhanced_at_the_basic_settings_not_the_panes(
        enhance, monkeypatch, stored):
    _launching_for_real(monkeypatch)
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_image("i1")]), jobs=jobs)
    _pane_set_to(controller, enhance_scale=3.0, enhance_steps=35, enhance_denoise=0.4,
                 enhance_detail_fixes={"hands": 0.3})

    controller.enhance_a_videos_start_image(_image("i1"))

    assert _basic_enhancement_was_asked_for(jobs)


def test_a_lock_enhances_the_locked_image_at_the_basic_settings_not_the_panes(
        enhance, monkeypatch, stored):
    _launching_for_real(monkeypatch)
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_image("i1")]), jobs=jobs)
    _pane_set_to(controller, enhance_scale=3.0, enhance_steps=35, enhance_denoise=0.4)

    assert controller.enhance_from_slideshow("i1") is True
    assert _basic_enhancement_was_asked_for(jobs)


def test_a_spoken_enhance_still_takes_the_panes_settings(enhance, monkeypatch, stored):
    _launching_for_real(monkeypatch)
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_image("i1")]), jobs=jobs)
    _pane_set_to(controller, enhance_steps=35)

    controller.enhance_it("i1")

    ((_key, params),) = jobs.prepared
    assert params["enhance_steps"] == 35


def test_a_run_shows_its_jobs_settings_not_the_panes(enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "enhance_run_targets_row",
                        lambda target, image, row: True)
    row = _image("i1")
    tab = FakeGenerateTab(row)
    launched = FakeJob("run-a")
    launched.params["enhance_scale"] = 3
    parts = EnhanceParts(jobs=FakeReroll([launched]),
                         gallery_pane=FakeGalleryPane(), slideshows=FakeSlideshows(),
                         info_tabs_of=lambda: FakeTabs([tab]))
    controller, _host = _assembled(FakeHost(rows=[row]), parts, stored())

    controller.reconcile()

    assert tab.pending[2]["enhance_scale"] == 3, (
        "the Enhance pane may have moved on since the run was launched, so the job's own settings "
        "are the only true word on what is being made")


def test_a_generate_pane_built_after_the_controller_still_hears_of_a_run(enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "enhance_run_targets_row",
                        lambda target, image, row: True)
    row = _image("i1")
    built_later = []
    parts = EnhanceParts(jobs=FakeReroll([FakeJob("run-a")]), gallery_pane=FakeGalleryPane(),
                         slideshows=FakeSlideshows(),
                         info_tabs_of=lambda: built_later[0] if built_later else FakeTabs())
    controller, _host = _assembled(FakeHost(rows=[row]), parts, stored())
    tab = FakeGenerateTab(row)
    built_later.append(FakeTabs([tab]))

    controller.reconcile()

    assert tab.pending == ("running", b"frame", {"input_image": "one.png"}), (
        "the tabs are built by the window's own layout after the controller, so they are asked "
        "for at each run rather than held from the start")


def test_a_tiles_cancel_clears_the_generate_tabs_waiting_row(enhance, monkeypatch, stored):
    monkeypatch.setattr(module.gallery, "enhance_run_targets_row",
                        lambda target, image, row: True)
    row = _image("i1")
    tab = FakeGenerateTab(row)
    jobs = FakeReroll([FakeJob("run-a")])
    jobs.cancel_job = lambda prompt_id: jobs.all_jobs.clear()
    parts = EnhanceParts(jobs=jobs, gallery_pane=FakeGalleryPane(),
                         slideshows=FakeSlideshows(), info_tabs_of=lambda: FakeTabs([tab]))
    controller, _host = _assembled(FakeHost(rows=[row]), parts, stored())
    controller.reconcile()
    assert tab.pending == ("running", b"frame", {"input_image": "one.png"})

    controller.cancel_for([row])

    assert tab.pending is None, (
        "the redraw after the cancel is what takes the waiting row out of the Generate tab")


_PLACE = [10, 10, 40, 40]


def _enhanced_with_fixes(*, seed=None, kept=True, off=(), left_out=()):
    settings = {"enhance_scale": 2.0, "enhance_steps": 20, "enhance_denoise": 0.1,
                "enhance_detail_fixes": {"faces": 0.45, "hands": 0.5, "eyes": 0.3}}
    better = {"filename": "better.png"}
    if kept:
        better.update(fixes_kept="run-0", fixes_off=list(off), fixes_left_out=list(left_out),
                      fixes=[{"part": part, "box": _PLACE, "over": []}
                             for part in ("faces", "hands", "eyes")])
    made = {"filename": "better.png", "params": settings}
    return {**_image("i1", params={"checkpoint": "made up.safetensors"}),
            "output_files": json.dumps([better, {"filename": "one.png"}]),
            "original_files": json.dumps([{"filename": "one.png"}]),
            "enhance_history": json.dumps([made if seed is None else {**made, "seed": seed}])}


def _launching_what_is_asked(monkeypatch, *, seed_in_the_file=None):
    monkeypatch.setattr(module.gallery, "enhance_params_for",
                        lambda row, settings: {"input_image": "one.png", "seed": 1,
                                               **settings.params})
    monkeypatch.setattr(module.gallery, "settings_folder_key", lambda row, index: "k")
    monkeypatch.setattr(module.gallery, "seed_written_in", lambda image: seed_in_the_file)
    monkeypatch.setitem(module.WORKFLOW_REGISTRY, ENHANCE, FakeWorkflow())


def test_a_re_enhance_is_the_same_enhancement_from_the_same_seed_without_the_fixes_off_or_marked_bad(
        enhance, monkeypatch, stored):
    _launching_what_is_asked(monkeypatch)
    jobs = FakeReroll()
    controller, _host = enhance(
        db=stored([_enhanced_with_fixes(seed=4242, off=["hands"], left_out=["eyes"])]), jobs=jobs)

    controller.enhance_again("i1", "better.png")

    ((_key, asked),) = jobs.prepared
    assert (asked["seed"], asked["enhance_detail_fixes"], asked["enhance_steps"]) == (
        4242, {"faces": 0.45}, 20)


def test_a_redo_is_asked_as_a_new_enhancement_though_the_image_has_those_settings_already(
        enhance, monkeypatch, stored):
    _launching_what_is_asked(monkeypatch, seed_in_the_file=777)
    monkeypatch.setattr(module.gallery, "version_matching_params", lambda row, wanted: 0)
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_enhanced_with_fixes(kept=False)]), jobs=jobs)

    controller.enhance_again("i1", "better.png")

    ((_key, asked),) = jobs.prepared
    assert asked["seed"] == 777, (
        "an enhancement folded before seeds were kept still has its seed written inside its file")
    assert asked["enhance_detail_fixes"] == {"faces": 0.45, "hands": 0.5, "eyes": 0.3}
    assert "enhance_in_place_of" not in asked, (
        "the redone enhancement is listed as a new one, and the old one stays")


def test_an_enhancement_whose_seed_is_nowhere_is_made_again_from_a_new_one(
        enhance, monkeypatch, stored):
    _launching_what_is_asked(monkeypatch)
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_enhanced_with_fixes(kept=False)]), jobs=jobs)

    controller.enhance_again("i1", "better.png")

    ((_key, asked),) = jobs.prepared
    assert asked["seed"] != 1


def test_asking_again_for_an_enhancement_the_image_no_longer_lists_launches_nothing(
        enhance, monkeypatch, stored):
    _launching_what_is_asked(monkeypatch)
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_enhanced_with_fixes(seed=5)]), jobs=jobs)

    controller.enhance_again("i1", "gone.png")

    assert jobs.prepared == []


def test_every_enhance_run_says_what_made_its_image_and_a_starting_frame_names_what_made_its_video(enhance, stored):
    from_a_video = {**_image("frame"), "source": "starting_frame", "workflow_name": starting_frames.NO_WORKFLOW_MADE_IT,
                    "output_files": json.dumps([{"filename": "vid1.jpg"}])}
    the_video = {**_image("vid1"), "workflow_name": "wan22_t2v"}
    jobs = FakeReroll()
    controller, _host = enhance(db=stored([_image("i1"), from_a_video, the_video]), jobs=jobs)

    controller.enhance_items(["i1", "frame"])

    assert [params[IMAGE_MADE_BY] for _key, params in jobs.prepared] == ["sdxl_t2i", "wan22_t2v"]


def test_enhancing_several_items_tells_the_slideshows_once_that_they_are_on_their_way(
        enhance, stored):
    rows = [_image("i1"), _image("i2", files=("two.png",)), _image("i3", files=("three.png",))]
    jobs, slideshows = FakeReroll(launches=("run-1", "run-2", "run-3")), FakeSlideshows()
    controller, _host = enhance(FakeHost(rows=rows), db=stored(rows), jobs=jobs,
                                slideshows=slideshows)
    jobs.changed.connect(controller.reconcile)

    controller.enhance_rows(rows)

    assert slideshows.times_told == 1
    assert jobs.put_first_asks == 1
    assert set(slideshows.told) == {"i1", "i2", "i3"}
