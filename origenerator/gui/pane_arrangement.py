from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from origenerator.gui.panes import PaneSplitter

TOC_OPENING_WIDTH = 220
SESSION_TOC_OPENING_WIDTH = 264


class PaneArrangement:
    def __init__(self, *, toc: QWidget, gallery_pane: QWidget, generate_column: QWidget,
                 generate_pane: QWidget, queue: QWidget):
        self._toc = toc
        self._generate_column = generate_column
        self._generate_pane = generate_pane
        self._queue = queue
        self.panes = PaneSplitter(Qt.Orientation.Horizontal, "panes")
        self.left_column = PaneSplitter(Qt.Orientation.Vertical, "left_column")
        self.folder_panes = PaneSplitter(Qt.Orientation.Horizontal, "folder_panes")
        toc.setMinimumWidth(120)
        gallery_pane.setMinimumWidth(210)
        self.folder_panes.addWidget(toc)
        self.folder_panes.addWidget(gallery_pane)
        self.left_column.addWidget(self.folder_panes)
        self.left_column.addWidget(queue)
        self.panes.addWidget(self.left_column)
        self.panes.addWidget(generate_column)
        self.folder_panes.setStretchFactor(0, 0)
        self.folder_panes.setStretchFactor(1, 1)
        self.left_column.setStretchFactor(0, 1)
        self.left_column.setStretchFactor(1, 0)
        self.unfold_from_the_session_column()

    @property
    def folded(self) -> bool:
        return self.panes.orientation() == Qt.Orientation.Vertical

    def unfold_from_the_session_column(self) -> None:
        self.panes.setOrientation(Qt.Orientation.Horizontal)
        self.panes.insertWidget(1, self._generate_column)
        self._generate_pane.setMinimumWidth(0)
        self._generate_column.setMinimumWidth(0)
        self.folder_panes.setSizes([max(TOC_OPENING_WIDTH, self._toc.sizeHint().width()), 560])
        self.left_column.setSizes([600, self._queue.minimumHeight()])
        self.panes.setStretchFactor(0, 3)
        self.panes.setStretchFactor(1, 2)
        self.panes.setSizes([780, 440])

    def fold_into_the_session_column(self) -> None:
        self.panes.setOrientation(Qt.Orientation.Vertical)
        self.panes.insertWidget(0, self._generate_column)
        self._generate_pane.setMinimumWidth(210)
        self._generate_column.setMinimumWidth(210)
        self.folder_panes.setSizes([SESSION_TOC_OPENING_WIDTH, 616])
        self.left_column.setSizes([640, self._queue.minimumHeight()])
        self.panes.setStretchFactor(0, 2)
        self.panes.setStretchFactor(1, 3)
        self.panes.setSizes([440, 640 + self._queue.minimumHeight()])
