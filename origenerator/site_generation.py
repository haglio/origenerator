from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass

from app_support.threading_utils import wait_until

from origenerator.site_chrome import ChromeRefused

logger = logging.getLogger(__name__)

SIGNED_OUT = "signed out"
NEVER_ANSWERED = "never answered"
WINDOW_CLOSED = "window closed"
CHROME_FAILED = "chrome failed"
TOO_FEW_TOKENS = "too few tokens"

LOADS_WITHIN_S = 60.0
ANSWERS_WITHIN_S = 900.0
LOOKS_FOR_A_SIGN_IN_EVERY_S = 1.0

ASKED_OF_THE_SCRIPT = "funTimeAsked"
THE_SCRIPTS_NOTE = "fun-time-note-host"

_NOWHERE = "about:blank"
_IS_NOWHERE = f"location.href === '{_NOWHERE}' && document.readyState === 'complete'"
_HAS_LOADED = "document.readyState === 'complete'"
_WHAT_IT_MADE = "JSON.stringify(window.funTimeMade || null)"
_IS_SIGNED_OUT = "window.funTimeSite ? window.funTimeSite.signedOut() : null"
_WHAT_IT_COSTS = """(() => {
  const note = document.getElementById("THE_SCRIPTS_NOTE");
  if (!note || !note.shadowRoot) return "null";
  const number = (shown) => {
    if (!shown) return null;
    const bare = shown.cloneNode(true);
    bare.querySelectorAll("svg,style").forEach((drawn) => drawn.remove());
    const digits = /\\d[\\d,.]*/.exec(bare.textContent || "");
    return digits ? parseInt(digits[0].replace(/[,.]/g, ""), 10) : null;
  };
  const generate = document.querySelector('button[aria-label="Generate video"]') ||
    [...document.querySelectorAll("button")].find((b) => /^GENERATE(\\s+[\\d,.]+)?$/i.test((b.innerText || "").trim()));
  return JSON.stringify({
    filled: [...note.shadowRoot.querySelectorAll(".row")].filter((row) => row.querySelector(".ok"))
      .map((row) => (row.querySelector(".v") || {}).textContent),
    costs: number(generate),
    left: number(document.querySelector('button[aria-label="Tokens"]')),
  });
})()""".replace("THE_SCRIPTS_NOTE", THE_SCRIPTS_NOTE)


@dataclass(frozen=True)
class Made:
    address: str
    seed: str = ""


@dataclass(frozen=True)
class Priced:
    costs: int | None = None
    tokens_left: int | None = None


class SiteRefused(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _filled(page, address: str, script: str, asked: str, until: Callable) -> None:
    page.go_to(_NOWHERE)
    until(lambda: page.read(_IS_NOWHERE), timeout=LOADS_WITHIN_S)
    page.go_to(address)
    until(lambda: page.read(_HAS_LOADED), timeout=LOADS_WITHIN_S)
    if asked:
        page.run(f"window.{ASKED_OF_THE_SCRIPT} = {json.dumps(asked)}")
    page.run(script)


def priced_on(page, address: str, script: str, quality: str, *,
              until: Callable = wait_until) -> Priced:
    _filled(page, address, script, "", until)
    said: list[dict] = []
    until(lambda: _has_answered(page, said, _WHAT_IT_COSTS), timeout=LOADS_WITHIN_S)
    answer = said[0]
    return Priced(costs=(answer.get("costs") or 0) if quality in answer.get("filled", ()) else None,
                  tokens_left=answer.get("left"))


def made_on(page, address: str, script: str, *, asked: str = "",
            until: Callable = wait_until) -> Made:
    try:
        _filled(page, address, script, asked, until)
        said: list[dict] = []
        until(lambda: _has_answered(page, said, _WHAT_IT_MADE), timeout=ANSWERS_WITHIN_S)
    except TimeoutError as late:
        raise SiteRefused(NEVER_ANSWERED) from late
    except (ChromeRefused, OSError) as failed:
        logger.warning("The Chrome for sites failed while a site made an item: %r", failed)
        raise SiteRefused(CHROME_FAILED) from failed
    answer = said[0]
    if answer.get("tooFewTokens"):
        raise SiteRefused(TOO_FEW_TOKENS)
    address = answer.get("image") or answer.get("video")
    if not address:
        raise SiteRefused(str(answer.get("refused") or NEVER_ANSWERED))
    return Made(address=str(address), seed=str(answer.get("seed") or ""))


def _has_answered(page, said: list[dict], expression: str) -> bool:
    answer = json.loads(page.read(expression) or "null")
    if answer is not None:
        said.append(answer)
    return answer is not None


class Site:
    def __init__(self, chrome, script: Callable[[], str], *, until: Callable = wait_until):
        self._chrome, self._script, self._until = chrome, script, until
        self._page = None

    def make(self, address: str, *, asked: str = "") -> Made:
        try:
            return self._made_unseen(address, asked)
        except SiteRefused as refused:
            if refused.reason != SIGNED_OUT:
                raise
        self._wait_for_a_sign_in(address.split("#", 1)[0])
        return self._made_unseen(address, asked)

    def price(self, address: str, quality: str) -> Priced:
        try:
            return priced_on(self._open_page(), address, self._script(), quality, until=self._until)
        except TimeoutError:
            return Priced()
        except (ChromeRefused, OSError) as failed:
            logger.warning("The Chrome for sites failed while it read a price: %r", failed)
            self.close()
            return Priced()

    def close(self) -> None:
        self._page = None
        self._chrome.close()

    def _open_page(self):
        if self._page is None:
            self._page = self._chrome.open()
        return self._page

    def _made_unseen(self, address: str, asked: str) -> Made:
        try:
            return made_on(self._open_page(), address, self._script(), asked=asked, until=self._until)
        except (ChromeRefused, OSError, TimeoutError) as failed:
            logger.warning("The Chrome for sites did not start: %r", failed)
            self.close()
            raise SiteRefused(CHROME_FAILED) from failed
        except SiteRefused as refused:
            if refused.reason == CHROME_FAILED:
                self.close()
            raise

    def _wait_for_a_sign_in(self, address: str) -> None:
        self.close()
        try:
            page = self._chrome.open(address, seen=True)
            self._until(lambda: self._has_signed_in(page), interval=LOOKS_FOR_A_SIGN_IN_EVERY_S)
        except (ChromeRefused, OSError, TimeoutError) as failed:
            raise SiteRefused(CHROME_FAILED) from failed
        finally:
            self.close()

    def _has_signed_in(self, page) -> bool:
        try:
            signed_out = page.read(_IS_SIGNED_OUT)
            if signed_out is None:
                page.run(self._script())
            return signed_out is False
        except Exception:
            if not self._chrome.is_open():
                raise SiteRefused(WINDOW_CLOSED) from None
            return False
