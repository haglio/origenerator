from __future__ import annotations

import html

from shared_ui.colors import BLUE_LIGHT

from origenerator.gui.inflight import around_the_foreign_jobs


def lit_foreign_jobs(text: str, foreign: tuple[str | None, ...]) -> str:
    before, jobs, after = around_the_foreign_jobs(text, foreign)
    if not jobs:
        return text
    return (f'{html.escape(before)}<span style="color: {BLUE_LIGHT.name()};">{jobs}</span>'
            f"{html.escape(after)}")
