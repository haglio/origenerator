# Qt is imported inside the calls: the startup windows come through here before anything has imported Qt.

from __future__ import annotations

import logging
from pathlib import Path

from app_support.work_on_this import WorkOnThis

log = logging.getLogger(__name__)

CHECKOUT = Path(__file__).resolve().parent.parent
ICON_FILE = CHECKOUT / "icon.ico"
WORK_ON_THIS = WorkOnThis("Origenerator", CHECKOUT)


def error(title: str, message: str, *, a_session_can_work_on: bool) -> None:
    _show(title, message, error=True, work_on_this=WORK_ON_THIS if a_session_can_work_on else None)


def warning(title: str, message: str) -> None:
    _show(title, message, error=False)


def window_icon():
    from shared_ui.preview_icon import app_icon  # noqa: PLC0415

    from origenerator.branch_session import shown_as  # noqa: PLC0415

    return app_icon(ICON_FILE, shown_as(CHECKOUT))


def _show(title: str, message: str, *, error: bool, work_on_this: WorkOnThis | None = None) -> None:
    try:
        from shared_ui import alert  # noqa: PLC0415

        if error:
            alert.show_error(title, message, icon=window_icon(), work_on_this=work_on_this)
        else:
            alert.show_warning(title, message, icon=window_icon())
    except Exception:
        log.exception("Could not open the alert window: %s", title)
        _fall_back_to_windows(title, message, work_on_this)


def _fall_back_to_windows(title: str, message: str, work_on_this: WorkOnThis | None) -> None:
    try:
        from app_support.win32 import show_error_popup  # noqa: PLC0415

        show_error_popup(title, message, app_icon=ICON_FILE, work_on_this=work_on_this)
    except Exception:
        log.exception("Could not open the Windows window either: %s", title)
