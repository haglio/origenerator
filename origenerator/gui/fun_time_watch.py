from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from app_support import origenerator_handoff as handoff
from app_support.bell import NewsListener, ring
from app_support.file_channel import publish_whole, read_whole, retried_while_held
from PySide6.QtCore import QObject, Signal

from origenerator.fun_time_mode import FunTimeSession, take_the_takeover

logger = logging.getLogger(__name__)

_HEARD = (handoff.OFFER, handoff.SHOWING, handoff.STARTING, handoff.SESSION, handoff.TAKEOVER)


class _Looked(NamedTuple):
    starting: bool
    claimed: bool
    session: FunTimeSession | None


class FunTimeWatch(QObject):
    _looked = Signal(object)

    def __init__(self, state_dir: Path, *, take_over: Callable[[FunTimeSession], None],
                 device_claimed: Callable[[bool], None] | None = None,
                 session_starting: Callable[[bool], None] | None = None,
                 showing_on: Callable[[], str | None] | None = None,
                 library_state_dir: Path | None = None):
        super().__init__()
        self._me = handoff.this_process()
        self._state_dirs = tuple(dict.fromkeys((state_dir, library_state_dir or state_dir)))
        self._take_over = take_over
        self._device_claimed = device_claimed or (lambda held: None)
        self._session_starting = session_starting or (lambda starting: None)
        self._showing_on = showing_on or (lambda: None)
        self._standing = threading.Lock()
        self._stands = False
        self._showing = None
        self._starting = False
        self._ends_the_news: int | None = None
        self._news: NewsListener | None = None
        self._looked.connect(self._answer)
        self.renew()

    def renew(self) -> None:
        for state_dir in self._state_dirs:
            state_dir.mkdir(parents=True, exist_ok=True)
        self._stands = True
        self._starting = False
        self._showing = self._showing_on()
        if self._news is None:
            self._listen_for_news()
        self._answer(self._look(self._showing))

    def slideshow_moved(self) -> None:
        self._showing = self._showing_on()
        if self._news is not None:
            self._news.ring()

    def _answer_the_session(self) -> None:
        self._answer(self._look(self._showing))

    def _listen_for_news(self) -> None:
        self._news = NewsListener(
            self._look_again, name="Fun Time watch", process=lambda: self._ends_the_news,
            paths=[state_dir / name for state_dir in self._state_dirs for name in _HEARD])

    def _look_again(self) -> None:
        if self._stands:
            self._looked.emit(self._look(self._showing))

    def _stop_listening(self) -> None:
        news, self._news = self._news, None
        if news is not None:
            news.close()

    def stands_its_offer(self) -> bool:
        return self._stands

    def a_session_is_starting(self) -> bool:
        return self._starting

    def _stand_the_offer_in(self, offer: Path) -> None:
        mine = handoff.offer_of(self._me)
        standing = _what_stands_in(offer)
        if standing == mine:
            return
        if standing not in (None, _UNREADABLE, handoff.offer_of(self._me, starting=True)):
            logger.info("The offer to Fun Time named someone else; standing ours again")
        if standing is _UNREADABLE:
            logger.info("The offer to Fun Time could not be read; standing ours again")
        publish_whole(offer, mine)

    def _mark_the_slideshow_in(self, place: Path, orientation: str | None) -> None:
        mark = place / handoff.SHOWING
        if orientation is not None:
            wanted = handoff.slideshow_mark_of(self._me, orientation)
            if _what_stands_in(mark) != wanted:
                publish_whole(mark, wanted)
            return
        if handoff.the_orientation_shown_in(place, by=self._me) is None:
            return
        with contextlib.suppress(PermissionError):
            retried_while_held(lambda: mark.unlink(missing_ok=True))
            ring(mark)

    def _the_session_starting(self) -> handoff.Process | None:
        return next(filter(None, map(handoff.the_session_starting_in, self._state_dirs)), None)

    def _the_session_claiming_the_osr2(self) -> handoff.Process | None:
        return next((claim for claim in (handoff.the_osr2_claim_in(place / handoff.SESSION)
                                         for place in self._state_dirs)
                     if claim is not None and claim.is_running()), None)

    def _look(self, showing_on: str | None) -> _Looked | None:
        with self._standing:
            if not self._stands:
                return None
            for place in self._state_dirs:
                self._stand_the_offer_in(place / handoff.OFFER)
                self._mark_the_slideshow_in(place, showing_on)
            starter, claimer = self._the_session_starting(), self._the_session_claiming_the_osr2()
            self._ends_the_news = next((session.pid for session in (starter, claimer) if session), None)
            return _Looked(
                starting=starter is not None, claimed=claimer is not None,
                session=next(filter(None, (take_the_takeover(state_dir, pid=self._me.pid)
                                           for state_dir in self._state_dirs)), None))

    def _answer(self, looked: _Looked | None) -> None:
        if looked is None or not self._stands:
            return
        self._device_claimed(looked.claimed)
        if looked.session is None:
            self._say_whether_one_is_starting(looked.starting)
            return
        logger.info("A Fun Time session asked for this window")
        self.withdraw()
        self._take_over(looked.session)

    def _say_whether_one_is_starting(self, starting: bool) -> None:
        if starting is not self._starting:
            self._starting = starting
            self._session_starting(starting)

    def withdraw(self) -> None:
        with self._standing:
            self._stands = False
            handoff.withdraw_the_offer(*self._state_dirs)
        self._stop_listening()


_UNREADABLE = object()


def _what_stands_in(path: Path) -> str | object | None:
    try:
        return read_whole(path)
    except FileNotFoundError:
        return None
    except OSError:
        return _UNREADABLE
