from __future__ import annotations

import html
from functools import cache

from shared_ui.colors import BLUE_LIGHT
from shared_ui.icons import inline_icon

from origenerator.gui.inflight import around_the_foreign_jobs


def lit_foreign_jobs(text: str, foreign: tuple[str | None, ...], *, icon: int) -> str:
    before, jobs, after = around_the_foreign_jobs(text, foreign)
    if not jobs:
        return text
    return (f'{html.escape(before)}<span style="color: {BLUE_LIGHT.name()};">{jobs}&nbsp;{_info_icon(icon)}</span>'
            f"{html.escape(after)}")


@cache
def _info_icon(size: int) -> str:
    return inline_icon("info", color=BLUE_LIGHT, size=size)
