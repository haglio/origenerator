from __future__ import annotations

import sys

from app_support.one_copy import ANOTHER_COPY_RUNS as STAYS_CLOSED
from shared_ui.application import application

from origenerator.app_link import made_for_a_click
from origenerator.gui.monitor_needed import refused_over_a_missing_monitor
from origenerator.single_instance import Copies


def main(*, copies: Copies | None = None) -> int:
    with application(sys.argv[:1]):
        if refused_over_a_missing_monitor():
            return STAYS_CLOSED
        return _beside_another_copy(copies)


def _beside_another_copy(copies: Copies | None) -> int:
    if copies is None:
        from origenerator.config import LIBRARY_STATE_DIR  # noqa: PLC0415

        copies = Copies(LIBRARY_STATE_DIR)
    if not copies.one_holds_the_library() or copies.one_is_closing() or made_for_a_click():
        return 0
    claim = copies.claim_the_library_if_asked_to_end_the_other()
    if claim is None:
        return STAYS_CLOSED
    claim.let_go()
    return 0


if __name__ == "__main__":
    from app_support.logging_utils import configure_logging

    from origenerator.config import STATE_DIR

    configure_logging("", STATE_DIR / "origenerator.log")
    sys.exit(main())
