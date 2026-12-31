from __future__ import annotations

import json
from pathlib import Path
from typing import NamedTuple

import shiboken6
from app_support.written_file import Look, ReadEachWhenChanged
from PySide6.QtCore import QByteArray, QMimeData, QPoint, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from shared_ui.colors import BG_PRIMARY, TEXT_PRIMARY, YELLOW
from shared_ui.icons import icon_pixmap
from shared_ui.spacing import BUTTON_RADIUS, GAP_MEDIUM, GAP_SMALL

from origenerator.fix_switches import left_out_of_a_re_enhance
from origenerator.gallery import describe_enhance_params, enhance_settings_fields, fix_details
from origenerator.gallery.enhance_settings import LABELS_ON_THE_ENHANCE_PANE
from origenerator.gallery.output import place_of_its_own
from origenerator.generation_metadata import UNDATED, Dating, MetadataItem, created_item, file_item
from origenerator.gui import icons, palette
from origenerator.gui.collapsible_section import CollapsibleSection
from origenerator.gui.copy_button import IconButton, shown_while_hovered
from origenerator.gui.drag_thumbnail import DragOut, fit_thumbnail
from origenerator.gui.fix_lines import FixList, ListedFix
from origenerator.gui.generation_job import JobState
from origenerator.gui.metadata_section import label_column_width, metadata_cells
from origenerator.gui.off_thread import run_off_thread
from origenerator.gui.param_fields import NOT_KNOWN
from origenerator.gui.picking import Picking
from origenerator.gui.thumbnail_box import THUMBNAIL_BOX, fitted_in_the_box
from origenerator.gui.tile_shape import caption_font
from origenerator.topaz_settings import settings_of

ENHANCE_VERSION_MIME = "application/x-origenerator-enhance-version"

_PLUS = THUMBNAIL_BOX.width() * 2 // 3
_PENDING_BORDER = f"2px solid {palette.IN_FLIGHT_BORDER}"
_MATCH_BORDER = f"2px solid {palette.MATCH_BORDER}"
_VALUE_COLUMN = 1
_FIXES = "Fixes"
_FACTS_OF_A_FILE = ("File", "Created")
_MADE_BEFORE_FIXES_WERE_KEPT = "This enhancement was made before fixes were individually removable"
_RE_ENHANCE = "Re-enhance"
_RE_ENHANCE_TIP = ("Make a new enhancement with the same settings and seed, "
                   "leaving out each fix that is unchecked or marked as bad")
_REDO = "Redo"
_REDO_TIP = ("Make a new enhancement with the same settings and seed as this one, "
             "whose fixes are individually removable. This one stays as it is.")
_TRASH_COLUMN = 3
# The app's global QWidget background paints every label opaque over the row's fill.
_ROW_CSS = "#versionRow QLabel { background-color: transparent; }"
_SELECTED_ROW_CSS = (
    f"#versionRow {{ background-color: {palette.SELECTED_FILL}; border-radius: {BUTTON_RADIUS}px; }}"
    + _ROW_CSS
)
_PICKED_FACT_CSS = f"color: {TEXT_PRIMARY.name()};"
_ADD_TILE_CSS = f"background-color: {YELLOW.name()}; border-radius: {BUTTON_RADIUS}px;"
_ARROW_STEPS = {Qt.Key.Key_Up: -1, Qt.Key.Key_Left: -1,
                Qt.Key.Key_Down: 1, Qt.Key.Key_Right: 1}
_ENHANCE_ROW = -1


def version_mime(params: dict) -> QMimeData:
    mime = QMimeData()
    mime.setData(ENHANCE_VERSION_MIME,
                 QByteArray(json.dumps(params).encode("utf-8")))
    return mime


def params_from_mime(mime) -> dict | None:
    if not mime.hasFormat(ENHANCE_VERSION_MIME):
        return None
    try:
        params = json.loads(bytes(mime.data(ENHANCE_VERSION_MIME)).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return params if isinstance(params, dict) else None


def _links(label: QLabel) -> bool:
    return label.textFormat() == Qt.TextFormat.RichText


def _pass_mouse_through(widget) -> None:
    # Qt gives selectable text its own Copy / Select All menu, which would sit over the row's Delete.
    widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    widget.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)


class RunningEnhancement(NamedTuple):
    status: str
    frame: bytes | None
    params: dict | None = None


class EnhanceOffer(NamedTuple):
    params: dict
    duplicate_of: object = None


def _fact_label_width() -> int:
    return label_column_width([MetadataItem(label, "") for label in (
        *LABELS_ON_THE_ENHANCE_PANE.values(), _FIXES, *_FACTS_OF_A_FILE)])


class _Row(QWidget):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("versionRow")
        # A stylesheet background on a plain QWidget paints nothing without this.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(_ROW_CSS)
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(GAP_SMALL, GAP_SMALL, GAP_SMALL, GAP_SMALL)
        self._column.setSpacing(GAP_MEDIUM)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(GAP_MEDIUM)
        self._column.addLayout(row)
        self._beside = row
        self._wrapped = False
        self._thumbnail = QLabel()
        self._thumbnail.setFixedSize(THUMBNAIL_BOX)
        self._thumbnail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._thumbnail.setWordWrap(True)
        _pass_mouse_through(self._thumbnail)
        row.addWidget(self._thumbnail, 0, Qt.AlignmentFlag.AlignTop)
        # Straight into the grid: Qt's hit test skips a transparent container along with the buttons inside it.
        facts = QGridLayout()
        facts.setContentsMargins(0, 0, 0, 0)
        facts.setHorizontalSpacing(GAP_MEDIUM)
        facts.setVerticalSpacing(GAP_SMALL)
        facts.setColumnStretch(_VALUE_COLUMN, 1)
        self._title = QLabel(title)
        self._title.setStyleSheet("font-weight: bold; background: transparent;")
        _pass_mouse_through(self._title)
        facts.addWidget(self._title, 0, 0, 1, -1)
        self._facts = facts
        self._fact_cells: list[QWidget] = []
        self.fix_list: FixList | None = None
        self._resting_ink: dict[QLabel, str] = {}
        self._selected = False
        row.addLayout(facts, 1)

    def set_selected(self, selected: bool) -> None:
        if selected == self._selected:
            return
        self._selected = selected
        self.setStyleSheet(_SELECTED_ROW_CSS if selected else _ROW_CSS)
        for label, resting in self._resting_ink.items():
            label.setStyleSheet(_PICKED_FACT_CSS if selected else resting)

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        margins = self._column.contentsMargins()
        widest = max(self._thumbnail.minimumSizeHint().width(),
                     self._facts.minimumSize().width())
        hint.setWidth(widest + margins.left() + margins.right())
        return hint

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._reflow(event.size().width())

    def _reflow(self, width: int) -> None:
        margins = self._column.contentsMargins()
        beside = (self._thumbnail.sizeHint().width() + self._beside.spacing()
                  + self._facts.minimumSize().width()
                  + margins.left() + margins.right())
        wrapped = width < beside
        if wrapped == self._wrapped:
            return
        if wrapped:
            self._beside.removeItem(self._facts)
            self._column.addItem(self._facts)
        else:
            self._column.removeItem(self._facts)
            self._beside.addLayout(self._facts, 1)
        self._wrapped = wrapped
        self.updateGeometry()

    def _show_settings(self, params: dict, listed_fixes=None) -> int:
        self._clear_facts()
        line = self._add_facts([MetadataItem(label, value)
                                for label, value in enhance_settings_fields(params)], line=1)
        details = fix_details(params)
        listed, under_the_label = (
            listed_fixes(details) if listed_fixes is not None
            else ([ListedFix(name, detail) for name, detail in details.items()], None))
        return self._add_fixes(listed[::-1], line, under_the_label)

    def _clear_facts(self) -> None:
        for widget in self._fact_cells:
            self._facts.removeWidget(widget)
            widget.setParent(None)
            widget.deleteLater()
        self._fact_cells = []
        self._resting_ink = {}

    def _add_facts(self, items: list[MetadataItem], line: int,
                   beside_copy: QWidget | None = None) -> int:
        key_width = _fact_label_width()
        for at, item in enumerate(items, start=line):
            label, value, copy = metadata_cells(item, key_width)
            beside = (beside_copy,) if beside_copy is not None and item.reveal is not None else ()
            shown_while_hovered(copy, self)
            self._facts.setColumnMinimumWidth(_TRASH_COLUMN, copy.sizeHint().width())
            for column, widget in enumerate((label, value, copy, *beside)):
                self._facts.addWidget(widget, at, column, Qt.AlignmentFlag.AlignVCenter)
                self._keep_fact(widget)
        return line + len(items)

    def _add_fixes(self, drawn_last_first: list[ListedFix], line: int,
                   under_the_label: QWidget | None) -> int:
        self.fix_list = None
        if not drawn_last_first:
            return line
        label = metadata_cells(MetadataItem(_FIXES, ""), _fact_label_width())[0]
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        _pass_mouse_through(label)
        beside_the_fixes = QWidget()
        beside_the_fixes.setObjectName("besideTheFixes")
        beside_the_fixes.setStyleSheet("#besideTheFixes { background: transparent; }")
        above = QVBoxLayout(beside_the_fixes)
        above.setContentsMargins(0, 0, 0, 0)
        above.setSpacing(GAP_SMALL)
        above.addWidget(label)
        if under_the_label is not None:
            above.addWidget(under_the_label, 0, Qt.AlignmentFlag.AlignRight)
        self.fix_list = FixList(drawn_last_first, beside_the_fixes)
        label.setFixedHeight(self.fix_list.lines()[0].sizeHint().height())
        self._facts.addWidget(self.fix_list, line, 0, 1, -1)
        self._fact_cells.append(self.fix_list)
        return line + 1

    def _keep_fact(self, widget: QWidget) -> None:
        self._fact_cells.append(widget)
        if isinstance(widget, QLabel):
            if not _links(widget):
                _pass_mouse_through(widget)
            self._resting_ink[widget] = widget.styleSheet()

    def _show_thumbnail(self, pixmap: QPixmap) -> None:
        self._thumbnail.setPixmap(fitted_in_the_box(pixmap))


class _Thumbnails(NamedTuple):
    shown: QPixmap
    dragged: QPixmap

    @classmethod
    def from_scaled(cls, scaled: tuple[QImage, QImage] | None) -> _Thumbnails | None:
        return None if scaled is None else cls(*map(QPixmap.fromImage, scaled))


def _scaled(image: QImage) -> tuple[QImage, QImage] | None:
    return None if image.isNull() else (fitted_in_the_box(image), fit_thumbnail(image))


_STILL_COMING = object()
_THUMBNAILS_KEPT = 64


class _VersionThumbnails:
    def __init__(self, read) -> None:
        self._read = read
        self._kept: ReadEachWhenChanged[str, _Thumbnails] = ReadEachWhenChanged(
            most=_THUMBNAILS_KEPT)

    def ask(self, image_path, show, *, owner) -> None:
        looked = self._kept.look(str(image_path)) if image_path else None
        if looked is None or not looked.holds_something:
            show(None)
        elif looked.fresh:
            show(looked.value)
        else:
            run_off_thread(lambda: _scaled(self._read(str(image_path))),
                           lambda scaled: show(_kept(looked, _Thumbnails.from_scaled(scaled))),
                           owner=owner)


def _kept(looked: Look, thumbnails: _Thumbnails | None) -> _Thumbnails | None:
    return thumbnails if thumbnails is None else looked.keep(thumbnails)


def _show_topaz_settings(row, settings: list[tuple[str, str]]) -> None:
    if shiboken6.isValid(row):
        row.show_topaz_settings(settings)


def _fill_in(row, thumbnails: _Thumbnails | None) -> None:
    if shiboken6.isValid(row):
        row.take_thumbnails(thumbnails)


class _VersionRow(_Row):
    clicked = Signal(int, Qt.KeyboardModifier)
    context_requested = Signal(int, QPoint)
    delete_pressed = Signal(int)
    fix_changed = Signal(int, str, str, bool)
    again_pressed = Signal(int)

    def __init__(self, version, position: int, thumbnails=_STILL_COMING,
                 dating: Dating = UNDATED, deletable: bool = False):
        super().__init__(version.label)
        self._position = position
        self._params = dict(version.params)
        self.drag_out = DragOut()
        self._drag_thumbnail = QPixmap()
        if thumbnails is not _STILL_COMING:
            self.take_thumbnails(thumbnails)
        trash = None
        if deletable:
            trash = IconButton(icons.delete_icon(), "Delete this version", "deleteButton")
            trash.clicked.connect(
                lambda _checked=False: self.delete_pressed.emit(self._position))
        self._again: QPushButton | None = None
        self._version = version
        self._trash = trash
        files = [] if version.is_original else [file_item(version.file, held=dating.held)]
        self._facts_of_its_file = [*files, created_item(version.file, dating.created_fallback)]
        self._lay_out_facts()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: self.context_requested.emit(
                self._position, self.mapToGlobal(pos))
        )
        self.setToolTip(
            f"{version.settings}\nDrag onto Enhance to reuse these settings"
            if version.params else version.label
        )

    def _lay_out_facts(self, topaz_settings: list[tuple[str, str]] = ()) -> None:
        line = self._show_settings(self._params,
                                   lambda details: self._listed_fixes(self._version, details))
        if self.fix_list is not None:
            self.fix_list.changed.connect(
                lambda part, what, to: self.fix_changed.emit(self._position, part, what, to))
        line = self._add_facts([MetadataItem(label, value) for label, value in topaz_settings], line)
        self._add_facts(self._facts_of_its_file, line, beside_copy=self._trash)

    def show_topaz_settings(self, settings: list[tuple[str, str]]) -> None:
        if settings:
            self._lay_out_facts(settings)

    def position(self) -> int:
        return self._position

    def take_thumbnails(self, thumbnails: _Thumbnails | None) -> None:
        self._drag_thumbnail = thumbnails.dragged if thumbnails is not None else QPixmap()
        if thumbnails is not None:
            self._thumbnail.setPixmap(thumbnails.shown)
        else:
            self._thumbnail.setText(NOT_KNOWN)
            self._thumbnail.setToolTip("This version's file is no longer on disk")

    def _listed_fixes(self, version, details: dict[str, str]) -> tuple[list[ListedFix], QWidget | None]:
        if version.fixes:
            self._again = self._again_button(_RE_ENHANCE, _RE_ENHANCE_TIP)
            self._again.setVisible(bool(left_out_of_a_re_enhance(version.file)))
            return [ListedFix(switch.part, details.get(switch.part, ""), switch)
                    for switch in version.fixes], self._again
        listed = [ListedFix(name, detail, tooltip=_MADE_BEFORE_FIXES_WERE_KEPT)
                  for name, detail in details.items()]
        return listed, (self._again_button(_REDO, _REDO_TIP) if listed else None)

    def show_fixes(self, version) -> None:
        if self.fix_list is None or self._again is None:
            return
        self.fix_list.show_switches(version.fixes)
        self._again.setVisible(bool(left_out_of_a_re_enhance(version.file)))

    def _again_button(self, says: str, tooltip: str) -> QPushButton:
        button = QPushButton(says, self)
        button.setObjectName("enhanceAgainButton")
        button.setToolTip(tooltip)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _checked=False: self.again_pressed.emit(self._position))
        return button

    def set_highlighted(self, on: bool) -> None:
        self._thumbnail.setStyleSheet(
            f"border: {_MATCH_BORDER}; border-radius: {BUTTON_RADIUS}px;" if on else ""
        )

    def mousePressEvent(self, event):
        self.drag_out.note_press(event)

    def mouseMoveEvent(self, event):
        if not self._params or not self.drag_out.should_start(event):
            return
        self.drag_out.start(version_mime(self._params), self._drag_thumbnail)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.drag_out.pressed:
            self.drag_out.forget()
            self.clicked.emit(self._position, event.modifiers())


class _PendingRow(_Row):
    def __init__(self, parent=None):
        super().__init__("Enhancing", parent)
        self._thumbnail.setFont(caption_font())
        self._thumbnail.setStyleSheet(
            f"background-color: transparent; border: {_PENDING_BORDER};"
            f" border-radius: {BUTTON_RADIUS}px;"
        )
        self._settings: dict | None = None
        self.setToolTip("An enhancement of this image is being generated")

    def update_pending(self, pending: RunningEnhancement):
        pixmap = QPixmap()
        if pending.frame and pixmap.loadFromData(pending.frame) and not pixmap.isNull():
            self._show_thumbnail(pixmap)
        else:
            self._thumbnail.setText(
                "Generating…" if pending.status == JobState.RUNNING else "Queued…"
            )
        if pending.params != self._settings:
            self._settings = pending.params
            self._show_settings(pending.params or {})
        settings = describe_enhance_params(pending.params or {})
        self.setToolTip(
            f"An enhancement of this image is being generated at {settings}"
            if settings else "An enhancement of this image is being generated"
        )


class _AddRow(_Row):
    clicked = Signal()
    hovered = Signal(bool)

    def __init__(self, params: dict, duplicate_of: int | None, parent=None):
        super().__init__("Enhance", parent)
        self._enabled = duplicate_of is None
        self._thumbnail.setStyleSheet(_ADD_TILE_CSS)
        self._thumbnail.setPixmap(icon_pixmap("plus", _PLUS, BG_PRIMARY))
        self._show_settings(params)
        settings = describe_enhance_params(params)
        # Opacity rather than setEnabled: Qt delivers no mouse events to a disabled widget, and the hover is the point.
        if not self._enabled:
            effect = QGraphicsOpacityEffect(self)
            effect.setOpacity(0.4)
            self.setGraphicsEffect(effect)
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._enabled
                       else Qt.CursorShape.ForbiddenCursor)
        self.setToolTip(
            f"Enhance this image at {settings}" if self._enabled
            else "This image already has a version at exactly these settings"
        )

    def enterEvent(self, event):
        self.hovered.emit(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovered.emit(False)
        super().leaveEvent(event)

    def press(self) -> None:
        if self._enabled:
            self.clicked.emit()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.press()


class Enhancements(QWidget):
    version_selected = Signal(int)
    enhance_requested = Signal()
    delete_requested = Signal(list)
    fix_change_requested = Signal(int, str, str, bool)
    enhance_again_requested = Signal(int)

    def __init__(self, parent=None, *, read=QImage, topaz_settings_of=settings_of):
        super().__init__(parent)
        self._thumbnails = _VersionThumbnails(read)
        self._topaz_settings_of = topaz_settings_of
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(GAP_SMALL)
        self._section = CollapsibleSection("Enhancements")
        column.addWidget(self._section)
        self._host = QWidget()
        QVBoxLayout(self._host)
        self._section.content_form().addRow(self._host)
        self._pending: _PendingRow | None = None
        self._enhance_row: _AddRow | None = None
        self._rows: list[_VersionRow] = []
        self._picking = Picking()
        self._arrows_from: int | None = None
        self._deletable = True
        self._versions_listed = 0
        self._originals: set[int] = set()
        self.hide()

    def is_collapsed(self) -> bool:
        return self._section.is_collapsed()

    def set_collapsed(self, collapsed: bool) -> None:
        self._section.set_collapsed(collapsed)

    def show_versions(self, items: list[tuple], pending: RunningEnhancement | None = None,
                    add: EnhanceOffer | None = None, dating: Dating = UNDATED, deletable: bool = True):
        form = self._section.content_form()
        form.removeRow(self._host)
        self._host = QWidget()
        column = QVBoxLayout(self._host)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(GAP_MEDIUM)
        self._pending = None
        self._enhance_row = None
        self._rows = []
        self._picking = Picking()
        self._arrows_from = None
        self._deletable = deletable
        self._versions_listed = len(items)
        self._originals = {position for position, (version, _path) in enumerate(items)
                           if version.is_original}
        if pending is not None:
            self._pending = _PendingRow()
            self._pending.update_pending(pending)
            column.addWidget(self._pending)
        elif add is not None:
            self._enhance_row = _AddRow(add.params, add.duplicate_of)
            self._enhance_row.clicked.connect(self.enhance_requested)
            self._enhance_row.hovered.connect(
                lambda on, at=add.duplicate_of: self._highlight_version(at, on))
            column.addWidget(self._enhance_row)
        for position, (version, image_path) in enumerate(items):
            row = _VersionRow(version, position, dating=dating,
                            deletable=bool(self._deleted_by([position])))
            self._thumbnails.ask(image_path, lambda thumbnails, row=row: _fill_in(row, thumbnails),
                                 owner=self)
            if version.made_by_topaz and (video := place_of_its_own(version.file)):
                run_off_thread(lambda video=Path(video): self._topaz_settings_of(video),
                               lambda settings, row=row: _show_topaz_settings(row, settings),
                               owner=self)
            row.clicked.connect(self._on_row_clicked)
            row.context_requested.connect(self._on_row_menu)
            row.delete_pressed.connect(lambda at: self.delete_requested.emit([at]))
            row.fix_changed.connect(self.fix_change_requested)
            row.again_pressed.connect(self.enhance_again_requested)
            self._rows.append(row)
            self._picking.note_shown(position)
            column.addWidget(row)
        form.addRow(self._host)
        self.setVisible(bool(items) or pending is not None or add is not None)

    def show_fixes(self, position: int, version) -> None:
        if 0 <= position < len(self._rows):
            self._rows[position].show_fixes(version)

    def pointer_is_on_the_fixes(self) -> bool:
        return any(row.fix_list is not None and row.fix_list.underMouse() for row in self._rows)

    def show_redrawn(self, position: int, image: QImage) -> None:
        if 0 <= position < len(self._rows):
            self._rows[position].take_thumbnails(_Thumbnails.from_scaled(_scaled(image)))

    def selected_positions(self) -> list[int]:
        return self._picking.in_shown_order()

    def _on_row_clicked(self, position: int, modifiers):
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        self._arrows_from = position
        self._picking.apply(position, ctrl=ctrl, shift=shift)
        self._show_picks()
        if not (ctrl or shift):
            self.version_selected.emit(position)

    def _show_picks(self) -> None:
        if self._enhance_row is not None:
            self._enhance_row.set_selected(False)
        for row in self._rows:
            row.set_selected(self._picking.holds(row.position()))

    def pick(self, position: int) -> None:
        if position == _ENHANCE_ROW:
            self._picking.clear()
            self._show_picks()
            self._enhance_row.set_selected(True)
            return
        self._picking.apply(position)
        self._show_picks()

    def pick_and_show(self, position: int) -> None:
        self.pick(position)
        self.version_selected.emit(position)

    def _step_to(self, position: int) -> None:
        top = _ENHANCE_ROW if self._enhance_row is not None else 0
        position = max(top, min(position, len(self._rows) - 1))
        if position == self._arrows_from:
            return
        self._arrows_from = position
        if position == _ENHANCE_ROW:
            self.pick(position)
        else:
            self.pick_and_show(position)

    def _on_row_menu(self, position: int, global_pos: QPoint):
        if position in self._originals:
            return
        if position not in self.selected_positions():
            self.pick(position)
        doomed = self._deleted_by(self.selected_positions())
        menu = QMenu(self)
        action = menu.addAction(
            f"Delete {len(doomed)} version{'s' if len(doomed) != 1 else ''}"
        )
        if not doomed:
            action.setEnabled(False)
            action.setText("Delete (this is the image's only version)" if self._deletable
                           else "Delete (a video's versions can't be deleted here)")
        if menu.exec(global_pos) is action and doomed:
            self.delete_requested.emit(doomed)

    def _deleted_by(self, positions: list[int]) -> list[int]:
        doomed = [position for position in positions if position not in self._originals]
        if not self._deletable or not doomed or len(doomed) >= self._versions_listed:
            return []
        return doomed

    def keyPressEvent(self, event):
        step = _ARROW_STEPS.get(event.key())
        if step is not None and self._arrows_from is not None:
            self._step_to(self._arrows_from + step)
            return
        if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and self._arrows_from == _ENHANCE_ROW):
            self._enhance_row.press()
            return
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            doomed = self._deleted_by(self.selected_positions())
            if doomed:
                self.delete_requested.emit(doomed)
                return
        super().keyPressEvent(event)

    def _highlight_version(self, position: int | None, on: bool) -> None:
        if position is None or not 0 <= position < len(self._rows):
            return
        self._rows[position].set_highlighted(on)

    def update_pending(self, pending: RunningEnhancement | None) -> bool:
        if (self._pending is None) != (pending is None):
            return False
        if pending is not None:
            self._pending.update_pending(pending)
        return True
