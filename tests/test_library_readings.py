from __future__ import annotations

import gc
import json
import weakref

from origenerator import combine_runs, gallery, item_names, library_readings, library_views, sites
from origenerator.gallery.collection import ALL_ITEMS_KEY
from origenerator.gallery.placement import Placement
from origenerator.item_names import ItemNames
from origenerator.library_readings import LibraryReadings, read_whole
from origenerator.media import MediaType
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.outside import outside_workflow
from tests.real_db import database_in, put_rows
from tests.site_support import write_a_site

_GEOMETRIES = ("landscape", "portrait")


def _image(prompt_id: str) -> dict:
    return {"prompt_id": prompt_id, "status": "completed",
            "params_json": json.dumps({"positive_prompt": "scene one", "seed": 1}),
            "output_files": json.dumps([{"filename": f"{prompt_id}.png", "subfolder": ""}])}


def _readings(tmp_path, *rows):
    db = database_in(tmp_path, rows)
    published = []
    return LibraryReadings(db, ItemNames(db), published.append), db, published


def test_a_library_read_for_the_first_time_has_moved_and_read_again_has_not(tmp_path):
    readings, _db, _published = _readings(tmp_path, _image("a"))

    assert readings.moved_to(*readings.read()) is True
    assert readings.moved_to(*readings.read()) is False


def test_taking_a_read_lists_its_rows_and_publishes_their_names_once(tmp_path):
    readings, _db, published = _readings(tmp_path, _image("a"), _image("b"))
    rows, meta = readings.read()

    taken = readings.take(rows, meta, _GEOMETRIES)
    readings.take(rows, meta, _GEOMETRIES)

    assert sorted(row["prompt_id"] for row in taken.rows) == ["a", "b"]
    assert readings.live_ids == {"a", "b"}
    assert readings.drawn_version == 2
    assert len(published) == 1


def test_the_names_are_published_in_the_order_all_lists_their_items(tmp_path):
    made_last = {**_image("made_last"), "completed_at": "2026-02-02 10:00:00"}
    made_first = {**_image("made_first"), "completed_at": "2026-01-01 10:00:00"}
    readings, _db, published = _readings(tmp_path, made_last, made_first)

    readings.take(*readings.read(), _GEOMETRIES)

    assert list(published[-1]) == ["made_last", "made_first"]


def test_a_file_two_items_were_made_as_is_published_once_at_the_newer_place_by_the_first_ones_name(
        tmp_path):
    made_once = {**_image("made_once"), "completed_at": "2026-01-01 10:00:00"}
    between = {**_image("between"), "completed_at": "2026-01-15 10:00:00"}
    made_again = {**made_once, "prompt_id": "made_again", "completed_at": "2026-02-02 10:00:00"}
    readings, _db, published = _readings(tmp_path, made_once, between, made_again)

    readings.take(*readings.read(), _GEOMETRIES)

    name_of = readings.drawn_from.name_of
    assert list(published[-1].items()) == [
        ("made_once", name_of("made_once")), ("between", name_of("between"))]
    assert name_of("made_once") != name_of("made_again")


def test_an_item_all_does_not_list_is_published_after_those_it_does(tmp_path):
    listed = {**_image("listed"), "completed_at": "2026-01-01 10:00:00"}
    trial = {**_image("trial"), "source": "experiment", "completed_at": "2026-02-02 10:00:00"}
    readings, _db, published = _readings(tmp_path, listed, trial)

    readings.take(*readings.read(), _GEOMETRIES)

    assert list(published[-1]) == ["listed", "trial"]


def test_a_read_taken_before_the_gallery_redrew_is_no_news(tmp_path):
    readings, db, _published = _readings(tmp_path, _image("a"))
    stale = read_whole(db)
    read_at = readings.drawn_version
    readings.take(*readings.read(), _GEOMETRIES)

    assert readings.is_news(stale, read_at) is False


def test_a_read_that_differs_from_the_last_one_is_news_once(tmp_path):
    readings, db, _published = _readings(tmp_path, _image("a"))
    readings.moved_to(*readings.read())
    db.set_generation_favorite("a", True)
    db.set_folder_favorite("image/sdxl_t2i", True)
    newer = read_whole(db)

    assert readings.is_news(newer, readings.drawn_version) is True
    assert readings.is_news(newer, readings.drawn_version) is False


def test_an_edit_the_gallery_made_to_a_folders_record_is_no_news_when_read_back(tmp_path):
    readings, db, _published = _readings(tmp_path, _image("a"))
    readings.take(*readings.read(), _GEOMETRIES)
    readings.moved_to(*readings.read())
    db.set_folder_favorite("image/sdxl_t2i", True)
    readings.folder_meta["image/sdxl_t2i"] = {"custom_name": None, "favorite": True}

    readings.folder_meta_edited()

    assert readings.is_news(read_whole(db), readings.drawn_version) is False


def test_a_row_is_found_among_the_listed_and_then_among_those_held_in_trash(tmp_path):
    readings, _db, _published = _readings(tmp_path, _image("a"))
    readings.take(*readings.read(), _GEOMETRIES)

    assert readings.row_for("a")["prompt_id"] == "a"
    assert readings.row_for("nobody") is None


def _an_enhance(prompt_id: str, status: str) -> dict:
    return {"prompt_id": prompt_id, "status": status, "workflow_name": "image_enhance",
            "params_json": json.dumps({"input_image": "a.png", "seed": 2}),
            "output_files": json.dumps(
                [{"filename": f"{prompt_id}.png"}] if status == "completed" else [])}


def test_an_enhance_still_being_made_is_no_news_and_the_finished_one_is(tmp_path):
    readings, db, _published = _readings(tmp_path, _image("a"))
    readings.moved_to(*readings.read())
    put_rows(db, [_an_enhance("e1", "pending")])
    waiting = read_whole(db)
    db.update_generation("e1", status="running")
    running = read_whole(db)
    db.update_generation("e1", status="completed",
                         output_files=json.dumps([{"filename": "e1.png"}]))
    finished = read_whole(db)

    assert [readings.is_news(read, readings.drawn_version)
            for read in (waiting, running, finished)] == [False, False, True], (
        "an Enhance being made has no place in the gallery, so nothing is drawn again for it")


def _a_job(prompt_id: str, status: str, **params) -> dict:
    return {**_image(prompt_id), "status": status,
            "params_json": json.dumps({"positive_prompt": "scene one", "seed": 3, **params}),
            "output_files": "[]"}


def test_a_job_that_starts_running_is_no_news_and_its_queuing_and_landing_are(tmp_path):
    readings, db, _published = _readings(tmp_path, _image("a"))
    readings.moved_to(*readings.read())
    put_rows(db, [_a_job("j", "pending")])
    queued = read_whole(db)
    db.update_generation("j", status="running")
    running = read_whole(db)
    db.update_generation("j", status="completed",
                         output_files=json.dumps([{"filename": "j.png", "subfolder": ""}]))
    landed = read_whole(db)

    assert [readings.is_news(read, readings.drawn_version)
            for read in (queued, running, landed)] == [True, False, True], (
        "a job's own tile in the gallery and its line in the Job Queue say it started; the "
        "folders, the TOC and the search are the same before and after")


def test_a_waiting_job_whose_settings_change_is_news(tmp_path):
    readings, db, _published = _readings(tmp_path, _image("a"), _a_job("j", "pending"))
    readings.moved_to(*readings.read())
    db.set_params_and_workflow("j", params_json=json.dumps(
        {"positive_prompt": "scene one", "seed": 3, "start_image": "a.png"}), workflow_json="{}")

    assert readings.is_news(read_whole(db), readings.drawn_version) is True, (
        "a waiting video's settings take its starting frame when it starts, and the folder "
        "it sits in can change with them")


def test_the_leaf_folders_are_those_of_the_sides_the_last_read_was_taken_for(tmp_path):
    readings, _db, _published = _readings(tmp_path, _image("a"), _image("b"))
    assert readings.leaf_folders({"any folder"}) == {}

    readings.take(*readings.read(), _GEOMETRIES)

    keys = {leaf.key for geometry in _GEOMETRIES
            for leaf in gallery.leaf_folders(readings.reading.tree(geometry))}
    [in_the_one_leaf] = readings.leaf_folders(keys).values()
    assert sorted(row["prompt_id"] for row in in_the_one_leaf) == ["a", "b"]


def test_a_poll_of_an_unchanged_library_reads_none_of_its_rows_again(tmp_path, monkeypatch):
    _, db, _ = _readings(tmp_path, _image("a"), _image("b"))
    last = read_whole(db)
    listed = []
    monkeypatch.setattr(db, "list_generations", lambda: listed.append(1) or [])

    assert read_whole(db, last) is last
    assert listed == []


def test_a_poll_after_any_write_reads_the_library_again(tmp_path):
    _, db, _ = _readings(tmp_path, _image("a"))
    last = read_whole(db)
    db.set_generation_favorite("a", True)

    assert read_whole(db, last).rows[0]["favorite"]


def test_a_library_nobody_wrote_to_since_it_was_read_is_known_unmoved_without_reading_it(
        tmp_path, monkeypatch):
    readings, db, _published = _readings(tmp_path, _image("a"))
    readings.moved_to(*readings.read())
    listed = []
    monkeypatch.setattr(db, "list_generations", lambda: listed.append(1) or [])

    assert (readings.unmoved_since_read(), listed) == (True, [])


def test_a_library_written_to_since_it_was_read_may_have_moved(tmp_path):
    readings, db, _published = _readings(tmp_path, _image("a"))
    readings.moved_to(*readings.read())

    db.set_generation_favorite("a", True)

    assert readings.unmoved_since_read() is False


def test_a_read_that_finds_nothing_moved_tells_the_library_it_is_unmoved_as_of_that_read(tmp_path):
    readings, db, _published = _readings(tmp_path, _image("a"))
    readings.moved_to(*readings.read())
    db.set_generation_favorite("a", True)
    db.set_generation_favorite("a", False)

    readings.is_news(read_whole(db), readings.drawn_version)

    assert readings.unmoved_since_read() is True


def test_a_library_never_read_may_have_moved(tmp_path):
    readings, _db, _published = _readings(tmp_path, _image("a"))

    assert readings.unmoved_since_read() is False


def test_a_library_known_through_a_read_made_off_the_windows_thread_is_known_unmoved(tmp_path):
    readings, db, _published = _readings(tmp_path, _image("a"))

    readings.moved_to_read(read_whole(db))

    assert readings.unmoved_since_read() is True


def _counting_fingerprints(monkeypatch) -> list[int]:
    counted: list[int] = []
    real = library_readings._rows_fingerprint
    monkeypatch.setattr(library_readings, "_rows_fingerprint",
                        lambda rows: counted.append(len(rows)) or real(rows))
    return counted


def test_rows_read_and_found_moved_are_not_fingerprinted_again_when_taken(tmp_path, monkeypatch):
    readings, _db, _published = _readings(tmp_path, _image("a"), _image("b"))
    counted = _counting_fingerprints(monkeypatch)
    rows, meta = readings.read()

    readings.moved_to(rows, meta)
    readings.take(rows, meta, _GEOMETRIES)

    assert counted == [2], "the fingerprint walks every row, so a rebuild works it out once"


def test_rows_the_poll_fingerprinted_are_not_fingerprinted_again_when_taken(tmp_path, monkeypatch):
    readings, db, _published = _readings(tmp_path, _image("a"))
    read = read_whole(db)
    counted = _counting_fingerprints(monkeypatch)

    assert readings.is_news(read, readings.drawn_version) is True
    readings.take(read.rows, read.meta, _GEOMETRIES)

    assert counted == []


def _a_start_frame_and_its_video() -> tuple[dict, dict]:
    image_workflow, video_workflow = WORKFLOW_REGISTRY["sdxl_t2i"], WORKFLOW_REGISTRY["wan22_i2v"]
    image = {"prompt_id": "img-1", "workflow_name": "sdxl_t2i",
             "workflow_version": image_workflow.version, "status": "completed",
             "params_json": json.dumps({**image_workflow.default_params(), "seed": 100}),
             "output_files": json.dumps([{"filename": "frame_001.png", "subfolder": "",
                                          "type": "output"}])}
    video = {"prompt_id": "vid-run", "workflow_name": "wan22_i2v",
             "workflow_version": video_workflow.version, "status": "running",
             "params_json": json.dumps({**video_workflow.default_params(),
                                        "input_image": "frame_001.png [output]"})}
    return image, video


def test_a_library_not_yet_read_files_a_video_by_its_start_frames_settings(tmp_path):
    image, video = _a_start_frame_and_its_video()
    readings, _db, _published = _readings(tmp_path, image, video)

    by_its_frame = gallery.settings_folder_key(video, gallery.image_config_index_of([image]))

    assert by_its_frame != gallery.settings_folder_key(video)
    assert readings.folder_keys()(video) == by_its_frame, (
        "Standalone takes its running jobs back before the gallery has read its library, so "
        "a video is filed by its start frame's settings read from the database")


def test_a_library_read_files_by_the_reading_it_holds_without_listing_again(
        tmp_path, monkeypatch):
    image, video = _a_start_frame_and_its_video()
    readings, db, _published = _readings(tmp_path, image, video)
    readings.take(*readings.read(), _GEOMETRIES)
    listed = []
    listing = db.list_generations
    monkeypatch.setattr(db, "list_generations", lambda: listed.append(1) or listing())

    filed = readings.folder_keys()(video)

    assert filed == gallery.settings_folder_key(video, gallery.image_config_index_of([image]))
    assert listed == []


def test_a_reading_writes_its_new_item_numbers_where_it_is_worked_out_never_where_it_is_taken(
        tmp_path, monkeypatch):
    readings, db, _published = _readings(tmp_path, _image("a"), _image("b"))
    rows, meta = readings.read()
    prepared = readings.prepare(rows, meta, _GEOMETRIES, readings._fingerprint_of(rows, meta))
    written = []
    monkeypatch.setattr(db, "record_item_numbers", written.append)

    readings.take(rows, meta, _GEOMETRIES, prepared)

    assert (written, sorted(db.list_item_numbers())) == ([], ["a", "b"]), (
        "the window's thread takes the reading, and a write there waits for any other "
        "program writing to the database")


def test_a_row_the_library_already_holds_is_handed_on_by_a_read_instead_of_its_copy(tmp_path):
    readings, db, _published = _readings(tmp_path, _image("a"), _image("b"))
    readings.take(*readings.read(), _GEOMETRIES)
    db.set_generation_favorite("b", True)

    read = readings.read_and_prepare(None, _GEOMETRIES)

    held = readings.reading
    assert [row is held.row_for(row["prompt_id"]) for row in sorted(
        read.rows, key=lambda row: row["prompt_id"])] == [True, False], (
        "the copies of the rows that did not change go where they were read, so the window's "
        "thread never frees a library's worth of them")


def test_a_library_worked_out_where_it_is_read_leaves_nothing_to_work_out_where_it_is_drawn(
        tmp_path, monkeypatch):
    readings, db, published = _readings(tmp_path, _image("a"), _image("b"))
    readings.take(*readings.read(), _GEOMETRIES)
    put_rows(db, [_image("c")])
    read = readings.read_and_prepare(None, _GEOMETRIES)
    worked_out = []
    for where, name in [(gallery, "recently_worked_folders"), (gallery, "enhancement_recency"),
                        (combine_runs, "rebuildable_videos"), (item_names, "stems_made_as"),
                        (library_views, "JobRows"), (library_readings, "_arrived")]:
        monkeypatch.setattr(where, name, lambda *_a, _name=name, **_kw: worked_out.append(_name))

    library = readings.take(read.rows, read.meta, _GEOMETRIES, read.prepared)

    drawn = (library.recently_worked(_GEOMETRIES), library.recency, library.animations_made,
             library.job_rows, [row["prompt_id"] for row in readings.just_arrived],
             readings.live_ids)
    assert (worked_out, drawn[-2:], len(published)) == ([], (["c"], {"a", "b", "c"}), 2)


def test_what_was_asked_about_the_map_of_one_reading_is_ready_in_the_next_where_it_is_drawn(
        tmp_path, monkeypatch):
    readings, db, _published = _readings(tmp_path, _image("a"), _image("b"))
    readings.take(*readings.read(), _GEOMETRIES)
    [a, _b] = sorted(readings.reading.rows, key=lambda row: row["prompt_id"])
    readings.reading.nav_index("landscape").seed_group(a)
    readings.reading.group_keys("landscape", by_seed_group=True)
    put_rows(db, [_image("c")])
    read = readings.read_and_prepare(None, _GEOMETRIES)
    worked_out = []
    keyed = gallery.settings_folder_key
    monkeypatch.setattr(gallery, "settings_folder_key",
                        lambda row, index=None: worked_out.append(row) or keyed(row, index))

    library = readings.take(read.rows, read.meta, _GEOMETRIES, read.prepared)

    group = library.nav_index("landscape").seed_group(library.row_for("c"))
    assert (sorted(row["prompt_id"] for row in group),
            sorted(library.group_keys("landscape", by_seed_group=True)), worked_out) == (
        ["a", "b", "c"], ["a", "b", "c"], []), (
        "a slideshow asks at every finished job, and working the map of the whole library out "
        "then held the window for a fifth of a second")


def test_a_superseded_reading_is_let_go_of_where_the_next_is_read_never_where_it_is_taken(tmp_path):
    readings, db, _published = _readings(tmp_path, _image("pic-1"))

    def draw_the_next(prompt_id):
        put_rows(db, [_image(prompt_id)])
        read = readings.read_and_prepare(None, ("landscape",))
        readings.take(read.rows, read.meta, ("landscape",), read.prepared)

    draw_the_next("pic-2")
    superseded = weakref.ref(readings.reading)
    draw_the_next("pic-3")
    draw_the_next("pic-4")
    gc.collect()
    assert superseded() is not None, (
        "letting go of a library of thousands took the window's thread 20 ms at each redraw")

    readings.read_and_prepare(None, ("landscape",))
    gc.collect()
    assert superseded() is None


def test_a_list_asked_of_one_reading_is_gathered_for_the_next_where_it_is_read(
        tmp_path, monkeypatch):
    readings, db, _published = _readings(tmp_path, _image("a"))
    readings.take(*readings.read(), _GEOMETRIES)
    readings.reading.in_collection(ALL_ITEMS_KEY, "both", gallery.ALL_KEY)
    _ = readings.reading.image_rows
    put_rows(db, [_image("b")])
    read = readings.read_and_prepare(None, _GEOMETRIES)
    library = readings.take(read.rows, read.meta, _GEOMETRIES, read.prepared)
    worked_out = []
    monkeypatch.setattr(Placement, "held_by", lambda *_: worked_out.append("list"))
    monkeypatch.setattr(gallery, "media_type_of_row", lambda _row: worked_out.append("images"))

    listed = library.in_collection(ALL_ITEMS_KEY, "both", gallery.ALL_KEY), library.image_rows

    assert (worked_out, [len(rows) for rows in listed]) == ([], [2, 2])


def test_the_settings_of_the_images_asked_of_one_reading_are_ready_in_the_next_where_it_is_read(
        tmp_path, monkeypatch):
    readings, db, _published = _readings(tmp_path, _image("a"))
    readings.take(*readings.read(), _GEOMETRIES)
    _ = readings.reading.image_config_index
    put_rows(db, [_image("b")])
    read = readings.read_and_prepare(None, _GEOMETRIES)
    library = readings.take(read.rows, read.meta, _GEOMETRIES, read.prepared)
    worked_out = []
    monkeypatch.setattr(gallery, "build_image_config_index", worked_out.append)

    index = library.image_config_index

    assert (worked_out, sorted(index)) == ([], ["a.png", "b.png"]), (
        "every Generate tab asks it of each redraw, and working it out over the whole library "
        "held the window's thread for a tenth of a second at each job that started or finished")


def test_the_slides_asked_of_one_reading_are_ready_in_the_next_where_a_slideshow_reads_them(
        tmp_path, monkeypatch):
    readings, db, _published = _readings(tmp_path, _image("a"))
    readings.take(*readings.read(), _GEOMETRIES)
    readings.reading.slides_of(readings.reading.rows)
    put_rows(db, [_image("b")])
    read = readings.read_and_prepare(None, _GEOMETRIES)
    library = readings.take(read.rows, read.meta, _GEOMETRIES, read.prepared)
    resolved = []
    monkeypatch.setattr(gallery, "resolve_preview", lambda row, _places: resolved.append(row))

    library.slides_of([library.row_for("a")])

    assert resolved == [], (
        "a slideshow asks for the slides of all its items at every change of its order, and "
        "finding each one's file again held the window's thread for most of a second")


def test_the_versions_asked_of_one_reading_are_ready_in_the_next_where_a_slideshow_reads_them(
        tmp_path, monkeypatch):
    readings, db, _published = _readings(tmp_path, _image("a"))
    readings.take(*readings.read(), _GEOMETRIES)
    readings.reading.versions_of(readings.reading.rows)
    put_rows(db, [_image("b")])
    read = readings.read_and_prepare(None, _GEOMETRIES)
    library = readings.take(read.rows, read.meta, _GEOMETRIES, read.prepared)
    worked_out = []
    monkeypatch.setattr(gallery, "displayed_versions",
                        lambda row, _upscale: worked_out.append(row) or [])

    library.versions_of([library.row_for("a")])

    assert worked_out == [], (
        "a slideshow asks for the versions of all its items at every change of its order, and "
        "looking for each one's enhanced copies again held the window's thread")


def test_a_library_of_a_sites_images_is_worked_out_on_one_read_of_the_sites_settings(
        tmp_path, monkeypatch):
    write_a_site(monkeypatch, tmp_path)
    readings, _db, _published = _readings(tmp_path, *(
        {**_image(f"made {steps}"), "workflow_name": outside_workflow("a-site", MediaType.IMAGE),
         "params_json": json.dumps({"positive_prompt": f"scene {steps}", "model": "Beta"})}
        for steps in range(5)))
    asked, value = [], sites.haglio_settings.value
    monkeypatch.setattr(sites.haglio_settings, "value",
                        lambda *keys: asked.append(keys) or value(*keys))

    readings.read_and_prepare(None, _GEOMETRIES)

    assert asked.count((sites.SETTING, "a-site")) == 1
