from __future__ import annotations

import pytest
from funestra.hud_title import LATEST_LABEL
from shared_ui.orientation import LANDSCAPE, PORTRAIT

from origenerator.gui.gallery_view import GalleryView
from tests.gallery_view_support import _row, database_of

_SIZES = {PORTRAIT: {"width": 832, "height": 1216}, LANDSCAPE: {"width": 1216, "height": 832}}
_THE_OTHER = {PORTRAIT: LANDSCAPE, LANDSCAPE: PORTRAIT}


@pytest.fixture
def opened_on(qtbot, monkeypatch, request):
    held = getattr(request, "param", (PORTRAIT, LANDSCAPE))
    rows = [_row(f"{orientation}-{n}", "sdxl_t2i", {**size, "positive_prompt": f"invented {n // 2}", "seed": n},
                 f"{orientation}{n}.png")
            for n in range(3) for orientation, size in _SIZES.items()
            if orientation in held]
    view = GalleryView(database_of(rows))
    qtbot.addWidget(view)
    view.refresh()
    director = view.slideshows
    monkeypatch.setattr(director, "items_of", lambda rows: [
        (f"{row['prompt_id']}.png", "image", row["prompt_id"], None) for row in rows])

    def open_on(orientation):
        return director.open_on_preview(("shown.png", "image"), f"{orientation}-0")

    return open_on


def _press_the_pair(slideshow, included: str) -> bool:
    return slideshow.shown.press(f"{slideshow.shown.hud_orientation}_orientation_{included}")


def _orientations_played(slideshow) -> set[str]:
    return {slide.prompt_id.partition("-")[0] for slide in slideshow._set.playlist.items}


@pytest.mark.parametrize("kept", [PORTRAIT, LANDSCAPE])
def test_a_slideshow_opened_on_one_item_plays_the_other_orientation_when_left_with_it(
        opened_on, kept):
    slideshow = opened_on(_THE_OTHER[kept])

    assert _press_the_pair(slideshow, kept)

    assert _orientations_played(slideshow) == {kept}
    assert not slideshow.locked
    slideshow.slideshow_step(1)
    assert slideshow.hud_orientations == (kept == PORTRAIT, kept == LANDSCAPE)
    assert _orientations_played(slideshow) == {kept}


@pytest.mark.parametrize("kept", [PORTRAIT, LANDSCAPE])
def test_the_nav_map_of_a_slideshow_left_with_one_orientation_names_the_neighbors_of_that_orientation(
        opened_on, kept):
    slideshow = opened_on(_THE_OTHER[kept])

    _press_the_pair(slideshow, kept)

    slideshow._set.playlist.jump_to(
        next(index for index, slide in enumerate(slideshow._set.playlist.items)
             if slide.prompt_id == f"{kept}-0"))
    assert {slide.prompt_id for slide in slideshow.hud_map().cells()} == {f"{kept}-0", f"{kept}-1"}


def test_turning_the_second_orientation_back_on_plays_both(opened_on):
    slideshow = opened_on(LANDSCAPE)
    _press_the_pair(slideshow, "portrait")

    _press_the_pair(slideshow, "both")

    assert slideshow.hud_orientations == (True, True)
    assert _orientations_played(slideshow) == {PORTRAIT, LANDSCAPE}


@pytest.mark.parametrize("opened_on", [(LANDSCAPE,)], indirect=True)
def test_an_orientation_the_gallery_holds_nothing_of_leaves_the_item_on_screen_locked(opened_on):
    slideshow = opened_on(LANDSCAPE)

    _press_the_pair(slideshow, PORTRAIT)

    assert _orientations_played(slideshow) == {LANDSCAPE}
    assert slideshow.locked


def test_a_slideshow_playing_latest_first_takes_the_other_orientation_latest_first(opened_on):
    slideshow = opened_on(LANDSCAPE)
    slideshow.reorder([("landscape-0.png", "image", "landscape-0", None)], order_label=LATEST_LABEL)

    _press_the_pair(slideshow, PORTRAIT)

    assert slideshow.hud_order_label == LATEST_LABEL
    assert _orientations_played(slideshow) == {PORTRAIT}
