from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from app_support import haglio_settings
from app_support.site_pages import fill_script
from PySide6.QtCore import QObject, Signal

from origenerator import config, site_items, sites
from origenerator.display_names import shown_name
from origenerator.gui.off_thread import run_off_thread
from origenerator.media import MediaType
from origenerator.output_places import OutputFolders
from origenerator.site_chrome import SiteChrome, chrome_here
from origenerator.site_download import downloaded
from origenerator.site_generation import (
    CHROME_FAILED,
    NEVER_ANSWERED,
    TOO_FEW_TOKENS,
    WINDOW_CLOSED,
    Made,
    Site,
    SiteRefused,
)
from origenerator.workflows.outside import outside_workflow

logger = logging.getLogger(__name__)

NOT_DOWNLOADED = "not downloaded"
NOT_SET_UP = "not set up"
NO_START_IMAGE = "no start image"
START_IMAGE_NOT_NAMED = "start image not named"

_WHY = {
    NEVER_ANSWERED: "the site never answered",
    WINDOW_CLOSED: "its window was closed before anyone signed in",
    CHROME_FAILED: "Chrome did not start, or stopped answering",
    NOT_DOWNLOADED: "the {item} it made could not be downloaded",
    NOT_SET_UP: "Chrome or Fun Time's script for the site's page is missing on this computer",
    TOO_FEW_TOKENS: "{site} has too few tokens for that Quality",
    NO_START_IMAGE: "the image this video starts from was not made on {site}",
    START_IMAGE_NOT_NAMED: "the image {site} made to start it from could not be opened on its video page",
}


_ON_THIS_COMPUTERS_SIDE = {CHROME_FAILED, NOT_DOWNLOADED, NOT_SET_UP, START_IMAGE_NOT_NAMED}


def a_session_can_work_on(reason: str) -> bool:
    return reason in _ON_THIS_COMPUTERS_SIDE


def why_in_words(site: str, made: MediaType, reason: str) -> str:
    name = shown_name(site)
    if reason in _WHY:
        return f"{name} did not make the {made}: {_WHY[reason].format(site=name, item=made)}."
    return f"{name} did not make the {made}. {name} said: {reason}"


@dataclass(frozen=True)
class _Asked:
    key: str
    prompt_id: str
    site: str
    made: MediaType
    params: dict
    starts_from_an_image: bool = False
    start_image: dict | None = None


@dataclass(frozen=True)
class _Ended:
    made: tuple[Made, bytes] | None = None
    start_image: tuple[Made, bytes] | None = None
    refused: SiteRefused | None = None


class _NothingToMakeItWith:
    def make(self, _address: str, *, asked: str = "") -> Made:
        raise SiteRefused(NOT_SET_UP)

    def close(self) -> None:
        pass


def the_site_here():
    chrome = chrome_here()
    script = fill_script([root / "fun_time" for root in haglio_settings.project_roots()])
    if chrome is None or script is None:
        return _NothingToMakeItWith()
    return Site(SiteChrome(config.LIBRARY_STATE_DIR / "site_chrome", chrome),
                lambda: script.read_text(encoding="utf-8"))


def _off_the_window_thread(work, done, *, owner) -> None:
    run_off_thread(work, done, owner=owner, waits_long=True)


class SiteGenerations(QObject):
    finished = Signal(str, str, str)
    failed = Signal(str, str, bool)

    def __init__(self, db, folders: OutputFolders, parent=None, *,
                 site: Callable = the_site_here, download: Callable[[str], bytes] = downloaded,
                 run_off: Callable = _off_the_window_thread):
        super().__init__(parent)
        self._db, self._folders = db, folders
        self._site_here, self._download, self._run_off = site, download, run_off
        self._site = None
        self._waiting: list[_Asked] = []
        self._making: str | None = None

    def start_batch(self, key: str, workflow, batch: list[dict]) -> list[str]:
        from_an_image = workflow.starts_from_an_image()
        started = [site_items.begin(self._db, workflow.name, params) for params in batch]
        self._waiting.extend(
            _Asked(key, prompt_id, workflow.source, workflow.output_type, params, from_an_image,
                   site_items.settings_of_its_start_image(self._db, workflow.source, params)
                   if from_an_image else None)
            for prompt_id, params in zip(started, batch, strict=True))
        self._make_the_next()
        return started

    def making(self) -> set[str]:
        return {asked.prompt_id for asked in self._waiting} | (
            {self._making} if self._making else set())

    def close(self) -> None:
        self._waiting.clear()
        if self._site is not None:
            self._site.close()

    def _make_the_next(self) -> None:
        if self._making or not self._waiting:
            return
        asked = self._waiting.pop(0)
        self._making = asked.prompt_id
        if self._site is None:
            self._site = self._site_here()
        self._run_off(lambda: self._made_for(asked), lambda ended: self._ended(asked, ended),
                      owner=self)

    def _made_for(self, asked: _Asked) -> _Ended:
        start_image = None
        try:
            if not asked.starts_from_an_image:
                return _Ended(self._made_at(sites.address_asking_for(
                    asked.site, asked.made, asked.params)))
            if asked.start_image is None:
                raise SiteRefused(NO_START_IMAGE)
            start_image = self._made_at(sites.address_asking_for(
                asked.site, MediaType.IMAGE, asked.start_image))
            where = sites.asking_for_a_video_from(asked.site, start_image[0].address, asked.params)
            if where is None:
                raise SiteRefused(START_IMAGE_NOT_NAMED)
            address, asked_of_the_page = where
            return _Ended(self._made_at(address, asked=asked_of_the_page), start_image)
        except SiteRefused as refused:
            return _Ended(start_image=start_image, refused=refused)
        except OSError as failed:
            logger.warning("What a site made could not be downloaded or read: %r", failed)
            return _Ended(start_image=start_image, refused=SiteRefused(NOT_DOWNLOADED))
        finally:
            if not self._waiting:
                self._site.close()

    def _made_at(self, address: str, *, asked: str = "") -> tuple[Made, bytes]:
        made = self._site.make(address, asked=asked)
        sent = self._download(made.address)
        site_items.kind_of(sent)
        return made, sent

    def _ended(self, asked: _Asked, ended: _Ended) -> None:
        self._making = None
        if ended.start_image is not None:
            self._file_the_start_image(asked, ended.start_image)
        if ended.refused is not None:
            reason = ended.refused.reason
            logger.info("%s made no %s: %s", asked.site, asked.made,
                        reason if reason in _WHY else "it said why in its own words")
            site_items.give_up(self._db, asked.prompt_id, reason)
            self.failed.emit(asked.key, why_in_words(asked.site, asked.made, reason),
                             a_session_can_work_on(reason))
        elif site_items.take_in(self._db, asked.prompt_id, *ended.made, self._folders):
            self.finished.emit(asked.key, asked.prompt_id, asked.prompt_id)
        self._make_the_next()

    def _file_the_start_image(self, asked: _Asked, start_image: tuple[Made, bytes]) -> None:
        image_id = site_items.begin(
            self._db, outside_workflow(asked.site, MediaType.IMAGE), asked.start_image)
        if site_items.take_in(self._db, image_id, *start_image, self._folders):
            site_items.start_from(self._db, asked.prompt_id, image_id)
