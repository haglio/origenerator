from __future__ import annotations

from PySide6.QtWidgets import QLayout, QWidget


def with_every_layout_applied(widget: QWidget) -> None:
    for layout in widget.findChildren(QLayout):
        layout.activate()


def at_width(widget: QWidget, width: int) -> None:
    widget.resize(width, widget.heightForWidth(width))
    with_every_layout_applied(widget)
