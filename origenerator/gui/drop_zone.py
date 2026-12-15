from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QMovie, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMenu,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)
from shared_ui.colors import TEXT_PRIMARY
from shared_ui.icons import icon_pixmap
from shared_ui.spacing import GAP_SMALL

from origenerator.content import an_item, item_words
from origenerator.gui import icons, tile_shape
from origenerator.gui.change_tip import Compared, comparison_tip
from origenerator.gui.corner_buttons import CornerButtonFace, corner_inset, size_a_corner_button
from origenerator.gui.drags import under_way
from origenerator.gui.drop_style import AIMED, BROWSING, LIT
from origenerator.gui.generation_drag import dragged_generation
from origenerator.gui.grayscale import grayscale_pixmap
from origenerator.gui.item_type_icon import ItemTypeIcon, VideoLength
from origenerator.gui.looping_preview import play_gray_in, play_in, put_down
from origenerator.gui.style_property import set_style_property
from origenerator.gui.thumbnail_box import THUMBNAIL_BOX, fitted_in_the_box

BROWSE = "Browse..."


def paste_label(name: str) -> str:
    return f"Paste “{name}”"


def placeholder_for(kind: str) -> str:
    return f"Drop {an_item(kind)}"


class _ThumbnailSizedLabel(QLabel):
    def sizeHint(self) -> QSize:
        margins = self.contentsMargins()
        return THUMBNAIL_BOX.grownBy(margins)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def hasHeightForWidth(self) -> bool:
        return False


class DropZones(QWidget):
    def __init__(self, zones=(), parent=None):
        super().__init__(parent)
        self._zones = tuple(zones)
        self.setAcceptDrops(True)

    def reaches(self) -> tuple[DropZone, ...]:
        return tuple(zone for zone in self._zones if not zone.isHidden() and zone.isEnabled())

    def catches(self) -> tuple[DropZone, ...]:
        return self.reaches()

    def _landing(self, mime) -> dict[DropZone, str]:
        dropped = dragged_generation(mime)
        if dropped is None:
            return {}
        lent = {zone: zone.lent_by(dropped) for zone in self.catches()}
        return {zone: held for zone, held in lent.items() if held is not None}

    def _aim(self, event):
        landing = self._landing(event.mimeData())
        for zone in self.reaches():
            zone.set_targeted(zone in landing)
        if landing:
            event.acceptProposedAction()
        else:
            event.ignore()

    def _put_out(self):
        for zone in self.reaches():
            zone.set_targeted(False)

    def dragEnterEvent(self, event):
        self._aim(event)

    def dragMoveEvent(self, event):
        self._aim(event)

    def dragLeaveEvent(self, event):
        self._put_out()

    def dropEvent(self, event):
        self._put_out()
        landing = self._landing(event.mimeData())
        for zone, held in landing.items():
            zone.set_item(held, dropped=dragged_generation(event.mimeData()))
        if landing:
            event.acceptProposedAction()
        else:
            event.ignore()


@dataclass(frozen=True)
class ZoneLookups:
    lent_by: Callable[[str], str | None]
    preview: Callable[[str], tuple[str | None, str | None]]
    named: Callable[[str], str | None] = lambda name: None
    name_of: Callable[[str], str] = lambda held: ""
    browse: Callable[[], None] | None = None
    leads_to: Callable[[str], str | None] = lambda held: held
    length_of: Callable[[str], str] = lambda held: ""
    video_of: Callable[[str], str | None] = lambda item: None
    pick_frame: Callable[[str, str], str | None] | None = None


class DropZone(DropZones):
    changed = Signal()
    removed = Signal()
    activated = Signal(str)

    def __init__(
        self,
        kind: str,
        lookups: ZoneLookups,
        parent=None,
        *,
        grayscale: bool = False,
    ):
        super().__init__(parent=parent)
        self._lent_by = lookups.lent_by
        self._preview = lookups.preview
        self._named = lookups.named
        self._name_of = lookups.name_of
        self._browse = lookups.browse
        self._leads_to = lookups.leads_to
        self._length_of = lookups.length_of
        self._video_of = lookups.video_of
        self._pick_frame = lookups.pick_frame
        self._video: str | None = None
        self._kind = kind
        self._grayscale = grayscale
        self._current_id: str | None = None
        self._movie: QMovie | None = None
        self._pointer_over = False
        self._comparison: Callable[[str], str] | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(GAP_SMALL)
        # A plain QWidget subclass paints no stylesheet border without WA_StyledBackground.
        self._label = _ThumbnailSizedLabel(placeholder_for(kind))
        self._label.setObjectName("dropZone")
        self._label.setProperty(LIT, False)
        self._label.setProperty(AIMED, False)
        self._label.setProperty(BROWSING, False)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setWordWrap(True)
        layout.addWidget(self._label)
        self._caption = QLabel()
        self._caption.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._caption.setWordWrap(True)
        tile_shape.style_caption(self._caption)
        self._caption.setMinimumHeight(self._caption.maximumHeight())
        self._caption.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout.addWidget(self._caption)
        self._item_type_icon = ItemTypeIcon(kind, self)
        self._length = VideoLength("", self._item_type_icon)
        self._remove = CornerButtonFace(self, lambda armed: icons.corner_remove_icon(armed=armed))
        self._remove.clicked.connect(self._remove_what_is_held)
        self._pick = CornerButtonFace(self, lambda armed: icons.corner_pick_frame_icon(armed=armed))
        self._pick.clicked.connect(self._pick_another_frame)
        self._label.installEventFilter(self)
        self._render()
        under_way.started.connect(self._light_for)
        under_way.ended.connect(self._put_out_for_the_drag)

    def compare_with(self, role: str, explanation: str, made_with: Callable[[str], Compared]) -> None:
        self._comparison = lambda held: comparison_tip(
            Compared(role, self._preview(held)[0] or held, self.shown_name(), explanation), made_with(held))

    def event(self, event):
        if (event.type() == QEvent.Type.ToolTip and self._comparison is not None
                and self._current_id is not None and self.isEnabled()):
            QToolTip.showText(event.globalPos(), self._comparison(self._current_id), self)
            return True
        return super().event(event)

    def current_id(self) -> str | None:
        return self._current_id

    def take(self, kind: str) -> None:
        if kind == self._kind:
            return
        self._kind = kind
        self._item_type_icon.wear(kind)
        self.reread_name()

    def set_item(self, prompt_id: str, *, dropped: str | None = None):
        self._current_id = prompt_id
        self._video = self._video_of(dropped or prompt_id)
        self._render()
        self.changed.emit()

    def clear(self):
        if self._current_id is None:
            return
        self._current_id = None
        self._video = None
        self._render()
        self.changed.emit()

    def _remove_what_is_held(self) -> None:
        self.clear()
        self.removed.emit()

    def _pick_another_frame(self) -> None:
        if self._video is None or self._current_id is None or self._pick_frame is None:
            return
        picked = self._pick_frame(self._video, self._current_id)
        if picked is not None:
            self.set_item(picked, dropped=self._video)

    def _offers_frames(self) -> bool:
        return self._video is not None and self._pick_frame is not None

    def _stop_movie(self):
        if self._movie is not None:
            put_down(self._movie)
            self._movie = None

    def shown_name(self) -> str:
        return self._caption.text()

    def reread_name(self) -> None:
        held = self._current_id
        named = self._name_of(held) if held is not None else ""
        self._caption.setText(named)
        self._show_where_a_click_goes(named)

    def _render(self):
        self._stop_movie()
        self._show_what_is_held()
        held = self._current_id
        self._item_type_icon.setVisible(held is not None)
        self._length.say(self._length_of(held) if held is not None else "")
        self.reread_name()

    def _show_what_is_held(self):
        if self._current_id is None:
            self._label.setPixmap(QPixmap())
            return
        thumb_path, movie_path = self._preview(self._current_id)
        if movie_path and Path(movie_path).exists():
            self._label.setText("")
            play = play_gray_in if self._grayscale else play_in
            self._movie = play(self._label, movie_path, THUMBNAIL_BOX)
        elif thumb_path and Path(thumb_path).exists() and not QPixmap(str(thumb_path)).isNull():
            self._label.setText("")
            thumbnail = fitted_in_the_box(QPixmap(str(thumb_path)))
            self._label.setPixmap(grayscale_pixmap(thumbnail) if self._grayscale else thumbnail)
        else:
            self._label.setText("")
            self._label.setPixmap(icon_pixmap("broken_image", 2 * self._label.fontMetrics().height(),
                                              TEXT_PRIMARY))

    def _leads_somewhere(self) -> bool:
        return self._current_id is not None and self._leads_to(self._current_id) is not None

    def _show_where_a_click_goes(self, named: str) -> None:
        go_to = f"Click to go to this {item_words(self._kind)[0]}"
        self.setToolTip(named or (go_to if self._leads_somewhere() else ""))
        self._remove.setToolTip(f"Remove this {item_words(self._kind)[0]}")
        self._pick.setToolTip(f"Pick a frame of {self._name_of(self._video)}"
                              if self._video is not None else "")
        self._show_the_pointer()

    def _answers_the_pointer(self) -> bool:
        return self._pointer_over and self.isEnabled()

    def _show_the_pointer(self) -> None:
        holding = self._answers_the_pointer() and self._current_id is not None
        self._remove.setVisible(holding)
        self._pick.setVisible(holding and self._offers_frames())
        browsing = self._offers_to_browse()
        set_style_property(self._label, BROWSING, browsing)
        if self._current_id is None:
            self._label.setText(self._empty_words(browsing))
        if browsing or (self.isEnabled() and self._leads_somewhere()):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()

    def _empty_words(self, browsing: bool) -> str:
        if not self.isEnabled():
            return ""
        return BROWSE if browsing else placeholder_for(self._kind)

    def _offers_to_browse(self) -> bool:
        return self._answers_the_pointer() and self._current_id is None and self._browse is not None

    def eventFilter(self, watched, event):
        if watched is self._label and event.type() == QEvent.Type.Resize:
            self._place_the_corner_buttons()
        return super().eventFilter(watched, event)

    def _place_the_corner_buttons(self) -> None:
        area = self._label.geometry()
        inset = corner_inset()
        self._remove.move(area.bottomLeft() + QPoint(inset, -inset - self._remove.height() + 1))
        self._pick.move(area.topRight() + QPoint(-inset - self._pick.width() + 1, inset))
        for button in (self._remove, self._pick):
            button.raise_()

    def draw_at_the_huds_scale_again(self) -> None:
        for button in (self._remove, self._pick):
            size_a_corner_button(button)
            button.redraw()
        self._place_the_corner_buttons()

    def changeEvent(self, event):
        if event.type() == QEvent.Type.EnabledChange:
            self._show_the_pointer()
        super().changeEvent(event)

    def enterEvent(self, event):
        self._pointer_over = True
        self._show_the_pointer()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._pointer_over = False
        self._show_the_pointer()
        super().leaveEvent(event)

    def reaches(self) -> tuple[DropZone, ...]:
        return (self,)

    def lent_by(self, prompt_id: str) -> str | None:
        return self._lent_by(prompt_id)

    def accepts(self, prompt_id: str) -> bool:
        return self.lent_by(prompt_id) is not None

    def _light_for(self, mime, _source):
        set_style_property(self._label, LIT, self.isEnabled() and bool(self._landing(mime)))

    def _put_out_for_the_drag(self):
        set_style_property(self._label, LIT, False)

    def set_targeted(self, targeted: bool):
        set_style_property(self._label, AIMED, targeted)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._current_id is None:
            if self._browse is not None:
                self._browse()
            return
        item = self._leads_to(self._current_id)
        if item is not None:
            self.activated.emit(item)

    def menu(self) -> QMenu:
        menu = QMenu(self)
        name = QApplication.clipboard().text().strip()
        pasted = self._pasted(name)
        if pasted is not None:
            dropped = self._named(name)
            menu.addAction(paste_label(name)).triggered.connect(
                lambda: self.set_item(pasted, dropped=dropped))
        return menu

    def _pasted(self, name: str) -> str | None:
        prompt_id = self._named(name) if name else None
        return self.lent_by(prompt_id) if prompt_id else None

    def contextMenuEvent(self, event):
        menu = self.menu()
        if not menu.isEmpty():
            menu.exec(event.globalPos())
