from __future__ import annotations

from PySide6.QtGui import QTextDocumentFragment


def job_names(count: int) -> tuple[str, ...]:
    return tuple(f"job {number}" for number in range(count))


_INFO_ICON = " \ufffc"


def said_by(label) -> str:
    return QTextDocumentFragment.fromHtml(label.text()).toPlainText().replace(_INFO_ICON, "")
