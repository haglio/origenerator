from __future__ import annotations

import json

import pytest
from app_support import haglio_settings
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent
from PySide6.QtWidgets import QApplication, QToolTip, QWidget
from shared_ui.spacing import GAP_DIALOG
from shared_ui.testing import appending_to, hover

from origenerator.content import genau_flick_words
from origenerator.gallery import source_image
from origenerator.generation_state import GenerationSource
from origenerator.gui import related_media
from origenerator.gui.inflight import InFlightItem, RunReading
from origenerator.gui.looping_preview import what_plays_in
from origenerator.gui.related_media import (
    ANIMATED_INTO,
    STARTING_FRAME_ANIMATED_INTO,
    RelatedLookups,
    RelatedMedia,
)
from origenerator.gui.source_tile import SourceTile
from origenerator.gui.tile_shape import caption_font
from origenerator.gui.trash_box import TrashBox
from origenerator.library_views import LibrarySnapshot
from origenerator.media import ItemType, MediaType
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.non_ai import non_ai_workflow
from tests.change_marks import shows_the_delta
from tests.related_links import (
    POINTING_BACK,
    no_sources,
    settings_tile,
    settings_used_for,
    settings_used_for_tiles,
    source_tile,
)
from tests.shown_as_windows import shown_as_windows


def _image_row(prompt_id="img1", filename="sdxl_t2i_img1.png"):
    return {
        "prompt_id": prompt_id, "workflow_name": "sdxl_t2i",
        "created_at": "2026-01-02 03:04:05",
        "params_json": "{}",
        "output_files": f'[{{"filename": "{filename}", "subfolder": "image",'
                        f' "type": "output"}}]',
    }


def _video_row(prompt_id="vid1", input_image="sdxl_t2i_img1.png"):
    return {
        "prompt_id": prompt_id, "workflow_name": "wan22_i2v",
        "created_at": "2026-01-02 03:05:06",
        "params_json": f'{{"input_image": "{input_image}"}}',
        "output_files": '[{"filename": "wan22_i2v_vid1.mp4",'
                        ' "subfolder": "video", "type": "output"}]',
        "thumbnail_path": "vid1_thumb.jpg",
    }


def _trim_row(prompt_id="cut1", trimmed_from="vid1", input_image="sdxl_t2i_img1.png"):
    return {
        "prompt_id": prompt_id, "workflow_name": "wan22_i2v",
        "created_at": "2026-01-02 03:06:07",
        "params_json": f'{{"input_image": "{input_image}"}}',
        "output_files": '[{"filename": "wan22_i2v_vid1_cycle.mp4",'
                        ' "subfolder": "video", "type": "output"}]',
        "thumbnail_path": "cut1_thumb.jpg",
        "trimmed_from": trimmed_from,
    }


def _combined_row(prompt_id="made1", source_video="vid0"):
    return {**_video_row(prompt_id), "source_video": source_video}


def _request(prompt_id, source_prompt_id, asked=""):
    return {"prompt_id": prompt_id, "source_prompt_id": source_prompt_id,
            "heard": "", "asked": asked}


def _links(section):
    return [(tile.heading, tile._prompt_id)
            for tile in section.findChildren(SourceTile) if not tile.isHidden()]


@pytest.fixture
def make_related(qtbot):
    def _make(*videos, rows=(), held=(), requests=(), movies=None, **lookups):
        by_id = {row["prompt_id"]: row for row in (*videos, *rows)}
        by_made = {record["prompt_id"]: record for record in requests}
        widget = RelatedMedia(RelatedLookups(
            row_of=lambda prompt_id: (looked_up.append(prompt_id), by_id.get(prompt_id))[1],
            held_rows=lambda: held,
            animated_preview=lambda row: (movies or {}).get(row["prompt_id"]),
            name_of={"img1": "3FA9C0D2 004", "vid0": "77B2E1A0 012"}.get,
            request_of=by_made.get,
            requests_about=lambda prompt_id: [
                record for record in requests
                if record["source_prompt_id"] == prompt_id],
            **{"video_rows": lambda: (asks.append(True), videos)[1], **lookups}))
        asks: list = []
        looked_up: list = []
        widget.asks = asks
        widget.looked_up = looked_up
        qtbot.addWidget(widget)
        return widget

    return _make


@pytest.fixture
def related(make_related):
    return make_related()


def test_a_row_tied_to_nothing_shows_no_links(related):
    assert no_sources(related)
    assert source_tile(related).isHidden()
    assert _animated(related) == []


def test_a_video_points_back_at_the_image_that_seeded_its_start_frame(related):
    image = _image_row()

    related.show_row(_video_row(), [image])

    assert not source_tile(related).isHidden()
    assert source_tile(related)._prompt_id == "img1"
    assert _animated(related) == []


def test_the_start_image_is_called_by_its_name_not_its_file(related):
    related.show_row(_video_row(), [_image_row()])

    assert source_tile(related)._name.text() == "3FA9C0D2 004"


def _hidden_frame():
    return {**_image_row("frame1", "frame1.jpg"), "source": GenerationSource.STARTING_FRAME}


def test_a_video_another_source_made_from_words_alone_points_at_no_source(related):
    video = {**_video_row(input_image="frame1.jpg"), "source": GenerationSource.OUTSIDE}

    related.show_row(video, [_hidden_frame()])

    assert no_sources(related)


@pytest.mark.parametrize("workflow_name", [
    name for name, workflow in WORKFLOW_REGISTRY.items()
    if workflow.output_type == MediaType.VIDEO and not workflow.starts_from_an_image()])
def test_a_video_made_here_from_words_alone_is_linked_to_nothing_by_its_own_starting_frame(
        make_related, workflow_name):
    video = {**_video_row(), "workflow_name": workflow_name, "params_json": "{}"}
    own_frame = {**_image_row("frame1", "vid1.jpg"), "source": GenerationSource.STARTING_FRAME}
    related = make_related(video)

    related.show_row(video, [own_frame])

    assert _links(related._animations) == []


def test_a_video_made_here_from_a_hidden_starting_frame_points_back_at_the_frame(related):
    related.show_row(_video_row(input_image="frame1.jpg"), [_hidden_frame()])

    assert source_tile(related)._prompt_id == "frame1"


def _taken_out_of(prompt_id="vid1"):
    return {**_video_row(prompt_id, input_image="frame1.jpg"), "source": GenerationSource.OUTSIDE}


def test_a_video_lists_what_its_starting_frame_was_animated_into(make_related):
    video = _taken_out_of()
    related = make_related(video, _video_row("vid2", input_image="frame1.jpg"))

    related.show_row(video, [_hidden_frame()])

    assert _animated(related) == ["vid2"]
    assert _links(related._animations) == [("Starting frame animated into", "vid2")]


def test_a_video_animated_from_another_videos_starting_frame_points_at_that_video(make_related):
    made_here = _video_row("vid2", input_image="frame1.jpg")
    related = make_related(_taken_out_of(), made_here)

    related.show_row(made_here, [_hidden_frame()])

    tile = source_tile(related)
    assert (tile._prompt_id, tile.heading, tile._item_type_icon.item_type) == (
        "vid1", "Animated from starting frame of", "video")


def test_two_videos_animated_from_one_starting_frame_are_not_listed_on_each_other(make_related):
    made_here = _video_row("vid2", input_image="frame1.jpg")
    related = make_related(_taken_out_of(), made_here, _video_row("vid3", input_image="frame1.jpg"))

    related.show_row(made_here, [_hidden_frame()])

    assert _animated(related) == []


def _picked_frame():
    return {**_image_row("frame2", "vid1 frame 30.jpg"), "workflow_name": "starting frame",
            "source": GenerationSource.STARTING_FRAME}


def test_a_video_animated_from_a_picked_frame_of_another_video_points_at_that_video(
        make_related):
    made_here = _video_row("vid2", input_image="vid1 frame 30.jpg")
    related = make_related(_video_row("vid1"), made_here)

    related.show_row(made_here, [_picked_frame(), _image_row()])

    tile = source_tile(related)
    assert (tile._prompt_id, tile.heading, tile._item_type_icon.item_type) == (
        "vid1", "Animated from a frame of", "video")


def test_a_video_lists_what_a_frame_picked_from_it_was_animated_into(make_related):
    video = _video_row("vid1")
    related = make_related(video, _video_row("vid2", input_image="vid1 frame 30.jpg"))

    related.show_row(video, [_picked_frame(), _image_row()])

    assert ("A frame animated into", "vid2") in _links(related._animations)


def test_an_image_s_links_drop_the_starting_frame_heading_a_video_shown_before_it_wore(
        make_related):
    video, image = _taken_out_of(), _image_row()
    related = make_related(video, _video_row("vid2", input_image="frame1.jpg"), _video_row("vid3"))
    related.show_row(video, [_hidden_frame(), image])

    related.show_row(image, [_hidden_frame(), image])

    assert "Starting frame animated into" not in {heading for heading, _ in _links(related)}


def test_a_video_points_at_each_video_combine_made_with_its_settings_under_combine(make_related):
    related = make_related(_combined_row("made1"), _combined_row("made2"))

    related.show_row(_video_row("vid0"), [_image_row()])

    assert settings_used_for(related) == [("Video settings used for animation of", "made1"), ("Video settings used for animation of", "made2")]


def test_a_video_combine_made_points_at_the_video_whose_settings_it_followed(make_related):
    related = make_related(_video_row("vid0"))

    related.show_row(_combined_row(), [_image_row()])

    assert source_tile(related)._prompt_id == "img1"
    assert not settings_tile(related).isHidden()
    assert settings_tile(related)._prompt_id == "vid0"
    assert settings_tile(related).heading == "Animated using video settings of"
    assert settings_tile(related)._item_type_icon.item_type == "video"
    assert settings_tile(related)._name.text() == "77B2E1A0 012"


def test_an_image_lists_the_videos_it_was_animated_into(make_related):
    image = _image_row()
    related = make_related(_video_row())

    related.show_row(image, [image])

    assert not related._animations.isHidden()
    assert len(related._animations.findChildren(SourceTile)) == 1
    assert source_tile(related).isHidden()


def test_listing_links_shows_no_tile_as_a_window_of_its_own(make_related, qtbot):
    image = _image_row()
    related = make_related(_video_row("vid1"), _video_row("vid2"))
    host = QWidget()
    qtbot.addWidget(host)
    related.setParent(host)
    host.show()

    with shown_as_windows() as shown:
        related.show_row(image, [image])

    assert shown == []


def _animated(related):
    return [tile._prompt_id for tile in related._animations.findChildren(SourceTile)
            if not tile.isHidden() and tile.heading in (ANIMATED_INTO,
                                                                 STARTING_FRAME_ANIMATED_INTO)]


def _drawn_links(related, row, image_rows):
    related.show_row(row, image_rows)
    QApplication.processEvents()
    shown = row["prompt_id"]
    drawn = set()
    for section in (related._requests, related._batch_modified,
                    related._animations, related._trims, related._structures):
        drawn |= {(other, shown) if heading in POINTING_BACK else (shown, other)
                  for heading, other in _links(section)}
    return drawn


def test_every_link_is_drawn_on_both_of_the_items_it_ties(make_related):
    image, twin = _image_row("img1"), _image_row("twin")
    kept, trashed = _video_row("vid1"), _video_row("vid2")
    cut = _trim_row("cut1", trimmed_from="vid1")
    combined, combined_in_trash = _combined_row("made1", "vid1"), _combined_row("made2", "vid2")
    requested = _image_row("img2", "sdxl_t2i_img2.png")
    modified = _image_row("img3", "sdxl_t2i_img3.png")
    asked_of_trash = _image_row("img4", "sdxl_t2i_img4.png")
    taken_out_of = _taken_out_of("vid3")
    from_its_frame = _video_row("vid4", input_image="frame1.jpg")
    posed = _posed_row("posed1", structure_image="sdxl_t2i_img2.png")
    related = make_related(kept, cut, combined, taken_out_of, from_its_frame,
                           rows=[image, twin, requested, asked_of_trash, posed],
                           held=[trashed, combined_in_trash, modified],
                           requests=[_request("img2", "img1", asked="two dogs"),
                                     _request("img3", "img1"),
                                     _request("img4", "img3", asked="two cats")])
    items = [image, twin, kept, trashed, cut, combined, combined_in_trash, requested,
             modified, asked_of_trash, taken_out_of, from_its_frame, posed]
    image_rows = [image, twin, requested, asked_of_trash, posed, _hidden_frame()]

    drawn = {item["prompt_id"]: _drawn_links(related, item, image_rows) for item in items}

    one_ended = [(made_from, made_into) for shown, links in drawn.items()
                 for made_from, made_into in links
                 if (made_from, made_into) not in drawn[made_into if made_from == shown
                                                          else made_from]]
    assert one_ended == []
    assert sum(map(len, drawn.values())) == 2 * 12


def test_an_image_lists_the_videos_in_the_trash_it_was_animated_into(make_related):
    image = _image_row()
    related = make_related(held=[_video_row()])

    related.show_row(image, [image])

    assert _animated(related) == ["vid1"]


def _trash_box_of(widget):
    while widget is not None and not isinstance(widget, TrashBox):
        widget = widget.parentWidget()
    return widget


def _boxed(tiles):
    return {tile._prompt_id: _trash_box_of(tile) is not None for tile in tiles
            if not tile.isHidden()}


def test_an_image_s_animations_in_the_trash_sit_together_in_a_box_labeled_trash(make_related):
    image = _image_row()
    related = make_related(_video_row("vid1"),
                           held=[_video_row("vid2"), _video_row("vid3")])

    related.show_row(image, [image])

    tiles = related._animations.findChildren(SourceTile)
    assert _boxed(tiles) == {"vid1": False, "vid2": True, "vid3": True}
    box, = {_trash_box_of(tile) for tile in tiles} - {None}
    assert box.label.text() == "in the Trash"


def test_linked_items_in_the_trash_sit_in_a_box_labeled_trash(make_related):
    related = make_related(_combined_row("made1"), held=[_combined_row("made2")])

    related.show_row(_video_row("vid0"), [_image_row()])

    assert _boxed(settings_used_for_tiles(related)) == {
        "made1": False, "made2": True}


def test_a_source_image_in_the_trash_sits_in_a_box_labeled_trash(make_related):
    trashed_image = _image_row()
    related = make_related(held=[trashed_image])

    related.show_row(_video_row(), [])

    assert _boxed([source_tile(related)]) == {"img1": True}


def test_a_source_image_put_back_from_the_trash_leaves_its_box(make_related):
    image = _image_row()
    related = make_related(held=[image])
    related.show_row(_video_row(), [])

    related._held_rows = list
    related.show_row(_video_row(), [image])

    assert _boxed([source_tile(related)]) == {"img1": False}


def _failed(row):
    return {**row, "status": "error", "output_files": None, "thumbnail_path": None}


def test_a_run_that_failed_to_make_its_video_is_not_among_the_animations(make_related):
    image = _image_row()
    related = make_related(_video_row("vid1"), _failed(_video_row("vid2")),
                           held=[_failed(_video_row("vid3"))])

    related.show_row(image, [image])

    assert _animated(related) == ["vid1"]


def test_a_run_that_failed_to_make_its_video_is_not_listed_under_combine(make_related):
    related = make_related(_combined_row("made1"), _failed(_combined_row("made2")))

    related.show_row(_video_row("vid0"), [_image_row()])

    assert settings_used_for(related) == [("Video settings used for animation of", "made1")]


def test_a_cut_is_not_among_the_animations_of_the_image_its_clip_was_made_from(make_related):
    image = _image_row()
    related = make_related(_video_row(), _trim_row())

    related.show_row(image, [image])

    assert _animated(related) == ["vid1"]


def test_of_two_images_listing_one_file_only_the_one_the_video_names_lists_it(make_related):
    first, twin = _image_row("img1"), _image_row("img2")
    related = make_related(_video_row())

    related.show_row(_video_row(), [first, twin])
    assert source_tile(related)._prompt_id == "img1"
    related.show_row(twin, [first, twin])

    assert _animated(related) == []


def test_a_hidden_starting_frame_lists_only_the_videos_made_from_it_here(make_related):
    frame = _hidden_frame()
    taken_out_of = {**_video_row("vid1", input_image="frame1.jpg"),
                    "source": GenerationSource.OUTSIDE}
    related = make_related(taken_out_of, _video_row("vid2", input_image="frame1.jpg"))

    related.show_row(frame, [frame])

    assert _animated(related) == ["vid2"]


def test_a_requested_row_points_at_the_item_it_was_asked_about_under_requests(make_related):
    related = make_related(rows=[_image_row()],
                           requests=[_request("img2", "img1", asked="two dogs")])

    related.show_row(_image_row("img2", "sdxl_t2i_img2.png"), [])

    section = related._requests
    assert not section.isHidden()
    assert _links(section) == [("Requested from", "img1")]
    assert no_sources(related)


def test_an_image_points_at_what_was_requested_of_it_under_requests(make_related):
    related = make_related(
        rows=[_image_row("img2", "sdxl_t2i_img2.png"), _image_row("img3", "sdxl_t2i_img3.png")],
        requests=[_request("img3", "img1", asked="two cats"),
                  _request("img2", "img1", asked="two dogs")])

    related.show_row(_image_row(), [])

    assert not related._requests.isHidden()
    assert _links(related._requests) == [
        ("Requested into", "img3"), ("Requested into", "img2")]


def test_an_image_points_at_what_a_folders_modify_batch_made_of_it_as_batch_modified_into(make_related):
    related = make_related(rows=[_image_row("img2", "sdxl_t2i_img2.png")],
                           requests=[_request("img2", "img1")])

    related.show_row(_image_row(), [])

    assert _links(related._batch_modified) == [("Batch-modified into", "img2")]
    assert related._requests.isHidden()


def test_a_requested_row_points_at_the_item_it_was_asked_about_in_the_trash(make_related):
    related = make_related(held=[_image_row()],
                           requests=[_request("img2", "img1", asked="two dogs")])

    related.show_row(_image_row("img2", "sdxl_t2i_img2.png"), [])

    assert _links(related._requests) == [("Requested from", "img1")]


def test_an_image_points_at_what_was_requested_of_it_from_the_trash_too(make_related):
    related = make_related(held=[_image_row("img2", "sdxl_t2i_img2.png")],
                           requests=[_request("img2", "img1", asked="two dogs")])

    related.show_row(_image_row(), [])

    assert _links(related._requests) == [("Requested into", "img2")]


def test_a_request_whose_image_is_gone_leaves_no_link_to_it(make_related):
    related = make_related(requests=[_request("gone", "img1", asked="two dogs")])

    related.show_row(_image_row(), [])

    assert related._requests.isHidden()


def _left_press():
    return QMouseEvent(
        QMouseEvent.Type.MouseButtonPress, QPoint(1, 1).toPointF(), QPoint(1, 1).toPointF(),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier)


def test_a_click_on_a_requested_into_link_names_that_image(make_related):
    related = make_related(rows=[_image_row("img2", "sdxl_t2i_img2.png")],
                           requests=[_request("img2", "img1", asked="two dogs")])
    related.show_row(_image_row(), [])
    named = []
    related.link_clicked.connect(appending_to(named))

    tile, = related._requests.findChildren(SourceTile)
    tile.mousePressEvent(_left_press())

    assert named == ["img2"]


def test_a_click_that_shows_the_image_it_names_outlives_its_own_link(make_related, qtbot):
    made = _image_row("img2", "sdxl_t2i_img2.png")
    related = make_related(rows=[_image_row(), made],
                           requests=[_request("img2", "img1", asked="two dogs")])
    related.show_row(_image_row(), [])
    related.link_clicked.connect(lambda _prompt_id: related.show_row(made, []))

    tile, = related._requests.findChildren(SourceTile)
    tile.mousePressEvent(_left_press())
    qtbot.wait(1)

    assert _links(related._requests) == [("Requested from", "img1")]


def test_an_image_a_folders_modify_batch_made_points_at_the_one_it_was_batch_modified_from(make_related):
    related = make_related(rows=[_image_row()], requests=[_request("img2", "img1")])

    related.show_row(_image_row("img2", "sdxl_t2i_img2.png"), [])

    section = related._batch_modified
    assert not section.isHidden()
    assert _links(section) == [("Batch-modified from", "img1")]
    assert no_sources(related)
    assert related._requests.isHidden()


def _with_thumbnail(row, tmp_path):
    image = QImage(40, 20, QImage.Format.Format_RGB32)
    image.fill(QColor("gray"))
    path = tmp_path / f"{row['prompt_id']}.png"
    image.save(str(path))
    return {**row, "thumbnail_path": str(path)}


def _batch_modified(prompt_id, source_prompt_id):
    return {**_request(prompt_id, source_prompt_id),
            "old_positive": "a hat", "new_positive": "a cap",
            "old_negative": "", "new_negative": ""}


def _tile_of(section, prompt_id):
    return next(tile for tile in section.findChildren(SourceTile) if tile.prompt_id == prompt_id)


def _tip_of(section, prompt_id):
    return _tile_of(section, prompt_id).change_mark.toolTip()


def _rest_on(widget):
    place = widget.rect().center()
    QToolTip.hideText()
    QApplication.sendPostedEvents()
    hover(widget, place)
    return QToolTip.text() if QToolTip.isVisible() else ""


def test_hovering_batch_modified_from_shows_the_image_before_then_this_one_then_the_change(
        make_related, tmp_path):
    before = _with_thumbnail(_image_row(), tmp_path)
    after = _with_thumbnail(_image_row("img2", "sdxl_t2i_img2.png"), tmp_path)
    related = make_related(rows=[before, after], requests=[_batch_modified("img2", "img1")])

    related.show_row(after, [])

    tip = _tip_of(related._batch_modified, "img1")
    assert tip.index(before["thumbnail_path"]) < tip.index(after["thumbnail_path"]) < tip.index("cap")
    assert "hat" in tip


def test_hovering_batch_modified_into_shows_this_image_before_the_one_made_of_it(
        make_related, tmp_path):
    before = _with_thumbnail(_image_row(), tmp_path)
    after = _with_thumbnail(_image_row("img2", "sdxl_t2i_img2.png"), tmp_path)
    related = make_related(rows=[before, after], requests=[_batch_modified("img2", "img1")])

    related.show_row(before, [])

    tip = _tip_of(related._batch_modified, "img2")
    assert tip.index(before["thumbnail_path"]) < tip.index(after["thumbnail_path"]) < tip.index("cap")


def test_hovering_requested_from_and_into_shows_the_same_before_and_after(make_related, tmp_path):
    before = _with_thumbnail(_image_row(), tmp_path)
    after = _with_thumbnail(_image_row("img2", "sdxl_t2i_img2.png"), tmp_path)
    request = {**_batch_modified("img2", "img1"), "asked": "a cap instead"}
    related = make_related(rows=[before, after], requests=[request])

    related.show_row(after, [])
    from_tip = _tip_of(related._requests, "img1")
    related.show_row(before, [])
    into_tip = _tip_of(related._requests, "img2")

    for tip in (from_tip, into_tip):
        assert tip.index(before["thumbnail_path"]) < tip.index(after["thumbnail_path"]) < tip.index("cap")


def test_resting_the_mouse_on_a_batch_modified_tiles_delta_opens_the_change(make_related, tmp_path):
    before = _with_thumbnail(_image_row(), tmp_path)
    after = _with_thumbnail(_image_row("img2", "sdxl_t2i_img2.png"), tmp_path)
    related = make_related(rows=[before, after], requests=[_batch_modified("img2", "img1")])
    related.show()
    related.show_row(after, [])

    assert "cap" in _rest_on(_tile_of(related._batch_modified, "img1").change_mark)


def test_resting_the_mouse_on_the_rest_of_a_batch_modified_tile_opens_nothing(
        make_related, tmp_path):
    before = _with_thumbnail(_image_row(), tmp_path)
    after = _with_thumbnail(_image_row("img2", "sdxl_t2i_img2.png"), tmp_path)
    related = make_related(rows=[before, after], requests=[_batch_modified("img2", "img1")])
    related.show()
    related.show_row(after, [])
    tile = _tile_of(related._batch_modified, "img1")

    assert [_rest_on(part) for part in (tile, tile._thumb, tile._name)] == ["", "", ""]


def test_a_requested_tiles_delta_sits_before_its_heading(make_related, tmp_path):
    before = _with_thumbnail(_image_row(), tmp_path)
    after = _with_thumbnail(_image_row("img2", "sdxl_t2i_img2.png"), tmp_path)
    request = {**_batch_modified("img2", "img1"), "asked": "a cap instead"}
    related = make_related(rows=[before, after], requests=[request])
    related.show()
    related.show_row(after, [])
    tile = _tile_of(related._requests, "img1")
    tile.layout().activate()

    mark, heading = (part.mapTo(tile, part.rect().center()) for part in (tile.change_mark, tile._heading))
    assert (shows_the_delta(tile.change_mark), tile.change_mark.isVisible(), mark.x() < heading.x()) == (
        True, True, True)


def test_a_click_on_a_requested_tiles_delta_opens_nothing(make_related, tmp_path, qtbot):
    before = _with_thumbnail(_image_row(), tmp_path)
    after = _with_thumbnail(_image_row("img2", "sdxl_t2i_img2.png"), tmp_path)
    request = {**_batch_modified("img2", "img1"), "asked": "a cap instead"}
    related = make_related(rows=[before, after], requests=[request])
    related.show()
    related.show_row(after, [])
    opened = []
    related.link_clicked.connect(appending_to(opened))
    mark = _tile_of(related._requests, "img1").change_mark

    qtbot.mouseClick(mark, Qt.MouseButton.LeftButton)

    assert (opened, mark.cursor().shape()) == ([], Qt.CursorShape.WhatsThisCursor)


def test_a_tile_with_no_change_to_show_has_no_delta(make_related):
    image = _image_row()
    related = make_related(_video_row())
    related.show()

    related.show_row(image, [image])

    assert all(tile.change_mark.isHidden() for tile in related.findChildren(SourceTile))


def test_every_kind_of_link_sits_in_the_one_section_headed_links(make_related):
    image = _image_row()
    related = make_related(_video_row())

    related.show_row(image, [image])

    section = related._section
    assert (section.title(), section.isHidden()) == ("Links", False)
    assert all(section.isAncestorOf(row) for row in (
        related._requests, related._batch_modified, related._animations, related._trims))


def _posed_row(prompt_id="posed1", structure_image="sdxl_t2i_img1.png", switched_on=True):
    return {**_image_row(prompt_id, f"sdxl_t2i_{prompt_id}.png"),
            "params_json": json.dumps({"pose_transfer": switched_on,
                                       "structure_image": structure_image})}


def test_an_item_points_at_its_structure_image_under_structure_image(make_related):
    image, posed = _image_row(), _posed_row()
    related = make_related(rows=[image, posed])

    related.show_row(posed, [image, posed])

    assert _links(related._structures) == [("Structure image", "img1")]


def test_a_structure_image_points_at_each_item_it_was_used_for(make_related):
    image, posed, posed_video = _image_row(), _posed_row(), {
        **_video_row("vid9"), "params_json": json.dumps(
            {"pose_transfer": True, "structure_image": "sdxl_t2i_img1.png"})}
    related = make_related(posed_video, rows=[image, posed])

    related.show_row(image, [image, posed])

    assert _links(related._structures) == [("Used as Structure image for", "posed1"),
                                           ("Used as Structure image for", "vid9")]


def test_an_item_made_a_favorite_has_no_other_items_structure_image_looked_up_again(
        make_related, monkeypatch):
    shown, posed = _image_row(), _posed_row()
    library = [LibrarySnapshot([shown, posed])]
    related = make_related(rows=[shown, posed], readings=lambda: library[-1].readings)
    related.show_row(shown, library[-1].image_rows)
    looked_up = []
    named_by = related_media.structure_image_named_by
    monkeypatch.setattr(related_media, "structure_image_named_by",
                        lambda row: looked_up.append(row["prompt_id"]) or named_by(row))
    library.append(LibrarySnapshot([{**shown, "favorite": 1}, dict(posed)], previous=library[-1]))

    related.show_row(library[-1].rows[0], library[-1].image_rows)

    assert _links(related._structures) == [("Used as Structure image for", "posed1")]
    assert "posed1" not in looked_up, (
        "every item's settings, 13,000 of them, were read through again after each favorite")


def test_a_structure_image_left_on_the_form_with_pose_transfer_off_links_nothing(make_related):
    image, posed = _image_row(), _posed_row(switched_on=False)
    related = make_related(rows=[image, posed])

    related.show_row(posed, [image, posed])
    on_the_item = _links(related._structures)
    related.show_row(image, [image, posed])

    assert (on_the_item, _links(related._structures)) == ([], [])


def test_a_row_animated_into_nothing_shows_no_animations(make_related):
    image = _image_row()
    related = make_related(_video_row())
    related.show_row(image, [image])

    related.show_row(_video_row(), [image])

    assert _animated(related) == []


def test_a_click_on_an_animation_names_the_video_that_was_clicked(make_related):
    image = _image_row()
    related = make_related(_video_row())
    related.show_row(image, [image])
    named = []
    related.link_clicked.connect(appending_to(named))

    tile, = related._animations.findChildren(SourceTile)
    tile.mousePressEvent(QMouseEvent(
        QMouseEvent.Type.MouseButtonPress, QPoint(1, 1).toPointF(), QPoint(1, 1).toPointF(),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier))

    assert named == ["vid1"]


def test_a_cut_points_back_at_the_video_it_was_cut_out_of_under_trimmed_from_video(make_related):
    video = _video_row()
    related = make_related(video)

    related.show_row(_trim_row(), [_image_row()])

    assert not source_tile(related).isHidden()
    assert source_tile(related)._prompt_id == "vid1"
    assert source_tile(related).heading == "Trimmed from video"
    assert source_tile(related)._item_type_icon.item_type == "video"


def test_a_clip_points_at_each_cut_out_of_it_under_trims(make_related):
    related = make_related(_trim_row("cut1"), _trim_row("cut2"))

    related.show_row(_video_row(), [_image_row()])

    section = related._trims
    assert _links(section) == [("Trimmed into video", "cut1"), ("Trimmed into video", "cut2")]


def test_a_video_names_a_flick_cut_out_of_it_by_the_word_a_flick_goes_by(make_related):
    flick = {**_trim_row("flick1"), "workflow_name": "wan22_flf2v_loop"}
    related = make_related(flick)

    related.show_row(_video_row(), [_image_row()])

    assert _links(related._trims) == [(f"Trimmed into {genau_flick_words()[0]}", "flick1")]


def test_a_flick_names_the_video_it_was_cut_out_of_as_a_video(make_related):
    related = make_related(_video_row())

    related.show_row({**_trim_row("flick1"), "workflow_name": "wan22_flf2v_loop"},
                     [_image_row()])

    assert _links(related._trims) == [("Trimmed from video", "vid1")]


def _non_ai_row(prompt_id, cut_from=None, version_group="", folder="sample full"):
    return {"prompt_id": prompt_id, "workflow_name": non_ai_workflow(folder),
            "created_at": "2026-01-02 03:05:06",
            "params_json": json.dumps({"folder": folder.replace(" ", "/"),
                                       "version_group": version_group}),
            "output_files": f'[{{"filename": "{prompt_id}.mp4"}}]',
            "thumbnail_path": f"{prompt_id}_thumb.jpg", "trimmed_from": cut_from}


def test_a_non_ai_clip_points_back_at_its_full_video_under_full_video(make_related):
    related = make_related(_non_ai_row("full1"))

    related.show_row(_non_ai_row("cut1", cut_from="full1"), [])

    assert _links(related._trims) == [("Full video", "full1")]


def test_a_non_ai_clip_cut_out_of_a_video_a_model_made_points_back_under_trimmed_from_video(
        make_related):
    related = make_related(_video_row())

    related.show_row(_non_ai_row("cut1", cut_from="vid1"), [])

    assert _links(related._trims) == [("Trimmed from video", "vid1")]


def test_a_non_ai_video_points_at_each_other_version_of_it_under_alternate_version_of(
        make_related):
    versions = [_non_ai_row(name, version_group="video one")
                for name in ("first", "second", "third")]
    related = make_related(*versions, _non_ai_row("another", version_group="video two"),
                           _non_ai_row("elsewhere", version_group="video one",
                                       folder="sample clips"))

    related.show_row(versions[1], [])

    assert _links(related._versions) == [("Alternate version of", "first"),
                                         ("Alternate version of", "third")]


def test_a_non_ai_video_with_no_other_version_shows_nothing_under_alternate_version_of(
        make_related):
    alone = _non_ai_row("first", version_group="video one")
    related = make_related(alone, _non_ai_row("unrecorded"))

    related.show_row(alone, [])
    its_own = (_links(related._versions), related._versions.isHidden())
    related.show_row(_non_ai_row("unrecorded"), [])

    assert (its_own, _links(related._versions)) == (([], True), [])


def test_a_clip_cut_from_one_version_is_linked_with_every_version_of_that_video(make_related):
    versions = [_non_ai_row(name, version_group="video one") for name in ("first", "second")]
    clip = _non_ai_row("cut1", cut_from="first", folder="sample clips")
    related = make_related(*versions, clip)

    related.show_row(clip, [])
    full_videos = _links(related._trims)
    clips_of = {}
    for version in versions:
        related.show_row(version, [])
        clips_of[version["prompt_id"]] = _links(related._trims)

    assert (full_videos, clips_of) == (
        [("Full video", "first"), ("Full video", "second")],
        {"first": [("Clip", "cut1")], "second": [("Clip", "cut1")]})


def test_a_non_ai_full_video_points_at_each_clip_under_the_words_the_shared_settings_give(
        make_related, monkeypatch, tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({**haglio_settings.EXAMPLE, "non_ai_clip_heading": "Sample cut"}),
                        encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(settings))
    related = make_related(_non_ai_row("cut1", cut_from="full1"),
                           _non_ai_row("cut2", cut_from="full1"))

    related.show_row(_non_ai_row("full1"), [])

    assert _links(related._trims) == [("Sample cut", "cut1"), ("Sample cut", "cut2")]


def test_a_flick_and_the_non_ai_full_video_it_was_cut_from_point_at_each_other_as_any_flick_and_video_do(
        make_related, monkeypatch):
    monkeypatch.setattr(related_media, "item_words", lambda item_type: (item_type.value, f"{item_type.value}s"))
    full, flick = _non_ai_row("full1"), _non_ai_row("flick1", cut_from="full1", folder="genaumacher")
    related = make_related(full, flick)

    related.show_row(full, [])
    from_the_full_video = _links(related._trims)
    related.show_row(flick, [])

    assert (from_the_full_video, _links(related._trims)) == (
        [("Trimmed into flick", "flick1")], [("Trimmed from video", "full1")])


def test_where_the_shared_settings_give_no_words_a_non_ai_clip_is_headed_clip(make_related):
    related = make_related(_non_ai_row("cut1", cut_from="full1"))

    related.show_row(_non_ai_row("full1"), [])

    assert _links(related._trims) == [("Clip", "cut1")]


def test_a_cut_does_not_point_past_its_clip_at_that_clip_s_start_frame(make_related):
    video = _video_row()
    related = make_related(video)

    related.show_row(_trim_row(), [_image_row()])

    assert source_tile(related)._prompt_id == "vid1"


def test_a_cut_whose_clip_is_gone_falls_back_to_the_start_frame(make_related):
    related = make_related()

    related.show_row(_trim_row(trimmed_from="deleted"), [_image_row()])

    assert source_tile(related)._prompt_id == "img1"
    assert source_tile(related)._item_type_icon.item_type == "image"


def test_a_cut_whose_video_is_in_the_trash_still_points_back_at_the_video(make_related):
    related = make_related(held=[_video_row()])

    related.show_row(_trim_row(), [_image_row()])

    assert source_tile(related)._prompt_id == "vid1"
    assert source_tile(related).heading == "Trimmed from video"


def test_a_video_whose_start_image_is_in_the_trash_still_points_back_at_it(make_related):
    related = make_related(held=[_image_row()])

    related.show_row(_video_row(), [])

    assert not source_tile(related).isHidden()
    assert source_tile(related)._prompt_id == "img1"
    assert source_tile(related).heading == "Animated from"


def test_a_click_on_the_source_tile_names_the_item_it_points_at(related):
    image = _image_row()
    related.show_row(_video_row(), [image])
    named = []
    related.link_clicked.connect(appending_to(named))

    source_tile(related).activated.emit("img1")

    assert named == ["img1"]


def test_a_row_built_from_nothing_shows_no_sources(make_related):
    related = make_related(_video_row("vid0"))
    related.show_row(_combined_row(), [_image_row()])

    related.show_row(_image_row(), [_image_row()])

    assert no_sources(related)


def test_clearing_takes_the_source_section_down(make_related):
    related = make_related(_video_row("vid0"))
    related.show_row(_combined_row(), [_image_row()])

    related.clear()

    assert no_sources(related)


def test_the_source_video_sits_beside_the_source_image(make_related, qtbot):
    related = make_related(_video_row("vid0"))
    related.show_row(_combined_row(), [_image_row()])
    related.resize(800, 600)
    with qtbot.waitExposed(related):
        related.show()

    image, video = source_tile(related).geometry(), settings_tile(related).geometry()
    assert video.top() == image.top()
    assert video.left() > image.right()


def test_a_click_on_the_source_video_names_that_video(make_related):
    related = make_related(_video_row("vid0"))
    related.show_row(_combined_row(), [_image_row()])
    named = []
    related.link_clicked.connect(appending_to(named))

    settings_tile(related).activated.emit("vid0")

    assert named == ["vid0"]


def test_showing_the_next_row_takes_the_last_one_s_answers_away(related):
    image = _image_row()
    related.show_row(_video_row(), [image])
    assert not source_tile(related).isHidden()

    related.show_row(image, [image])

    assert source_tile(related).isHidden()


def test_clearing_puts_both_links_down(make_related):
    image = _image_row()
    related = make_related(_video_row())
    related.show_row(image, [image])

    related.clear()

    assert source_tile(related).isHidden()
    assert _animated(related) == []


def test_clearing_puts_the_source_video_down_too(make_related):
    related = make_related(_video_row("vid0"))
    related.show_row(_combined_row(), [_image_row()])

    related.clear()

    assert settings_tile(related).isHidden()


def test_the_next_row_with_no_source_video_takes_that_link_away(make_related):
    related = make_related(_video_row("vid0"))
    related.show_row(_combined_row(), [_image_row()])

    related.show_row(_video_row(), [_image_row()])

    assert settings_tile(related).isHidden()


def test_a_source_video_deleted_for_good_leaves_no_link_to_it(related):
    related.show_row(_combined_row(source_video="deleted"), [_image_row()])

    assert settings_tile(related).isHidden()
    assert source_tile(related)._prompt_id == "img1"


def test_a_source_video_in_the_trash_keeps_its_link(make_related):
    related = make_related(held=[_video_row("vid0")])

    related.show_row(_combined_row(), [_image_row()])

    assert not settings_tile(related).isHidden()
    assert settings_tile(related)._prompt_id == "vid0"


def test_an_image_lists_every_video_it_was_animated_into_however_many(make_related):
    image = _image_row()
    videos = [_video_row(f"vid{n}") for n in range(20)]
    related = make_related(*videos)

    related.show_row(image, [image])

    assert _animated(related) == [f"vid{n}" for n in range(20)]


def test_a_row_with_no_source_video_looks_none_up(related):
    related.show_row(_video_row(), [_image_row()])

    assert related.looked_up == []


@pytest.mark.parametrize("shown", [_image_row(), _video_row()], ids=["image", "video"])
def test_a_showing_asks_for_the_library_s_videos_once(make_related, shown):
    related = make_related(_video_row())

    related.show_row(shown, [_image_row()])

    assert len(related.asks) == 1


def test_an_image_s_animations_read_animated_in(make_related):
    image = _image_row()
    related = make_related(_video_row())

    related.show_row(image, [image])

    assert _links(related._animations) == [("Animated into", "vid1")]


def _two_frames(path):
    frames = [Image.new("RGB", (16, 12), (i * 60, 0, 0)) for i in range(2)]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=80, loop=0)
    return str(path)


def test_a_linked_video_plays_its_animated_thumbnail(make_related, tmp_path):
    image = _image_row()
    related = make_related(_video_row(), movies={"vid1": _two_frames(tmp_path / "vid1.gif")})

    related.show_row(image, [image])

    (tile,) = related._animations.findChildren(SourceTile)
    assert tile._thumb.movie() is not None


def _red_frames(path):
    frames = [Image.new("RGB", (16, 12), (220, 20 + i * 10, 20)) for i in range(2)]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=80, loop=0)
    return str(path)


def _color_at_middle(tile):
    return tile._thumb.pixmap().toImage().pixelColor(8, 6)


def test_the_video_whose_settings_were_used_plays_drained_of_color(make_related, tmp_path):
    related = make_related(_video_row("vid0"), movies={"vid0": _red_frames(tmp_path / "vid0.gif")})

    related.show_row(_combined_row(), [_image_row()])

    shown = _color_at_middle(settings_tile(related))
    assert what_plays_in(settings_tile(related)._thumb) is not None
    assert shown.red() == shown.green() == shown.blue()


def test_a_video_made_with_this_ones_settings_plays_in_color(make_related, tmp_path):
    related = make_related(_combined_row(), movies={"made1": _red_frames(tmp_path / "made1.gif")})

    related.show_row(_video_row("vid0"), [_image_row()])

    (tile,) = settings_used_for_tiles(related)
    assert tile._thumb.movie() is not None


def test_the_tiles_in_a_row_stand_a_wide_gap_apart(make_related, qtbot):
    image = _image_row()
    related = make_related(_video_row("vid1"), _video_row("vid2"))
    related.resize(800, 400)
    with qtbot.waitExposed(related):
        related.show()
    related.show_row(image, [image])
    related._animations.layout().activate()

    left, right = sorted((tile.geometry() for tile in related._animations.findChildren(SourceTile)),
                         key=lambda box: box.x())
    assert right.x() - (left.x() + left.width()) == GAP_DIALOG


def test_showing_another_item_reads_the_files_of_no_other_item_again(make_related, monkeypatch):
    images = [_image_row("img1"), _image_row("img2", "sdxl_t2i_img2.png")]
    trash = [_image_row("img3", "sdxl_t2i_img3.png"), _video_row("vid3", "sdxl_t2i_img3.png")]
    videos = [_video_row("vid1"), _video_row("vid2", "sdxl_t2i_img2.png")]
    related = make_related(*videos, held=trash)
    related.show_row(videos[0], images)
    read = []
    monkeypatch.setattr(source_image, "frame_names_of",
                        lambda files, real=source_image.frame_names_of: read.append(files) or real(files))

    related.show_row(videos[1], images)

    assert read == []


def _with_a_person_added(prompt_id="added1", input_image="sdxl_t2i_img1.png"):
    return {**_image_row(prompt_id, f"krea2_add_person_{prompt_id}.png"),
            "workflow_name": "krea2_add_person",
            "params_json": json.dumps({"input_image": input_image})}


def test_an_image_with_a_person_added_and_the_image_it_was_made_from_link_to_each_other(related):
    before, after = _image_row(), _with_a_person_added()

    related.show_row(after, [before, after])
    assert _links(related._animations) == [("Person added to", "img1")]

    related.show_row(before, [before, after])
    assert _links(related._animations) == [("Person added in", "added1")]


def test_an_image_with_a_person_added_to_a_videos_frame_links_to_that_video(make_related):
    video = _video_row(input_image="")
    frame = {**_image_row("frame1", "vid1 frame 3.jpg"), "source": GenerationSource.STARTING_FRAME}
    after = _with_a_person_added(input_image="vid1 frame 3.jpg")
    related = make_related(video)

    related.show_row(after, [frame, after])
    assert _links(related._animations) == [("Person added to a frame of", "vid1")]

    related.show_row(video, [frame, after])
    assert _links(related._animations) == [("Person added to a frame in", "added1")]


def _still_being_made(row, status="running"):
    return {**row, "status": status, "output_files": None, "thumbnail_path": None}


@pytest.mark.parametrize("status", ["running", "pending"])
def test_an_image_lists_a_video_still_being_made_from_it(make_related, status):
    image = _image_row()
    related = make_related(_video_row("vid1"), _still_being_made(_video_row("vid2"), status))

    related.show_row(image, [image])

    assert _animated(related) == ["vid1", "vid2"]


def _in_flight(prompt_id, status="running", **more):
    return InFlightItem(key=prompt_id, caption="wan22_i2v", reading=RunReading(status=status),
                        reveal=lambda: None, item_type=ItemType.VIDEO, **more)


def _only_tile(section):
    [tile] = [tile for tile in section.findChildren(SourceTile) if not tile.isHidden()]
    return tile


def test_a_run_that_failed_is_no_link(make_related):
    failed = {**_still_being_made(_video_row("vid1")), "status": "error"}
    related = make_related(failed, requests=[_request("vid1", "img1", "slower")])

    related.show_row(_image_row(), [_image_row()])

    assert _animated(related) == []
    assert _links(related._requests) == []


def test_a_run_going_to_trash_is_no_link(make_related):
    going = {**_still_being_made(_video_row("vid1")), "trash_requested_at": "2026-01-02 03:06:07"}
    related = make_related(going)

    related.show_row(_image_row(), [_image_row()])

    assert _animated(related) == []


def test_an_item_being_made_from_a_request_is_drawn_as_one_being_made(make_related):
    related = make_related(_still_being_made(_video_row("vid2"), "pending"), rows=[_image_row()],
                           requests=[_request("vid2", "img1", "slower")])

    related.show_row(_image_row(), [_image_row()])

    assert _links(related._requests) == [("Requested into", "vid2")]
    assert _only_tile(related._requests).run.scrim.text() == "Queued…"


def test_a_link_being_made_follows_its_job(make_related):
    canceled = []
    related = make_related(_still_being_made(_video_row("vid2")))
    related.show_row(_image_row(), [_image_row()])
    tile = _only_tile(related._animations)
    assert tile.run.scrim.text() == "Generating…"

    related.note_in_flight({"vid2": _in_flight("vid2", "queued", cancel=lambda: canceled.append(1))})

    assert _only_tile(related._animations) is tile
    assert tile.run.scrim.text() == "Queued…"
    tile.run.bar.clicked.emit()
    assert canceled == [1]


def test_a_job_already_known_draws_the_links_shown_after_it(make_related):
    related = make_related(_still_being_made(_video_row("vid2")))
    related.note_in_flight({"vid2": _in_flight("vid2", "queued")})

    related.show_row(_image_row(), [_image_row()])

    assert _only_tile(related._animations).run.scrim.text() == "Queued…"


def test_a_link_already_made_shows_no_run(make_related):
    related = make_related(_video_row("vid1"))

    related.show_row(_image_row(), [_image_row()])

    assert _only_tile(related._animations).run is None


def test_the_run_stays_inside_the_links_thumbnail(make_related):
    related = make_related(_still_being_made(_video_row("vid2")))
    related.show_row(_image_row(), [_image_row()])
    tile = _only_tile(related._animations)

    inside = tile._thumb.rect().adjusted(2, 2, -2, -2)
    scrim, bar = tile.run.scrim, tile.run.bar
    assert scrim.geometry() == inside
    assert inside.contains(bar.geometry())


def test_links_that_have_not_changed_keep_their_tiles(make_related):
    related = make_related(_video_row("vid1"))
    related.show_row(_image_row(), [_image_row()])
    tile = _only_tile(related._animations)

    related.reread([_image_row()])

    assert _only_tile(related._animations) is tile


def test_a_link_that_finished_becomes_the_item_made(make_related):
    videos = {"now": (_still_being_made(_video_row("vid2")),)}
    related = make_related(video_rows=lambda: videos["now"])
    related.show_row(_image_row(), [_image_row()])

    videos["now"] = (_video_row("vid2"),)
    related.reread([_image_row()])

    assert _only_tile(related._animations).run is None


def test_nothing_is_reread_once_the_links_are_cleared(make_related):
    related = make_related(_video_row("vid1"))
    related.show_row(_image_row(), [_image_row()])
    related.clear()

    related.reread([_image_row()])

    assert _animated(related) == []


def test_a_links_thumbnail_is_small_so_its_run_is_told_in_the_captions_letters(make_related):
    related = make_related(_still_being_made(_video_row("vid2")))

    related.show_row(_image_row(), [_image_row()])

    said_in = _only_tile(related._animations).run.scrim.font()
    assert said_in.pointSizeF() == caption_font().pointSizeF()
