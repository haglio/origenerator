from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QListView

from origenerator.gui.thumbnail_dropdown import THUMBNAILS_ROLE, ThumbnailDropdown

_ROWS_MEASURED_A_TURN = 50


@dataclass(frozen=True)
class RecentVideo:
    item: str
    thumbnail: str | None
    size = None


class RecentVideos(ThumbnailDropdown):
    picked = Signal(str)

    def __init__(self, recent: Callable[[], list[RecentVideo]],
                 looping_preview: Callable[[str], str | None], parent=None):
        super().__init__(parent, gray=True, looping_preview=looping_preview)
        self._recent = recent
        self.setPlaceholderText("Recent")
        self.view().setLayoutMode(QListView.LayoutMode.Batched)
        self.view().setBatchSize(_ROWS_MEASURED_A_TURN)
        self.activated.connect(self._on_activated)

    def refresh(self) -> None:
        self._list_rows(("", (video,)) for video in self._recent())

    def _on_activated(self, row: int) -> None:
        video = self.itemData(row, THUMBNAILS_ROLE)[0]
        self.setCurrentIndex(-1)
        self.picked.emit(video.item)

    def showPopup(self):
        self.refresh()
        super().showPopup()
