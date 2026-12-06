from __future__ import annotations

from functools import partial

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from shared_ui.flow_layout import FlowLayout
from shared_ui.icon_button import fill_square_with_icon
from shared_ui.icons import qt_icon
from shared_ui.spacing import (
    BUTTON_GAP,
    BUTTON_GROUP_GAP,
    BUTTON_ICON_INSET,
    BUTTON_ROW_GAP,
    BUTTON_SIZE,
    GAP_MEDIUM,
    GAP_SMALL,
)

from origenerator import ui_scale
from origenerator.gallery.orientations import (
    BOTH,
    LANDSCAPE,
    ORIENTATION_LABELS,
    ORIENTATIONS_AND_BOTH,
    SEPARATE,
    TOGETHER,
)
from origenerator.gallery.tree import ALL_KEY
from origenerator.gui import folder_icons
from origenerator.gui.folder_tree import FolderTree
from origenerator.gui.panes import PaneSplitter
from origenerator.gui.stylesheet import CHOSEN

_AS_TALL_AS_ANY_SCREEN = 10_000
_MIN_SECTION_HEIGHT = 90
_GAP_UNDER_THE_CHOICES = 2
_UNDER_A_WORDS_INK = 5  # clear rows under a heading's word in Windows' Segoe UI and the offscreen font
_HEADING_FOOT = GAP_MEDIUM - _UNDER_A_WORDS_INK
_ROOM_BESIDE_A_MARK = 1  # Qt at Fun Time's 18/28 scale cuts the last column of a label as wide as its pixmap

_SEPARATE_WORD = "Separate"
_TOGETHER_WORD = "Together"
_SEPARATE_TIP = ("A list for each orientation — Portrait and Landscape apart, so a "
                 "slideshow started in one plays that orientation alone")
_TOGETHER_TIP = ("One list of both orientations, for a slideshow that mixes portrait and "
                 "landscape items")
_CURRENT_FOLDER_TIP = "Scroll the current folder into view"
_TOP_TIP = "Scroll to the top"


class _Choice(QFrame):
    def __init__(self, word: str, mark, tip: str):
        super().__init__()
        self.setToolTip(tip)
        self._mark = mark
        self.button = QPushButton()
        self.button.setObjectName("sidesChoice")
        self.button.setProperty(CHOSEN, True)
        self.button.setCheckable(True)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.button)
        self._word = QLabel(word)
        row.addWidget(self._word)

    def show_its_word(self, shown: bool) -> None:
        self._word.setVisible(shown)

    def draw_at(self, landing) -> None:
        square = landing(BUTTON_SIZE)
        fill_square_with_icon(self.button, size=square)
        self.button.setIcon(QIcon(self._mark(square - 2 * BUTTON_ICON_INSET)))
        self.layout().setSpacing(landing(BUTTON_GAP))

    def mousePressEvent(self, _event) -> None:
        self.button.click()


def _scroll_button(icon: str, tip: str, scroll) -> QPushButton:
    button = QPushButton()
    button.setIcon(qt_icon(icon))
    button.setToolTip(tip)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    button.clicked.connect(scroll)
    return button


class _ScrollButtons(QHBoxLayout):
    def __init__(self, tree_they_scroll, *, gap_under: int = 0):
        super().__init__()
        self._tree_they_scroll = tree_they_scroll
        self.reticle = _scroll_button(
            "reticle", _CURRENT_FOLDER_TIP, lambda: tree_they_scroll().scroll_to_the_current_folder())
        self.up_arrow = _scroll_button(
            "arrow_up", _TOP_TIP, lambda: tree_they_scroll().scrollToTop())
        self.setContentsMargins(0, 0, 0, gap_under)
        for button in (self.reticle, self.up_arrow):
            self.addWidget(button)

    def draw_at(self, landing) -> None:
        self.setSpacing(landing(BUTTON_GAP))
        for button in (self.reticle, self.up_arrow):
            fill_square_with_icon(button, size=landing(BUTTON_SIZE))

    def gray_what_would_do_nothing(self) -> None:
        tree = self._tree_they_scroll()
        self.reticle.setEnabled(tree.scrolling_to_the_current_folder_would_move_it())
        self.up_arrow.setEnabled(tree.verticalScrollBar().value() > 0)


def _heading(orientation: str, scroll_buttons: _ScrollButtons | None) -> QFrame:
    heading = QFrame()
    heading.setObjectName("treeSectionLabel")
    heading.setToolTip(f"Everything in {orientation} orientation — its own collections, folders and "
                       f"library. A slideshow started here plays {orientation} items alone.")

    row = QHBoxLayout(heading)
    row.setContentsMargins(GAP_SMALL, 0, 0, 0)
    row.setSpacing(0)
    named = QHBoxLayout()
    named.setContentsMargins(0, GAP_SMALL, GAP_SMALL, _HEADING_FOOT)
    named.setSpacing(GAP_MEDIUM)
    row.addLayout(named)
    row.setAlignment(named, Qt.AlignmentFlag.AlignBottom)

    mark = QLabel()
    mark.setObjectName("treeSectionMark")
    mark.setPixmap(folder_icons.orientation_mark(orientation))
    mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
    mark.setFixedWidth(mark.pixmap().width() + 2 * _ROOM_BESIDE_A_MARK)
    named.addWidget(mark)

    name = QLabel(ORIENTATION_LABELS[orientation])
    name.setObjectName("treeSectionName")
    named.addWidget(name)
    row.addStretch(1)
    if scroll_buttons is not None:
        row.addLayout(scroll_buttons)
        row.setAlignment(scroll_buttons, Qt.AlignmentFlag.AlignBottom)
    return heading


def _rule() -> QFrame:
    rule = QFrame()
    rule.setObjectName("treeSectionRule")
    rule.setFixedHeight(1)
    return rule


class SplitFolderTree(QWidget):
    orientations_changed = Signal()
    currentItemChanged = Signal(object, object)
    itemSelectionChanged = Signal()
    favorite_clicked = Signal(object)
    delete_clicked = Signal(object)
    dropped = Signal(str, list, list)
    context_menu_requested = Signal(object, object, str)

    def __init__(self, group_role, takes_item=lambda _row_key, _prompt_id: False,
                 takes_folder=lambda _row_key, _folder_key: True, parent=None):
        super().__init__(parent)
        self._takes_item = takes_item
        self._takes_folder = takes_folder
        self._trees: dict[str, FolderTree] = {}
        self._sections: dict[str, QWidget] = {}
        self._orientations = SEPARATE
        self._chosen = SEPARATE
        self._active = SEPARATE[0]
        self.over_the_lists = _ScrollButtons(lambda: self._trees[self._orientations[0]])
        self.over_landscape = _ScrollButtons(lambda: self._trees[LANDSCAPE], gap_under=GAP_MEDIUM)

        self._splitter = PaneSplitter(Qt.Orientation.Vertical, "side_sections")
        for orientation in ORIENTATIONS_AND_BOTH:
            self._splitter.addWidget(self._build_section(group_role, orientation))
            self._splitter.setStretchFactor(len(self._trees) - 1, 1)
        self._splitter.setSizes([_AS_TALL_AS_ANY_SCREEN] * len(ORIENTATIONS_AND_BOTH))

        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(_GAP_UNDER_THE_CHOICES)
        column.addWidget(self._build_the_row_over_the_lists())
        column.addWidget(self._splitter, 1)
        self._show_sections(SEPARATE)

    def _build_the_row_over_the_lists(self) -> QWidget:
        self._choices = self._build_radio()
        over_the_lists = QWidget()
        self._row = QHBoxLayout(over_the_lists)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.addWidget(self._choices, 1)
        self._row.addStretch()
        self._row.addLayout(self.over_the_lists)
        self._row.setAlignment(self.over_the_lists, Qt.AlignmentFlag.AlignBottom)
        self.draw_at_the_huds_scale(hosted=False)
        return over_the_lists

    def draw_at_the_huds_scale(self, *, hosted: bool) -> None:
        landing = partial(ui_scale.landing_at_the_huds_scale, hosted=hosted)
        self._row.setSpacing(landing(BUTTON_GAP))
        for pair in (self.over_the_lists, self.over_landscape):
            pair.draw_at(landing)
        self._choices.layout().setSpacing(landing(BUTTON_GROUP_GAP))
        self._choices.layout().set_row_spacing(landing(BUTTON_ROW_GAP))
        for choice in self._choices.findChildren(_Choice):
            choice.draw_at(landing)
            choice.show_its_word(not hosted)

    def _build_radio(self) -> QWidget:
        separate = _Choice(_SEPARATE_WORD, folder_icons.separate_mark, _SEPARATE_TIP)
        together = _Choice(_TOGETHER_WORD, partial(folder_icons.orientation_mark, BOTH), _TOGETHER_TIP)
        self.separate_button = separate.button
        self.together_button = together.button
        radio = QButtonGroup(self)
        radio.setExclusive(True)
        choices = QWidget()
        FlowLayout(choices)
        for choice, orientations in ((separate, SEPARATE), (together, TOGETHER)):
            choice.button.clicked.connect(lambda _checked, s=orientations: self.choose_orientations(s))
            radio.addButton(choice.button)
            choices.layout().addWidget(choice)
        return choices

    @property
    def orientations(self) -> tuple[str, ...]:
        return self._orientations

    @property
    def chosen_sides(self) -> tuple[str, ...]:
        return self._chosen

    def choose_orientations(self, orientations) -> None:
        self._chosen = tuple(orientations)
        self._redraw()

    def _redraw(self) -> None:
        if self._chosen == self._orientations:
            return
        self._show_sections(self._chosen)
        self.orientations_changed.emit()

    def _show_sections(self, orientations) -> None:
        self._orientations = tuple(orientations)
        for orientation, section in self._sections.items():
            section.setVisible(orientation in self._orientations)
        if self._active not in self._orientations:
            self._active = self._orientations[0]
        self.separate_button.setChecked(self._orientations == SEPARATE)
        self.together_button.setChecked(self._orientations == TOGETHER)
        self._gray_the_scroll_buttons()

    def _gray_the_scroll_buttons(self) -> None:
        for pair in (self.over_the_lists, self.over_landscape):
            pair.gray_what_would_do_nothing()

    def _build_section(self, group_role, orientation: str) -> QWidget:
        section = QWidget()
        column = QVBoxLayout(section)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        if orientation in SEPARATE:
            column.addWidget(_heading(
                orientation, self.over_landscape if orientation == LANDSCAPE else None))
        else:
            column.addSpacing(GAP_MEDIUM - _GAP_UNDER_THE_CHOICES)
        column.addWidget(_rule())
        column.addSpacing(GAP_SMALL)

        tree = FolderTree(group_role, all_key=ALL_KEY, takes_item=self._takes_item,
                          takes_folder=self._takes_folder)
        tree.setHeaderHidden(True)
        tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tree.setMinimumHeight(_MIN_SECTION_HEIGHT)
        tree.customContextMenuRequested.connect(
            lambda pos, t=tree, s=orientation: self._on_context_menu(t, pos, s))
        tree.currentItemChanged.connect(
            lambda current, previous, s=orientation: self._on_current(s, current, previous))
        tree.itemSelectionChanged.connect(self.itemSelectionChanged)
        tree.favorite_clicked.connect(self.favorite_clicked)
        tree.delete_clicked.connect(self.delete_clicked)
        tree.dropped.connect(self.dropped)
        bar = tree.verticalScrollBar()
        for moved in (tree.selectionModel().currentChanged, tree.model().modelReset,
                      bar.valueChanged, bar.rangeChanged, tree.expanded, tree.collapsed):
            moved.connect(self._gray_the_scroll_buttons)
        column.addWidget(tree, 1)

        self._trees[orientation] = tree
        self._sections[orientation] = section
        return section

    def root_for(self, orientation: str):
        return self._trees[orientation].invisibleRootItem()

    def orientation_of_item(self, item) -> str | None:
        holder = item.treeWidget() if item is not None else None
        return next((orientation for orientation, tree in self._trees.items() if tree is holder), None)

    def landing_on(self, item, mime, source):
        orientation = self.orientation_of_item(item)
        return self._trees[orientation].landing_on(item, mime, source) if orientation is not None else None

    def _on_current(self, orientation: str, current, previous) -> None:
        if current is not None and orientation != self._active:
            self._active = orientation
            self._release_all_but(orientation)
        self.currentItemChanged.emit(current, previous)

    def _release_all_but(self, orientation: str) -> None:
        for other, tree in self._trees.items():
            if other != orientation:
                self._release(tree)

    def _release(self, tree) -> None:
        blocked = tree.signalsBlocked()
        tree.blockSignals(True)
        try:
            tree.selectionModel().clearCurrentIndex()
            tree.clearSelection()
        finally:
            tree.blockSignals(blocked)

    def _on_context_menu(self, tree, pos, orientation: str) -> None:
        self.context_menu_requested.emit(tree.itemAt(pos), tree.viewport().mapToGlobal(pos),
                                         orientation)

    def currentItem(self):
        current = self._trees[self._active].currentItem()
        if current is not None:
            return current
        return next((tree.currentItem() for tree in self._trees.values()
                     if tree.currentItem() is not None), None)

    def is_current(self, item) -> bool:
        orientation = self.orientation_of_item(item)
        return orientation is not None and self._trees[orientation].currentItem() is item

    def setCurrentItem(self, item, column=0, command=None) -> None:
        orientation = self.orientation_of_item(item)
        if orientation is None:
            return
        self._release_all_but(orientation)
        self._active = orientation
        self._trees[orientation].setCurrentItem(item, column, command)

    def scroll_places(self) -> dict[str, int]:
        return {orientation: tree.verticalScrollBar().value() for orientation, tree in self._trees.items()}

    def scroll_back_to(self, places: dict[str, int]) -> None:
        for orientation, value in places.items():
            if orientation in self._trees:
                self._trees[orientation].verticalScrollBar().setValue(value)

    def selected_folder_keys(self) -> list[str]:
        return [key for tree in self._trees.values() for key in tree.selected_folder_keys()]

    def offer_delete_on_picked_rows(self, offered: bool) -> None:
        for tree in self._trees.values():
            tree.offer_delete_on_picked_rows(offered)

    def selectedItems(self) -> list:
        return [item for tree in self._trees.values() for item in tree.selectedItems()]

    def clearSelection(self) -> None:
        for tree in self._trees.values():
            tree.clearSelection()

    def clear(self) -> None:
        for tree in self._trees.values():
            tree.clear()

    def blockSignals(self, block: bool) -> bool:
        for tree in self._trees.values():
            tree.blockSignals(block)
        return super().blockSignals(block)
