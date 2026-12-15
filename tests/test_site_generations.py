from __future__ import annotations

import json
from urllib.parse import unquote

import pytest
from app_support import haglio_settings

from origenerator import site_items, sites
from origenerator.db import Database
from origenerator.gallery.output import input_image_reference
from origenerator.generation_state import GenerationStatus
from origenerator.gui.site_generations import (
    NO_START_IMAGE,
    NOT_DOWNLOADED,
    NOT_SET_UP,
    START_IMAGE_NOT_NAMED,
    SiteGenerations,
    a_session_can_work_on,
    why_in_words,
)
from origenerator.media import MediaType
from origenerator.output_places import OutputFolders
from origenerator.search import model_lora_heading
from origenerator.site_generation import (
    CHROME_FAILED,
    NEVER_ANSWERED,
    TOO_FEW_TOKENS,
    WINDOW_CLOSED,
    Made,
    Priced,
    SiteRefused,
)
from origenerator.site_prices import PricesOf
from origenerator.workflows import workflow_named
from origenerator.workflows.outside import VideoKind, outside_workflow
from tests.media_files import write_mp4
from tests.places_support import places_in
from tests.site_support import write_a_site_that_makes_videos_from_images
from tests.test_site_items import _webp

KEY = "made-up folder"
ASKED = {"positive_prompt": "a red apple", "quality": "Base"}
ALPHA = PricesOf("madeup", MediaType.IMAGE, "Alpha")


class FakeSite:
    def __init__(self, *answers, prices=None):
        self._answers = list(answers)
        self._prices = prices or {}
        self.asked: list[str] = []
        self.asked_of_the_page: list[str] = []
        self.priced: list[tuple[str, str]] = []
        self.closed = 0

    def price(self, address: str, quality: str) -> Priced:
        self.priced.append((address, quality))
        return self._prices.get(quality, Priced())

    def make(self, address: str, *, asked: str = "") -> Made:
        self.asked.append(address)
        self.asked_of_the_page.append(asked)
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self) -> None:
        self.closed += 1


class Later:
    def __init__(self):
        self.waiting: list = []

    def __call__(self, work, done, *, owner) -> None:
        self.waiting.append((work, done))

    def run_one(self) -> None:
        work, done = self.waiting.pop(0)
        done(work())


@pytest.fixture
def making(qapp, monkeypatch, tmp_path):
    written = tmp_path / "haglio_settings.json"
    written.write_text(json.dumps({**haglio_settings.example_inside(tmp_path), sites.SETTING: {
        "madeup": {"image": "https://example.com/create", "video": "https://example.com/video"}}}),
        encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(written))

    def build(site, download=lambda address: _webp()):
        db = Database(tmp_path / "test.db")
        folders = OutputFolders(places_in(tmp_path / "out"), tmp_path / "thumbs")
        later = Later()
        generations = SiteGenerations(db, folders, site=lambda: site, download=download,
                                      run_off=later)
        heard = {"finished": [], "failed": []}
        generations.finished.connect(lambda *said: heard["finished"].append(said))
        generations.failed.connect(lambda *said: heard["failed"].append(said))
        return generations, db, later, heard

    return build


def _its_images():
    return workflow_named(outside_workflow("madeup", MediaType.IMAGE))


def test_an_image_asked_of_a_site_is_made_off_the_windows_thread_and_filed(making):
    site = FakeSite(Made("https://example.com/a.webp", seed="5"))
    generations, db, later, heard = making(site)

    (prompt_id,) = generations.start_batch(KEY, _its_images(), [ASKED])

    assert db.get_generation(prompt_id)["status"] == GenerationStatus.RUNNING
    assert generations.making() == {prompt_id}
    later.run_one()
    assert db.get_generation(prompt_id)["status"] == GenerationStatus.COMPLETED
    assert heard == {"finished": [(KEY, prompt_id, prompt_id)], "failed": []}
    assert site.asked[0].startswith("https://example.com/create#ft=")
    assert generations.making() == set()


def test_several_images_are_made_one_after_another_and_the_chrome_closed_after_the_last(making):
    site = FakeSite(Made("https://example.com/a.webp"), Made("https://example.com/b.webp"))
    generations, _db, later, heard = making(site)

    first, second = generations.start_batch(KEY, _its_images(), [ASKED, ASKED])

    assert len(later.waiting) == 1
    later.run_one()
    assert site.closed == 0
    assert generations.making() == {second}
    later.run_one()
    assert site.closed == 1
    assert [said[1] for said in heard["finished"]] == [first, second]


def test_an_image_a_site_refuses_fails_with_the_reason_in_words(making):
    generations, db, later, heard = making(FakeSite(SiteRefused(NEVER_ANSWERED)))

    (prompt_id,) = generations.start_batch(KEY, _its_images(), [ASKED])
    later.run_one()

    assert db.get_generation(prompt_id)["status"] == GenerationStatus.ERROR
    assert heard["failed"] == [(KEY, "madeup did not make the image: the site never answered.", False)]


def test_an_image_that_cannot_be_downloaded_fails(making):
    def refuse(address):
        raise OSError("refused")

    generations, _db, later, heard = making(FakeSite(Made("https://example.com/a.webp")), refuse)

    generations.start_batch(KEY, _its_images(), [ASKED])
    later.run_one()

    assert heard["failed"] == [(KEY, why_in_words("madeup", MediaType.IMAGE, NOT_DOWNLOADED), True)]


def test_a_download_that_is_no_image_fails_before_anything_is_filed(making):
    generations, db, later, heard = making(FakeSite(Made("https://example.com/a.webp")),
                                           lambda address: b"<html>not found</html>")

    (prompt_id,) = generations.start_batch(KEY, _its_images(), [ASKED])
    later.run_one()

    assert heard["failed"] == [(KEY, why_in_words("madeup", MediaType.IMAGE, NOT_DOWNLOADED), True)]
    assert db.get_generation(prompt_id)["status"] == GenerationStatus.ERROR


def test_an_image_deleted_while_the_site_made_it_ends_without_a_word(making):
    generations, db, later, heard = making(FakeSite(Made("https://example.com/a.webp")))
    (prompt_id,) = generations.start_batch(KEY, _its_images(), [ASKED])
    db.delete_generation(prompt_id)

    later.run_one()

    assert heard == {"finished": [], "failed": []}


def test_closing_drops_what_waits_and_closes_the_chrome(making):
    site = FakeSite(Made("https://example.com/a.webp"))
    generations, _db, later, _heard = making(site)
    generations.start_batch(KEY, _its_images(), [ASKED, ASKED])

    generations.close()
    later.run_one()

    assert site.closed == 2
    assert later.waiting == []


def test_a_reason_the_site_gives_in_its_own_words_is_passed_on():
    assert why_in_words("madeup", MediaType.IMAGE, "Please revise what you asked for.") == (
        "madeup did not make the image. madeup said: Please revise what you asked for.")


def test_a_refusal_in_the_sites_own_words_is_no_failure_a_session_can_work_on(making):
    generations, _db, later, heard = making(FakeSite(SiteRefused("Please revise what you asked for.")))

    generations.start_batch(KEY, _its_images(), [ASKED])
    later.run_one()

    ((_key, _said, can_work_on_it),) = heard["failed"]
    assert not can_work_on_it


def test_only_a_failure_on_this_computers_side_is_one_a_session_can_work_on():
    assert [reason for reason in (NEVER_ANSWERED, WINDOW_CLOSED, CHROME_FAILED, NOT_DOWNLOADED,
                                  NOT_SET_UP, "Please revise what you asked for.")
            if a_session_can_work_on(reason)] == [CHROME_FAILED, NOT_DOWNLOADED, NOT_SET_UP]
    assert a_session_can_work_on(START_IMAGE_NOT_NAMED)
    assert not a_session_can_work_on(NO_START_IMAGE)


def test_what_a_site_said_is_never_written_to_the_log(making, caplog):
    said = "Please revise what you asked for, which named a made-up phrase."
    generations, db, later, heard = making(FakeSite(SiteRefused(said)))
    caplog.set_level("DEBUG")

    (prompt_id,) = generations.start_batch(KEY, _its_images(), [ASKED])
    later.run_one()

    assert said in heard["failed"][0][1]
    assert db.get_generation(prompt_id)["error_message"] == said
    assert "made-up phrase" not in caplog.text


def test_too_few_tokens_is_said_in_the_sites_name():
    assert why_in_words("madeup", MediaType.IMAGE, TOO_FEW_TOKENS) == (
        "madeup did not make the image: madeup has too few tokens for that Quality.")


def test_a_video_asked_of_a_site_is_asked_on_its_video_page_and_filed_as_a_video(making, tmp_path):
    site = FakeSite(Made("https://example.com/a.mp4"))
    sent = write_mp4(tmp_path / "sent.mp4").read_bytes()
    generations, db, later, heard = making(site, lambda address: sent)
    its_videos = workflow_named(outside_workflow("madeup", MediaType.VIDEO, VideoKind.TEXT_TO_VIDEO))

    (prompt_id,) = generations.start_batch(KEY, its_videos, [ASKED])
    later.run_one()

    assert site.asked[0].startswith("https://example.com/video#ft=")
    assert heard["finished"] == [(KEY, prompt_id, prompt_id)]
    assert db.get_generation(prompt_id)["output_files"].count(".mp4") == 1


def test_a_video_asked_for_with_site_actions_asks_the_site_for_them_and_lands_filed_by_them(
        making, tmp_path):
    site = FakeSite(Made("https://example.com/a.mp4"))
    sent = write_mp4(tmp_path / "sent.mp4").read_bytes()
    generations, db, later, _heard = making(site, lambda address: sent)
    its_videos = workflow_named(outside_workflow("madeup", MediaType.VIDEO, VideoKind.TEXT_TO_VIDEO))

    (prompt_id,) = generations.start_batch(
        KEY, its_videos, [{**ASKED, "site_action_1": "Spin", "site_action_2": "Bow"}])
    later.run_one()

    made = db.get_generation(prompt_id)
    asked = json.loads(unquote(site.asked[0].split("#ft=", 1)[1]))
    assert ["Action", "Bow, Spin"] in asked["settings"]
    assert (made["status"], made["action"]) == (GenerationStatus.COMPLETED, "Bow, Spin")
    assert model_lora_heading(made).endswith("Bow / Spin")


def test_a_video_a_site_did_not_make_is_called_a_video():
    assert why_in_words("madeup", MediaType.VIDEO, NEVER_ANSWERED) == (
        "madeup did not make the video: the site never answered.")


MADE_IMAGE_AT = "https://cdn.example.com/made/0a1b2c3d-1111-2222-3333-444455556666.webp"
THE_START_IMAGE = {"positive_prompt": "a green pear", "model": "Gamma", "quality": "Low", "seed": "11"}


def _videos_from_images():
    return workflow_named(outside_workflow("madeup", MediaType.VIDEO, VideoKind.IMAGE_TO_VIDEO))


def _images_of(db) -> list[dict]:
    return [row for row in db.list_generations()
            if row["workflow_name"] == outside_workflow("madeup", MediaType.IMAGE)]


@pytest.fixture
def making_from_an_image(making, monkeypatch, tmp_path):
    def build(site):
        sent = write_mp4(tmp_path / "sent.mp4").read_bytes()
        generations, db, later, heard = making(
            site, lambda address: sent if address.endswith(".mp4") else _webp())
        write_a_site_that_makes_videos_from_images(monkeypatch, tmp_path, "madeup")
        folders = OutputFolders(places_in(tmp_path / "out"), tmp_path / "thumbs")
        first = site_items.begin(db, outside_workflow("madeup", MediaType.IMAGE), THE_START_IMAGE)
        site_items.take_in(db, first, Made("https://example.com/first.webp"), _webp(), folders)
        asked = {"positive_prompt": "the pear rolls off the counter", "model": "Swift",
                 "quality": "Fine", "input_image": input_image_reference(db.get_generation(first))}
        return generations, db, later, heard, asked

    return build


def test_a_video_from_an_image_has_its_image_made_again_and_is_made_from_that(making_from_an_image):
    site = FakeSite(Made(MADE_IMAGE_AT, seed="11"), Made("https://example.com/a.mp4"))
    generations, db, later, heard, asked = making_from_an_image(site)

    (prompt_id,) = generations.start_batch(KEY, _videos_from_images(), [asked])
    later.run_one()

    assert site.asked[0].startswith("https://example.com/create#ft=")
    assert site.asked[1] == "https://example.com/video?from=0a1b2c3d-1111-2222-3333-444455556666"
    assert (site.asked_of_the_page[0], site.asked_of_the_page[1][:3]) == ("", "ft=")
    assert heard == {"finished": [(KEY, prompt_id, prompt_id)], "failed": []}
    first, again = sorted(_images_of(db), key=lambda row: row["completed_at"])
    assert json.loads(again["params_json"]) == THE_START_IMAGE
    video = db.get_generation(prompt_id)
    assert video["output_files"].count(".mp4") == 1
    assert json.loads(video["params_json"])["input_image"] == input_image_reference(again)
    assert input_image_reference(again) != input_image_reference(first)


def test_a_video_whose_start_image_no_site_made_is_not_asked_for(making_from_an_image):
    site = FakeSite()
    generations, _db, later, heard, asked = making_from_an_image(site)

    generations.start_batch(KEY, _videos_from_images(), [{**asked, "input_image": "a frame.png"}])
    later.run_one()

    assert site.asked == []
    assert heard["failed"] == [(KEY, why_in_words("madeup", MediaType.VIDEO, NO_START_IMAGE), False)]


def test_the_image_made_again_is_kept_when_the_site_then_refuses_the_video(making_from_an_image):
    site = FakeSite(Made(MADE_IMAGE_AT), SiteRefused(TOO_FEW_TOKENS))
    generations, db, later, heard, asked = making_from_an_image(site)

    (prompt_id,) = generations.start_batch(KEY, _videos_from_images(), [asked])
    later.run_one()

    assert len(_images_of(db)) == 2
    assert db.get_generation(prompt_id)["status"] == GenerationStatus.ERROR
    assert heard["failed"] == [(KEY, why_in_words("madeup", MediaType.VIDEO, TOO_FEW_TOKENS), False)]


def test_an_image_whose_address_does_not_name_it_cannot_start_the_video(making_from_an_image):
    site = FakeSite(Made("https://example.com/unnamed.webp"))
    generations, _db, later, heard, asked = making_from_an_image(site)

    generations.start_batch(KEY, _videos_from_images(), [asked])
    later.run_one()

    assert len(site.asked) == 1
    assert heard["failed"] == [
        (KEY, why_in_words("madeup", MediaType.VIDEO, START_IMAGE_NOT_NAMED), True)]


def test_how_a_sites_item_ended_is_logged_without_the_sites_own_words(making, caplog):
    generations, _db, later, _heard = making(FakeSite(SiteRefused(NEVER_ANSWERED)))
    caplog.set_level("INFO")

    generations.start_batch(KEY, _its_images(), [ASKED])
    later.run_one()

    assert "madeup made no image: never answered" in caplog.text


def test_a_forms_prices_are_read_off_the_windows_thread_and_kept(making):
    site = FakeSite(prices={"Low": Priced(1, 9), "Top": Priced(4, 9)})
    generations, _db, later, _heard = making(site)
    told = []
    generations.priced.connect(lambda: told.append(True))

    generations.ask_prices(ALPHA, ("Low", "Top"))
    later.run_one()

    assert generations.prices.costs(ALPHA) == {"Low": 1, "Top": 4}
    assert generations.prices.tokens_left("madeup") == 9
    assert [quality for _address, quality in site.priced] == ["Low", "Top"]
    assert told == [True]
    assert site.closed == 1


def test_prices_asked_while_an_item_is_being_made_are_read_once_it_is_made(making):
    site = FakeSite(Made("https://example.com/a.webp"), prices={"Top": Priced(4, 9)})
    generations, _db, later, _heard = making(site)

    generations.start_batch(KEY, _its_images(), [ASKED])
    generations.ask_prices(ALPHA, ("Top",))

    assert len(later.waiting) == 1
    later.run_one()
    assert site.priced == []
    later.run_one()
    assert generations.prices.costs(ALPHA) == {"Top": 4}


def test_prices_already_read_are_not_read_again(making):
    site = FakeSite(prices={"Top": Priced(4, 9)})
    generations, _db, later, _heard = making(site)
    generations.ask_prices(ALPHA, ("Top",))
    later.run_one()

    generations.ask_prices(ALPHA, ("Top",))
    generations.ask_prices(PricesOf("madeup", MediaType.IMAGE, "Beta"), ("Top",))
    generations.ask_prices(PricesOf("madeup", MediaType.IMAGE, "Beta"), ("Top",))

    assert len(later.waiting) == 1


def test_once_an_item_is_made_on_a_site_its_tokens_left_are_read_again(making):
    site = FakeSite(Made("https://example.com/a.webp"),
                       prices={"Low": Priced(1, 9), "Top": Priced(4, 9)})
    generations, _db, later, _heard = making(site)
    generations.ask_prices(ALPHA, ("Low", "Top"))
    later.run_one()
    generations.start_batch(KEY, _its_images(), [ASKED])
    later.run_one()
    site._prices = {"Low": Priced(1, 8)}

    later.run_one()

    assert generations.prices.tokens_left("madeup") == 8
    assert generations.prices.costs(ALPHA) == {"Low": 1, "Top": 4}
    assert [quality for _address, quality in site.priced] == ["Low", "Top", "Low"]


def test_a_site_forms_prices_are_asked_and_shown_through_the_sites_queue(making):
    site = FakeSite(prices={"Top": Priced(4, 9)})
    generations, _db, later, _heard = making(site)
    form = generations.prices_of_form(_its_images())
    shown = []
    form.when_priced(lambda: shown.append(True))

    form.ask("Alpha", "", ("Top",))
    later.run_one()

    assert (form.costs("Alpha", ""), form.tokens_left(), shown) == ({"Top": 4}, 9, [True])


def test_a_form_of_a_video_from_an_image_reads_no_prices_but_shows_the_tokens_left(making):
    site = FakeSite(prices={"Top": Priced(4, 9)})
    generations, _db, later, _heard = making(site)
    generations.ask_prices(ALPHA, ("Top",))
    later.run_one()
    form = generations.prices_of_form(workflow_named(
        outside_workflow("madeup", MediaType.VIDEO, VideoKind.IMAGE_TO_VIDEO)))

    form.ask("Swift", "5 seconds", ("Rough",))

    assert (later.waiting, form.costs("Swift", "5 seconds"), form.tokens_left()) == ([], {}, 9)
