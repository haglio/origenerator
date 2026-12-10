from __future__ import annotations

import logging
from dataclasses import replace

from funestra.messages import read_message

from origenerator.fun_time_bridge import FunTimeBridge
from origenerator.gui.gallery_view import GalleryView
from tests.real_db import database_of
from tests.test_fun_time_bridge import _funestras_session, _open_portrait_slideshow


def _view_whose_portrait_says_to(qtbot, tmp_path):
    session = _funestras_session(tmp_path)
    portrait = replace(session.portrait_funestra,
                       message_file=tmp_path / "origenerator_portrait_notice.txt")
    session = replace(session, portrait_funestra=portrait)
    view = GalleryView(database_of([]), fun_time=session)
    qtbot.addWidget(view)
    return view, FunTimeBridge(session, view, parent=view), portrait.message_file



def test_portrait_request_said_in_fun_time_puts_up_the_staying_line_at_once(
        qtbot, tmp_path, monkeypatch):
    view, bridge, notice = _view_whose_portrait_says_to(qtbot, tmp_path)
    _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)

    (tmp_path / "origenerator_cmd.txt").write_text(
        "PORTRAIT_SAY:request" + chr(10),
        encoding="utf-8")
    bridge._tick()

    said = read_message(notice)
    assert said.stays, "the Request's line goes up on the Satellite the tick it is read"


def test_portrait_request_said_in_fun_time_tells_fun_time_the_request_is_open(
        qtbot, tmp_path, monkeypatch):
    view, bridge, _notice = _view_whose_portrait_says_to(qtbot, tmp_path)
    _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)

    (tmp_path / "origenerator_cmd.txt").write_text(
        "PORTRAIT_SAY:request" + chr(10),
        encoding="utf-8")
    bridge._tick()

    told = bridge._session.dashboard_cmd_file.read_text(encoding="utf-8")
    assert "portrait_request_open" in told


def test_a_request_opened_from_fun_time_is_logged(
        qtbot, tmp_path, monkeypatch, caplog):
    view, bridge, _notice = _view_whose_portrait_says_to(qtbot, tmp_path)
    _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)
    caplog.set_level(logging.INFO, logger="origenerator.fun_time_bridge")

    (tmp_path / "origenerator_cmd.txt").write_text(
        "PORTRAIT_SAY:request" + chr(10),
        encoding="utf-8")
    bridge._tick()

    assert any("Request opened on the portrait Satellite" in record.getMessage()
               for record in caplog.records)
