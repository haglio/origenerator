from __future__ import annotations

import logging

from origenerator import alert
from origenerator.branch_session import titled
from origenerator.gui.two_screens import missing_monitor

logger = logging.getLogger(__name__)


def refused_over_a_missing_monitor() -> bool:
    missing = missing_monitor()
    if missing is None:
        return False
    logger.warning("The %s monitor is missing; not starting", missing)
    alert.warning(titled("Origenerator"),
                  f"The {missing} monitor is missing. Origenerator needs both monitors to open.")
    return True
