from __future__ import annotations

import logging

from shared_ui import both_monitors

from origenerator import alert
from origenerator.branch_session import titled
from origenerator.gui.two_screens import monitors_here

logger = logging.getLogger(__name__)


def refused_over_a_missing_monitor() -> bool:
    return both_monitors.refused_over_a_missing_monitor(
        "Origenerator", monitors_here(), log=logger.warning,
        warn=lambda message: alert.warning(titled("Origenerator"), message))
