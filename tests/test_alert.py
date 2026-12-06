from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from app_support.testing import error_popup
from app_support.work_on_this import WorkOnThis
from shared_ui.alert import Level
from shared_ui.testing import alert_shown

from origenerator import alert
from tests.alert_windows import Alert


def test_an_error_is_the_familys_red_x_window(qapp, alerts):
    alert.error("Sample title", "Something made up went wrong.", a_session_can_work_on=True)

    assert alerts == [Alert("Sample title", "Something made up went wrong.", Level.ERROR)]


def test_a_warning_is_the_familys_yellow_triangle_window(qapp, alerts):
    alert.warning("Sample title", "Open a made-up window first.")

    assert alerts == [Alert("Sample title", "Open a made-up window first.", Level.WARNING)]


def test_the_alert_wears_the_apps_icon(qapp):
    icon = MagicMock()

    with alert_shown() as shown, patch.object(alert, "window_icon", return_value=icon):
        alert.warning("Sample title", "A made-up warning.")

    assert shown.call_args.kwargs["icon"] is icon


def test_an_alert_qt_cannot_open_is_said_in_a_windows_window_instead(qapp):
    with alert_shown(side_effect=RuntimeError("no Qt today")), error_popup() as windows:
        alert.error("Sample title", "A made-up error.", a_session_can_work_on=True)

    windows.assert_called_once_with("Sample title", "A made-up error.", app_icon=alert.ICON_FILE,
                                    work_on_this=alert.WORK_ON_THIS)


def test_an_error_offers_work_on_this_in_origenerators_checkout(qapp):
    with alert_shown() as shown:
        alert.error("Sample title", "A made-up error.", a_session_can_work_on=True)

    assert shown.call_args.kwargs["work_on_this"] == WorkOnThis("Origenerator", alert.CHECKOUT)


def test_a_warning_qt_cannot_open_offers_no_work_on_this(qapp):
    with alert_shown(side_effect=RuntimeError("no Qt today")), error_popup() as windows:
        alert.warning("Sample title", "A made-up warning.")

    assert windows.call_args.kwargs["work_on_this"] is None


def test_an_error_only_the_user_can_act_on_offers_no_work_on_this_even_in_windows_own_window(qapp):
    with alert_shown() as shown:
        alert.error("Sample title", "Do a made-up thing only you can do.", a_session_can_work_on=False)
    with alert_shown(side_effect=RuntimeError("no Qt today")), error_popup() as windows:
        alert.error("Sample title", "Do a made-up thing only you can do.", a_session_can_work_on=False)

    assert (shown.call_args.kwargs["work_on_this"], windows.call_args.kwargs["work_on_this"]) == (None, None)


def test_every_error_says_whether_a_session_can_work_on_it(qapp):
    with alert_shown(), pytest.raises(TypeError):
        alert.error("Sample title", "A made-up error.")
