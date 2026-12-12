from __future__ import annotations

import pytest
from shared_ui.colors import BLUE_LIGHT
from shared_ui.icons import inline_icon

from origenerator.gallery.collection import ENHANCED_KEY, Glyph, collection
from origenerator.gui.generation_job import JobState
from origenerator.gui.inflight import (
    InFlightItem,
    RunReading,
    around_the_foreign_jobs,
    cancel_tooltip,
    clear_queue_tooltip,
    foreign_jobs_tooltip,
    foreign_queue_text,
    leading_job,
    queue_lead_mark,
    queue_lead_text,
    queue_lead_tooltip,
    queue_wait_text,
    seconds_until_start,
    starting_row_text,
    stop_populate_text,
    stop_populate_tooltip,
)
from origenerator.gui.lit_foreign_jobs import lit_foreign_jobs
from origenerator.media import ItemType, icon_name
from tests.foreign_jobs import job_names


def _item(**over) -> InFlightItem:
    fields = {"key": "p1", "caption": "Alpha Workflow \u203a a cat",
                  "reading": RunReading(status=JobState.QUEUED, typical_seconds=120.0),
                  "reveal": lambda: None}
    fields.update(over)
    return InFlightItem(**fields)


def test_the_first_job_leads_the_left_part_unless_another_apps_jobs_are_ahead_of_it():
    ours = _item()
    assert leading_job([ours, _item(key="p2")]) is ours
    assert leading_job([_item(foreign_ahead=job_names(1)), _item(key="p2")]) is None
    assert leading_job([]) is None


def test_the_price_comes_first_because_that_is_what_a_wait_is_added_up_out_of():
    assert queue_lead_text(_item()).startswith("~2 min")


@pytest.mark.parametrize(("kind", "made"), [
    ("Image", ItemType.IMAGE), ("Video", ItemType.VIDEO), ("Flick", ItemType.FLICK)])
def test_a_row_making_an_item_starts_with_that_items_icon_in_place_of_its_word(kind, made):
    item = _item(job_kind=kind)
    assert queue_lead_mark(item) == Glyph(icon_name(made)), (
        "the user asked for the row to start with the icon the gallery gives the item it makes, "
        "rather than its word (2026-12-08)")
    assert queue_lead_text(item) == "~2 min"


def test_an_enhancement_starts_with_the_enhanced_folders_plus_in_place_of_its_word():
    item = _item(job_kind="Enhance")
    assert queue_lead_mark(item) == collection(ENHANCED_KEY).glyph, (
        "the user asked for an enhancement's row to wear the plus his Enhancements "
        "wear everywhere else (2026-12-09)")
    assert queue_lead_text(item) == "~2 min"


def test_a_training_keeps_its_word_and_has_no_icon():
    item = _item(job_kind="Training")
    assert queue_lead_mark(item) is None
    assert queue_lead_text(item) == "~2 min · Training"
    assert queue_lead_mark(_item(job_kind="")) is None
    assert queue_lead_text(_item(job_kind="")) == "~2 min"


def test_the_action_follows_the_price_so_two_runs_on_one_image_read_apart():
    assert queue_lead_text(_item(job_kind="Video", action="alpha")) == "~2 min · alpha"


def test_the_two_marks_at_the_end_are_only_ever_added():
    plain = queue_lead_text(_item(job_kind="Image"))
    assert plain == "~2 min"
    assert queue_lead_text(_item(job_kind="Image", populating=True)) == plain + " · Populate", (
        "a job nobody typed a prompt for is the kind that piles up unnoticed, so its row says "
        "where it came from")
    assert queue_lead_text(_item(job_kind="Image", requested=True)) == plain + " · Request", (
        "a request is the one kind of job the user launched without looking at a form, so it is "
        "easy not to recognize later")
    assert queue_lead_text(_item(job_kind="Image", populating=True, requested=True)) == (
        plain + " · Populate · Request")
    assert queue_lead_text(_item(job_kind="Image", batch_modified=True)) == plain + " · Modify batch", (
        "a folder's Modify batch is a job nobody typed a prompt for too: it queues a run per "
        "image at once, so its row says where it came from")


def test_a_row_not_sent_yet_says_so_before_anything_about_timing():
    assert queue_lead_tooltip(_item(starting=True)).splitlines()[0] == (
        "Not sent to ComfyUI yet — this row stands in until it is")


def test_a_workflow_with_no_earlier_runs_says_so_rather_than_guessing():
    item = _item(reading=RunReading(status=JobState.QUEUED, typical_seconds=None))
    assert queue_lead_tooltip(item).splitlines()[0] == "No timing data for this workflow yet"


def test_the_hover_expands_the_abbreviated_estimate():
    assert queue_lead_tooltip(_item()).splitlines()[0] == (
        "About 2 min on this workflow's recent runs")


@pytest.mark.parametrize(("kind", "line"), [
    ("Image", "An image"),
    ("Video", "A video made from a start image"),
    ("Enhance", "An enhancement of an image already made"),
])
def test_each_kind_of_work_is_spelled_out_on_hover(kind, line):
    assert line in queue_lead_tooltip(_item(job_kind=kind)).splitlines()


def test_a_workflow_this_build_has_no_template_for_contributes_no_line():
    lines = queue_lead_tooltip(_item(job_kind="")).splitlines()
    assert len(lines) == 1


def test_the_hover_names_who_asked_when_it_was_not_a_press_of_generate():
    lines = queue_lead_tooltip(_item(populating=True, requested=True,
                                     action="beta")).splitlines()
    assert lines[1:] == [
        "The “beta” action, picked in Combine",
        "Queued by its folder's Populate",
        "Queued by a request",
    ]


def test_the_hover_says_a_run_came_from_its_folders_modify_batch_batch():
    lines = queue_lead_tooltip(_item(batch_modified=True)).splitlines()
    assert lines[1:] == ["Queued by its folder's Modify batch (all seeds)"]


def test_a_run_is_rendering_only_while_comfyui_is_working_on_it():
    assert RunReading(status=JobState.RUNNING).rendering is True
    assert RunReading(status=JobState.QUEUED).rendering is False


def test_a_run_still_waiting_reports_no_bars_because_it_has_nothing_to_report():
    waiting = RunReading(status=JobState.QUEUED, progress=(3, 20), pass_progress=(1, 2))
    assert waiting.bars() == (None, None)


def test_a_running_run_reports_both_its_counts():
    running = RunReading(status=JobState.RUNNING, progress=(3, 20), pass_progress=(1, 2))
    assert running.bars() == ((3, 20), (1, 2))


def test_the_line_over_the_bar_names_what_the_app_is_doing():
    running = RunReading(status=JobState.RUNNING, progress=(5, 20), stage="Upscale")
    assert "Upscale" in running.caption()


def test_the_cancel_hover_says_which_of_the_two_the_press_will_do():
    assert cancel_tooltip(populating=False) == "Cancel this generation"
    assert cancel_tooltip(populating=True) == (
        "Throw away this seed and start the next")


def test_the_menu_carries_the_act_the_button_has_no_room_for():
    assert stop_populate_text() == "Cancel and stop populating", (
        "it says Populate goes off too, a bigger step than throwing one seed away")
    assert stop_populate_tooltip() == (
        "Throw this run away and switch Populate off")


def test_a_wait_on_the_users_own_jobs_earns_no_line():
    assert queue_wait_text(None) is None, (
        "a line about a wait on the user's own jobs would send them hunting for jobs that are theirs")
    assert queue_wait_text(()) is None


def test_a_wait_on_another_app_counts_its_jobs_and_says_job_or_jobs():
    assert queue_wait_text(("backfill audio",)) == "Waiting on 1 job from another app"
    assert queue_wait_text(("a", "b", None, "d")) == "Waiting on 4 jobs from another app"


def test_a_video_waiting_out_the_minute_after_an_image_counts_down_to_its_start():
    assert queue_wait_text(None, starts_at=1042.3, now=lambda: 1000.0) == "Starts in 0:43"


def test_a_start_already_due_says_nothing_rather_than_count_past_it():
    assert queue_wait_text(None, starts_at=1000.0, now=lambda: 1000.5) is None


def test_clear_says_how_many_of_another_apps_jobs_it_drops():
    assert clear_queue_tooltip(1) == "Drop the 1 job another app has queued on ComfyUI"
    assert clear_queue_tooltip(3) == "Drop the 3 jobs another app has queued on ComfyUI"


def test_a_start_still_to_come_is_counted_down_and_one_already_due_is_not():
    assert seconds_until_start(1042.0, now=lambda: 1000.0) == 42.0
    assert seconds_until_start(1000.0, now=lambda: 1000.5) is None
    assert seconds_until_start(None) is None


def test_a_row_that_is_not_a_job_yet_says_it_is_not_in_the_line():
    assert starting_row_text(starting=True) == "Starting…"
    assert starting_row_text(starting=False) is None


def test_the_line_to_read_before_pressing_generate_counts_the_foreign_queue():
    assert foreign_queue_text(()) is None
    assert foreign_queue_text(("backfill audio",)) == "1 job from another app is queued on ComfyUI", (
        "ComfyUI is shared, and can hold work this session never launched")
    assert foreign_queue_text(("a",) * 6) == "6 jobs from another app are queued on ComfyUI"


def test_hovering_over_the_other_apps_jobs_lists_each_one_by_its_name():
    assert foreign_jobs_tooltip(("backfill audio", None, 'Demo for "new I2V workflow"')) == (
        'backfill audio\n(no name)\nDemo for "new I2V workflow"'), (
        "a job queued by a program older than names says so rather than vanishing from the list")


def test_only_the_words_for_the_other_apps_jobs_are_lit(qapp):
    said = foreign_queue_text(("backfill audio", None))

    assert around_the_foreign_jobs(said, ("backfill audio", None)) == (
        "", "2 jobs from another app", " are queued on ComfyUI")
    assert BLUE_LIGHT.name() in lit_foreign_jobs(said, ("backfill audio", None), icon=15)


def test_an_info_icon_follows_the_lit_words_to_say_they_answer_a_hover(qapp):
    lit = lit_foreign_jobs("1 job from another app is queued on ComfyUI", ("backfill audio",), icon=15)

    assert f"app&nbsp;{inline_icon('info', color=BLUE_LIGHT, size=15)}</span> is queued" in lit


def test_a_line_about_his_own_jobs_is_left_unlit():
    assert lit_foreign_jobs("Starts in 0:43", (), icon=15) == "Starts in 0:43"
