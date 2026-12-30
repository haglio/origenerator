from __future__ import annotations

from dataclasses import replace

from funestra.file_channel import publish_whole
from funestra.messages import MessageWriter
from funestra.modes import MessageLevel
from funestra.satellite_hud import hud_text
from shared_ui.message_shape import ERROR, FAVORITE, HEARD_MARK, INFO, WARNING

from origenerator.gui.hud_queue import JobQueueFile, QueueFoot
from origenerator.gui.request_notes import RequestNotes
from origenerator.gui.slideshow_hud import USUAL_PLACEMENT, HudPlacement, slideshow_hud_model

READER_HOLD_BUDGET_S = 1.0
_RETRY_SPACING_S = 0.005
_LEVELS = {INFO: MessageLevel.NORMAL, WARNING: MessageLevel.WARNING,
           ERROR: MessageLevel.ERROR, FAVORITE: MessageLevel.HIGHLIGHT}


class HudOnFile:
    def __init__(self, hud_file, geometry: str, foot: QueueFoot) -> None:
        self._hud_file = hud_file
        self._geometry = geometry
        self._foot = foot
        self._published = ""
        self._painted = JobQueueFile(hud_file, geometry)

    def wear(self, geometry: str) -> None:
        if geometry != self._geometry:
            self._painted.forget()
            self._geometry, self._painted = geometry, JobQueueFile(self._hud_file, geometry)

    def publish(self, slideshow, placement: HudPlacement = USUAL_PLACEMENT, **placed) -> None:
        self.publish_built(
            lambda foot: slideshow_hud_model(self._geometry, slideshow, placement, foot=foot), **placed)

    def publish_built(self, build, **placed) -> None:
        model = build(self._painted.of(self._foot.section()))
        if model is not None and placed:
            model = replace(model, **placed)
        text = hud_text(model) if model is not None else ""
        if text != self._published and publish_whole(self._hud_file, text):
            self._published = text

    def blank(self) -> None:
        publish_whole(self._hud_file, "",
                      attempts=round(READER_HOLD_BUDGET_S / _RETRY_SPACING_S),
                      delay_s=_RETRY_SPACING_S)
        self._published = ""
        self._painted.forget()


class OnASessionsFunestra:

    player = None
    plays_the_slideshow = True

    def let_the_loop_go_round(self) -> None:
        return

    def osr2_seat(self) -> None:
        return None

    def __init__(self, slideshow, geometry: str, channel, messages=None, *, actions) -> None:
        self._slideshow = slideshow
        self._messages = messages if messages is not None else MessageWriter(channel.message_file)
        self.queue_foot = QueueFoot(actions)
        self._request_notes = RequestNotes()
        self._staying = ""
        self._hud = HudOnFile(channel.hud_file, geometry, self.queue_foot)

    def hud_changed(self) -> None:
        self._hud.publish(self._slideshow)

    def flash(self, text: str, *, kind: str = INFO, mark: str = "") -> None:
        self._messages.say(text, level=_LEVELS[kind], mark=mark)

    def request_message(self, message: str, request=None, *, working: bool = False,
                     kind: str = INFO) -> None:
        if working:
            self._request_notes.working(message, request)
            self._say_what_stays()
            return
        self._request_notes.answered(request)
        self._say_what_stays()
        self.flash(message, kind=kind, mark=HEARD_MARK)

    def dictating(self, note: str) -> None:
        self._request_notes.dictating(note)
        self._say_what_stays()

    def _say_what_stays(self) -> None:
        staying = self._request_notes.staying
        if staying == self._staying:
            return
        self._staying = staying
        if staying:
            self._messages.say(staying, level=MessageLevel.NORMAL, mark=HEARD_MARK, stays=True)
        else:
            self._messages.stop_staying()

    def room_paused(self, paused: bool) -> None:
        pass

    def set_queue(self, items, foreign: tuple[str | None, ...] = ()) -> None:
        self.queue_foot.set(items, foreign)
        self.hud_changed()

    def press_the_queue(self, verb: str, payload: str) -> None:
        self.queue_foot.press(verb, payload)
        self.hud_changed()

    def gone(self) -> None:
        self._hud.blank()
