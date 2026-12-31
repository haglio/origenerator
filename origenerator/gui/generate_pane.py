from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import shiboken6
from app_support.written_file import ReadEachWhenChanged
from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QMenu,
    QStackedWidget,
    QStyle,
    QTabWidget,
    QToolButton,
    QWidget,
)

from origenerator.comfyui_client import ComfyUIClient
from origenerator.db import Database
from origenerator.gallery import settings_signature
from origenerator.gui import icons
from origenerator.gui.copy_names import offer_copy_names
from origenerator.gui.eliding_tab_bar import MARK_CANVAS, ElidingTabBar, tab_mark
from origenerator.gui.generate_tab import GenerateTab
from origenerator.gui.how_many import HOW_MANY
from origenerator.gui.inflight import InFlightItem
from origenerator.gui.saved_tabs import SavedTab, parse_tabs_state, saved_entry
from origenerator.gui.turn_shares import TurnShares
from origenerator.item_names import ItemNames
from origenerator.library_views import NO_VIEWS, LibraryViews, TabViews
from origenerator.media import ItemType

_MARKS_KEPT = 64
_FILLED = object()


def _thumbnail_mark(thumbnail: str) -> QIcon | None:
    if not Path(thumbnail).is_file():
        return None
    return tab_mark(QIcon(QPixmap(thumbnail)))


class TabToFill(QWidget):
    def __init__(self, saved: SavedTab):
        super().__init__()
        self.saved = saved


def _new_tab_button(style: QStyle) -> QToolButton:
    mark = style.pixelMetric(QStyle.PixelMetric.PM_TabCloseIndicatorWidth)
    plus = QToolButton()
    plus.setObjectName("newTabButton")
    plus.setIcon(icons.new_tab_icon())
    plus.setIconSize(QSize(mark, mark))
    plus.setAutoRaise(True)
    plus.setCursor(Qt.CursorShape.PointingHandCursor)
    plus.setToolTip("New tab")
    return plus


class GeneratePane(QTabWidget):
    tab_added = Signal(object)
    generate_requested = Signal(str, list)
    turn_generate_requested = Signal(object, str, dict, dict, bool)
    turn_cancel_requested = Signal(str)
    modify_batch_requested = Signal(str, str, dict)
    folder_requested = Signal(str)

    def __init__(self, client: ComfyUIClient | None, db: Database,
                 *, fun_time=None,
                 views: TabViews = NO_VIEWS):
        super().__init__()
        self._stack = self.findChild(QStackedWidget, "qt_tabwidget_stackedwidget",
                                     Qt.FindChildOption.FindDirectChildrenOnly)
        self._client = client
        self._fun_time = fun_time
        self.currentChanged.connect(self._front_tab_relayout)
        self._db = db
        self._views = replace(views, library=views.library or LibraryViews(db),
                              names=views.names or ItemNames(db))
        # Qt drops setTabsClosable when the bar is swapped afterwards.
        self.setTabBar(ElidingTabBar())
        self.setTabsClosable(True)
        self.setMovable(True)
        self.setIconSize(MARK_CANVAS)
        self.tabCloseRequested.connect(self._close_subtab)
        self.tabBarDoubleClicked.connect(self._pin_subtab)
        bar = self.tabBar()
        bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        bar.customContextMenuRequested.connect(self._open_tab_menu)
        bar.tabMoved.connect(lambda _from, _to: self._sync_preview_tab())
        self._preview_tab: GenerateTab | None = None
        self._last_close_at = float("-inf")
        self._in_flight: dict[str, InFlightItem] = {}
        self._how_many = HOW_MANY[0]
        self._request_auto_generate = False
        self._thumbnail_marks = ReadEachWhenChanged(_thumbnail_mark, most=_MARKS_KEPT)
        self._media_marks: dict[ItemType | None, QIcon] = {}
        self._to_fill: list[TabToFill] = []
        self._fills: dict[TabToFill, Iterator[None]] = {}
        self._fill = TurnShares(self, self._fill_a_step)
        self._fills_at_once = True
        self._plus = _new_tab_button(self.style())
        self._plus.clicked.connect(lambda _checked=False: self._add_subtab())
        self.setCornerWidget(self._plus, Qt.Corner.TopRightCorner)
        self._add_subtab()

    def _stand_the_plus_after_the_last_tab(self) -> None:
        bar = self.tabBar()
        if bar.count() == 0:
            return
        last = bar.tabRect(bar.count() - 1)
        self._plus.setGeometry(bar.x() + last.right() + 1, bar.y(),
                               self._plus.sizeHint().width(), bar.height())

    def event(self, event) -> bool:
        handled = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest:
            self._stand_the_plus_after_the_last_tab()
        return handled

    def _front_tab_relayout(self, _index: int = -1) -> None:
        tab = self.currentWidget()
        if isinstance(tab, TabToFill):
            self._fill_now(tab)
            return
        for each in self.generate_tabs():
            each.set_in_front(each is tab)
        refresh = getattr(tab, "refresh_media_layout", None)
        if callable(refresh):
            refresh()

    def become_hosted(self, session) -> None:
        self._fun_time = session
        for tab in self.generate_tabs():
            tab.become_hosted(session)

    def become_standalone(self) -> None:
        self._fun_time = None
        for tab in self.generate_tabs():
            tab.become_standalone()

    def note_in_flight(self, items: list) -> None:
        self._in_flight = {item.key: item for item in items}
        for tab in self.generate_tabs():
            tab.note_in_flight(self._in_flight)

    def generate_tabs(self) -> list[GenerateTab]:
        return [
            w for i in range(self.count())
            if isinstance((w := self.widget(i)), GenerateTab)
        ]

    def how_many(self) -> int:
        return self._how_many

    def set_how_many(self, count: int) -> None:
        self._how_many = count
        for tab in self.generate_tabs():
            tab.set_how_many(count)

    def restore_how_many(self, saved) -> None:
        self.set_how_many(saved if saved in HOW_MANY else HOW_MANY[0])

    def request_auto_generate(self) -> bool:
        return self._request_auto_generate

    def set_request_auto_generate(self, on: bool) -> None:
        self._request_auto_generate = on
        for tab in self.generate_tabs():
            tab.set_request_auto_generate(on)

    def restore_request_auto_generate(self, saved) -> None:
        self.set_request_auto_generate(saved is True)

    def current_generate_tab(self) -> GenerateTab | None:
        widget = self.currentWidget()
        if isinstance(widget, TabToFill):
            self._fill_now(widget)
            widget = self.currentWidget()
        return widget if isinstance(widget, GenerateTab) else None

    def _add_subtab(self, *, preview: bool = False) -> GenerateTab:
        tab = self._made_tab()
        index = self.addTab(tab, self._mark_of(tab.tab_mark_source()), tab.title())
        self.setCurrentIndex(index)
        if preview:
            self._set_preview_tab(tab)
        self.tab_added.emit(tab)
        return tab

    def _made_tab(self) -> GenerateTab:
        return self._wired(self._new_tab(built_at_once=True))

    def _new_tab(self, *, built_at_once: bool, parent: QWidget | None = None) -> GenerateTab:
        return GenerateTab(self._client, self._db, fun_time=self._fun_time,
                           views=self._views, built_at_once=built_at_once, parent=parent)

    def _wired(self, tab: GenerateTab) -> GenerateTab:
        tab.title_changed.connect(lambda title, p=tab: self._update_tab(p, title))
        tab.displayed_changed.connect(lambda p=tab: self._close_if_a_second_copy(p))
        tab.user_edited.connect(lambda p=tab: self._pin_tab(p))
        tab.note_in_flight(self._in_flight)
        tab.set_how_many(self._how_many)
        tab.how_many_chosen.connect(self.set_how_many)
        tab.set_request_auto_generate(self._request_auto_generate)
        tab.request_auto_generate_chosen.connect(self.set_request_auto_generate)
        tab.generate_requested.connect(
            lambda name, batch, p=tab: self._on_tab_generate(p, name, batch)
        )
        tab.modify_batch_requested.connect(
            lambda key, name, params, p=tab: self._on_tab_changes(p, key, name, params)
        )
        tab.turn_cancel_requested.connect(self.turn_cancel_requested)
        tab.turn_generate_requested.connect(
            lambda name, params, asked, the_tab_follows, p=tab: self._on_turn_generate(
                p, name, params, asked, the_tab_follows))
        return tab

    def _mark_of(self, source: tuple[str | None, ItemType | None]) -> QIcon:
        thumbnail, media = source
        if thumbnail and (mark := self._thumbnail_marks.latest(thumbnail)) is not None:
            return mark
        if media not in self._media_marks:
            self._media_marks[media] = tab_mark(
                icons.item_type_mark(media) if media else QIcon())
        return self._media_marks[media]

    def _update_tab(self, tab: GenerateTab, title: str):
        index = self.indexOf(tab)
        if index >= 0:
            self._retitle(index, title)
            mark = self._mark_of(tab.tab_mark_source())
            if self.tabIcon(index).cacheKey() != mark.cacheKey():
                self.setTabIcon(index, mark)
        self._sync_preview_tab()

    def _closed_within_double_click(self) -> bool:
        interval = QApplication.doubleClickInterval() / 1000
        return time.monotonic() - self._last_close_at < interval

    def _pin_subtab(self, index: int):
        if index < 0:
            return
        if self._closed_within_double_click():
            return
        tab = self.widget(index)
        if isinstance(tab, GenerateTab):
            self._pin_tab(tab)

    def _discard_subtab(self, index: int):
        tab = self.widget(index)
        if isinstance(tab, TabToFill):
            self._forget_the_fill_of(tab)
        elif not isinstance(tab, GenerateTab):
            return
        if tab is self._preview_tab:
            self._preview_tab = None
        self.removeTab(index)
        tab.deleteLater()

    def _close_subtab(self, index: int):
        self._last_close_at = time.monotonic()
        self._discard_subtab(index)
        self._keep_a_tab_open()

    def _keep_a_tab_open(self):
        if self.count() == 0:
            self._add_subtab()

    @contextmanager
    def _the_front_changes_once(self) -> Iterator[None]:
        front = self.currentWidget()
        was_blocked = self.blockSignals(True)
        try:
            yield
        finally:
            self.blockSignals(was_blocked)
        if self.currentWidget() is not front and self.count():
            self.currentChanged.emit(self.currentIndex())

    def _discard_subtabs(self, indexes) -> None:
        front = self.currentWidget()
        closing = [self.widget(index) for index in sorted(indexes, reverse=True)]
        with self._the_front_changes_once():
            for tab in sorted(closing, key=lambda tab: tab is front):
                self._discard_subtab(self.indexOf(tab))

    def _discard_all_subtabs(self):
        self._discard_subtabs(range(self.count()))

    def _close_other_subtabs(self, index: int):
        self._discard_subtabs(i for i in range(self.count()) if i != index)

    def _close_subtabs_to_the_right(self, index: int):
        self._discard_subtabs(range(index + 1, self.count()))

    def _close_all_subtabs(self):
        self._last_close_at = time.monotonic()
        self._discard_all_subtabs()
        self._keep_a_tab_open()

    def _tab_menu(self, index: int) -> QMenu:
        menu = QMenu(self)
        tab = self.widget(index)
        if isinstance(tab, GenerateTab):
            folder = tab.settings_folder_key()
            if folder is not None:
                menu.addAction("Go to folder").triggered.connect(
                    lambda: self.folder_requested.emit(folder)
                )
            offer_copy_names(menu, [tab.name()])
        if self.count() > 1:
            if not menu.isEmpty():
                menu.addSeparator()
            menu.addAction("Close others").triggered.connect(
                lambda: self._close_other_subtabs(index)
            )
        if index < self.count() - 1:
            menu.addAction("Close to the right").triggered.connect(
                lambda: self._close_subtabs_to_the_right(index)
            )
        if self.count() > 1:
            menu.addAction("Close all").triggered.connect(self._close_all_subtabs)
        return menu

    def _open_tab_menu(self, pos):
        index = self.tabBar().tabAt(pos)
        if index < 0:
            return
        menu = self._tab_menu(index)
        if menu.actions():
            menu.exec(self.tabBar().mapToGlobal(pos))

    def _set_preview_tab(self, tab: GenerateTab | None):
        self._preview_tab = tab
        self._sync_preview_tab()

    def _italic_tab(self) -> GenerateTab | None:
        if self._preview_tab is not None:
            return self._preview_tab
        return self._first_blank_tab()

    def _first_blank_tab(self) -> GenerateTab | None:
        return next((tab for tab in self.generate_tabs() if tab.is_blank()), None)

    def _sync_preview_tab(self):
        tab = self._italic_tab()
        self.tabBar().set_preview_index(self.indexOf(tab) if tab is not None else -1)

    def _pin_tab(self, tab):
        if self._preview_tab is tab:
            self._set_preview_tab(None)

    def _landing_tab(self) -> GenerateTab:
        cur = self.current_generate_tab()
        blank = cur if cur is not None and cur.is_blank() else self._first_blank_tab()
        if blank is not None:
            self._set_preview_tab(blank)
            return blank
        if self._preview_tab is not None:
            return self._preview_tab
        return self._add_subtab(preview=True)

    def pin_current_tab(self):
        self._pin_tab(self.currentWidget())

    def pin_tab(self, tab):
        self._pin_tab(tab)

    def _on_tab_generate(self, tab, workflow_name: str, batch: list[dict]):
        self._pin_tab(tab)
        self.generate_requested.emit(workflow_name, batch)

    def _on_turn_generate(self, tab, workflow_name: str, params: dict, asked: dict,
                          the_tab_follows: bool):
        self._pin_tab(tab)
        self.turn_generate_requested.emit(tab, workflow_name, params, asked, the_tab_follows)

    def _on_tab_changes(self, tab, folder_key: str, workflow_name: str,
                           params: dict):
        self._pin_tab(tab)
        self.modify_batch_requested.emit(folder_key, workflow_name, params)

    def tabInserted(self, index: int):
        super().tabInserted(index)
        self._sync_preview_tab()

    def tabRemoved(self, index: int):
        super().tabRemoved(index)
        self._sync_preview_tab()

    @staticmethod
    def _row_settings_key(row: dict, image_index: dict):
        workflow_name = row.get("workflow_name", "")
        return workflow_name, settings_signature(workflow_name, row.get("params_json"),
                                                 image_index,
                                                 workflow_version=row.get("workflow_version"))

    def open_config(self, workflow_name: str, params: dict) -> GenerateTab | None:
        if self._client is None:
            return None
        tab = self._landing_tab()
        tab.prefill(workflow_name, params)
        self.setCurrentWidget(tab)
        return tab

    def open_holding_image(self, image_id: str, still: str | None,
                           made: ItemType) -> GenerateTab | None:
        if self._client is None:
            return None
        tab = self._first_blank_tab() or self._add_subtab()
        tab.hold_image(image_id, still, made)
        self.setCurrentWidget(tab)
        return tab

    def open_modify_batch(self, folder_key: str, label: str, workflow_name: str,
                          params: dict, thumbnails: list) -> GenerateTab | None:
        if self._client is None:
            return None
        tab = self._tab_modifying_the_batch_of(folder_key)
        if tab is None:
            tab = self._landing_tab()
            tab.open_modify_batch(folder_key, label, workflow_name, params, thumbnails)
            self._pin_tab(tab)
        self.setCurrentWidget(tab)
        return tab

    def _tab_modifying_the_batch_of(self, folder_key: str) -> GenerateTab | None:
        return next((tab for tab in self.generate_tabs()
                     if tab.modify_batch_folder() == folder_key), None)

    def _tab_showing(self, row: dict) -> GenerateTab | None:
        for stand_in in self._tabs_to_fill():
            if stand_in.saved.config.workflow_name == row.get("workflow_name"):
                self._fill_now(stand_in)
        return self._filled_tab_showing(row["prompt_id"])

    def _filled_tab_showing(self, prompt_id: str, *, besides: GenerateTab | None = None,
                            ) -> GenerateTab | None:
        return next((tab for tab in self.generate_tabs()
                     if tab is not besides
                     and (tab.displayed_row() or {}).get("prompt_id") == prompt_id), None)

    def _close_if_a_second_copy(self, tab: GenerateTab) -> None:
        shown = (tab.displayed_row() or {}).get("prompt_id")
        first = self._filled_tab_showing(shown, besides=tab) if shown else None
        if first is None:
            return
        was_in_front = self.currentWidget() is tab
        self._discard_subtab(self.indexOf(tab))
        if was_in_front:
            self.setCurrentWidget(first)

    def load_selection(self, row: dict, image_rows: list[dict]):
        target = (self._tab_showing(row)
                  or self._tab_for_the_same_folder(row)
                  or self._landing_tab())
        target.show_saved_generation(row, image_rows)
        self.setCurrentWidget(target)

    def _tab_for_the_same_folder(self, row: dict) -> GenerateTab | None:
        cur = self.current_generate_tab()
        if cur is None or cur.is_blank():
            return None
        image_index = self._views.library.now().image_config_index
        if cur.workflow_and_signature(image_index) == self._row_settings_key(row, image_index):
            return cur
        return None

    def tab_that_launched(self, origin: str | None):
        if not origin:
            return None
        for stand_in in self._tabs_to_fill():
            if origin in stand_in.saved.launched_runs:
                self._fill_now(stand_in)
        return next((tab for tab in self.generate_tabs()
                     if origin in tab.launched_runs()), None)

    def watchers_of(self, key: str) -> list[GenerateTab]:
        self._fill_every_tab_now()
        return [tab for tab in self.generate_tabs()
                if tab.watched_key() == key]

    def show_landed(self, key: str, row: dict, *, besides: GenerateTab | None = None) -> None:
        for tab in self.watchers_of(key):
            if tab is besides:
                continue
            was_blank = tab.is_blank()
            tab.show_finished_media(row)
            if was_blank:
                self._set_preview_tab(tab)

    def tab_watching(self, key: str) -> GenerateTab | None:
        watching = self.watchers_of(key)
        return watching[0] if watching else None

    def landing_tab(self) -> GenerateTab:
        return self._landing_tab()

    def hear_actions(self, side: str, actions_by_id: dict) -> None:
        for tab in self.generate_tabs():
            tab.hear_actions(side, actions_by_id)

    def refresh_displayed(self, row: dict, image_rows: list[dict]):
        for tab in self.generate_tabs():
            tab.refresh_displayed(row, image_rows)

    def show_fixes_changed(self, prompt_id: str, filename: str, shown) -> None:
        for tab in self.generate_tabs():
            tab.show_fixes_changed(prompt_id, filename, shown)

    def pointer_is_on_the_fixes(self) -> bool:
        return any(tab.pointer_is_on_the_fixes() for tab in self.generate_tabs())

    def take_fixes_recorded(self, row: dict) -> None:
        for tab in self.generate_tabs():
            tab.take_fixes_recorded(row)

    def reread_links(self) -> None:
        for tab in self.generate_tabs():
            tab.reread_links()

    def reread_names(self):
        for tab in self.generate_tabs():
            self._retitle(self.indexOf(tab), tab.title())
            tab.reread_name()

    def _retitle(self, index: int, title: str) -> None:
        if self.tabText(index) != title:
            self.setTabText(index, title)

    def reconcile_previews(self, live_ids):
        for tab in self.generate_tabs():
            tab.reconcile_preview(live_ids)

    def reread_folder_buttons(self):
        for tab in self.generate_tabs():
            tab.reread_folder_buttons()

    def release_media(self, paths):
        for tab in self.generate_tabs():
            tab.release_media(paths)

    def capture_state(self) -> dict:
        tabs = []
        for index in range(self.count()):
            tab = self.widget(index)
            if isinstance(tab, TabToFill):
                tabs.append(tab.saved.entry)
            elif isinstance(tab, GenerateTab):
                settings = tab.current_config()
                tabs.append(saved_entry(settings, tab.launched_runs(), tab.saved_layout(),
                                        self.tabText(index), tab.tab_mark_source()))
        return {"tabs": tabs, "current": self.currentIndex()}

    def restore_state(self, state: dict):
        if self._client is None:
            return
        restored, current = parse_tabs_state(state)
        if not restored:
            return
        if any(saved.title is None for saved in restored):
            self._put_back_at_once(restored, current)
            return
        self._fills_at_once = False
        try:
            with self._the_front_changes_once():
                self._discard_all_subtabs()
                for saved in restored:
                    self.addTab(TabToFill(saved), self._mark_of(saved.mark), saved.title)
                if 0 <= current < self.count():
                    self.setCurrentIndex(current)
        finally:
            self._fills_at_once = True
        front = self.currentWidget()
        self._to_fill = [front, *(stand_in for stand_in in self._tabs_to_fill()
                                  if stand_in is not front)]
        if not self.window().isVisible():
            self._fill_now(front)
        self._fill.start()

    def _put_back_at_once(self, restored: list[SavedTab], current: int) -> None:
        self._discard_all_subtabs()
        for saved in restored:
            tab = self._add_subtab()
            for _step in tab.restoring(saved):
                pass
        if 0 <= current < self.count():
            self.setCurrentIndex(current)

    def _tabs_to_fill(self) -> list[TabToFill]:
        return [w for i in range(self.count())
                if isinstance((w := self.widget(i)), TabToFill)]

    def _fill_a_step(self) -> bool:
        if not self._to_fill:
            return False
        stand_in = self._to_fill[0]
        if next(self._steps_filling(stand_in), _FILLED) is _FILLED:
            self._forget_the_fill_of(stand_in)
        return True

    def _fill_now(self, stand_in: TabToFill) -> None:
        if not self._fills_at_once:
            return
        steps = self._steps_filling(stand_in)
        if steps.gi_running:
            return
        for _step in steps:
            pass
        self._forget_the_fill_of(stand_in)

    def _fill_every_tab_now(self) -> None:
        for stand_in in self._tabs_to_fill():
            self._fill_now(stand_in)

    def _steps_filling(self, stand_in: TabToFill) -> Iterator[None]:
        if stand_in not in self._fills:
            self._fills[stand_in] = self._filled(stand_in)
        return self._fills[stand_in]

    def _forget_the_fill_of(self, stand_in: TabToFill) -> None:
        if stand_in in self._to_fill:
            self._to_fill.remove(stand_in)
        steps = self._fills.pop(stand_in, None)
        if steps is not None and not steps.gi_running:
            steps.close()

    def _filled(self, stand_in: TabToFill) -> Iterator[None]:
        tab = self._new_tab(built_at_once=False, parent=self._stack)
        try:
            yield from tab.building_its_ui()
            self._wired(tab)
            yield
            self.tab_added.emit(tab)
            yield
            yield from tab.restoring(stand_in.saved)
        except GeneratorExit:
            if shiboken6.isValid(tab):
                tab.deleteLater()
            raise
        self._put_in_place(stand_in, tab)

    def _put_in_place(self, stand_in: TabToFill, tab: GenerateTab) -> None:
        index = self.indexOf(stand_in)
        shown = (tab.displayed_row() or {}).get("prompt_id")
        if index < 0 or (shown and self._filled_tab_showing(shown)):
            if index >= 0:
                self._discard_subtabs([index])
            tab.deleteLater()
            return
        with self._the_front_changes_once():
            self.insertTab(index, tab, self._mark_of(tab.tab_mark_source()), tab.title())
            if self.currentWidget() is stand_in:
                self.setCurrentIndex(index)
            self.removeTab(index + 1)
        stand_in.deleteLater()
