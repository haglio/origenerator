from __future__ import annotations

from dataclasses import dataclass

from origenerator.gui.slideshow_pass import playlist_item, rotated_onto
from origenerator.media import MediaType
from tests.funscript_files import script_a_video
from tests.library_items import item_place


@dataclass
class _Slide:
    prompt_id: str | None


def test_the_pass_is_turned_so_the_slide_on_screen_leads_and_the_order_is_otherwise_kept():
    a, b, c, d = _Slide("a"), _Slide("b"), _Slide("c"), _Slide("d")

    assert rotated_onto([a, b, c, d], c) == [c, d, a, b]


def test_the_slide_on_screen_is_found_by_its_generation_when_the_set_holds_another_copy_of_it():
    items = [_Slide("a"), _Slide("b"), _Slide("c")]

    assert rotated_onto(items, _Slide("b")) == [items[1], items[2], items[0]]


def test_a_pass_with_nothing_on_screen_or_without_the_slide_on_screen_is_left_alone():
    items = [_Slide("a"), _Slide(None), _Slide("c")]

    assert rotated_onto(items, None) is items
    assert rotated_onto(items, _Slide("z")) is items
    assert rotated_onto(items, _Slide(None)) is items


def test_an_enhanced_video_from_a_site_plays_with_the_script_of_its_item(tmp_path):
    enhanced = item_place(tmp_path, "enhanced", "video one_topaz.mp4", category="external_site")
    script = script_a_video(enhanced)

    assert playlist_item(enhanced, MediaType.VIDEO).funscript == script
