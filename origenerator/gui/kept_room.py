from __future__ import annotations

from PySide6.QtWidgets import QWidget


def kept_room_while_hidden[Widget: QWidget](widget: Widget) -> Widget:
    policy = widget.sizePolicy()
    policy.setRetainSizeWhenHidden(True)
    widget.setSizePolicy(policy)
    return widget
