from __future__ import annotations

import json
import threading
import urllib.request
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtWidgets import QWidget
from shared_ui.message_shape import ERROR, INFO, WARNING

from origenerator import (
    action_settings,
    animation_paths,
    animation_settings,
    evolver_export,
    gallery,
    starting_frames,
)
from origenerator.action_vocabulary import vocabulary
from origenerator.animate_command import AnimateRequest
from origenerator.animation_names import JOINER, item_actions_named
from origenerator.db import Database
from origenerator.generation_state import GenerationSource
from origenerator.gui import combine_controller as module
from origenerator.gui import file_pick
from origenerator.gui.combination import Combination
from origenerator.gui.combine import CombineRequest
from origenerator.gui.combine_controller import (
    ALREADY_GENAUD,
    CombineController,
    CombineParts,
)
from origenerator.gui.recent_videos import RecentVideo
from origenerator.gui.starting_rows import StartingRows
from origenerator.item_actions import ItemActions
from origenerator.media import ItemType, MediaType
from origenerator.outside_videos import (
    OutsideVideo,
    Record,
    rows_bringing_in,
)
from origenerator.pressed_combine import UNSTARTED_KIND, PressedCombine
from origenerator.starting_frames import FrameFolders
from origenerator.workflows import WORKFLOW_REGISTRY
from tests.inbox_support import InboxThatKeepsAList, handed_to_evolver
from tests.places_support import places_in
from tests.real_db import database_in, put_rows
from tests.thumbnail_rows import square

IMAGE_WORKFLOW = "sdxl_t2i"
VIDEO_WORKFLOW = "wan22_i2v"
_IMAGE_WORDS = vocabulary(MediaType.IMAGE)
LOOP_WORKFLOW = "wan22_flf2v_loop"


_A_CLIENT = object()


class FakePanel:
    class _Slot:
        def __init__(self):
            self.item = None
            self.changed = _Signal()

        def current_id(self):
            return self.item

        def set_item(self, prompt_id):
            self.item = prompt_id
            self.changed.emit()

    def __init__(self, image_lookups, video_lookups, history):
        self.history = history
        self.name_of = image_lookups.name_of
        self.image_lent_by = image_lookups.lent_by
        self.video_lent_by = video_lookups.lent_by
        self.browse_image = image_lookups.browse
        self.browse_video = video_lookups.browse
        self.video_length_of = video_lookups.length_of
        self.image_zone = self._Slot()
        self.video_zone = self._Slot()
        self.intent = action_settings.VIDEO
        self.category = ""
        self.dropped = {}
        self.available = None
        self.visible = None
        self.folder_generating = None
        self.combine_requested = _Signal()
        self.animation_settings_requested = _Signal()
        self.intent_changed = _Signal()
        self.checked_changed = _Signal()
        self.item_activated = _Signal()
        self.video_used = _Signal()
        self.checked = ()

    def checked_boxes(self):
        return self.checked

    def set_checked_boxes(self, names):
        self.checked = tuple(names)

    def selected_intent(self):
        return self.intent

    def selected_category(self):
        return self.category

    def set_intent(self, intent):
        self.intent = intent

    def set_category(self, category):
        self.category = category

    def dropped_videos(self):
        return dict(self.dropped)

    def set_dropped_videos(self, videos):
        self.dropped = dict(videos)
        if not self.category:
            self.video_zone.set_item(self.dropped.get(self.intent))

    def set_available_categories(self, categories):
        self.available = list(categories)

    def hide(self):
        self.visible = False

    def note_folder_generating(self, generating):
        self.folder_generating = generating


class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class FakeWorkflow:
    item_type = ItemType.VIDEO
    output_type = MediaType.VIDEO

    def starts_from_an_image(self):
        return True

    def __init__(self, name=VIDEO_WORKFLOW, version="3"):
        self.name = name
        self.version = version

    def seed_keys(self):
        return ("seed",)

    def enhance_keys(self):
        return ()

    def default_params(self):
        return {}

    def param_definitions(self):
        return []


class FakeJob:
    def __init__(self, prompt_id):
        self.prompt_id = prompt_id


class FakeReroll:
    def __init__(self, launches="new-run", making=()):
        self.prepared = []
        self.launches = launches
        self.making = set(making)

    def start_prepared(self, key, workflow, params):
        self.prepared.append((key, workflow.name, dict(params)))
        return self.launches

    def job_for(self, key):
        return FakeJob("the-run-already-going") if key in self.making else None


class SpiedDB(Database):
    def __init__(self, path):
        super().__init__(path)
        self.requested = []
        self.exported = []
        self.uses = []
        self.actions_by_id = {}
        self.listings = 0

    def list_generations(self):
        self.listings += 1
        return super().list_generations()

    def set_many_actions(self, side, actions_by_id):
        self.actions_by_id.update({prompt_id: (side, item_actions)
                                   for prompt_id, item_actions in actions_by_id.items()})
        super().set_many_actions(side, actions_by_id)

    def record_combine_video_use(self, intent, video_prompt_id, generation_prompt_id=None):
        self.uses.append((intent, video_prompt_id, generation_prompt_id))
        super().record_combine_video_use(intent, video_prompt_id, generation_prompt_id)

    def mark_genau_requested(self, prompt_id):
        self.requested.append(prompt_id)
        super().mark_genau_requested(prompt_id)

    def mark_genau_exported(self, prompt_id):
        self.exported.append(prompt_id)
        super().mark_genau_exported(prompt_id)


@pytest.fixture
def stored(tmp_path):
    def make(rows=()):
        return database_in(tmp_path, rows, kind=SpiedDB)
    return make


class FakeSlideshows:
    def __init__(self, showing=None):
        self.showing = showing
        self.runs_said = []

    def note_voice_run(self, prompt_id, message, *, kind):
        self.runs_said.append((prompt_id, message, kind))

    def pause_or_play_the_room(self):
        self.runs_said.append("pause or play")


class FakeTabs:
    def __init__(self, tab=None):
        self.tab = tab
        self.opened = []
        self.holding = []

    def open_config(self, workflow_name, params):
        self.opened.append((workflow_name, dict(params)))
        return self.tab

    def open_holding_image(self, image_id, still, made):
        self.holding.append((image_id, still, made))


class FakeGenerateTab:
    def __init__(self):
        self.source = None
        self.combination = None

    def set_settings_source(self, category, video_id, intent, checked=()):
        self.source = (category, video_id, intent)
        self.checked = checked

    def show_combination(self, combination):
        self.combination = combination


class FakeLibrary:
    def __init__(self, rows):
        self.reading = SimpleNamespace(image_index=gallery.build_image_config_index(list(rows)))

    def folder_key_of(self, row):
        return f"folder-of-{row['prompt_id']}"

    def folder_key_for(self, workflow_name, params, workflow_version=None):
        return f"folder-for-{workflow_name}-{workflow_version}"


class FakeHost:
    def __init__(self, *, rows=()):
        self.library = FakeLibrary(rows)
        self.revealed = []
        self.told = []

    def animated_preview(self, row):
        return f"{row['prompt_id']}.webp"

    def reveal_launch(self, key):
        self.revealed.append(key)

    def follow_link(self, prompt_id):
        pass

    def tell(self, title, message):
        self.told.append((title, message))


def _image(prompt_id="img", *, prompt="a doll on a couch", files=("one.png",),
           source="generated", state=None):
    return {
        "prompt_id": prompt_id,
        "workflow_name": IMAGE_WORKFLOW,
        "positive_prompt": prompt,
        "status": "completed",
        "source": source,
        "thumbnail_path": f"{prompt_id}-thumb.png",
        "output_files": json.dumps([{"filename": name} for name in files]),
        "params_json": "{}",
        "image_actions": json.dumps(list(_IMAGE_WORDS.buttons.get(state, ()))) if state else None,
    }


def _video(prompt_id="clip", **given):
    files = given.get("files")
    source_image = given.get("source_image")
    return {
        "prompt_id": prompt_id,
        "video_actions": (json.dumps(list(item_actions_named(given["action"]).actions))
                          if given.get("action") else None),
        "workflow_name": given.get("workflow_name", VIDEO_WORKFLOW),
        "positive_prompt": "a doll on a couch, waving",
        "status": given.get("status", "completed"),
        "thumbnail_path": f"{prompt_id}-thumb.png",
        "output_files": json.dumps(
            [{"filename": name} for name in files] if files is not None
            else [{"filename": f"{prompt_id}.mp4"}]),
        "params_json": json.dumps({"input_image": source_image} if source_image else {}),
        "genau_requested_at": given.get("requested"),
        "genau_exported_at": given.get("exported"),
    }


@pytest.fixture
def starting(qtbot):
    return StartingRows()


@pytest.fixture
def combine(qtbot, monkeypatch, starting, tmp_path, stored):
    monkeypatch.setattr(module, "Combine", FakePanel)

    def build(host=None, *, db=None, rows=(), jobs=None, slideshows=None, tabs=None):
        parts = CombineParts(
            jobs=jobs or FakeReroll(), client=_A_CLIENT, info_tabs_of=lambda: tabs or FakeTabs(),
            slideshows=slideshows or FakeSlideshows(), starting=starting,
            inbox=evolver_export.EvolverInbox())
        return _assembled(qtbot, host, parts, db or stored(rows))
    return build


def _assembled(qtbot, host, parts, db):
    host = host or FakeHost()
    parent = QWidget()
    qtbot.addWidget(parent)
    controller = CombineController(host, parts, parent=parent, db=db, library=host.library)
    controller._after_painting = lambda work: work()
    return controller, host


def _on_the_real_panel(qtbot, db):
    parts = CombineParts(jobs=FakeReroll(), client=_A_CLIENT, info_tabs_of=FakeTabs,
                         slideshows=FakeSlideshows(), starting=StartingRows())
    controller, _host = _assembled(qtbot, None, parts, db)
    qtbot.addWidget(controller.widget)
    return controller


def test_the_image_slot_takes_an_image_with_a_file_to_seed_from(combine):
    controller, _host = combine(rows=([_image("img"), _video("clip")]))

    assert controller._accepts_image("img") is True
    assert controller._accepts_image("clip") is False


def test_an_image_lends_the_image_slot_itself(combine):
    controller, _host = combine(rows=([_image("img")]))

    assert controller._image_lent_by("img") == "img"
    assert controller._image_lent_by("gone") is None


def test_a_video_lends_the_image_slot_the_image_it_was_made_from(combine):
    image = _image("img", files=("frame.png",))
    controller, _host = combine(
        FakeHost(rows=[image]),
        rows=([image, _video("clip", source_image="images/frame.png [output]")]))

    assert controller._image_lent_by("clip") == "img"


def test_a_video_made_from_words_alone_lends_the_image_slot_its_starting_frame(combine, tmp_path):
    db = Database(tmp_path / "test.db")
    file = tmp_path / "outbox" / "portrait" / "a-site" / "c1_topaz.mp4"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"not really a video")
    db.insert_rows(rows_bringing_in(
        OutsideVideo(file, "a-site"), Record(), FrameFolders(tmp_path / "frames", tmp_path / "thumbs"),
        grab=lambda _path: Image.new("RGB", (64, 96))))
    rows = db.list_generations()
    [shown] = [row for row in rows if gallery.media_type_of_row(row) == MediaType.VIDEO]
    controller, _host = combine(
        FakeHost(rows=[row for row in rows if gallery.media_type_of_row(row) == MediaType.IMAGE]),
        db=db)

    lent = controller._image_lent_by(shown["prompt_id"])

    assert db.get_generation(lent)["source"] == GenerationSource.STARTING_FRAME


def test_a_video_this_app_made_from_words_alone_lends_the_image_slot_its_starting_frame(
        combine, tmp_path):
    file = tmp_path / "videos" / "made.mp4"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"not really a video")
    db = database_in(tmp_path, [{**_video("made", workflow_name="wan22_t2v"),
                                 "output_files": json.dumps([{"filename": file.name,
                                                              "library_path": str(file)}])}])
    starting_frames.give_starting_frames(
        db, places_in(tmp_path), FrameFolders(tmp_path / "frames", tmp_path / "thumbs"),
        grab=lambda _path: Image.new("RGB", (64, 96)))
    rows = db.list_generations()
    controller, _host = combine(
        FakeHost(rows=[row for row in rows if gallery.media_type_of_row(row) == MediaType.IMAGE]),
        db=db)

    lent = controller._image_lent_by("made")

    assert db.get_generation(lent)["source"] == GenerationSource.STARTING_FRAME


def test_a_video_made_from_an_image_the_gallery_lacks_lends_the_image_slot_nothing(combine):
    controller, _host = combine(rows=([_video("clip", source_image="elsewhere.png")]))

    assert controller._image_lent_by("clip") is None


def _a_dropped_pair(combine, *, making=()):
    image = _image("img", files=("frame.png",))
    controller, _host = combine(FakeHost(rows=[image]),
                                rows=([image, _video("clip")]),
                                jobs=FakeReroll(making=making))
    controller.widget.image_zone.set_item("img")
    controller.widget.video_zone.set_item("clip")
    return controller


def test_generate_grays_while_the_folder_a_dropped_pair_lands_in_is_making_one(combine):
    controller = _a_dropped_pair(combine, making={"folder-of-clip"})

    assert controller.widget.folder_generating is True


def test_a_pair_whose_folder_is_making_nothing_leaves_generate_alone(combine):
    controller = _a_dropped_pair(combine, making={"folder-of-another"})

    assert controller.widget.folder_generating is False


def test_generate_comes_back_when_the_run_in_that_folder_ends(combine):
    controller = _a_dropped_pair(combine, making={"folder-of-clip"})

    controller._jobs.making.clear()
    controller.reconcile_generating()

    assert controller.widget.folder_generating is False


def test_the_video_slot_takes_only_a_video_this_app_can_rebuild(combine):
    controller, _host = combine(rows=([
        _video("clip"), _video("import", workflow_name="a_stranger")]))

    assert controller._accepts_video("clip") is True
    assert controller._accepts_video("import") is False


def test_a_dropped_item_shows_its_still_and_its_loop(combine):
    controller, _host = combine(rows=([_video("clip")]))

    assert controller._zone_preview("clip") == ("clip-thumb.png", "clip.webp")
    assert controller._zone_preview("gone") == (None, None)


def test_a_panel_with_no_server_behind_it_hides(qtbot, combine, starting, stored):
    parts = CombineParts(jobs=FakeReroll(), client=None, info_tabs_of=FakeTabs,
                         slideshows=FakeSlideshows(), starting=starting)
    controller, _host = _assembled(qtbot, None, parts, stored())

    assert controller.widget.visible is False



def test_the_session_keeps_the_image_each_lanes_videos_the_lane_the_action_and_its_boxes(combine):
    controller, _host = combine()
    controller.widget.image_zone.set_item("img")
    controller.widget.set_dropped_videos({action_settings.VIDEO: "clip"})
    controller.widget.set_intent(action_settings.GENAU)
    controller.widget.set_category("alpha")
    controller.widget.set_checked_boxes(("third box",))

    assert controller.selection() == {
        "image": "img", "videos": {action_settings.VIDEO: "clip"},
        "intent": action_settings.GENAU, "category": "alpha", "checked": ["third box"]}, (
        "none of them can be recovered from the others: an action says nothing about which lane "
        "answers it")


def test_a_restore_ticks_the_boxes_that_were_ticked(combine):
    controller, _host = combine()

    controller.restore({"intent": action_settings.VIDEO, "checked": ["third box"]})

    assert controller.widget.checked_boxes() == ("third box",)


def test_a_restore_hands_each_lane_back_the_video_it_had_if_it_still_fits(combine):
    controller, _host = combine(rows=([_image("img"), _video("clip"),
                                       _video("loop", workflow_name=LOOP_WORKFLOW)]))

    controller.restore({"image": "img", "intent": action_settings.GENAU,
                        "videos": {action_settings.VIDEO: "clip", action_settings.GENAU: "loop",
                                   "elsewhere": "gone"}})

    assert controller.widget.dropped == {action_settings.VIDEO: "clip", action_settings.GENAU: "loop"}
    assert controller.widget.video_zone.item == "loop"


def test_a_video_put_in_the_slot_is_kept_in_the_library_under_its_lane(combine, stored):
    db = stored()
    controller, _host = combine(db=db)

    controller.widget.video_used.emit(action_settings.GENAU, "clip")

    assert db.uses == [(action_settings.GENAU, "clip", None)]


def _recent_under(controller, intent):
    return [video.item for video in controller.widget.history(intent)]


def test_recent_lists_each_kinds_videos_out_of_the_library(combine):
    videos = [_video("full"), _video("loop", workflow_name=LOOP_WORKFLOW)]
    controller, _host = combine(rows=(videos))

    assert _recent_under(controller, action_settings.VIDEO) == ["full"]
    assert _recent_under(controller, action_settings.GENAU) == ["loop"]


def test_recent_shows_each_video_with_its_own_thumbnail(combine):
    controller, _host = combine(rows=([_video("full")]))

    assert controller.widget.history(action_settings.VIDEO) == [RecentVideo("full", "full-thumb.png")]


def test_recent_leaves_out_a_finished_row_with_no_file(combine):
    fileless = {**_video("fileless"), "output_files": None}
    controller, _host = combine(rows=([fileless]))

    assert _recent_under(controller, action_settings.VIDEO) == []


def test_recent_leaves_out_what_the_video_slot_would_not_take(combine):
    controller, _host = combine(rows=([_image("img"), _video("running", status="running")]))

    assert _recent_under(controller, action_settings.VIDEO) == []


def test_a_restore_puts_the_lane_in_before_the_action(qtbot, stored):
    controller = _on_the_real_panel(qtbot, stored([_image("img")]))

    controller.restore({"image": "img", "intent": action_settings.GENAU, "category": "beta"})

    assert controller.widget.selected_intent() == action_settings.GENAU
    assert controller.widget.selected_category() == "beta", (
        "the lane decides which actions can be answered, so it goes in before the action does")


def test_a_restore_skips_an_item_that_no_longer_fits_its_slot(combine):
    controller, _host = combine(rows=([_image("img")]))

    controller.restore({"image": "img", "video": "gone"})

    assert controller.widget.image_zone.item == "img"
    assert controller.widget.video_zone.item is None


def test_the_two_item_list_older_sessions_wrote_still_restores(combine):
    controller, _host = combine(rows=([_image("img"), _video("clip")]))

    controller.restore(["img", "clip"])

    assert controller.widget.image_zone.item == "img"
    assert controller.widget.video_zone.item == "clip"



def test_a_press_puts_a_row_in_the_line_before_there_is_a_job(combine, starting):
    controller, _host = combine(rows=([_image("img"), _video("clip")]))

    key = controller._show_starting("img", video_id="clip")

    (row,) = starting.rows()
    assert row.key == key
    assert row.reading.status == "queued"
    assert row.starting is True
    assert row.source_video_thumbnail == "clip-thumb.png"


def test_a_picked_action_names_itself_rather_than_showing_a_video(combine, starting):
    controller, _host = combine(rows=([_image("img")]))

    controller._show_starting("img", category="alpha")

    (row,) = starting.rows()
    assert row.action == "alpha"
    assert row.source_video_thumbnail is None


def test_the_stand_in_row_comes_off_when_the_launch_finds_nothing_to_make(combine, starting):
    controller, _host = combine(rows=([_image("img")]))

    controller.widget.combine_requested.emit(CombineRequest(
        image_id="img", video_id="a-video-gone-from-the-database",
        intent=action_settings.VIDEO))

    assert starting.rows() == []


def test_a_dropped_pair_runs_the_videos_settings_on_the_image(combine, monkeypatch):
    workflow = FakeWorkflow()
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, workflow)
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    monkeypatch.setattr(module.gallery, "combined_params",
                        lambda video_row, image_row, wf: {"seed": 7, "input_image": "one.png"})
    jobs = FakeReroll()
    controller, host = combine(rows=([_image("img"), _video("clip")]), jobs=jobs)

    controller._generate_combination("img", "clip")

    assert [name for _key, name, _params in jobs.prepared] == [VIDEO_WORKFLOW]
    assert host.revealed == ["folder-of-clip"]


class _RevealsAndAsksWhetherOthersCanRead(FakeHost):
    def __init__(self, db):
        super().__init__()
        self._db = db
        self.others_could_read = []

    def reveal_launch(self, key):
        super().reveal_launch(key)
        answer = []

        def try_to_read():
            took = self._db.generations._file._owning.acquire(blocking=False)
            if took:
                self._db.generations._file._owning.release()
            answer.append(took)

        reader = threading.Thread(target=try_to_read)
        reader.start()
        reader.join()
        self.others_could_read.extend(answer)


def test_a_dropped_pair_opens_its_folder_only_once_the_library_is_free_again(
        combine, monkeypatch, stored):
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, FakeWorkflow())
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    monkeypatch.setattr(module.gallery, "combined_params", lambda v, i, wf: {"seed": 7})
    db = stored([_image("img"), _video("clip")])
    host = _RevealsAndAsksWhetherOthersCanRead(db)
    controller, _host = combine(host, db=db)

    controller._generate_combination("img", "clip")

    assert host.others_could_read == [True]


def _a_pair_combine_can_make(monkeypatch):
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, FakeWorkflow())
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    monkeypatch.setattr(module.gallery, "combined_params", lambda v, i, wf: {"seed": 7})


def test_a_press_is_kept_before_anything_of_its_run_is_worked_out(combine, stored):
    db = stored([_image("img"), _video("clip")])
    controller, _host = combine(db=db)
    controller._after_painting = lambda work: None

    controller.widget.combine_requested.emit(CombineRequest(
        image_id="img", video_id="clip", checked=("alpha",)))

    assert [PressedCombine.from_asked(asked) for _number, asked in db.unstarted(UNSTARTED_KIND)] == [PressedCombine(
        image_id="img", video_id="clip", category="", intent=action_settings.VIDEO,
        checked=("alpha",), send=False)]


def test_a_press_is_forgotten_once_its_run_is_in_the_line(combine, monkeypatch, stored):
    _a_pair_combine_can_make(monkeypatch)
    jobs = FakeReroll()
    db = stored([_image("img"), _video("clip")])
    controller, _host = combine(db=db, jobs=jobs)

    controller.widget.combine_requested.emit(CombineRequest(image_id="img", video_id="clip"))

    assert len(jobs.prepared) == 1
    assert db.unstarted(UNSTARTED_KIND) == []


def test_a_press_that_finds_nothing_to_make_is_forgotten_too(combine, stored):
    db = stored([_image("img"), _video("clip", workflow_name="not_a_workflow")])
    controller, _host = combine(db=db)

    controller.widget.combine_requested.emit(CombineRequest(image_id="img", video_id="clip"))

    assert db.unstarted(UNSTARTED_KIND) == []


def test_a_press_a_close_cut_off_is_carried_out_and_forgotten(combine, monkeypatch, stored):
    _a_pair_combine_can_make(monkeypatch)
    jobs = FakeReroll()
    db = stored([_image("img"), _video("clip")])
    db.record_unstarted(UNSTARTED_KIND, PressedCombine(image_id="img", video_id="clip", category="",
                                             intent=action_settings.VIDEO, checked=(),
                                             send=False).as_asked())
    controller, _host = combine(db=db, jobs=jobs)

    controller.carry_out_the_presses_a_close_cut_off()

    assert len(jobs.prepared) == 1
    assert db.unstarted(UNSTARTED_KIND) == []


def test_a_dropped_pair_notes_the_lane_its_video_was_used_under(combine, monkeypatch, stored):
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, FakeWorkflow())
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    monkeypatch.setattr(module.gallery, "combined_params", lambda v, i, wf: {"seed": 7})
    db = stored([_image("img"), _video("clip")])
    controller, _host = combine(db=db)

    controller._generate_combination("img", "clip", intent=action_settings.GENAU)
    controller._generate_combination("img", "clip", category="alpha")

    assert db.uses == [(action_settings.GENAU, "clip", "new-run")]


def test_an_unrebuildable_pair_launches_nothing(combine, monkeypatch):
    monkeypatch.delitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, raising=False)
    jobs = FakeReroll()
    controller, _host = combine(rows=([_image("img"), _video("clip")]), jobs=jobs)

    controller._generate_combination("img", "clip")

    assert jobs.prepared == []



def test_a_video_combine_makes_is_given_its_actions_and_its_ticked_boxes(
        combine, monkeypatch, stored):
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, FakeWorkflow())
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    monkeypatch.setattr(module.gallery, "combined_params",
                        lambda video_row, image_row, wf: {"seed": 7})
    db = stored([_image("img", state="state one"), _video("clip", action="alpha")])
    controller, _host = combine(db=db, jobs=FakeReroll(launches="made"))

    controller._generate_combination("img", "clip", category="alpha + beta + third box")

    assert db.actions_by_id == {"made": (MediaType.VIDEO, ItemActions(("alpha", "beta"), ("third box",)))}


def test_a_dropped_video_combined_with_a_ticked_box_is_given_the_box_alone(
        combine, monkeypatch, stored):
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, FakeWorkflow())
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    monkeypatch.setattr(module.gallery, "combined_params",
                        lambda video_row, image_row, wf: {"seed": 7})
    db = stored([_image("img"), _video("clip")])
    controller, _host = combine(db=db, jobs=FakeReroll(launches="made"))

    controller._generate_combination("img", "clip", checked=("third box",))

    assert db.actions_by_id == {"made": (MediaType.VIDEO, ItemActions((), ("third box",)))}


def test_ticking_a_box_offers_the_actions_again_with_it(combine, monkeypatch):
    asked = []
    monkeypatch.setattr(module.action_settings, "available_categories",
                        lambda rows, intent, checked=(): asked.append(checked) or set())
    controller, _host = combine()
    controller.widget.set_checked_boxes(("third box",))

    controller.widget.checked_changed.emit()

    assert asked[-1] == ("third box",)


def test_an_action_with_nothing_assigned_runs_its_most_used_video_and_asks_no_model(
        combine, monkeypatch):
    sent = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(module.action_settings, "pinned_settings", lambda c, i: None)
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, FakeWorkflow())
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    monkeypatch.setattr(module.gallery, "combined_params",
                        lambda video_row, image_row, wf: {"seed": 7})
    controller, host = combine(
        rows=([_image("img", state="state one"), _video("clip", action="alpha")]))

    controller.generate_category("img", "alpha")

    assert sent == []
    assert host.revealed == ["folder-of-clip"]


def test_a_video_the_gallery_gained_after_the_window_opened_is_one_generate_can_run(
        combine, monkeypatch, stored):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: None)
    monkeypatch.setattr(module.action_settings, "pinned_settings", lambda c, i: None)
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, FakeWorkflow())
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    monkeypatch.setattr(module.gallery, "combined_params",
                        lambda video_row, image_row, wf: {"seed": 7})
    db = stored([_image("img", state="state one")])
    controller, host = combine(db=db)
    controller.generate_category("img", "alpha")
    assert host.revealed == []
    gained = _video("clip", action="alpha")
    put_rows(db, [gained])

    controller.generate_category("img", "alpha")

    assert host.revealed == ["folder-of-clip"], (
        "the pool of past videos is read fresh when Generate is pressed: the gallery may have "
        "gained a video since")


def test_pinned_settings_outrank_the_mining(combine, monkeypatch):
    workflow = FakeWorkflow()
    monkeypatch.setattr(module.action_settings, "pinned_settings",
                        lambda category, intent: {"workflow": VIDEO_WORKFLOW})
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, workflow)
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    monkeypatch.setattr(module.gallery, "written_params",
                        lambda settings, row, wf: {"seed": 3})
    mined = []
    monkeypatch.setattr(module.action_settings, "most_used_video",
                        lambda *a, **k: mined.append(1))
    jobs = FakeReroll()
    controller, host = combine(rows=([_image("img")]), jobs=jobs)

    controller.generate_category("img", "alpha")

    assert mined == []
    assert jobs.prepared[0][0] == f"folder-for-{VIDEO_WORKFLOW}-3"
    assert host.revealed == [f"folder-for-{VIDEO_WORKFLOW}-3"]


def test_an_action_with_no_past_video_says_so_and_launches_nothing(combine,
                                                                monkeypatch):
    monkeypatch.setattr(module.action_settings, "pinned_settings", lambda c, i: None)
    monkeypatch.setattr(module.action_settings, "most_used_video", lambda *a, **k: None)
    jobs = FakeReroll()
    controller, host = combine(rows=([_image("img")]), jobs=jobs)

    controller.generate_category("img", "alpha")

    assert jobs.prepared == []
    assert host.told == [("No past video yet",
                          ("No past “alpha” video to take settings from yet — make "
                           "one first, or drop a specific video instead."))]


def test_that_hint_lands_at_the_center_top_of_the_slideshow_rather_than_a_dialog(combine, monkeypatch):
    monkeypatch.setattr(module.action_settings, "pinned_settings", lambda c, i: None)
    monkeypatch.setattr(module.action_settings, "most_used_video", lambda *a, **k: None)
    slideshows = FakeSlideshows(showing=object())
    controller, host = combine(rows=([_image("img")]), slideshows=slideshows)

    controller.generate_category("img", "alpha", action_settings.GENAU)

    assert host.told == []
    assert slideshows.runs_said == [
        (None, "no past looping “alpha” flick to take settings from yet", WARNING)]


def test_the_stand_in_row_goes_whatever_the_match_answers(combine, starting, monkeypatch):
    monkeypatch.setattr(module.action_settings, "pinned_settings", lambda c, i: None)
    monkeypatch.setattr(module.action_settings, "most_used_video", lambda *a, **k: None)
    controller, _host = combine(rows=([_image("img")]))

    controller.widget.combine_requested.emit(CombineRequest(
        image_id="img", category="alpha", intent=action_settings.VIDEO))

    assert starting.rows() == []



def test_an_opened_combination_prefills_a_tab_with_both_its_halves(combine,
                                                                   monkeypatch):
    workflow = FakeWorkflow()
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, workflow)
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    monkeypatch.setattr(module.gallery, "combined_params", lambda v, i, wf: {"seed": 7})
    tab = FakeGenerateTab()
    tabs = FakeTabs(tab)
    controller, _host = combine(rows=([_image("img"), _video("clip")]), tabs=tabs)

    controller._open_combination("img", "clip")

    assert tabs.opened == [(VIDEO_WORKFLOW, {"seed": 7})]
    assert tab.source == ("", "clip", action_settings.VIDEO)
    assert tab.combination == Combination("img-thumb.png", "clip.webp")


@pytest.mark.parametrize(("intent", "made"), [(action_settings.VIDEO, ItemType.VIDEO),
                                              (action_settings.GENAU, ItemType.FLICK)])
def test_edit_individual_on_an_image_alone_opens_a_new_tab_holding_it_for_combines_type(
        combine, intent, made):
    tabs = FakeTabs(FakeGenerateTab())
    controller, _host = combine(rows=([_image("img")]), tabs=tabs)

    controller._on_request(CombineRequest(image_id="img", intent=intent, edit_first=True))

    assert (tabs.holding, tabs.opened) == ([("img", "img-thumb.png", made)], [])


def _a_curated_action_opened(combine, monkeypatch):
    monkeypatch.setattr(module.action_settings, "pinned_settings",
                        lambda c, i: {"workflow": VIDEO_WORKFLOW})
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, FakeWorkflow())
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    monkeypatch.setattr(module.gallery, "written_params", lambda s, r, wf: {"seed": 3})
    tab = FakeGenerateTab()
    controller, _host = combine(rows=([_image("img")]), tabs=FakeTabs(tab))
    controller._open_category("img", "alpha")
    return tab


def test_a_curated_action_opened_shows_the_frame_alone(combine, monkeypatch):

    tab = _a_curated_action_opened(combine, monkeypatch)

    assert tab.combination == Combination("img-thumb.png")


def test_a_curated_action_opened_shows_the_images_full_size_file_over_its_thumbnail(
        combine, monkeypatch, tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    (output / "one.png").write_bytes(b"pixels")
    monkeypatch.setattr(module, "OUTPUT_PLACES", places_in(output))

    tab = _a_curated_action_opened(combine, monkeypatch)

    assert tab.combination == Combination(str(output / "one.png")), (
        "a pane this big would be enlarging the stored thumbnail, so the full-size output is "
        "shown where it is a still")


def _nothing_assigned(monkeypatch):
    monkeypatch.setattr(animation_settings, "settings_for",
                        lambda lane, action, state: None)
    monkeypatch.setattr(module.action_settings, "pinned_settings", lambda c, i: None)


def _apart_from_the_image_and_the_seeds(params, workflow):
    rolled = {*workflow.seed_keys(), "input_image"}
    return {key: value for key, value in params.items() if key not in rolled}


@pytest.mark.parametrize("state", ["state one", None], ids=["sorted", "unsorted"])
def test_an_action_with_no_settings_assigned_opens_the_lanes_workflow_as_it_starts(
        combine, monkeypatch, state):
    _nothing_assigned(monkeypatch)
    tab = FakeGenerateTab()
    tabs = FakeTabs(tab)
    controller, host = combine(
        rows=([_image("img", state=state), _video("clip", action="alpha")]), tabs=tabs)

    controller._open_category("img", "alpha")

    (name, params), = tabs.opened
    workflow = WORKFLOW_REGISTRY[name]
    assert workflow.display_name == "I2V WAN 2.2"
    assert params["input_image"] == "one.png [output]"
    assert (params["positive_prompt"], params["negative_prompt"]) == ("", ""), (
        "a past video of the action is there, and its settings are not what opens")
    assert (_apart_from_the_image_and_the_seeds(params, workflow)
            == _apart_from_the_image_and_the_seeds(workflow.default_params(), workflow))
    assert tab.source == ("alpha", None, action_settings.VIDEO)
    assert tab.combination == Combination("img-thumb.png")
    assert host.told == []


def test_the_lanes_workflow_opens_with_its_prompts_empty_whatever_it_starts_with(
        combine, monkeypatch):
    class StartsWithWords(FakeWorkflow):
        def default_params(self):
            return {"positive_prompt": "scene one", "negative_prompt": "scene two",
                    "steps": 20}

    _nothing_assigned(monkeypatch)
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, StartsWithWords())
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    tabs = FakeTabs(FakeGenerateTab())
    controller, _host = combine(rows=([_image("img", state="state one")]), tabs=tabs)

    controller._open_category("img", "alpha")

    (_name, params), = tabs.opened
    assert (params["positive_prompt"], params["negative_prompt"]) == ("", "")
    assert params["steps"] == 20


def _what_the_press_runs(combine, monkeypatch, *, edit_first, lane, assigned):
    monkeypatch.setattr(animation_settings, "settings_for", lambda *_: assigned)
    monkeypatch.setattr(module.action_settings, "pinned_settings", lambda c, i: None)
    jobs, tabs = FakeReroll(), FakeTabs(FakeGenerateTab())
    controller, _host = combine(rows=([_image("img", state="state one")]),
                                jobs=jobs, tabs=tabs)

    controller.widget.combine_requested.emit(CombineRequest(
        image_id="img", category="alpha", intent=lane, edit_first=edit_first))

    ran = tabs.opened if edit_first else [
        (name, params) for _key, name, params in jobs.prepared]
    return [(name, _apart_from_the_image_and_the_seeds(
        params, WORKFLOW_REGISTRY[name])) for name, params in ran]


@pytest.mark.parametrize("lane", [action_settings.VIDEO, action_settings.GENAU])
@pytest.mark.parametrize("edit_first", [False, True],
                         ids=["generate", "edit individual"])
def test_settings_assigned_by_prompts_alone_run_as_if_they_named_the_lanes_own_workflow(
        combine, monkeypatch, edit_first, lane):
    prompts = {"positive_prompt": "scene one", "negative_prompt": "scene two"}
    lanes_own = action_settings.starting_settings(lane)["workflow"]

    ran = {workflow: _what_the_press_runs(
               combine, monkeypatch, edit_first=edit_first, lane=lane,
               assigned={"workflow": workflow, "params": prompts})
           for workflow in ("", lanes_own)}

    assert ran[""] == ran[lanes_own]
    (_name, params), = ran[""]
    assert params["positive_prompt"].startswith("scene one")
    assert params["negative_prompt"].startswith("scene two")



def test_a_run_that_errored_made_no_clip_and_does_not_stand_in_for_one(combine,
                                                                       monkeypatch, stored):
    _paths(monkeypatch)
    _no_mining(monkeypatch)
    monkeypatch.setattr(module.gallery, "find_source_image_id",
                        lambda row, rows: "img")
    db = stored([_image("img", state="state one"),
                 _video("clip", status="error", requested="now", files=[])])
    controller, _host = combine(db=db)

    assert controller.animate_it(
        "img", AnimateRequest(action_settings.GENAU, "alpha"))[1] != ALREADY_GENAUD


def test_a_spoken_launch_is_stamped_to_hand_its_clip_on(combine, monkeypatch, stored):
    workflow = FakeWorkflow()
    monkeypatch.setattr(module.action_settings, "pinned_settings",
                        lambda c, i: {"workflow": VIDEO_WORKFLOW})
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, workflow)
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    monkeypatch.setattr(module.gallery, "written_params", lambda s, r, wf: {"seed": 3})
    db = stored([_image("img")])
    controller, _host = combine(db=db)

    controller.generate_category("img", "alpha", action_settings.GENAU, send=True)

    assert db.requested == ["new-run"]


def test_a_pressed_generate_leaves_its_clip_in_the_gallery(combine, monkeypatch, stored):
    workflow = FakeWorkflow()
    monkeypatch.setattr(module.action_settings, "pinned_settings",
                        lambda c, i: {"workflow": VIDEO_WORKFLOW})
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, workflow)
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    monkeypatch.setattr(module.gallery, "written_params", lambda s, r, wf: {"seed": 3})
    db = stored([_image("img")])
    controller, _host = combine(db=db)

    controller.generate_category("img", "alpha", action_settings.GENAU)

    assert db.requested == [], (
        "only a spoken animation is sent on to Genau by itself: someone pressing Generate is at "
        "the keyboard and can look at the video first")


def test_a_spoken_clip_hands_itself_on_when_it_lands(combine, monkeypatch, tmp_path, stored):
    output = tmp_path / "output"
    output.mkdir()
    (output / "clip.mp4").write_bytes(b"pixels")
    monkeypatch.setattr(module, "OUTPUT_PLACES", places_in(output))
    sent = handed_to_evolver(monkeypatch)
    db = stored()
    controller, _host = combine(db=db)

    controller.send_to_genau_if_requested(_video("clip", requested="now"))

    assert sent == [output / "clip.mp4"]
    assert db.exported == ["clip"]


def test_the_clip_lands_in_the_inbox_this_controller_was_handed(qtbot, combine, starting,
                                                                monkeypatch, tmp_path, stored):
    output = tmp_path / "output"
    output.mkdir()
    (output / "clip.mp4").write_bytes(b"pixels")
    monkeypatch.setattr(module, "OUTPUT_PLACES", places_in(output))
    inbox = InboxThatKeepsAList()
    parts = CombineParts(jobs=FakeReroll(), client=_A_CLIENT, info_tabs_of=FakeTabs,
                         slideshows=FakeSlideshows(), starting=starting,
                         inbox=inbox)
    controller, _host = _assembled(qtbot, None, parts, stored())

    controller.send_to_genau_if_requested(_video("clip", requested="now"))

    assert inbox.handed == [output / "clip.mp4"]


def test_a_clip_already_handed_on_is_not_sent_twice(combine, monkeypatch, tmp_path):
    sent = handed_to_evolver(monkeypatch)
    controller, _host = combine()

    controller.send_to_genau_if_requested(
        _video("clip", requested="then", exported="then"))

    assert sent == []


def test_a_failed_hand_off_leaves_the_clip_in_the_gallery(combine, monkeypatch,
                                                          tmp_path, stored):
    output = tmp_path / "output"
    output.mkdir()
    (output / "clip.mp4").write_bytes(b"pixels")
    monkeypatch.setattr(module, "OUTPUT_PLACES", places_in(output))

    handed_to_evolver(monkeypatch, refuses=OSError("the inbox is not there"))
    db = stored()
    controller, _host = combine(db=db)

    controller.send_to_genau_if_requested(_video("clip", requested="now"))

    assert db.exported == []



def test_an_action_with_no_video_under_it_is_grayed_out(combine, monkeypatch):
    monkeypatch.setattr(module.gallery, "is_image_conditioned",
                        lambda name: name == VIDEO_WORKFLOW)
    monkeypatch.setattr(module.action_settings, "available_categories",
                        lambda rows, intent, checked=(): [r["prompt_id"] for r in rows])
    controller, _host = combine()

    controller.offer_the_actions(module.combine_runs.rebuildable_videos(
        [_video("clip"), _image("img"), _video("half", status="running")]))

    assert controller.widget.available == ["clip"]


def test_the_actions_offered_come_only_from_videos_the_video_slot_would_take(combine, monkeypatch):
    monkeypatch.setattr(module.gallery, "is_image_conditioned",
                        lambda name: name == VIDEO_WORKFLOW)
    monkeypatch.setattr(module.action_settings, "available_categories",
                        lambda rows, intent, checked=(): [r["prompt_id"] for r in rows])
    rows = [_video("vid"), _video("made from words alone", workflow_name="wan22_t2v"),
            _image("img")]
    controller, _host = combine(rows=(rows))

    controller.offer_the_actions(module.combine_runs.rebuildable_videos(rows))

    taken = [row["prompt_id"] for row in rows
             if controller.widget.video_lent_by(row["prompt_id"])]
    assert controller.widget.available == taken == ["vid"], (
        "the actions offered and the video slot agree on which videos can be a source video, "
        "or an action would be offered whose only video the slot would refuse")


def test_an_item_dragged_out_of_the_trash_is_taken_by_neither_slot(combine):
    controller, _host = combine(rows=([_image("img"), _video("vid")]))

    taken = (controller.widget.image_lent_by("deleted"),
             controller.widget.video_lent_by("deleted"))

    assert taken == (None, None), (
        "a deleted item has no row in the gallery, and both slots look an item up by its row")


def test_switching_lanes_re_asks_which_actions_are_answerable(combine, monkeypatch):
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    seen = []
    monkeypatch.setattr(module.action_settings, "available_categories",
                        lambda rows, intent, checked=(): seen.append(intent) or [])
    controller, _host = combine(rows=([_video("clip")]))
    controller.widget.set_intent(action_settings.GENAU)

    controller.widget.intent_changed.emit(action_settings.GENAU)

    assert seen == [action_settings.GENAU]


def test_ticks_lane_switches_and_drops_read_the_gallery_once_until_it_changes(
        combine, stored):
    db = stored([_video("clip"), _image("img")])
    controller, _host = combine(db=db)
    listed_before = db.listings

    for _ in range(3):
        controller.widget.checked_changed.emit()
        controller.widget.intent_changed.emit(action_settings.GENAU)
        controller.image_dropped()
    read_while_unchanged = db.listings - listed_before
    put_rows(db, [_video("made since")])
    controller.widget.checked_changed.emit()

    assert (read_while_unchanged, db.listings - listed_before) == (1, 2)


def test_a_spoken_action_whose_folder_is_already_making_one_joins_that_run(combine, monkeypatch, stored):
    workflow = FakeWorkflow()
    monkeypatch.setattr(module.action_settings, "pinned_settings",
                        lambda c, i: {"workflow": VIDEO_WORKFLOW})
    monkeypatch.setitem(WORKFLOW_REGISTRY, VIDEO_WORKFLOW, workflow)
    monkeypatch.setattr(module.gallery, "is_image_conditioned", lambda name: True)
    monkeypatch.setattr(module.gallery, "written_params", lambda s, r, wf: {"seed": 3})
    slideshows = FakeSlideshows(showing="img")
    db = stored([_image("img")])
    jobs = FakeReroll(launches=None, making={f"folder-for-{VIDEO_WORKFLOW}-3"})
    controller, _host = combine(db=db, slideshows=slideshows, jobs=jobs)

    controller.generate_category("img", "alpha", send=True)

    assert db.requested == ["the-run-already-going"]
    assert jobs.prepared == []
    assert [message for _pid, message, _kind in slideshows.runs_said] == [module.ALREADY_MAKING_ONE]

_PATHS = {"video_actions": {
    "buttons": {"alpha": ["alpha"], "leaning": ["leaning"]},
    "starts_from": {
        action_settings.VIDEO: {"alpha": ["state one"], "leaning": ["state one"]},
        action_settings.GENAU: {"alpha": ["state one"]},
    },
}}


def _paths(monkeypatch):
    monkeypatch.setattr(animation_paths, "load_content", lambda: _PATHS)


def _no_mining(monkeypatch, available=("alpha",)):
    monkeypatch.setattr(module.action_settings, "available_categories",
                        lambda rows, intent, checked=(): list(available))
    monkeypatch.setattr(module.action_settings, "pinned_settings", lambda c, i: None)
    monkeypatch.setattr(module.action_settings, "most_used_video", lambda *a, **k: None)


def test_animate_as_runs_the_action_it_names_in_the_lane_it_names(combine, monkeypatch):
    _paths(monkeypatch)
    _no_mining(monkeypatch)
    controller, _host = combine(rows=([_image("img", state="state one")]))
    launched = []
    controller.generate_category = lambda *args, **kw: launched.append((args, kw))

    answer = controller.animate_it("img", AnimateRequest(action_settings.GENAU, "alpha"))

    assert answer == ("img", "animating as “alpha”", INFO)
    assert launched == [(("img", "alpha", action_settings.GENAU), {"send": True})]


def test_animate_as_with_no_action_said_takes_the_one_the_image_leaves(combine,
                                                                    monkeypatch):
    _paths(monkeypatch)
    _no_mining(monkeypatch)
    controller, _host = combine(rows=([_image("img", state="state one")]))
    launched = []
    controller.generate_category = lambda *args, **kw: launched.append((args, kw))

    controller.animate_it("img", AnimateRequest(action_settings.GENAU, ""))

    assert launched == [(("img", "alpha", action_settings.GENAU), {"send": True})]


def test_a_full_length_animation_is_left_in_the_gallery_rather_than_handed_on(
        combine, monkeypatch):
    _paths(monkeypatch)
    _no_mining(monkeypatch, available=("alpha", "leaning"))
    controller, _host = combine(rows=([_image("img", state="state one")]))
    launched = []
    controller.generate_category = lambda *args, **kw: launched.append((args, kw))

    controller.animate_it("img", AnimateRequest(action_settings.VIDEO, "leaning"))

    assert launched == [(("img", "leaning", action_settings.VIDEO), {"send": False})]


def test_an_action_this_image_cannot_do_is_said_and_nothing_is_run(combine,
                                                                monkeypatch):
    _paths(monkeypatch)
    _no_mining(monkeypatch)
    controller, _host = combine(rows=([_image("img", state="state one")]))

    prompt_id, message, kind = controller.animate_it(
        "img", AnimateRequest(action_settings.GENAU, "leaning"))

    assert prompt_id is None
    assert "leaning" in message
    assert kind == ERROR


def test_an_image_nobody_has_sorted_yet_is_asked_about_first(combine, monkeypatch):
    _paths(monkeypatch)
    _no_mining(monkeypatch)
    controller, _host = combine(rows=([_image("img")]))

    prompt_id, message, kind = controller.animate_it(
        "img", AnimateRequest(action_settings.VIDEO, "alpha"))

    assert prompt_id is None
    assert "sorted" in message
    assert kind == WARNING


def test_animate_as_declines_a_video(combine):
    controller, _host = combine(rows=([_video("clip")]))

    assert controller.animate_it("clip", AnimateRequest(action_settings.VIDEO, "alpha")) == (
        None, "only an image can be animated", WARNING)


def test_an_action_with_no_past_video_yet_says_so(combine, monkeypatch):
    _paths(monkeypatch)
    _no_mining(monkeypatch, available=())
    controller, _host = combine(rows=([_image("img", state="state one")]))

    prompt_id, message, kind = controller.animate_it(
        "img", AnimateRequest(action_settings.GENAU, "alpha"))

    assert prompt_id is None
    assert "alpha" in message
    assert kind == WARNING


def test_a_second_loop_asked_for_over_an_image_with_one_coming_is_refused(
        combine, monkeypatch, stored):
    _paths(monkeypatch)
    _no_mining(monkeypatch)
    monkeypatch.setattr(module.gallery, "find_source_image_id", lambda row, rows: "img")
    db = stored([_image("img", state="state one"),
                 _video("clip", status="running", requested="now")])
    controller, _host = combine(db=db)

    assert controller.animate_it("img", AnimateRequest(action_settings.GENAU, "alpha")) == (
        None, ALREADY_GENAUD, WARNING), (
        "saying it twice is what someone does when the first time appeared to do nothing, and a "
        "second identical run would spend minutes of the one GPU on a video that already exists")


def test_the_actions_narrow_to_what_the_dropped_image_can_start_from(combine,
                                                                     monkeypatch):
    _paths(monkeypatch)
    monkeypatch.setattr(module.action_settings, "available_categories",
                        lambda rows, intent, checked=(): {"alpha", "leaning"})
    controller, _host = combine(rows=([_image("img", state="state one"),
                                           _video("clip")]))

    controller.widget.image_zone.set_item("img")

    assert sorted(controller.widget.available) == ["alpha", "leaning"]

    monkeypatch.setattr(animation_paths, "actions_for",
                        lambda state, lane, **kw: ("alpha",))
    controller.image_dropped()

    assert sorted(controller.widget.available) == ["alpha"], (
        "read off what the image was sorted as showing, said rather than guessed: a guess would be an action the image cannot do, which is "
        "minutes of the one machine spent on a video that was never going to work")


def test_an_image_nobody_has_sorted_yet_narrows_nothing(combine, monkeypatch):
    _paths(monkeypatch)
    monkeypatch.setattr(module.action_settings, "available_categories",
                        lambda rows, intent, checked=(): {"alpha", "leaning"})
    controller, _host = combine(rows=([_image("img"), _video("clip")]))

    controller.widget.image_zone.set_item("img")

    assert sorted(controller.widget.available) == ["alpha", "leaning"], (
        "graying every action over an image that says nothing about itself would read as the Combine "
        "being broken")


def _accepted_only(monkeypatch, *accepted):
    _paths(monkeypatch)
    monkeypatch.setattr(module.action_settings, "available_categories",
                        lambda rows, intent, checked=(): set())
    table: dict = {}
    for lane, name, state in accepted:
        table.setdefault(lane, {}).setdefault(name, {})[state] = {"workflow": VIDEO_WORKFLOW}
    monkeypatch.setattr(animation_settings, "every_accepted", lambda: table)


def test_an_action_with_settings_accepted_for_the_dropped_images_button_is_offered(
        combine, monkeypatch):
    _accepted_only(monkeypatch, (action_settings.GENAU, "beta", "state one"))
    controller, _host = combine(rows=([_image("img", state="state one")]))
    controller.widget.set_intent(action_settings.GENAU)

    controller.widget.image_zone.set_item("img")

    assert sorted(controller.widget.available) == ["beta"]


def test_settings_accepted_for_another_lane_or_another_button_offer_nothing(combine, monkeypatch):
    _accepted_only(monkeypatch, (action_settings.VIDEO, "beta", "state one"),
                   (action_settings.GENAU, "beta", "state two"))
    controller, _host = combine(rows=([_image("img", state="state one")]))
    controller.widget.set_intent(action_settings.GENAU)

    controller.widget.image_zone.set_item("img")

    assert sorted(controller.widget.available) == []


def test_the_accepted_settings_asked_for_are_those_of_the_action_with_its_ticked_boxes(
        combine, monkeypatch):
    _accepted_only(monkeypatch, (action_settings.VIDEO, f"alpha{JOINER}third box", "state one"))
    controller, _host = combine(rows=([_image("img", state="state one")]))
    controller.widget.checked = ("third box",)

    controller.widget.image_zone.set_item("img")

    assert sorted(controller.widget.available) == ["alpha"]


def test_the_settings_accepted_for_this_images_own_state_outrank_the_actions_pin(
        combine, monkeypatch, tmp_path):
    pinned = {"workflow": VIDEO_WORKFLOW, "params": {"steps": 4}}
    accepted = {"workflow": VIDEO_WORKFLOW, "params": {"steps": 24}}
    monkeypatch.setattr(module.action_settings, "pinned_settings", lambda c, i: pinned)
    monkeypatch.setattr(animation_settings, "settings_for",
                        lambda lane, action, state: accepted if state else None)
    controller, _host = combine(rows=([_image("img", state="state one")]))

    built = controller._curated_combination("img", "alpha")

    assert built is not None
    assert built[1]["steps"] == 24, (
        "settings accepted for the image's own state outrank the action's one pin, which can be "
        "right for only one situation")


def test_an_image_nobody_sorted_still_gets_the_actions_pin(combine, monkeypatch):
    pinned = {"workflow": VIDEO_WORKFLOW, "params": {"steps": 4}}
    monkeypatch.setattr(module.action_settings, "pinned_settings", lambda c, i: pinned)
    monkeypatch.setattr(animation_settings, "settings_for",
                        lambda lane, action, state: None)
    controller, _host = combine(rows=([_image("img")]))

    built = controller._curated_combination("img", "alpha")

    assert built is not None
    assert built[1]["steps"] == 4


def test_edit_default_opens_the_window_that_settles_each_animation(combine, monkeypatch, qtbot):
    controller, _host = combine()
    made = QWidget()
    qtbot.addWidget(made)
    monkeypatch.setattr(module, "the_default_animation_settings_window", lambda **_: made)

    controller.widget.animation_settings_requested.emit()

    assert made.isVisible()


def test_esc_in_the_window_it_opens_pauses_or_plays_the_whole_room(combine, monkeypatch, qtbot):
    slideshows = FakeSlideshows()
    controller, _host = combine(slideshows=slideshows)
    handed = []

    def made(*, pause_or_play):
        handed.append(pause_or_play)
        opened = QWidget()
        qtbot.addWidget(opened)
        return opened

    monkeypatch.setattr(module, "the_default_animation_settings_window", made)
    controller.widget.animation_settings_requested.emit()

    handed[0]()

    assert slideshows.runs_said == ["pause or play"]


def test_a_second_press_brings_that_window_back_rather_than_another(combine, monkeypatch, qtbot):
    controller, _host = combine()
    built = []

    def one_more(**_):
        made = QWidget()
        qtbot.addWidget(made)
        built.append(made)
        return made

    monkeypatch.setattr(module, "the_default_animation_settings_window", one_more)

    controller.widget.animation_settings_requested.emit()
    controller.widget.animation_settings_requested.emit()

    assert len(built) == 1


def test_the_button_on_the_real_panel_reaches_the_controller(qtbot, monkeypatch, stored):
    made = QWidget()
    qtbot.addWidget(made)
    monkeypatch.setattr(module, "the_default_animation_settings_window", lambda **_: made)
    controller = _on_the_real_panel(qtbot, stored())

    controller.widget._defaults_btn.click()

    assert made.isVisible()


def test_an_image_browsed_from_outside_runs_the_settings_on_that_file(combine, tmp_path):
    photo = square(tmp_path, "red")
    controller, _host = combine(rows=([_video("clip")]))
    controller.widget.image_zone.set_item(photo)
    controller.widget.video_zone.set_item("clip")

    run = controller._combined_run(photo, "clip")

    assert run.params["input_image"] == photo
    assert controller._accepts_image(photo) is True
    assert controller._accepts_image(str(tmp_path / "nowhere.png")) is False
    assert controller._state_of(photo) == ""
    assert controller._zone_preview(photo) == (photo, None)
    assert controller.widget.name_of(photo) == "made-red.png"


def test_browsing_an_image_puts_the_file_in_the_image_zone(combine, monkeypatch, tmp_path):
    photo = square(tmp_path, "blue")
    monkeypatch.setattr(file_pick.QFileDialog, "getOpenFileName",
                        lambda *_args: (photo, ""))
    controller, _host = combine()

    controller.widget.browse_image()

    assert controller.widget.image_zone.current_id() == photo


def test_browsing_a_video_combine_can_use_puts_its_item_in_the_video_zone(combine, monkeypatch):
    monkeypatch.setattr(file_pick.QFileDialog, "getOpenFileName",
                        lambda *_args: ("C:/somewhere/clip.mp4", ""))
    controller, host = combine(rows=[_video("clip")])

    controller.widget.browse_video()

    assert (controller.widget.video_zone.current_id(), host.told) == ("clip", [])


@pytest.mark.parametrize("picked", ["C:/somewhere/no such video.mp4", "C:/somewhere/one.png"])
def test_browsing_a_file_combine_cannot_use_says_why_in_a_window(combine, monkeypatch, picked):
    monkeypatch.setattr(file_pick.QFileDialog, "getOpenFileName", lambda *_args: (picked, ""))
    controller, host = combine(rows=[_image("img")])

    controller.widget.browse_video()

    assert controller.widget.video_zone.current_id() is None
    assert host.told == [("Combine can't use this file",
                          "Combine can only use a video Origenerator made from an image, "
                          "and this file is not one.")]


def test_a_picked_action_runs_its_pinned_settings_on_a_browsed_image(combine, tmp_path, monkeypatch):
    photo = square(tmp_path, "green")
    monkeypatch.setattr(action_settings, "pinned_settings",
                        lambda category, intent: {"workflow": VIDEO_WORKFLOW,
                                                  "params": {"steps": 7}})
    controller, _host = combine(rows=([_video("clip")]))

    built = controller._curated_combination(photo, "gamma")

    assert built is not None
    assert (built.params["input_image"], built.params["steps"]) == (photo, 7)


def test_the_second_slot_takes_a_video_or_a_flick_whichever_combine_is_making(combine):
    controller, _host = combine(rows=([
        _video("full"), _video("loop", workflow_name=LOOP_WORKFLOW)]))
    making_videos = [controller._accepts_video(item) for item in ("full", "loop")]

    controller.widget.set_intent(action_settings.GENAU)

    assert (making_videos, [controller._accepts_video(item) for item in ("full", "loop")]) == (
        [True, False], [False, True])


def test_the_video_zone_says_a_video_s_length_and_a_flick_s_frames_as_their_tiles_do(combine):
    video = {**_video("clip"), "video_seconds": 5.06, "video_frames": 81}
    flick = {**_video("loop", workflow_name=LOOP_WORKFLOW), "video_seconds": 1.76,
             "video_frames": 197}
    controller, _host = combine(rows=[video, flick])

    said = [controller.widget.video_length_of(held) for held in ("clip", "loop", "gone")]

    assert said == ["0:05", "197 frames", ""]


def _picked_frame(prompt_id="frame", video="clip", index=12):
    return {**_image(prompt_id, files=(f"{video} frame {index}.jpg",), source="starting_frame"),
            "workflow_name": "starting frame"}


def test_the_image_box_offers_the_frames_of_a_video_dropped_on_it(qtbot, stored, monkeypatch):
    controller = _on_the_real_panel(qtbot, stored([_image("img"), _video("clip"),
                                                   _picked_frame()]))
    asked = []

    def pick_a_frame(_parent, _db, video, _name, *, at):
        asked.append((video, at))
        return {"prompt_id": "frame 30"}

    monkeypatch.setattr("origenerator.gui.frame_picking.pick_a_frame", pick_a_frame)
    zone = controller.widget.image_zone
    zone.set_item("frame")

    zone._pick_another_frame()

    assert asked == [("clip", 12)]
    assert zone.current_id() == "frame 30"
