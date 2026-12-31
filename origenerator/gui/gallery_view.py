from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import NamedTuple

from funestra.hud_place import HudPlace
from funestra.omnipause import ENTER, LEAVE, turn_the_room
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from shared_ui import press_timing
from shared_ui.find_bar import FindBar
from shared_ui.message_shape import ERROR, INFO
from shared_ui.tick_control import TickControl

from origenerator import (
    alert,
    combine_runs,
    gallery,
    outside_videos,
    timing,
    trash_collection,
)
from origenerator.action_setter_tool import SetterHost, ThrownInto
from origenerator.branch_session import is_branch_session
from origenerator.comfyui_api import format_execution_error, one_queue_read
from origenerator.comfyui_client import ComfyUIClient
from origenerator.config import (
    OUTPUT_PLACES,
    THUMB_DIR,
)
from origenerator.db import Database, NewRequest
from origenerator.db_generations import ENHANCE_WHEN_FINISHED, TRASH_WHEN_FINISHED
from origenerator.deferred import behind_the_press, defer
from origenerator.evolver_trash import in_the_background as delete_through_evolver
from origenerator.fixes_being_chosen import FixesBeingChosen
from origenerator.fun_time_bridge import ask_for_origenerator_mode
from origenerator.fun_time_mode import FunTimeSession
from origenerator.gallery.collection import (
    ALL_ITEMS_KEY as _ALL_ITEMS_KEY,
)
from origenerator.gallery.collection import (
    EXPERIMENTS_KEY as _EXPERIMENTS_KEY,
)
from origenerator.gallery.collection import (
    FAVORITES_KEY as _FAVORITES_KEY,
)
from origenerator.gallery.collection import (
    POPULATING_KEY as _POPULATING_KEY,
)
from origenerator.gallery.collection import (
    TRASH_KEY as _TRASH_KEY,
)
from origenerator.gallery.collection import (
    FolderCollection,
    folder_collection,
)
from origenerator.gallery.geometries import (
    SEPARATE as _SEPARATE,
)
from origenerator.gallery.geometries import (
    TOGETHER as _TOGETHER,
)
from origenerator.gallery.geometries import (
    geometry_holding as _geometry_holding,
)
from origenerator.gallery_edits import (
    GalleryEdits,
    GalleryEnvironment,
)
from origenerator.generation_config import (
    filled_params,
    randomize_seeds,
    what_a_request_makes,
    would_reproduce_a_completed_run,
)
from origenerator.generation_state import GenerationSource
from origenerator.gui import corner_buttons, omnipause, square_buttons, thin_divider
from origenerator.gui.action_row import sides_under
from origenerator.gui.app_buttons import AppButtons, AppHandlers
from origenerator.gui.app_keys import AppKeys, Presses
from origenerator.gui.app_title import under
from origenerator.gui.busy_cursor import spin_the_pointer
from origenerator.gui.choosing_fixes import ChoosingFixes
from origenerator.gui.combination import Combination
from origenerator.gui.combine_controller import CombineController, CombineParts
from origenerator.gui.copy_names import copy_names, offer_copy_names_above_a_line
from origenerator.gui.deleting import asked_to_delete
from origenerator.gui.drop_target import DropTarget
from origenerator.gui.drop_zone import DropZone
from origenerator.gui.enhance_controller import (
    ALREADY_AT_THESE_SETTINGS,
    EnhanceController,
    EnhanceParts,
)
from origenerator.gui.enhance_settings_drags import EnhanceSettingsDrag, SettingsDropOnTheButton
from origenerator.gui.fitting_scroll import FittingScroll
from origenerator.gui.folder_actions import FolderActions
from origenerator.gui.folder_icons import collection_mark
from origenerator.gui.folder_path import FolderPath
from origenerator.gui.folder_switches import FolderSwitches
from origenerator.gui.folder_tree import TREE_KEY_ROLE as _TREE_KEY_ROLE
from origenerator.gui.gallery_navigation import NavigationController
from origenerator.gui.gallery_pane import (
    REROLL_VIDEO,
    GalleryPane,
    GalleryPaneScrollArea,
    LeadTiles,
    PaneHost,
    TreeNavigation,
)
from origenerator.gui.gallery_pane_buttons import (
    GROUP_TIP,
    POPULATE_TIP,
    Button,
    ButtonHandlers,
    ButtonStates,
    GalleryPaneButtons,
    OfferedPress,
    populate_elsewhere_tip,
)
from origenerator.gui.gallery_search import GallerySearchController, SearchScope
from origenerator.gui.gallery_tree import (
    GROUP_ROLE as _GROUP_ROLE,
)
from origenerator.gui.gallery_tree import (
    GalleryTree,
    GeometryModel,
    takes_a_favorite,
)
from origenerator.gui.gallery_view_parts import NO_SHARED, Shared
from origenerator.gui.generate_pane import GeneratePane, TabViews
from origenerator.gui.generation_failed import GenerationFailed
from origenerator.gui.header_parts import HeadingOverParts, with_at_its_right_end
from origenerator.gui.inflight import (
    ALREADY_MAKING_ONE_TIP,
    CANCEL_TEXT,
    WaitNote,
    cancel_tooltip,
    queue_wait_text,
    stop_populate_text,
    stop_populate_tooltip,
)
from origenerator.gui.item_tile import ItemTile
from origenerator.gui.item_type_icon import ItemTypeIcon
from origenerator.gui.job_queue import JobQueue
from origenerator.gui.library_redraws import LibraryRedraws
from origenerator.gui.look_training_controller import LookTrainingController
from origenerator.gui.modify_batch_tile import ModifyBatchTile
from origenerator.gui.motion_hud import apply_motion_key
from origenerator.gui.new_tile import NewTile
from origenerator.gui.off_thread import run_off_thread
from origenerator.gui.one_change_per_fill import OneChangePerFill
from origenerator.gui.open_setters import OpenSetters
from origenerator.gui.osr2_control import FunscriptsSwitch
from origenerator.gui.osr2_controls import Osr2Controls
from origenerator.gui.osr2_driving import Osr2Driving
from origenerator.gui.pane_arrangement import PaneArrangement
from origenerator.gui.panes import (
    FootSplitter,
    PaneSplitter,
    hold_the_borders_still,
    pane,
)
from origenerator.gui.populate_controller import PopulateController
from origenerator.gui.prompt_reveal import reveal_prompt
from origenerator.gui.request_aims import RequestAims
from origenerator.gui.shown_job_queue import ShownJobQueue, read_foreign_queue
from origenerator.gui.site_generations import SiteGenerations
from origenerator.gui.slideshow_clip_seconds import ClipSeconds
from origenerator.gui.slideshow_director import (
    DirectorSources,
    DirectorSurroundings,
    SlideshowDirector,
)
from origenerator.gui.slideshow_wiring import Listing
from origenerator.gui.sort_by import SortBy
from origenerator.gui.starting_rows import StartingRows
from origenerator.gui.toc_editing import (
    AroundAnEdit,
    TocEditing,
    names_of_the_picked_folders,
    saved_custom_collection,
)
from origenerator.gui.two_screens import TwoScreens
from origenerator.gui.voice_router import VoiceRouter, VoiceSources, VoiceSwitches
from origenerator.item_geometry import (
    base_of as _base_of,
)
from origenerator.item_geometry import (
    geometry_key,
    plays_in_a_slideshow,
    requested_geometry,
    row_geometry,
    what_plays_at,
)
from origenerator.item_geometry import (
    geometry_of as _geometry_of,
)
from origenerator.item_geometry import (
    split_key as _split_collection_key,
)
from origenerator.item_names import ItemNames
from origenerator.job_rows import JobRows
from origenerator.library_readings import LibraryReadings, Prepared, Read
from origenerator.media import MediaType
from origenerator.one_look import Look, a_look_in, folders_listed_in, looking_once, one_look
from origenerator.output_places import OutputFolders
from origenerator.prompt_tokens import boxed_as_typed
from origenerator.radio import OrigeneratorRadio
from origenerator.setting_advice import files_not_installed, made_with_files_not_installed
from origenerator.trash import Trash
from origenerator.voice.app_commands import AppCommand
from origenerator.workflows import WORKFLOW_REGISTRY, workflow_named
from origenerator.workflows.derived_size import input_image_file

logger = logging.getLogger(__name__)


_POLL_INTERVAL_MS = 1500
_FOLDERS_A_CLICK_KEEPS_LISTED = 16
_SATELLITE_GEOMETRIES = ("portrait", "landscape")
_DELETE_FAILED = "Delete failed"
_COULD_NOT_DELETE = "Could not delete the selected item(s)"


def _say_why_it_failed(error: Exception, *, failed: str, could_not: str, logged: str) -> None:
    logger.error(logged, exc_info=error)
    alert.error(failed, f"{could_not}:\n\n{error}", a_session_can_work_on=True)


def _row_under(row, folder_key: str):
    if row is None or _geometry_of(folder_key) is not None:
        return None
    return next((child for child in (row.child(i) for i in range(row.childCount()))
                 if _base_of(child.data(0, _TREE_KEY_ROLE)) == folder_key), None)


def _why_its_files_are_gone(row: dict) -> str | None:
    workflow = WORKFLOW_REGISTRY[row["workflow_name"]]
    missing = files_not_installed(filled_params(row, workflow), workflow)
    return made_with_files_not_installed(missing) if missing else None


def _why_new_is_grayed(row: dict, job) -> str | None:
    return _why_its_files_are_gone(row) or (None if job is None else ALREADY_MAKING_ONE_TIP)


ONLY_A_LEAF_IS_DELETED = "Only a leaf folder can be deleted"


def _stacked(*widgets: QWidget) -> QWidget:
    stacked = QWidget()
    column = QVBoxLayout(stacked)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(0)
    for widget in widgets:
        column.addWidget(widget, 1 if widget is widgets[-1] else 0)
    return stacked




def _held_in_a_row(header: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.addWidget(header)
    return row


def _generate_with_random_seeds_text(rows: list[dict]) -> str:
    if len(rows) == 1:
        return "Generate with random seed"
    return f"Generate {gallery.counted(rows)} with random seeds"

def _an_image_on_its_way(row: dict) -> bool:
    return gallery.is_in_progress(row) and gallery.media_type_of_row(row) == MediaType.IMAGE


class GalleryView(QWidget):
    run_ended = Signal(object)
    quit_asked = Signal()
    slideshows_moved = Signal()

    def __init__(self, db: Database, *,
                 client: ComfyUIClient | None = None,
                 actions: GalleryEdits | None = None,
                 fun_time: FunTimeSession | None = None,
                 shared: Shared = NO_SHARED,
                 the_rest_later: bool = False):
        super().__init__()
        self._db = db
        self._prompt_heights = shared.prompt_heights
        self._two_screens = shared.two_screens or TwoScreens(self)
        self._app_title = shared.app_title
        self._client = client
        self._fun_time = fun_time
        square_buttons.draw_in_fun_time(fun_time is not None)
        self._radio = shared.radio if shared.radio is not None else OrigeneratorRadio()
        omnipause.holds(self._radio)
        self.osr2 = Osr2Driving(
            self._slideshow_in_front, hosted=fun_time is not None,
            robot_hand=shared.robot_hand, device_on=shared.device_on, waits_for_the_window=shared.device_waits_for_the_window, parent=self)
        self._clip_seconds = ClipSeconds(parent=self)
        self._build_the_queue_of_runs(db, client)
        self._item_names = ItemNames(db)
        self.library = LibraryReadings(db, self._item_names, shared.publish_names,
                                       populating=self._populated_ids)
        self._redraws = LibraryRedraws(
            version=db.library_version, drawn_version=lambda: self.library.drawn_version,
            read=lambda *, even_unmoved: self._read_and_work_out(None, even_unmoved=even_unmoved),
            draw=self._draw_a_read, off_thread=self._read_off_the_window_thread)
        self._build_what_the_satellites_play(db, client)
        self._edits_given = actions
        self._button_aims = OneChangePerFill(self._aim_every_button)
        self.rest_built = False
        self._went_to: tuple[str | None, str] | None = None
        if not the_rest_later:
            self.build_the_rest()

    def _build_what_the_satellites_play(self, db, client):
        self._build_the_toc()
        self._gallery_pane: GalleryPane | None = None
        self._starting = StartingRows(self)
        self.job_queue = ShownJobQueue(
            self._jobs, client, starting=self._starting,
            in_flight=self._in_flight_items,
            listed=lambda: (self.library.reading.job_rows, self.library.requests), asks_over=self)
        self.sort_by = SortBy()
        self.slideshows = SlideshowDirector(
            self,
            DirectorSources.of_this_library(db=db, jobs=self._jobs, names=self._item_names,
                                            library=lambda: self.library.reading, listing=self.listing,
                                            chosen_sort=self.sort_by.chosen),
            DirectorSurroundings(
                clip_seconds=self._clip_seconds, robot_hand=self.osr2.robot_hand, osr2=self.osr2,
                job_queue=self.job_queue, fun_time=self._fun_time,
                radio=self._radio, turn_the_radio_on=lambda: self.set_radio_enabled(True),
                enhancing_of=lambda: self.enhance,
                two_screens=self._two_screens,
                slideshows_moved=self._slideshows_moved))

    def _slideshows_moved(self) -> None:
        self.slideshows_moved.emit()
        if self.rest_built:
            self._re_aim_every_button()

    def _in_flight_items(self, listed: JobRows | None = None, requests=None) -> list:
        if self._gallery_pane is None:
            return []
        on_a_site = self._sites.making()
        return [item for item in self._gallery_pane.inflight_items(listed, requests)
                if item.key not in on_a_site]

    def every_satellite_has_its_list(self) -> bool:
        return all(self.slideshows.region_slideshow(geometry) is not None
                   for geometry in _SATELLITE_GEOMETRIES
                   if self._fun_time is not None and self._fun_time.funestra(geometry) is not None)

    def build_the_rest(self) -> None:
        for piece in self.pieces_of_the_rest():
            piece()

    def pieces_of_the_rest(self) -> list[Callable[[], None]]:
        if self.rest_built:
            return []
        return [lambda: self._build_the_panes(self._db, self._client), self._build_the_edits,
                self._build_ui, self._start_answering]

    def _build_the_edits(self) -> None:
        db = self._db
        self._edits = self._edits_given or GalleryEdits(
            db, OUTPUT_PLACES, Trash.of(OUTPUT_PLACES),
            environment=GalleryEnvironment(
                release_files=self._release_held_media, thumb_dir=THUMB_DIR,
                cancel_enhancements=self.enhance.cancel_for_delete,
                bring_in=partial(outside_videos.bring_in_one, db),
                delete_for_good=delete_through_evolver,
            ),
        )
        self.toc_editing = TocEditing(
            self._tree, self.toc, edits=self._edits, library=self.library,
            folder_switches=self._folder_switches, asks_over=self,
            screen=AroundAnEdit(
                refresh=self.refresh, re_aim_every_button=self._re_aim_every_button,
                delete_rows=self._delete_rows, current_group=self.current_group,
                showing_search=self._gallery_pane.showing_search,
                draw_folder_favorite=self._draw_a_folders_favorite,
                forget_folders=self._forget_folders))
        DropTarget(self._scroll, self.toc_editing.landing_in_the_open_collection,
                   self.toc_editing.dropped)
        self._gallery_pane.folder_menu_requested.connect(self.toc_editing.folder_context_menu)
        self._tree.context_menu_requested.connect(self.toc_editing.tree_context_menu)
        self._tree.favorite_clicked.connect(self.toc_editing.toggle_favorite)
        self._tree.delete_clicked.connect(self.toc_editing.delete_folder_by_key)
        self._tree.dropped.connect(self.toc_editing.dropped)

    def _start_answering(self) -> None:
        self._voice.bind_the_buttons(
            VoiceSwitches(
                populate=self._buttons.populate, radio=self._radio_switch(),
                drive=self._the_osr2_switch(), funscripts=self._the_funscript_switch(),
                mic=self._mic_switch(),
                reference=self._app_buttons.reference),
            enhance=(OfferedPress(self._enhance_the_picked_offer),
                     self.enhance.enhance_the_selection),
            actions={
                AppCommand.BACK: (self._buttons.back, self._go_back),
                AppCommand.FORWARD: (self._buttons.forward, self._go_forward),
                AppCommand.CULL: (OfferedPress(self._delete_the_picked_offer),
                                  self._delete_selection),
                AppCommand.FAVORITE: (OfferedPress(self._favorite_the_picked_offer),
                                      self._favorite_selection),
                AppCommand.UNDO: (self._buttons.undo, self._undo),
                AppCommand.REDO: (self._buttons.redo, self._redo),
                AppCommand.GROUP: (self._buttons.group, self.toc_editing.group_the_picked),
            },
            quit=self.quit_asked.emit,
        )
        self._re_aim_every_button()
        self.keys = AppKeys(
            self, find_bar=self._find_bar, generate_pane=self.generate_pane,
            standalone=lambda: self._fun_time is None,
            presses=Presses(
                delete=self._delete_selection, copy_names=self._copy_names_of_the_selection,
                undo=self._undo, redo=self._redo, open_find=self._open_find,
                pause_or_play=self.slideshows.pause_or_play_the_room,
                relieve=self.relieve,
                accept=self.accept_what_the_mic_was_not_sure_of,
                motion_key=self._motion_key,
                slideshows_key=self.slideshows.take_key))
        self.keys.intercept(True)

        self._poll_inflight = False
        self._last_poll_read = None
        self._folders_listed_at_the_last_redraw: list[Path] = []
        self._folders_clicks_listed: list[Path] = []
        self._look_for_clicks: Look | None = None
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(_POLL_INTERVAL_MS)
        self._poll_timer.timeout.connect(self._poll)
        self._poll_timer.start()
        self.rest_built = True
        defer(self, self.carry_out_when_finished)

    def _build_the_queue_of_runs(self, db, client):
        self._jobs = JobQueue(db, client)
        self._jobs.changed.connect(self._rerender_current_leaf)
        self._jobs.changed.connect(self._reconcile_generating)
        self._jobs.preview.connect(self._on_reroll_preview)
        self._jobs.finished.connect(self._on_reroll_finished)
        self._jobs.failed.connect(self._on_reroll_failed)
        self._jobs.run_ended.connect(self.run_ended)
        self._sites = SiteGenerations(db, OutputFolders(OUTPUT_PLACES, THUMB_DIR), self)
        self._sites.finished.connect(self._on_reroll_finished)
        self._sites.failed.connect(self._on_generation_failed)
        self._generation_failed = GenerationFailed(self)
        self._populate = PopulateController(self._start_populate_reroll)
        self._populate.stopped.connect(self._on_populate_stopped)
        self._populate_settings: dict = {}
        self._selected_reroll_key: str | None = None
        self._lead_drawn_for: tuple | None = None

    def _build_the_panes(self, db, client):
        self._selected_row: dict | None = None
        self._scroll = GalleryPaneScrollArea()
        self._gallery_pane = GalleryPane(
            self._scroll, db, self._jobs, self._populate,
            PaneHost(
                rows=lambda: self.library.reading.rows,
                animated_preview=self.animated_preview,
                enhancing=lambda: self.enhance,
                experiments_enabled=self.experiments_enabled,
                lead_tiles=self._lead_tiles,
                item_name=self._item_names.of,
                tree=TreeNavigation(
                    listed_key=self.toc.listed_key,
                    folder_context=self.toc.folder_context,
                    group_for_key=self.group_for_key,
                ),
                sort_by=self.sort_by,
            ),
        )
        self.sort_by.changed.connect(self._redraw_in_the_new_order)
        self.search = GallerySearchController(
            self, parent=self, library=self.library, toc=self.toc, pane=self._gallery_pane)
        self._gallery_pane.pane_reset.connect(self._forget_the_lead_drawn)
        self._gallery_pane.thumbnail_activated.connect(self._on_thumbnail_clicked)
        self._gallery_pane.tab_pin_requested.connect(self.pin_generate_tab)
        self._gallery_pane.item_jump_requested.connect(self.follow_link)
        self._gallery_pane.folder_open_requested.connect(self._go_to_folder)
        self._gallery_pane.reveal_reroll_requested.connect(self._reveal_reroll)
        self._gallery_pane.menu_requested.connect(self.generation_menu)
        self._gallery_pane.trash_menu_requested.connect(self._trash_menu)
        self._gallery_pane.item_action_triggered.connect(self.run_item_action)
        self._gallery_pane.seed_reroll_requested.connect(self._reroll_item_seed)
        self._gallery_pane.experiment_verdict.connect(self._on_experiment_verdict)
        self._gallery_pane.trash_action_triggered.connect(self._on_trash_action)
        self._gallery_pane.cancel_requested.connect(self._cancel_job)
        self._gallery_pane.selection_changed.connect(self._re_aim_every_button)
        self._pending_key: str | None = None
        self._pending_selection: str | None = None
        self._pending_combine_key: str | None = None
        self._navigation = NavigationController(
            self, search=self.search, toc=self.toc, pane=self._gallery_pane)
        self._trail = (False, False)
        self._gallery_pane.slideshow_requested.connect(self.slideshows.open_on_tile)
        self.combine = CombineController(
            self,
            CombineParts(
                jobs=self._jobs, client=client, info_tabs_of=lambda: self.generate_pane,
                slideshows=self.slideshows, starting=self._starting,
                names=self._item_names),
            parent=self, db=db, library=self.library)
        self.enhance = EnhanceController(
            self,
            EnhanceParts(
                jobs=self._jobs, gallery_pane=self._gallery_pane,
                slideshows=self.slideshows, info_tabs_of=lambda: self.generate_pane),
            db=db, library=self.library)
        self._folder_switches = FolderSwitches(self, db, self.enhance, library=self.library)
        self.enhance.pane.take_folders_settings_from(
            self._folder_switches.enhance_params_of_the_one_enhancing)
        self.enhance.after_restoring(
            self._folder_switches.keep_the_settings_of_folders_switched_on_before_settings_were_kept)
        self._jobs.changed.connect(self.enhance.reconcile)
        self._jobs.enhance_images_with(self.enhance.enhance_a_videos_start_image)
        self._look_training = LookTrainingController(
            self._jobs, info_tabs_of=lambda: self.generate_pane, parent=self)
        open_setters = OpenSetters()
        self._setter_host = SetterHost(
            lambda library: ThrownInto(library, self._delete_rows, self.restore_from_trash),
            open_setters.hold, self.slideshows.pause_or_play_the_room)
        self._voice = VoiceRouter(
            self, VoiceSources(db=db, slideshows=self.slideshows, client=client,
                               starting=self._starting, jobs=self._jobs, setters=open_setters,
                               toc=self.toc, pane=self._gallery_pane, enhance=self.enhance,
                               combine=self.combine),
            parent=self, robot_hand=self.osr2.robot_hand)
        self._gallery_pane.selection_changed.connect(self._note_picks_for_the_voice)

    def _note_picks_for_the_voice(self) -> None:
        self._voice.note_picks(self._gallery_pane.picks(), now=time.monotonic())

    def _motion_key(self, key) -> bool:
        if key == Qt.Key.Key_Space:
            self.slideshows.set_the_room_paused(True)
            return True
        if not apply_motion_key(self.osr2.robot_hand, key,
                                robot_hand_drives=self.osr2.robot_hand_drives,
                                playback_speed=self.slideshows.step_the_playback_speed):
            return False
        self._osr2_controls.refresh()
        return True

    def _build_ui(self):
        layout = QVBoxLayout(self)
        toc = self._build_toc_pane()
        gallery_pane = self._build_gallery_pane()
        self._arrangement = PaneArrangement(
            toc=toc, gallery_pane=gallery_pane, generate_column=self._build_generate_pane(),
            generate_pane=self.generate_pane, queue=self.job_queue.view)
        self.job_queue.changed.connect(self._tell_of_the_queue)
        self._folder_actions.saved.connect(self.generate_pane.hear_actions)
        layout.addWidget(self._arrangement.panes, 1)
        self.wear_the_room(self._fun_time)

    def _build_the_toc(self):
        self.toc = GalleryTree()
        self._tree = self.toc.widget
        self._tree.draw_at_the_huds_scale(hosted=self._fun_time is not None)

    def _build_toc_pane(self):
        self._tree.geometries_changed.connect(self._on_geometries_changed)
        self._tree.currentItemChanged.connect(self._on_folder_selected)
        # Qt emits itemSelectionChanged after currentItemChanged, so the selection has the last word on what the panes show.
        self._tree.itemSelectionChanged.connect(self._on_tree_selection_changed)
        finding, toc_column = pane()
        toc_column.addWidget(self.search.row)
        toc_column.addWidget(thin_divider.across())
        toc_column.addWidget(self._tree, 1)
        combining, combining_column = pane()
        combining_column.addWidget(self.combine.widget)
        if self.combine.widget.isHidden():
            combining.hide()
        sections = [finding, combining]
        self._osr2_controls = None
        self._motion_pane = None
        if self.osr2.robot_hand is not None:
            self._osr2_controls = Osr2Controls(self.osr2.robot_hand, control=self.osr2.control,
                                               say=self.slideshows.say)
            hud_scroll = FittingScroll(self._osr2_controls)
            self._motion_pane, hud_column = pane()
            hud_column.addWidget(hud_scroll)
            sections[0] = _stacked(self._motion_pane, thin_divider.across(), finding)
        toc = PaneSplitter(Qt.Orientation.Vertical, "left_pane_sections")
        for section in sections:
            toc.addWidget(section)
        toc.setStretchFactor(0, 1)
        return toc if self._app_title is None else under(self._app_title, toc)

    def _build_gallery_pane(self):
        gallery_pane, gallery_column = pane()
        self._folder_path = FolderPath()
        self._folder_path.folder_chosen.connect(self._go_to_folder)
        self._folder_actions = FolderActions(self._db)
        self._folder_actions.set_setter_host(self._setter_host)
        self._buttons = GalleryPaneButtons(
            ButtonHandlers(
                go_back=self._go_back,
                go_forward=self._go_forward,
                undo=self._undo,
                redo=self._redo,
                start_slideshow=self.slideshows.start,
                toggle_populate=self._toggle_populate,
                go_to_populating_folder=self._go_to_populating_folder,
                favorite=self._switch_the_open_folders_favorite,
                enhance=self._switch_the_open_folders_enhance,
                group=self.toc_editing.group_the_picked,
                delete=self._delete_the_open_folder,
            ),
            hosted=self._fun_time is not None,
        )
        self._app_buttons = AppButtons(
            AppHandlers(quit=self.quit_asked.emit,
                        pause_or_play=self.slideshows.pause_or_play_the_room,
                        toggle_mic=self._voice.mic_toggled, toggle_radio=self._on_radio_toggle),
            self._two_screens)
        if self._app_title is not None:
            self._app_title.hold(self._app_buttons.groups)
        else:
            self._app_buttons.keep_out_of_sight_in(self)
        EnhanceSettingsDrag(self._buttons.enhance,
                            self._folder_switches.enhance_params_of_the_open_folder)
        EnhanceSettingsDrag(self.enhance.pane, lambda: self.enhance.settings.params)
        SettingsDropOnTheButton(
            self._buttons.enhance, self._folder_switches.enhance_params_of_the_one_enhancing,
            takes_them=self._folder_switches.the_open_folder_takes_enhance_settings,
            keep=self._folder_switches.keep_enhance_params_of_the_open_folder)
        self._avg_label = QLabel("")
        self._avg_label.setObjectName("mutedLabel")
        gallery_column.addLayout(_held_in_a_row(HeadingOverParts(
            with_at_its_right_end(self._folder_path, self._avg_label),
            self._buttons, self.sort_by, self._folder_actions)))
        self._experiments_cb = TickControl("Run experiments while the app is closed")
        self._experiments_cb.toggled.connect(self._on_experiments_toggled)
        self._experiments_cb.setEnabled(not is_branch_session())
        self._experiments_status = QLabel("")
        self._experiments_status.setObjectName("mutedLabel")
        self._experiments_bar = QWidget()
        experiments_row = QHBoxLayout(self._experiments_bar)
        experiments_row.setContentsMargins(0, 0, 0, 0)
        experiments_row.addWidget(self._experiments_cb)
        experiments_row.addWidget(self._experiments_status)
        experiments_row.addStretch(1)
        self._experiments_bar.hide()
        self._sync_experiments_bar()
        gallery_column.addWidget(self._experiments_bar)
        gallery_column.addWidget(self.search.bar)
        gallery_column.addWidget(thin_divider.across())
        self._scroll.setWidgetResizable(True)
        self._scroll.background_clicked.connect(
            self._gallery_pane.clear_thumbnail_selection)
        gallery_column.addWidget(self._scroll, 1)
        enhance, enhance_column = pane()
        enhance_column.addWidget(self.enhance.pane)
        browsing = FootSplitter("browser_and_enhance")
        browsing.addWidget(gallery_pane)
        browsing.addWidget(enhance)
        browsing.setStretchFactor(0, 1)
        browsing.setStretchFactor(1, 0)
        return browsing

    def _build_generate_pane(self):
        self.generate_pane = GeneratePane(
            self._client, self._db, fun_time=self._fun_time,
            views=TabViews(heights=self._prompt_heights, names=self._item_names, library=self.library,
                           animated_preview=self.animated_preview,
                           requests=self._voice.requests, request_aims=RequestAims(self),
                           site_prices=self._sites.prices_of_form))
        self.choosing_fixes = ChoosingFixes(
            FixesBeingChosen(self._db, OUTPUT_PLACES, THUMB_DIR, off_thread=self.off_thread,
                             written=self.slideshows.show_again),
            db=self._db, tabs=self.generate_pane, slideshows=self.slideshows,
            read_the_gallery_again=self.refresh, parent=self)
        self._find_bar = FindBar("Find in prompts:", "a word you wrote…",
                                 dismiss_key="Esc", reveal=reveal_prompt)
        self.generate_pane.tab_added.connect(self._wire_generate_tab)
        for tab in self.generate_pane.generate_tabs():
            self._wire_generate_tab(tab)
        self.generate_pane.currentChanged.connect(self._on_front_tab_changed)
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._radio.stop)
        self.generate_pane.generate_requested.connect(self._on_generate_requested)
        self.generate_pane.turn_generate_requested.connect(self._on_turn_generate_requested)
        self.generate_pane.turn_cancel_requested.connect(self._cancel_job)
        self.generate_pane.modify_batch_requested.connect(self._on_modify_batch_requested)
        self.generate_pane.folder_requested.connect(self._go_to_folder)
        generate_pane = QWidget()
        info_column = QVBoxLayout(generate_pane)
        info_column.setContentsMargins(0, 0, 0, 0)
        info_column.addWidget(self.generate_pane, 1)
        info_column.addWidget(self._find_bar)
        return generate_pane

    def become_hosted(self, session) -> None:
        self._app_buttons.radio.setChecked(False)
        self._app_buttons.mic.setChecked(False)
        self.osr2.let_go_for_a_session()
        self._fun_time = session
        self._tree.draw_at_the_huds_scale(hosted=True)
        self._draw_every_square_again(in_fun_time=True)
        self.slideshows.become_hosted(session)
        self.generate_pane.become_hosted(session)
        self._voice.become_hosted()
        self._buttons.become_hosted()
        if self._motion_pane is not None:
            self._motion_pane.hide()
        self.osr2.leave_the_device_to_the_session()
        self.wear_the_room(session)

    def _draw_every_square_again(self, *, in_fun_time: bool) -> None:
        square_buttons.draw_in_fun_time(in_fun_time)
        square_buttons.draw_every_square_again(self)
        for corners in self.findChildren(corner_buttons.CornerButtons):
            corners.draw_at_the_huds_scale_again()
        for drawn in (*self.findChildren(ItemTypeIcon), *self.findChildren(ItemTile),
                      *self.findChildren(DropZone),
                      *sides_under(self)):
            drawn.draw_at_the_huds_scale_again()

    def wear_the_room(self, session) -> None:
        wants_the_fold = session is not None and not session.in_a_headset
        if wants_the_fold and not self._arrangement.folded:
            self._arrangement.fold_into_the_session_column()
        elif self._arrangement.folded and not wants_the_fold:
            self._arrangement.unfold_from_the_session_column()
        hold_the_borders_still(self, session is not None)

    def become_standalone(self) -> None:
        self.set_room_paused(False)
        self.osr2.take_the_device_back()
        if self._motion_pane is not None:
            self._motion_pane.show()
        self._fun_time = None
        self._tree.draw_at_the_huds_scale(hosted=False)
        self._draw_every_square_again(in_fun_time=False)
        self.slideshows.become_standalone(self.osr2.robot_hand)
        self.generate_pane.become_standalone()
        self._buttons.become_standalone()
        self._voice.become_standalone(
            self.osr2.robot_hand, radio=self._radio_switch(), drive=self._the_osr2_switch(),
            funscripts=self._the_funscript_switch(), mic=self._mic_switch())
        self.wear_the_room(None)

    def _wire_generate_tab(self, tab):
        tab.link_clicked.connect(self.follow_link)
        tab.go_to_folder_requested.connect(self.follow_link)
        tab.set_folder_check(self._can_open_containing_folder)
        tab.set_making_one_check(
            lambda config: self._config_folder_key(config) in self._live_jobs)
        tab.item_action_requested.connect(self.run_item_action)
        tab.context_menu_requested.connect(
            lambda prompt_id, pos: self.generation_menu([prompt_id], pos))
        tab.displayed_changed.connect(self.enhance.reconcile)
        tab.displayed_changed.connect(lambda tab=tab: self._reconcile_generating_in(tab))
        tab.enhance_requested.connect(lambda pid: self.enhance.enhance_items([pid]))
        tab.versions_delete_requested.connect(self.delete_versions)
        tab.fix_change_requested.connect(self.choosing_fixes.change)
        tab.enhance_again_requested.connect(
            self.choosing_fixes.settled_before(self.enhance.enhance_again))
        tab.set_enhance_settings(self.enhance.settings)
        tab.set_fullscreen_factory(self.slideshows.open_on_preview)
        tab.set_pause_or_play(self.slideshows.pause_or_play_the_room)
        tab.follow_slideshows(self.slideshows.playing)
        tab.set_setter_host(self._setter_host)
        tab.actions_saved.connect(self._folder_actions.hear)
        tab.actions_saved.connect(self.generate_pane.hear_actions)
        tab.cancel_requested.connect(lambda p=tab: self._cancel_tab_reroll(p))
        tab.prompt_fields_changed.connect(self._retarget_find)
        tab.form_edited.connect(self._find_bar.refresh)
        self._look_training.wire(tab)

    def _the_osr2_switch(self):
        return self.osr2.control if self.osr2.robot_hand is not None else None

    def _the_funscript_switch(self):
        return FunscriptsSwitch(self.osr2.control) if self.osr2.robot_hand is not None else None

    def video_in_front(self) -> str | None:
        surface = self._surface_in_front()
        return surface.video_on_screen() if surface is not None else None

    def _surface_in_front(self):
        slideshow = self._slideshow_in_front()
        if slideshow is not None:
            return slideshow
        return self.generate_pane.current_generate_tab()

    def _slideshow_in_front(self):
        return self.slideshows.surface_for(None)

    def group_for_key(self, key: str):
        return self.toc.group_for_key(key)

    def _on_front_tab_changed(self, _index):
        self._reconcile_generating()
        self._retarget_find()

    def _on_radio_toggle(self, on: bool):
        if on:
            if self.isVisible():
                self._radio.start()
        else:
            self._radio.stop()

    def _radio_switch(self) -> QToolButton | None:
        return self._app_buttons.radio if self._fun_time is None else None

    def _mic_switch(self) -> QToolButton | None:
        return self._app_buttons.mic if self._fun_time is None else None

    def radio_enabled(self) -> bool:
        return self._radio_switch() is not None and self._app_buttons.radio.isChecked()

    def set_radio_enabled(self, enabled):
        if self._radio_switch() is not None:
            self._app_buttons.radio.setChecked(bool(enabled))

    def mic_enabled(self) -> bool:
        return self._mic_switch() is not None and self._app_buttons.mic.isChecked()

    def set_mic_enabled(self, enabled):
        if self._mic_switch() is not None:
            self._app_buttons.mic.setChecked(True if enabled is None else bool(enabled))

    def experiments_enabled(self) -> bool:
        return self._experiments_cb.isChecked()

    def set_experiments_enabled(self, enabled):
        self._experiments_cb.setChecked(bool(enabled) and not is_branch_session())

    def flush_queue_to_server(self) -> int:
        return self._jobs.flush_to_server()

    def _on_experiments_toggled(self, _checked: bool):
        self._sync_experiments_bar()

    def _sync_experiments_bar(self):
        if is_branch_session():
            self._experiments_status.setText("")
            self._experiments_cb.setToolTip(
                "A branch preview never queues experiments; only production does")
            return
        self._experiments_status.setText(
            "Variations run after you close the app and land here for review"
            if self.experiments_enabled() else "The graphics card stays all yours"
        )

    def _on_experiment_verdict(self, prompt_id: str, action_id: str):
        if action_id == "keep":
            self._db.set_experiment_verdict(prompt_id, "up")
        else:
            row = self._db.get_generation(prompt_id)
            if row is not None:
                self._edits.reject_experiment(row)
            self._re_aim_every_button()
        self.refresh_off_the_window_thread()

    def _config_folder_key(self, config) -> str:
        return self.library.folder_key_for(config.workflow_name, config.params)

    def _reconcile_generating(self):
        for tab in self.generate_pane.generate_tabs():
            self._reconcile_generating_in(tab)
        self.combine.reconcile_generating()

    def _reconcile_generating_in(self, tab) -> None:
        live = [(origin, job) for origin in tab.launched_runs()
                if (job := self._jobs.job_for_origin(origin)) is not None]
        tab.forget_launched({origin for origin in tab.launched_runs()
                               if origin not in {o for o, _ in live}})
        job = live[0][1] if live else None
        tab.set_generating(job is not None, populating=self._populating(job))
        if tab is self.generate_pane.current_generate_tab():
            tab.reread_generate_button()

    def _populating(self, job) -> bool:
        key = self._job_folder_key(job)
        return key is not None and self._populate.is_active(key)

    def _job_folder_key(self, job) -> str | None:
        if job is None:
            return None
        return next((k for k, jobs in self._jobs.jobs_by_folder.items()
                     if job in jobs), None)

    def _claim_launch(self, key: str):
        tab = self.generate_pane.current_generate_tab()
        job = self._jobs.newest_job_for(key)
        if tab is None or job is None or tab.workflow_and_signature() is None:
            return
        if self._config_folder_key(tab.current_config()) == key:
            tab.note_launched(job.origin)
            self.generate_pane.pin_tab(tab)
            self._reconcile_generating()

    def _cancel_tab_reroll(self, tab):
        for origin in tab.launched_runs():
            job = self._jobs.job_for_origin(origin)
            if job is not None:
                self._cancel_job(job.prompt_id)
                return

    def would_reproduce_a_completed_run(self, workflow, params: dict) -> bool:
        return would_reproduce_a_completed_run(
            self.library.now().rows_made_by(workflow.name), workflow, params)

    def _on_generate_requested(self, workflow_name: str, batch: list[dict]):
        launching = self.generate_pane.current_generate_tab()
        self._generate_from(launching, workflow_name, batch,
                            launching.asked() if launching is not None else None)

    def _on_turn_generate_requested(self, tab, workflow_name: str, params: dict, asked: dict,
                                    the_tab_follows: bool):
        launched = self._generate_from(tab, workflow_name, [params], asked, the_tab_follows=the_tab_follows)
        if launched:
            tab.note_turn_made(launched[0])

    def _generate_from(self, launching, workflow_name: str, batch: list[dict],
                       asked: dict | None, *, the_tab_follows: bool = True) -> list[str]:
        with self._aiming_the_buttons_once_painted():
            return self._generate_and_show(launching, workflow_name, batch, asked,
                                           the_tab_follows=the_tab_follows)

    @contextmanager
    def _aiming_the_buttons_once_painted(self) -> Iterator[None]:
        with self._button_aims.filling(
                then=lambda aim: self._after_painting(lambda: self._aim_from_the_polls_look(aim))):
            yield

    def _aim_from_the_polls_look(self, aim: Callable[[], object]) -> None:
        with self._answering_from_the_polls_look():
            aim()

    def _generate_and_show(self, launching, workflow_name: str, batch: list[dict],
                           asked: dict | None, *, the_tab_follows: bool) -> list[str]:
        launch = self._launch(workflow_name, batch, launching, asked)
        if launch is None:
            return []
        key, launched = launch
        if not the_tab_follows:
            self.refresh_off_the_window_thread()
            return launched
        if launching is not None:
            for prompt_id in launched:
                launching.note_launched(prompt_id, made_of=batch[0])
        if self.toc.item_for(key) is None and self.library.drawn_from is not None:
            self._show_the_run_before_its_folder(key)
            self._after_painting(lambda: self._stand_on_the_run_in_its_new_folder(key))
        else:
            self._stand_on_the_run_or_once_drawn(key)
        return launched

    def _show_the_run_before_its_folder(self, key: str) -> None:
        self._gallery_pane.show_thumbnails(gallery.SettingsGroup(key, "", []))
        if key in self._live_jobs:
            self._enter_reroll_selection(key)
        press_timing.result_drawn()

    def _stand_on_the_run_in_its_new_folder(self, key: str) -> None:
        if self.toc.item_for(key) is None:
            self._draw_the_toc(self.library.as_it_stands())
        self._stand_on_the_run_or_once_drawn(key)

    def _stand_on_the_run_or_once_drawn(self, key: str) -> None:
        if self._stand_on_the_run_in(key):
            press_timing.result_drawn()
            self.refresh_off_the_window_thread()
        else:
            self._stand_on_the_run_once_drawn(key)

    def _launch(self, workflow_name: str, batch: list[dict], launching,
                asked: dict | None) -> tuple[str, list[str]] | None:
        wf = workflow_named(workflow_name)
        if self._client is None or wf is None or not (wf.generates_here or wf.makes_on_its_site):
            return None
        batch = [{**wf.default_params(), **params} for params in batch]
        if asked is not None:
            made = what_a_request_makes(self.library.now().rows_made_by(wf.name), wf, batch[0],
                                        self._db.get_generation(asked["source_prompt_id"]))
            if made is None:
                return None
            batch = [made]
        key = self.library.folder_key_for(workflow_name, batch[0])
        makers = self._sites if wf.makes_on_its_site else self._jobs
        if makers is self._jobs and key in self._live_jobs:
            return None
        if asked is None and self.would_reproduce_a_completed_run(wf, batch[0]):
            batch[0] = randomize_seeds(batch[0], wf.seed_keys())
            if launching is not None:
                launching.use_random_seed()
        with self._db.in_one_go():
            launched = [prompt_id for prompt_id in makers.start_batch(key, wf, batch) if prompt_id]
            if not launched:
                return None
            if launching is not None:
                category, video_id, intent, checked = launching.settings_source()
                for prompt_id in launched:
                    combine_runs.note_its_settings(self._db, prompt_id, category, video_id, checked)
                    combine_runs.note_the_video_it_used(self._db, prompt_id, category, intent,
                                                        video_id)
                    if asked is not None:
                        self._db.record_request(NewRequest(
                            prompt_id=prompt_id, heard="",
                            new_positive=batch[0].get("positive_prompt", ""),
                            new_negative=batch[0].get("negative_prompt", ""), **asked))
        return key, launched

    def _stand_on_the_run_once_drawn(self, key: str) -> None:
        self._once_drawn_unless_he_moved(lambda: self._stand_on_the_run_in(key))

    def _once_drawn_unless_he_moved(self, then: Callable[[], None]) -> None:
        standing = self.toc.selected_folder_key()

        def drawn() -> None:
            if self.toc.selected_folder_key() == standing:
                then()
        self.refresh_off_the_window_thread(drawn)

    def _stand_on_the_run_in(self, key: str) -> bool:
        item = self.toc.item_for(key)
        if item is None:
            return False
        with self._navigation.off_the_record():
            self._show_the_folder_again(item)
        if self._run_being_made_in(key) is not None:
            self._enter_reroll_selection(key)
            self._after_painting(lambda: self._show_the_run_in_its_tab(key))
        self._navigation.record()
        return True

    def showEvent(self, event):
        super().showEvent(event)
        self._poll_timer.start()
        self.keys.intercept(True)
        self.refresh(only_if_moved=True)
        if self.radio_enabled():
            self._radio.start()
        self.osr2.the_window_is_up()

    def hideEvent(self, event):
        super().hideEvent(event)
        if not (event.spontaneous() or self.window().isMinimized()):
            self._poll_timer.stop()

    def closeEvent(self, event):
        """Qt never hides a widget that was never shown, so ``hideEvent`` alone leaves the poll and the key filter armed."""
        self._poll_timer.stop()
        self.keys.intercept(False)
        self.close_the_slideshows()
        self._voice.close()
        self._jobs.close()
        self._sites.close()
        self.choosing_fixes.close()
        super().closeEvent(event)

    def refresh(self, *, only_if_moved: bool = False):
        if not (only_if_moved and self.library.unmoved_since_read()):
            rows, meta = self.library.read()
            if self.library.moved_to(rows, meta) or not only_if_moved:
                self._take_the_moved_library(rows, meta)
        self.slideshows.fill_the_wanted_regions()

    def refresh_off_the_window_thread(self, then: Callable[[], None] | None = None) -> None:
        self._redraws.ask(None if then is None else lambda _drew: then())

    def _draw_a_read(self, read: Read | None, *, even_unmoved: bool) -> bool:
        if read is None:
            self.refresh()
            return True
        if not (self.library.moved_to_read(read) or even_unmoved):
            return False
        self._take_the_moved_library(read.rows, read.meta, read.prepared)
        self.slideshows.fill_the_wanted_regions()
        return True

    def _take_the_moved_library(self, rows, meta, prepared: Prepared | None = None) -> None:
        if self.rest_built:
            self._rebuild(rows, meta, prepared=prepared)
        else:
            self.library.take(rows, meta, self._tree.geometries, prepared)
        self.slideshows.library_moved()

    def _poll(self):
        if self._poll_inflight or (self.window().isMinimized()
                                   and not self.slideshows.any_up()):
            return
        self._poll_inflight = True
        jobs = self._jobs.all_jobs
        targets = [(job.prompt_id, job.state) for job in jobs]
        client = self._client
        self.off_thread(lambda: _fetch_poll_facts(client, targets),
                             lambda facts: self._finish_poll(jobs, facts))

    def _finish_poll(self, jobs, facts):
        try:
            if facts is not None:
                self._apply_poll_facts(jobs, facts)
            self.enhance.put_what_is_locked_first()
        except Exception:
            self._poll_inflight = False
            raise
        read_at = self.library.drawn_version
        work_out, clicks_listed = self._read_and_work_out(self._last_poll_read), tuple(
            self._folders_clicks_listed)
        self.off_thread(lambda: _Polled(work_out(), a_look_in(clicks_listed)),
                        lambda polled: self._finish_poll_rebuild(polled, read_at))

    def _read_and_work_out(self, last, *, even_unmoved: bool = False) -> Callable[[], Read]:
        library, index, geometries = self.library, self.search.index, tuple(self._tree.geometries)
        folders_listed = self._folders_listed_at_the_last_redraw

        def work() -> Read:
            read = library.read_and_prepare(last, geometries, even_unmoved=even_unmoved)
            prepared = read.prepared
            if prepared is None:
                return read
            worked = prepared.library
            return read._replace(prepared=prepared._replace(
                searched=index.worked_out(worked.rows + worked.held_rows,
                                          prepared.named_folders(), item_name=prepared.name_of),
                look=a_look_in(folders_listed)))
        return work

    def _finish_poll_rebuild(self, polled: _Polled | None, read_at: int):
        try:
            if polled is None:
                return
            read, look_for_clicks = polled
            self._last_poll_read = read
            if self.library.is_news(read, read_at):
                self._rebuild(read.rows, read.meta, prepared=read.prepared)
                self.slideshows.note_arrived(self.library.just_arrived)
            else:
                self._gallery_pane.refresh_inflight(read.job_rows, read.requests)
                self.job_queue.update(self.job_queue.items(read.job_rows, read.requests))
            self.enhance.show_where_each_run_is()
            self._refresh_wait_note()
            self._look_for_clicks = look_for_clicks
        finally:
            self._poll_inflight = False

    def _apply_poll_facts(self, jobs, facts: _PollFacts):
        for job in jobs:
            job.reconcile_with(facts.histories.get(job.prompt_id))
            job.take_backlog(facts.backlogs.get(job.prompt_id))
            job.take_executing(job.prompt_id in facts.executing)
        self.job_queue.take_foreign(facts.foreign)

    def _rebuild(self, rows, meta, *, prepared: Prepared | None = None):
        with (one_look(None if prepared is None else prepared.look) as look,
              self._button_aims.filling(), self._gallery_pane.listing_the_jobs_once()):
            self._redraw(rows, meta, prepared)
        self._folders_listed_at_the_last_redraw = folders_listed_in(look)
        self._look_for_clicks = None

    def _redraw(self, rows, meta, prepared: Prepared | None):
        with self._standing_where_the_view_stood():
            trash_collection.settle_regenerations(self._db)
            library = self.library.take(rows, meta, self._tree.geometries, prepared)
            drawn_from = self.library.drawn_from
            self.combine.offer_the_actions(library.animations_made)
            rows = library.rows
            searched = drawn_from.searched
            if searched is None or not self.search.index.take_worked_out(searched):
                self.search.index.update(rows + library.held_rows, drawn_from.named_folders(),
                                         item_name=drawn_from.name_of)
            requests = self.library.requests
            self._gallery_pane.set_model(library, requests=requests)
            self._draw_the_toc(library)
            self._selected_row = None
            self.generate_pane.reconcile_previews(self.library.live_ids)
            self.generate_pane.reread_names()
            self.generate_pane.reread_links()
            self.combine.reread_names()
        self.job_queue.update(self.job_queue.items(library.job_rows, requests))
        self._reconcile_generating()
        self._folder_switches.take_in_the_arrivals()

    @contextmanager
    def _standing_where_the_view_stood(self):
        standing = self.toc.selected_folder_key()
        place = self._gallery_pane.place()
        toc_place = self.toc.place()
        selected_key = standing or self._pending_key
        multi_keys = self._tree.selected_folder_keys()
        if len(multi_keys) <= 1:
            multi_keys = []
        selected_gen = self.selected_generation()
        reroll_key = self._selected_reroll_key
        self._pending_key = self._pending_selection = None
        yield
        target = (self.toc.item_for(selected_key) if selected_key
                  else None) or self.toc.default_item()
        with self._navigation.off_the_record():
            if target is not None:
                self._show_the_folder_again(target)
                self._reselect_generation(selected_gen)
            else:
                self._folder_path.set_display("")
                self._avg_label.setText("")
                self._gallery_pane.show_empty()
            self._restore_multi_selection(multi_keys)
            self._restore_reroll_selection(reroll_key)
        self._navigation.seed()
        if self.search.query:
            self.search.run()
        if standing is not None and self.toc.selected_folder_key() == standing:
            self._gallery_pane.return_to(place)
            self.toc.return_to(toc_place)

    def _draw_the_toc(self, library) -> None:
        trees = {geometry: library.tree(geometry) for geometry in self._tree.geometries}
        self.toc.populate(
            self._build_sides(trees), folder_meta=self.library.folder_meta,
            recently_worked=library.recently_worked(trees),
        )
        self.toc.picked_together = None

    def _forget_folders(self, keys: set[str]) -> None:
        self._navigation.forget_folders(keys)

    def _show_the_folder_again(self, item) -> None:
        if self._tree.is_current(item):
            self._on_folder_selected(item, None)
        else:
            self._tree.setCurrentItem(item)

    def _build_sides(self, trees):
        return [GeometryModel(
            geometry=geometry,
            tree_model=trees[geometry],
            custom_collections=gallery.outermost(self.library.customs_by_geometry[geometry]),
            collection_counts=self._gallery_pane.collection_counts(geometry),
        ) for geometry in self._tree.geometries]

    def open_folders(self) -> list[str]:
        return sorted(self.toc.folders_left_open())

    def set_open_folders(self, saved) -> None:
        if isinstance(saved, list):
            self.toc.leave_folders_open(key for key in saved if isinstance(key, str))

    def toc_geometries(self) -> list[str]:
        return list(self._tree.chosen_sides)

    def set_toc_sides(self, saved) -> None:
        self._tree.choose_geometries(_TOGETHER if saved == list(_TOGETHER) else _SEPARATE)

    def _on_geometries_changed(self):
        if not self.toc.built:
            return
        stop_spinning = spin_the_pointer()
        try:
            self.library.show_sides(self._tree.geometries)
            with (self._button_aims.filling(),
                  self._gallery_pane.listing_the_jobs_once(),
                  self._standing_where_the_view_stood()):
                self._draw_the_toc(self.library.reading)
                self._re_aim_every_button()
        finally:
            stop_spinning()

    def _reselect_generation(self, prompt_id: str | None):
        if not prompt_id or prompt_id not in self._gallery_pane.listed_prompt_ids():
            return
        row = self.row_for(prompt_id)
        if row:
            self._select_saved_generation(row)

    def _open_find(self):
        fields = self._prompt_fields()
        if not fields:
            self.search.focus_field()
            return
        self._find_bar.open_find(fields)

    def _prompt_fields(self) -> list:
        tab = self.generate_pane.current_generate_tab()
        return tab.prompt_fields() if tab is not None else []

    def _retarget_find(self):
        typing = QApplication.focusWidget()
        caret = typing.textCursor() if isinstance(typing, QPlainTextEdit) else None
        self._find_bar.retarget(self._prompt_fields())
        if caret is not None:
            typing.setTextCursor(caret)


    def name_search_on_screen(self, query: str, scope: SearchScope) -> None:
        self._folder_path.show_search(f"Search: “{query}” in ", scope.steps)
        self._folder_actions.show_folder(None)
        self._avg_label.setText("")
        self._experiments_bar.hide()

    def search_results_drawn(self) -> None:
        self._re_aim_every_button()
        self._navigation.record()

    def suppress_history(self):
        return self._navigation.off_the_record()

    def selected_prompt_id(self) -> str | None:
        return self._selected["prompt_id"] if self._selected else None

    def show_folder(self, key: str) -> bool:
        row = self.toc.item_for(key)
        if row is None:
            return False
        if self._tree.currentItem() is row:
            self._on_folder_selected(row, None)
        else:
            self._tree.setCurrentItem(row)
        return True

    def reveal(self, prompt_id: str) -> bool:
        if self._gallery_pane.reveal_tile(prompt_id):
            self._on_thumbnail_clicked(prompt_id)
            return True
        row = self._db.get_generation(prompt_id)
        return row is not None and self._gallery_pane.reveal_folder(
            self.library.folder_key_of(row))

    def clear_selection(self) -> None:
        self._clear_metadata()

    def _go_back(self) -> None:
        with self._button_aims.filling():
            self._navigation.go_back()

    def _go_forward(self) -> None:
        with self._button_aims.filling():
            self._navigation.go_forward()

    def nav_state_changed(self, can_go_back: bool, can_go_forward: bool) -> None:
        self._trail = (can_go_back, can_go_forward)
        self._re_aim_every_button()

    def _redraw_in_the_new_order(self) -> None:
        with self._aiming_the_buttons_once_painted():
            self._gallery_pane.redraw_in_the_new_order()

    def hand_pane_back(self) -> None:
        self._on_folder_selected(self._tree.currentItem(), None)

    def search_scope(self) -> SearchScope:
        item = self._tree.currentItem()
        if self._current_collection_key() is not None:
            rows = self._gallery_pane.selected_collection_rows() or []
            return SearchScope(tuple(self.toc.path_steps(item)),
                               {row["prompt_id"] for row in rows})
        group = item.data(0, _GROUP_ROLE) if item is not None else None
        if group is None:
            return SearchScope.everything(self.library.live_ids)
        return SearchScope(tuple(self.toc.path_steps(item)),
                           {row["prompt_id"] for row in gallery.rows_under(group)})

    def slideshow_showing_on(self) -> str | None:
        return self.slideshows.slideshow_showing_on()

    def _showing_search(self) -> bool:
        return self._gallery_pane.showing_search()

    def _on_folder_selected(self, current, _previous):
        with self._answering_from_the_polls_look(), self._aiming_the_buttons_once_painted():
            self._show_the_selected_folder(current)

    def _show_the_selected_folder(self, current):
        if self.toc.picked_together is not None:
            return
        self._re_aim_every_button()
        self.search.sync_placeholder()
        if self.search.query and not self._navigation.suppressed:
            self.search.follow_the_folder()
            self.search.run()
            return
        base, geometry = _split_collection_key(self.toc.listed_key())
        collection = folder_collection(base)
        self._experiments_bar.setVisible(collection is not None
                                         and collection.which == _EXPERIMENTS_KEY)
        if current is None:
            self._folder_path.set_display("")
            self._folder_actions.show_folder(None)
            self._avg_label.setText("")
            self._gallery_pane.show_empty()
            return
        if collection is not None:
            self._open_collection(collection, geometry, current)
            return
        group = current.data(0, _GROUP_ROLE)
        here = self.toc.selected_folder_key()
        self._folder_path.show_folder(self.toc.path_steps(current))
        self._update_folder_average(group)
        self._show_group_contents(group, current)
        if not self._navigation.suppressed:
            self._after_painting(lambda: self._land_where_the_click_left_it(here, group))

    def _after_painting(self, work: Callable[[], None]) -> None:
        behind_the_press(self, work)

    def _land_where_the_click_left_it(self, here: str | None, group) -> None:
        if self.toc.selected_folder_key() != here or self._navigation.suppressed:
            return
        landed = self._land_on_the_first_item()
        if group is not None:
            self._navigation.record(landed)
        self._re_aim_every_button()

    def _land_on_the_first_item(self) -> str | None:
        first = next(iter(self._gallery_pane.listed_prompt_ids()), None)
        if first is None or not self._show_generation(first):
            return None
        self._gallery_pane.apply_selection(first, Qt.KeyboardModifier.NoModifier)
        return first

    def _open_collection(self, collection: FolderCollection, geometry: str | None, item):
        if collection.which == _EXPERIMENTS_KEY:
            self._sync_experiments_bar()
        folder = item.data(0, _GROUP_ROLE)
        self._folder_path.show_folder(
            self.toc.path_steps(item),
            mark=None if folder is not None else collection_mark(collection.which))
        self._folder_actions.show_folder(None)
        if folder is None:
            self._avg_label.setText("")
        else:
            self._update_folder_average(folder)
        self._clear_metadata()
        self._gallery_pane.show_collection(
            collection.key, geometry,
            under=() if folder is None else (gallery.child_groups(folder),
                                             self.toc.collections_in(item)))
        self._navigation.record()

    def _show_group_contents(self, group, item):
        self._folder_actions.show_folder(group)
        if isinstance(group, gallery.SettingsGroup):
            self._gallery_pane.show_thumbnails(group)
        elif isinstance(group, gallery.CustomCollection):
            self._gallery_pane.show_custom_collection(group)

    def _go_to_folder(self, key: str):
        item = _row_under(self._tree.currentItem(), key) or self.toc.item_for(key)
        if item is not None:
            self.search.leave()
            self._tree.setCurrentItem(item)

    def _on_tree_selection_changed(self):
        groups = self._selected_groups()
        if len(groups) > 1:
            self.toc.picked_together = gallery.selection_group(groups)
            self._show_selection()
            return
        was_multi = self.toc.picked_together is not None
        self.toc.picked_together = None
        if was_multi:
            self._on_folder_selected(self._tree.currentItem(), None)

    def _selected_groups(self) -> list:
        return [group for key in self._tree.selected_folder_keys()
                if (group := self.group_for_key(key)) is not None]

    def _show_selection(self):
        group = self.toc.picked_together
        self._experiments_bar.hide()
        self._folder_path.set_display(group.label)
        self._folder_actions.show_folder(None)
        self._update_folder_average(group)
        self._gallery_pane.show_custom_collection(group)
        self._re_aim_every_button()

    def _restore_multi_selection(self, keys: list[str]):
        items = [item for key in keys if (item := self.toc.item_by_key.get(key)) is not None]
        if len(items) <= 1:
            return
        self._tree.blockSignals(True)
        try:
            self._tree.setCurrentItem(items[0])
            for item in items[1:]:
                item.setSelected(True)
        finally:
            self._tree.blockSignals(False)
        self._on_tree_selection_changed()

    def _update_folder_average(self, group):
        durations = [
            row["duration_seconds"] for row in gallery.rows_under(group)
            if row.get("duration_seconds") is not None
        ]
        if not durations:
            workflow = _group_workflow(group)
            if workflow:
                durations = timing.recent_durations_among(
                    self.library.reading.rows_made_by(workflow), workflow)
        label = timing.average_label(durations)
        self._avg_label.setText(f"Average time: {label}" if label else "")

    def _can_reroll(self, group) -> bool:
        return self._why_no_more_can_be_made(group) is None

    @property
    def _live_jobs(self) -> dict:
        return self._jobs.jobs

    @property
    def _selected(self) -> dict | None:
        return self._selected_row

    def selected_folder_key(self) -> str | None:
        return self.toc.selected_folder_key()

    def current_group(self):
        if self.toc.picked_together is not None:
            return self.toc.picked_together
        if self._showing_search():
            return None
        item = self._tree.currentItem()
        return item.data(0, _GROUP_ROLE) if item else None

    def _lead_tiles(self, group) -> LeadTiles:
        self._lead_drawn_for = self._lead_state(group)
        if not self._can_reroll(group):
            return LeadTiles()
        job = self._jobs.job_for(group.key)
        plus = NewTile(grayed_because=_why_new_is_grayed(group.rows[0], job))
        plus.add_requested.connect(lambda: self._start_reroll(group.key))
        return LeadTiles(
            reroll=plus,
            modify_batch=(self._modify_batch_tile_for(group)
                           if self._can_modify_batch(group) else None))

    def _forget_the_lead_drawn(self):
        self._lead_drawn_for = None

    def _lead_state(self, group) -> tuple:
        leading = self._jobs.job_for(group.key)
        place = {pid: at for at, pid in enumerate(self._jobs.queue_order)}
        behind = sorted((job.prompt_id for job in self._jobs.jobs_by_folder.get(group.key, ())
                         if job is not leading),
                        key=lambda pid: (place.get(pid, len(place)), pid))
        return (group.key, leading.prompt_id if leading is not None else None, tuple(behind),
                self._populate.is_active(group.key))

    def _can_modify_batch(self, group) -> bool:
        return self._can_reroll(group) and bool(self._modify_batch_rows(group))

    @staticmethod
    def _modify_batch_rows(group) -> list[dict]:
        if not isinstance(group, gallery.SettingsGroup):
            return []
        return [row for row in group.rows if gallery.produced_output(row)]

    def _modify_batch_tile_for(self, group) -> ModifyBatchTile:
        tile = ModifyBatchTile()
        tile.clicked.connect(lambda g=group: self._open_modify_batch(g))
        return tile

    def _open_modify_batch(self, group):
        rows = self._modify_batch_rows(group)
        workflow = WORKFLOW_REGISTRY.get(rows[0].get("workflow_name") or "") if rows else None
        if workflow is None or self._client is None:
            return
        thumbnails = [row.get("thumbnail_path") for row in rows]
        self._clear_reroll_selection()
        self.generate_pane.open_modify_batch(group.key, group.label, workflow.name,
                                              filled_params(rows[0], workflow), thumbnails)

    def _on_modify_batch_requested(self, folder_key: str, workflow_name: str, params: dict):
        wf = WORKFLOW_REGISTRY.get(workflow_name)
        item = self.toc.item_for(folder_key)
        group = item.data(0, _GROUP_ROLE) if item is not None else None
        rows = self._modify_batch_rows(group) if group is not None else []
        if self._client is None or wf is None or not rows:
            return
        params = {**wf.default_params(), **params}
        key = self.library.folder_key_for(workflow_name, params)
        launching = self.generate_pane.current_generate_tab()
        seed_keys = wf.seed_keys()
        olds = [(row, filled_params(row, wf)) for row in reversed(rows)]
        batch = [{**params, **{k: was[k] for k in seed_keys if k in was}} for _, was in olds]
        launched = 0
        for (row, was), run, prompt_id in zip(olds, batch,
                                              self._jobs.start_batch(key, wf, batch), strict=True):
            if not prompt_id:
                continue
            launched += 1
            if launching is not None:
                launching.note_launched(prompt_id, made_of=params)
            self._db.record_request(NewRequest(
                prompt_id=prompt_id, source_prompt_id=row["prompt_id"], heard="",
                old_positive=was.get("positive_prompt", ""),
                old_negative=was.get("negative_prompt", ""),
                new_positive=run.get("positive_prompt", ""),
                new_negative=run.get("negative_prompt", ""),
            ))
        logger.info("Requested changes to %s: %d of %d images queued into %s",
                    folder_key, launched, len(rows), key)
        if launched:
            self._stand_on_the_run_once_drawn(key)

    def _job_source_image(self, job) -> str | None:
        if job is None:
            return None
        record = self._db.get_request(job.prompt_id)
        source = self._db.get_generation(record["source_prompt_id"]) \
            if record else None
        if source is not None and source.get("thumbnail_path"):
            return source["thumbnail_path"]
        return input_image_file(job.params.get("input_image"))

    def _job_made_from(self, job, source_video_media) -> Combination:
        row = self._db.get_generation(job.prompt_id) if job is not None else None
        source_video = (None if row is None or row.get("action")
                        else self._db.get_generation(row.get("source_video") or ""))
        return Combination(
            self._job_source_image(job),
            source_video_media(source_video) if source_video is not None else None,
            source_video is not None
            and gallery.prompts_differ_from(job.params, source_video, job.workflow))

    def _start_populate_reroll(self, key: str) -> bool:
        return self._start_reroll(key, from_populate=True)

    def _start_reroll(self, key: str, *, from_populate: bool = False) -> bool:
        if self._client is None:
            return False
        if key in self._live_jobs:
            return True
        settings = self._populate_settings.get(key)
        if settings is not None:
            workflow, params = settings
            self._jobs.start_prepared(key, workflow,
                                      randomize_seeds(params, workflow.seed_keys()),
                                      takes_turns=from_populate)
        else:
            self._jobs.start_reroll(key, self.group_for_key(key), self.library.reading.image_rows,
                                    takes_turns=from_populate)
        self._claim_launch(key)
        if not from_populate:
            self._select_reroll(key)
        else:
            self._note_populate_launch(key)
            if self._selected_reroll_key == key:
                self._enter_reroll_selection(key)
        return self._jobs.has(key)

    def _note_populate_launch(self, key: str):
        job = self._jobs.newest_job_for(key)
        if job is None:
            return
        self._populate.note_launch(key, origin=job.origin)

    def _populated_ids(self) -> frozenset[str]:
        return self._populate.made_ids() | {job.prompt_id for job in self._jobs.all_jobs
                                            if self._populate.owns(job.origin)}

    def _toggle_populate(self, checked: bool):
        group = self.current_group()
        if self._in_populating():
            if not checked:
                self._populate.stop_all()
        elif not checked:
            if group is not None:
                self._populate.stop(group.key)
        elif group is not None:
            self._begin_populate(group.key)
        self._re_aim_every_button()
        self._sync_cancel_buttons()

    def _begin_populate(self, key: str):
        self._capture_populate_settings(key)
        self._populate.start(key)
        if self._populate.is_active(key):
            self.toc_editing.set_folder_favorite(key, True)
        else:
            self._populate_settings.pop(key, None)

    def _capture_populate_settings(self, key: str):
        group = (self.current_group() if key == self.selected_folder_key()
                 else self.group_for_key(key))
        if not isinstance(group, gallery.SettingsGroup) or not group.rows:
            return
        workflow = WORKFLOW_REGISTRY.get(group.rows[0].get("workflow_name") or "")
        if workflow is not None:
            self._populate_settings[key] = (
                workflow, filled_params(group.rows[0], workflow))

    def _on_populate_stopped(self, key: str):
        self._populate_settings.pop(key, None)
        if key == self._selected_reroll_key and key not in self._live_jobs:
            self._clear_reroll_selection()
        if self._in_populating():
            self.refresh_off_the_window_thread()
        self._re_aim_every_button()
        self._sync_cancel_buttons()

    def _sync_cancel_buttons(self):
        self._rerender_current_leaf()
        self.job_queue.update()
        self._reconcile_generating()

    def run_spoken_command(self, text: str, said_at: float | None = None) -> bool:
        return self._voice.run_spoken_command(text, said_at)

    def taking_a_request(self) -> bool:
        return self._voice.listener.taking_a_request

    def drop_the_request(self) -> None:
        self._voice.drop_the_request()

    def _go_to_populating_folder(self, _href: str):
        self._tree.setCurrentItem(self.toc.collection_item(_POPULATING_KEY,
                                                           self.toc.geometry_in_view()))

    def rows_to_play(self) -> list[dict]:
        rows = [] if self._in_the_trash() else self._gallery_pane.collection_rows()
        if rows is None:
            group = self.current_group()
            rows = gallery.rows_under(group) if group is not None else []
        if self._showing_search():
            return plays_in_a_slideshow(rows)
        return what_plays_at(self.slideshow_location(), rows)

    def listing(self) -> Listing:
        if not self.rest_built:
            return Listing()
        pane = self._gallery_pane
        return Listing(location=self.slideshow_location(), rows=tuple(self.rows_to_play()),
                       shown=tuple(self.listed_prompt_ids()),
                       picked=tuple(self.selected_prompt_ids()),
                       subject=self.slideshow_subject(), geometry=self.toc.geometry_in_view(),
                       latest=pane.showing_all_items() and not pane.showing_search())

    def slideshow_subject(self) -> str:
        if self._showing_search():
            return "these results"
        if self._current_collection_key() is not None:
            return self.toc.folder_path(self._tree.currentItem())
        return "this folder"

    def _re_aim_every_button(self) -> None:
        self._button_aims.changed()

    @looking_once
    def _aim_every_button(self) -> None:
        enhance = self.enhance.offer()
        self._buttons.apply(self.button_states())
        self.enhance.sync_pane(enhance)
        self.generate_pane.reread_folder_buttons()
        self._tree.offer_delete_on_picked_rows(
            self.toc.picked_together is None or bool(self.toc_editing.deletable_folders()))

    def button_states(self) -> ButtonStates:
        can_go_back, can_go_forward = self._trail
        undo_label = self._edits.undo_label()
        redo_label = self._edits.redo_label()
        populate = self._populate_switch()
        return ButtonStates(
            back=Button(enabled=can_go_back, tip="Back"),
            forward=Button(enabled=can_go_forward, tip="Forward"),
            undo=Button(enabled=self._edits.can_undo(),
                        tip=f"Undo: {undo_label}" if undo_label else "Nothing to undo"),
            redo=Button(enabled=self._edits.can_redo(),
                        tip=f"Redo: {redo_label}" if redo_label else "Nothing to redo"),
            group=Button(visible=self.toc.picked_together is not None,
                         tip=GROUP_TIP),
            favorite=self._folder_switches.favorite_switch(),
            enhance=self._folder_switches.enhance_switch(),
            delete=self._delete_the_folder_offer(),
            slideshow=self._slideshow_button(),
            populate=populate,
            populate_tip=self._populate_elsewhere_tip(populate),
        )

    def _slideshow_button(self) -> Button:
        if self._in_the_trash():
            return Button(enabled=False, tip="Trash doesn't play as a slideshow")
        listing = self.listing()
        return Button(visible=self.slideshows.anything_to_play(listing),
                      tip=f"Play {listing.subject} as a slideshow",
                      checked=self.slideshows.is_playing(listing))

    def _populate_elsewhere_tip(self, populate: Button) -> str:
        if populate.tip:
            return ""
        group = self.current_group()
        return populate_elsewhere_tip(
            sum(key != getattr(group, "key", None) for key in self._populate.active_keys()))

    def _populate_switch(self) -> Button:
        if self._in_populating():
            running = bool(self._populate.active_keys())
            return Button(enabled=running, checked=running,
                          tip=("Stop Populate in every folder it is running in" if running
                               else "Populate is not running in any folder"))
        group = self.current_group()
        if group is not None and self._populate.is_active(group.key):
            return Button(tip="Populate is running in this folder — click to stop it",
                          checked=True)
        why_not = self._why_populate_cannot(group)
        if why_not is None and self._populate.active_keys():
            return Button(tip="", checked=False)
        return Button(enabled=why_not is None, checked=False,
                      tip=why_not or POPULATE_TIP)

    def _in_populating(self) -> bool:
        return self._gallery_pane.showing_populating()

    def _why_populate_cannot(self, group) -> str | None:
        if not isinstance(group, gallery.SettingsGroup):
            return ("Populate works in a leaf folder, where every item shares its settings. "
                    "Open one to use it.")
        return self._why_no_more_can_be_made(group) or _why_its_files_are_gone(group.rows[0])

    def _why_no_more_can_be_made(self, group) -> str | None:
        if self._client is None:
            return "Populate needs ComfyUI, and Origenerator is not connected to it."
        if not group.rows:
            return "Populate has nothing to make more of: this folder is empty."
        if WORKFLOW_REGISTRY.get(group.rows[0].get("workflow_name") or "") is None:
            return "Populate can't make more of these: they were made outside Origenerator."
        if not gallery.rerollable(group.rows[0]):
            return "Populate can't make more of these: what they were made from is gone."
        return None

    def _favorite_the_picked_offer(self) -> Button:
        pids = self.selected_prompt_ids() if self._gallery_pane.selected_ids else []
        if pids and not self._in_the_trash():
            favoriting = not self._all_favorites(pids)
            return Button(tip=f"{'Favorite' if favoriting else 'Unfavorite'} "
                              f"{self._counted(pids)}")
        group = None if pids else self._favoritable_folder()
        if group is None:
            return Button(enabled=False, tip="Nothing here to favorite")
        return Button(tip=f"{'Unfavorite' if group.favorite else 'Favorite'} "
                          f"folder “{group.label}”")

    def _enhance_the_picked_offer(self) -> Button:
        offer = self.enhance.offer()
        return Button(enabled=offer.available, tip=offer.tip)

    def _delete_the_picked_offer(self) -> Button:
        picked = list(self._gallery_pane.selected_ids)
        if self._in_the_trash():
            return Button(
                enabled=bool(picked),
                tip=f"Permanently delete {self._counted(picked)}"
                if picked else "Pick an item to delete permanently")
        if picked:
            return Button(tip=f"Delete {self._counted(picked)}")
        return self._delete_the_folder_offer()

    def _delete_the_folder_offer(self) -> Button:
        folders = self.toc_editing.deletable_folders()
        if not folders:
            return Button(enabled=False, tip=ONLY_A_LEAF_IS_DELETED)
        if len(folders) == 1:
            return Button(tip=f"Delete folder “{folders[0].label}”")
        return Button(tip=f"Delete {len(folders)} folders")

    def _delete_the_open_folder(self):
        self.toc_editing.delete_folders(self.toc_editing.deletable_folders())

    def open_leaf_folder(self):
        group = self.current_group()
        if (self.toc.picked_together is not None or self._current_collection_key() is not None
                or not isinstance(group, gallery.SettingsGroup)):
            return None
        return group

    def _switch_the_open_folders_favorite(self, on: bool):
        leaf = self.open_leaf_folder()
        if leaf is not None:
            self.toc_editing.set_folder_favorite(leaf.key, on)
        self._re_aim_every_button()

    def _switch_the_open_folders_enhance(self, on: bool):
        leaf = self.open_leaf_folder()
        if leaf is not None:
            self._folder_switches.set_enhancing(leaf.key, on)
        self._re_aim_every_button()

    def _favoritable_folder(self):
        if self.toc.picked_together is not None or not takes_a_favorite(self.current_group()):
            return None
        return self.current_group()

    def _all_favorites(self, prompt_ids) -> bool:
        rows = [self._db.get_generation(pid) for pid in prompt_ids]
        return all(row and row.get("favorite") for row in rows)

    def _favorite_selection(self):
        if self._gallery_pane.selected_ids and not self._in_the_trash():
            pids = self.selected_prompt_ids()
            self.set_items_favorite(pids, not self._all_favorites(pids))
            return
        group = self._favoritable_folder()
        if group is not None:
            self.toc_editing.toggle_favorite(group.key)

    def close_the_slideshows(self) -> None:
        self.slideshows.close_the_slideshows()

    def fill_the_region(self, geometry: str) -> None:
        self.slideshows.fill_the_region(geometry)

    def queue_request(self, row, workflow, params, spoken, revision) -> tuple[str, str]:
        name = row.get("workflow_name") or ""
        revised = {**params, **dict(revision.settings),
                   **{key: boxed_as_typed(name, params, key, said) for key, said in (
                       ("positive_prompt", revision.positive), ("negative_prompt", revision.negative))}}
        key = self.library.folder_key_for(name, revised)
        if not self._jobs.start_prepared(key, workflow, revised):
            return "couldn't queue the request — see the log", ERROR
        job = self._jobs.newest_job_for(key)
        logger.info("Request on %s: term %s, queued as %s", row.get("prompt_id"),
                    revision.action, job.prompt_id)
        self._db.record_request(NewRequest(
            prompt_id=job.prompt_id, source_prompt_id=row["prompt_id"],
            heard=spoken.heard, asked=spoken.text, term=revision.term,
            polarity=revision.polarity, action=revision.action,
            old_positive=params.get("positive_prompt", ""),
            old_negative=params.get("negative_prompt", ""),
            new_positive=revised["positive_prompt"], new_negative=revised["negative_prompt"],
            turns=(revision.turn(spoken.text),),
        ))
        if not isinstance(self.current_group(), gallery.SettingsGroup):
            self._gallery_pane.show_a_new_run(job.prompt_id)
            press_timing.result_drawn()
        self.refresh_off_the_window_thread()
        return "Request submitted", INFO

    def delete_versions(self, prompt_id: str, filenames: list[str]):
        self.choosing_fixes.settle()
        row = self._db.get_generation(prompt_id)
        left = {} if row is None else gallery.remove_versions(row, filenames)
        if not left:
            return
        self._show_the_versions_held({**row, **left})
        press_timing.result_drawn()
        self._after_painting(lambda: self._delete_versions_behind_the_tab(row, filenames))

    def _delete_versions_behind_the_tab(self, row: dict, filenames: list[str]) -> None:
        def as_the_library_has_it():
            updated = self._db.get_generation(row["prompt_id"])
            if updated is not None:
                self._show_the_versions_held(updated)

        try:
            self._edits.delete_versions(row, filenames)
        except Exception as e:
            self.refresh_off_the_window_thread(as_the_library_has_it)
            _say_why_it_failed(e, failed=_DELETE_FAILED, could_not="Could not delete the version(s)",
                               logged=f"Failed to delete {len(filenames)} version(s)")
            return
        self.refresh_off_the_window_thread(as_the_library_has_it)

    def _show_the_versions_held(self, row: dict) -> None:
        self.generate_pane.refresh_displayed(row, self.library.reading.image_rows)
        self.slideshows.note_versions_deleted(row)


    def slideshow_location(self):
        collection = self._current_collection_key()
        if collection is not None:
            return collection
        return (self.selected_folder_key()
                if self.current_group() is not None else None)

    def set_room_paused(self, paused: bool) -> None:
        was_paused = omnipause.frozen()
        turned = turn_the_room(ENTER if paused else LEAVE, paused=was_paused,
                               told=self._everything_in_the_room())
        if turned.paused != was_paused:
            logger.info(turned.log_line)

    def _everything_in_the_room(self) -> list:
        everything = [lambda turned: self.slideshows.set_room_paused(turned.paused),
                      lambda turned: self._two_screens.on_top.room_paused(turned.paused)]
        if self._fun_time is None:
            everything.append(
                lambda turned: self._voice.room_paused(turned.paused, at=time.monotonic()))
        everything.append(lambda turned: omnipause.freeze(turned.paused))
        return everything

    def relieve(self) -> None:
        self._voice.on_command(AppCommand.STOP)

    def accept_what_the_mic_was_not_sure_of(self) -> bool:
        return self._voice.accept()

    def hud_place(self, geometry: str) -> HudPlace:
        return self.slideshows.hud_place(geometry)

    def tell_the_hud(self, geometry: str, action: str, argument: str) -> None:
        self.slideshows.tell_the_hud(geometry, action, argument)

    def region_slideshow(self, geometry: str):
        return self.slideshows.region_slideshow(geometry)

    def favorite_generation(self, prompt_id: str, favorite: bool = True):
        self.set_items_favorite([prompt_id], favorite)

    def trash_generation(self, prompt_id: str):
        row = self._db.get_generation(prompt_id)
        if row is None:
            return
        self._take_out_at_once([prompt_id] if self._edits.trash_takes_it_away(row) else [])
        if self._trashed_or_said_why(lambda: self._edits.trash(row), prompt_id):
            self._re_aim_every_button()

    def _take_out_at_once(self, prompt_ids) -> None:
        self._gallery_pane.take_out(prompt_ids)
        self.slideshows.let_go_of(prompt_ids)
        if prompt_ids:
            press_timing.result_drawn(painted=True)

    def trash_file(self, path: str, already_at: str | None = None):
        if self._trashed_or_said_why(lambda: self._edits.trash_file(path, already_at) or True, path):
            self.refresh_off_the_window_thread(self._re_aim_every_button)

    def _trashed_or_said_why(self, trashing: Callable[[], bool], what: str) -> bool:
        try:
            return trashing()
        except OSError as refused:
            self.refresh_off_the_window_thread()
            _say_why_it_failed(refused, failed=_DELETE_FAILED, could_not=_COULD_NOT_DELETE,
                               logged=f"Could not send {what} to Trash")
            return False

    def _reroll_item_seed(self, prompt_id: str, which: str):
        if self._client is None:
            return
        row = self._db.get_generation(prompt_id)
        if row is None:
            return
        key = self.library.folder_key_of(row)
        if key in self._live_jobs:
            return
        if which == REROLL_VIDEO:
            self._jobs.reroll_video_seed(key, row)
        else:
            self._jobs.reroll_image_seed(key, row, self.library.reading.image_rows)
        self._select_reroll(key)

    def _counted(self, prompt_ids) -> str:
        return gallery.counted([self.row_for(pid) or {} for pid in prompt_ids])

    def _generate_with_random_seeds(self, rows: list[dict]):
        for row in rows:
            self._jobs.reroll_every_seed(
                self.library.folder_key_of(row), row, self.library.reading.image_rows)

    def _made_again_from_here(self, rows: list[dict]) -> list[dict]:
        if self._client is None or isinstance(self.current_group(), gallery.SettingsGroup):
            return []
        return [row for row in rows if gallery.rerollable(row)]

    def _read_off_the_window_thread(self, work, done):
        self.off_thread(work, done)

    def off_thread(self, work, done):
        run_off_thread(work, done, owner=self)

    def enhance_offer_changed(self) -> None:
        self._re_aim_every_button()

    def enhance_items(self, prompt_ids: list[str]) -> None:
        self.enhance.enhance_items(prompt_ids)

    def tell(self, title: str, message: str) -> None:
        alert.warning(title, message)

    def reveal_launch(self, key: str):
        if self._stand_on_the_run_in(key):
            return
        if (latest := self.toc.collection_item(_ALL_ITEMS_KEY, self._launched_side(key))) is not None:
            self._pending_combine_key = key
            self._tree.setCurrentItem(latest)

    def _launched_side(self, key: str) -> str:
        job = self._jobs.job_for(key)
        asked = requested_geometry(job.params) if job is not None else None
        return _geometry_holding(asked, self._tree.geometries) or self.toc.geometry_in_view()

    def _reveal_reroll(self, key: str):
        self.search.leave()
        if not self._stand_on_the_run_in(key):
            self._once_drawn_unless_he_moved(lambda: self._stand_on_the_run_in(key) or logger.info(
                "Nothing to reveal for %s: no folder row", key))

    def _select_reroll(self, key: str):
        if key in self._live_jobs:
            self._enter_reroll_selection(key)
            self._show_the_run_in_its_tab(key)

    def _run_being_made_in(self, key: str):
        return self._live_jobs.get(key) or self._sites.run_in(key)

    def _show_the_run_in_its_tab(self, key: str):
        job = self._run_being_made_in(key)
        if job is None:
            return
        tabs = self.generate_pane
        row = self._db.get_generation(job.prompt_id)
        tab = tabs.tab_watching(key) or tabs.tab_that_launched(job.origin)
        if tab is None:
            front = tabs.current_generate_tab()
            if (front is not None and front.workflow_and_signature() is not None
                    and self._config_folder_key(front.current_config()) == key):
                tab = front
            else:
                tab = tabs.landing_tab()
                if row is not None:
                    tab.show_running_generation(row)
            if job.origin not in tab.launched_runs():
                tab.note_launched(job.origin)
            tabs.pin_tab(tab)
            self._reconcile_generating()
        tab.watch_folder(key, row, job.last_preview, self._wait_note(key),
                           self._job_made_from(job, self.animated_preview))
        tabs.setCurrentWidget(tab)

    def _restore_reroll_selection(self, key: str | None):
        if (key is None or key not in self._live_jobs
                or getattr(self.current_group(), "key", None) != key):
            return
        self._enter_reroll_selection(key)

    def _enter_reroll_selection(self, key: str):
        self._selected_reroll_key = key
        self._selected_row = None
        self._gallery_pane.clear_thumbnail_selection()
        self._gallery_pane.select_run(self._run_being_made_in(key).prompt_id)

    def _wait_note(self, key: str) -> WaitNote | None:
        job = self._run_being_made_in(key)
        if job is None:
            return None
        text = queue_wait_text(job.foreign_ahead, self._jobs.starts_at(job.prompt_id))
        return WaitNote(text, job.foreign_ahead or ()) if text else None

    def _refresh_wait_note(self):
        for tab in self.generate_pane.generate_tabs():
            key = tab.watched_key()
            if key is not None and tab.is_awaiting_frame():
                tab.show_live_wait(self._wait_note(key))

    def _on_reroll_preview(self, key: str, prompt_id: str, data: bytes):
        for tab in self.generate_pane.watchers_of(key):
            tab.show_live_frame(data, prompt_id)
        self._gallery_pane.show_live_frame(prompt_id, data)
        self.enhance.show_the_frame_of(prompt_id)
        self.slideshows.note_generating(prompt_id, data)

    def _clear_reroll_selection(self):
        self._selected_reroll_key = None
        self._gallery_pane.select_run(None)

    def reconnect_running_jobs(self):
        self.enhance.take_up_trainings()
        self._look_training.take_up_trainings()
        self._jobs.reconnect_running(folder_key_of=self.library.folder_keys(),
                                     run=self.off_thread, then=self._after_the_running_jobs)

    def _after_the_running_jobs(self):
        self.combine.carry_out_the_presses_a_close_cut_off()
        self._voice.ask_again_what_a_close_cut_off()

    def _cancel_job(self, prompt_id: str):
        key = self._job_folder_key(self._jobs.job_for_prompt(prompt_id))
        self._jobs.cancel_job(prompt_id)
        if key is not None:
            self._populate.note_canceled(key)
            self._after_a_job_ended_unfinished(key)

    def _after_a_job_ended_unfinished(self, key: str):
        self._abandon_reroll_preview(key)
        self._rerender_current_leaf()
        self._reconcile_generating()
        self.enhance.reconcile()

    def _abandon_reroll_preview(self, key: str):
        if key == self._selected_reroll_key:
            self._clear_reroll_selection()
            self._selected_row = None
        if not self._jobs.has(key):
            for tab in self.generate_pane.watchers_of(key):
                tab.stop_watching()

    def _on_reroll_finished(self, key: str, prompt_id: str, origin: str = ""):
        run = origin or prompt_id
        launcher = (None if self._populate.note_landed(origin=run, prompt_id=prompt_id)
                    else self.generate_pane.tab_that_launched(run))
        finished_row = self._db.get_generation(prompt_id)
        if finished_row is None or finished_row.get("source") == GenerationSource.EXPERIMENT:
            self.refresh_off_the_window_thread(lambda: self._populate.note_finished(key))
            return
        folded = False
        if finished_row is not None \
                and finished_row.get("workflow_name") in gallery.ENHANCING_WORKFLOWS:
            source_id = gallery.fold_enhancement(self._db, finished_row)
            if source_id is not None:
                folded = True
                finished_row = self._db.get_generation(source_id)
                self.slideshows.note_enhanced(finished_row)
        self.carry_out_when_finished()
        if key == self._selected_reroll_key and not self._populate.is_active(key):
            self._clear_reroll_selection()
        self.slideshows.note_landed(finished_row)
        self.refresh_off_the_window_thread(
            lambda: self._once_the_landing_is_drawn(key, finished_row, launcher, folded=folded))

    def _once_the_landing_is_drawn(self, key: str, finished_row: dict, launcher, *,
                                   folded: bool) -> None:
        self.slideshows.note_finished(finished_row)
        self._show_reroll_result_in_tab(finished_row, launcher)
        if folded:
            self.generate_pane.refresh_displayed(finished_row, self.library.reading.image_rows)
        self._show_landed_to_watchers(key, finished_row, launcher)
        if key == self._pending_combine_key:
            self._pending_combine_key = None
            item = self.toc.item_for(key)
            if item is not None:
                self._tree.setCurrentItem(item)
        self._reconcile_generating()
        self._populate.note_finished(key)
        self.enhance.enhance_when_wanted(finished_row)
        self.enhance.reconcile()

    def _show_reroll_result_in_tab(self, finished_row: dict | None, launcher):
        if launcher is not None and finished_row is not None \
                and gallery.produced_output(finished_row):
            launcher.show_completed_result(finished_row, self.library.reading.image_rows)

    def _show_landed_to_watchers(self, key: str, finished_row: dict | None, launcher):
        if finished_row is not None and gallery.produced_output(finished_row):
            self.generate_pane.show_landed(key, finished_row, besides=launcher)

    def _on_reroll_failed(self, key: str, message: str = ""):
        self._on_generation_failed(key, format_execution_error(message), a_session_can_work_on=True)

    def _on_generation_failed(self, key: str, message: str, a_session_can_work_on: bool):
        self._populate.note_failed(key)
        self._after_a_job_ended_unfinished(key)
        self._generation_failed.say(message, a_session_can_work_on=a_session_can_work_on)

    def _rerender_current_leaf(self):
        if isinstance(self.current_group(), gallery.SettingsGroup):
            self._redraws.ask(self._rerender_the_leaf_unless_drawn, even_unmoved=False)

    def _rerender_the_leaf_unless_drawn(self, drew: bool):
        group = self.current_group()
        if not drew and isinstance(group, gallery.SettingsGroup):
            if self._lead_drawn_for != self._lead_state(group):
                place = self._gallery_pane.place()
                self._gallery_pane.show_thumbnails(group)
                self._gallery_pane.return_to(place)
            else:
                self._re_aim_every_button()
            self._folder_actions.show_folder(group)

    def listed_prompt_ids(self) -> list[str]:
        return self._gallery_pane.listed_prompt_ids()

    def _tell_of_the_queue(self, items: list, foreign: tuple[str | None, ...]) -> None:
        self.generate_pane.note_in_flight(items)
        self.slideshows.note_queue(items, foreign)
        self.slideshows.note_in_flight(items)

    def selected_folder(self) -> str | None:
        return self.toc.selected_folder_key() or self._pending_key

    def select_folder(self, key: str | None):
        self._pending_key = key or None

    def selected_generation(self) -> str | None:
        if self._selected:
            return self._selected.get("prompt_id")
        return self._pending_selection

    def select_generation(self, prompt_id: str | None):
        self._pending_selection = prompt_id or None

    def selected_prompt_ids(self) -> list[str]:
        return self._gallery_pane.selected_prompt_ids()

    def generation_menu(self, prompt_ids: list[str], global_pos):
        rows = [row for pid in prompt_ids
                if (row := self._db.get_generation(pid)) is not None]
        if not rows:
            return
        menu = QMenu(self)
        choices = {}

        def offer(label, carry_out, *, enabled=True, tip=None):
            action = menu.addAction(label)
            action.setEnabled(enabled)
            if tip:
                action.setToolTip(tip)
                menu.setToolTipsVisible(True)
            choices[action] = carry_out

        ids = [row["prompt_id"] for row in rows]
        suffix = " " + gallery.counted(rows)
        if len(rows) == 1 and self._can_open_containing_folder(rows[0]):
            offer("Go to folder", lambda: self.follow_link(ids[0]))
        if self.slideshows.can_open_on(ids):
            offer("Open in slideshow", lambda: self.slideshows.open_on(ids))
        if to_generate := self._made_again_from_here(rows):
            offer(_generate_with_random_seeds_text(to_generate),
                  lambda: self._generate_with_random_seeds(to_generate))
        offer_copy_names_above_a_line(menu, [self._item_names.of(pid) for pid in ids])
        all_favorites = all(row.get("favorite") for row in rows)
        offer(("Unfavorite" if all_favorites else "Favorite") + suffix,
              lambda: self.set_items_favorite(ids, not all_favorites))
        self._offer_out_of_the_open_folder(offer, ids)
        self._offer_to_enhance(offer, rows)
        self._offer_to_cancel_runs(offer, [row for row in rows if gallery.is_in_progress(row)])
        offer("Delete" + suffix, lambda: self._delete_or_ask_when_finished(rows))
        chosen = menu.exec(global_pos)
        if chosen in choices:
            choices[chosen]()

    def _offer_out_of_the_open_folder(self, offer, ids: list[str]) -> None:
        open_custom = saved_custom_collection(self.current_group())
        held = {row["prompt_id"] for row in open_custom.rows} if open_custom else set()
        held_here = [pid for pid in ids if pid in held]
        if held_here:
            offer(f"Remove from “{open_custom.label}”",
                  lambda: self.toc_editing.remove_from_collection(open_custom, items=held_here))

    def _offer_to_enhance(self, offer, rows: list[dict]) -> None:
        enhanceable = [row for row in rows if gallery.is_enhanceable_row(row)
                       or _an_image_on_its_way(row)]
        to_enhance = [row["prompt_id"] for row in enhanceable
                      if (not row.get("enhance_requested_at") if gallery.is_in_progress(row)
                          else self.enhance.would_enhance(row))]
        if enhanceable:
            named = [row for row in enhanceable if row["prompt_id"] in to_enhance] or enhanceable
            offer(f"Enhance {gallery.counted(named)}",
                  lambda: [self.run_item_action(pid, corner_buttons.ENHANCE) for pid in to_enhance],
                  enabled=bool(to_enhance),
                  tip=None if to_enhance else ALREADY_AT_THESE_SETTINGS)
        if in_flight := self.enhance.jobs_targeting(rows):
            n = len(in_flight)
            offer(f"Cancel {n} enhancement{'s' if n != 1 else ''}",
                  lambda: self.enhance.cancel_for(rows))

    def _delete_or_ask_when_finished(self, rows: list[dict]) -> None:
        for row in rows:
            if gallery.is_in_progress(row):
                self._ask_when_finished(row["prompt_id"], corner_buttons.TRASH)
        self._delete_rows([row for row in rows if not gallery.is_in_progress(row)])

    def _populating_folders_of(self, rows: list[dict]) -> set[str]:
        keys = {self._job_folder_key(self._jobs.job_for_prompt(row["prompt_id"])) for row in rows}
        return {key for key in keys if key is not None and self._populate.is_active(key)}

    def _offer_to_cancel_runs(self, offer, on_their_way: list[dict]) -> None:
        ids = [row["prompt_id"] for row in on_their_way
               if self._jobs.job_for_prompt(row["prompt_id"]) is not None]
        if not ids:
            return
        populating = self._populating_folders_of(on_their_way)

        def cancel():
            for pid in ids:
                self._cancel_job(pid)

        def stop_and_cancel():
            for key in populating:
                self._populate.stop(key)
            cancel()

        offer(CANCEL_TEXT, cancel, tip=cancel_tooltip(bool(populating)))
        if populating:
            offer(stop_populate_text(), stop_and_cancel, tip=stop_populate_tooltip())

    def _can_open_containing_folder(self, row: dict) -> bool:
        if row.get("deleted_at") is not None:
            return False
        leaf = self.toc.leaf_by_id.get(row.get("prompt_id"))
        return leaf is not None and leaf is not self._tree.currentItem()

    def run_item_action(self, prompt_id: str, action: str):
        row = self._db.get_generation(prompt_id)
        if row is None:
            return
        if action == corner_buttons.CANCEL_ENHANCE:
            self.enhance.cancel_for([row])
        elif gallery.is_in_progress(row) and action != corner_buttons.STAR:
            self._ask_when_finished(prompt_id, action)
        elif action == corner_buttons.STAR:
            self.set_items_favorite([prompt_id], not row.get("favorite"))
        elif action == corner_buttons.TRASH:
            self._delete_rows([row])
        elif action == corner_buttons.ENHANCE:
            self.enhance.enhance_items([prompt_id])

    def _ask_when_finished(self, prompt_id: str, action: str):
        wish = (TRASH_WHEN_FINISHED if action == corner_buttons.TRASH
                else ENHANCE_WHEN_FINISHED)
        self._db.ask_when_finished(prompt_id, wish)
        if wish == TRASH_WHEN_FINISHED:
            self.refresh_off_the_window_thread()
            return
        self._gallery_pane.refresh_inflight()

    def carry_out_when_finished(self):
        for prompt_id, wish in self._db.asked_when_finished():
            self._db.forget_when_finished(prompt_id, wish)
            row = self._db.get_generation(prompt_id)
            if row is None:
                continue
            if wish == TRASH_WHEN_FINISHED:
                self._delete_rows([row])
            else:
                self.enhance.enhance_items([prompt_id])

    def set_items_favorite(self, prompt_ids, favorite: bool):
        for pid in prompt_ids:
            self._db.set_generation_favorite(pid, favorite)
        ids = set(prompt_ids)
        for row in self.library.reading.rows:
            if row["prompt_id"] in ids:
                row["favorite"] = 1 if favorite else 0
        if not self._redrew_the_favorites_collection():
            self._gallery_pane.mark_favorite(ids, favorite)
        self.generate_pane.reconcile_previews(self.library.live_ids)
        if ids & self._gallery_pane.selected_ids:
            self._re_aim_every_button()

    def _recount_the_collections(self) -> None:
        for geometry in self._tree.geometries:
            self.toc.set_collection_counts(geometry, self._gallery_pane.collection_counts(geometry))

    def _draw_a_folders_favorite(self, key: str, favorite: bool) -> None:
        if not self._redrew_the_favorites_collection():
            self._gallery_pane.mark_folder_favorite(key, favorite)

    def _redrew_the_favorites_collection(self) -> bool:
        self._recount_the_collections()
        base, geometry = _split_collection_key(self.selected_folder_key())
        collection = folder_collection(base)
        if collection is None or collection.which != _FAVORITES_KEY:
            return False
        place = self._gallery_pane.place()
        self._gallery_pane.show_collection(collection.key, geometry)
        self._gallery_pane.return_to(place)
        return True

    def _delete_selection(self):
        if self._in_the_trash():
            self.purge_from_trash(self.selected_prompt_ids())
            return
        if self._gallery_pane.selected_ids:
            rows = [self._db.get_generation(pid) for pid in self.selected_prompt_ids()]
            self._delete_rows([r for r in rows if r])
            return
        self.toc_editing.delete_folders(self.toc_editing.deletable_folders())

    def _copy_names_of_the_selection(self):
        if self._gallery_pane.selected_ids:
            copy_names([self._item_names.of(pid) for pid in self.selected_prompt_ids()])
        elif self.toc.picked_together is not None:
            copy_names(names_of_the_picked_folders(self.toc.picked_together))
        elif (group := self.current_group()) is not None:
            copy_names([group.label])


    def _in_the_trash(self) -> bool:
        return self._gallery_pane.showing_trash()

    def _on_trash_action(self, prompt_id: str, action_id: str):
        if action_id == "restore":
            self.restore_from_trash([prompt_id])
        else:
            self.purge_from_trash([prompt_id])

    def _trash_menu(self, global_pos):
        ids = self.selected_prompt_ids()
        suffix = " " + self._counted(ids)
        menu = QMenu(self)
        offer_copy_names_above_a_line(menu, [self._item_names.of(pid) for pid in ids])
        restore_action = trash_collection.restore_action_on(menu, "Restore" + suffix,
                                                    [self.row_for(pid) or {} for pid in ids])
        purge_action = menu.addAction("Delete" + suffix + " permanently")
        chosen = menu.exec(global_pos)
        if chosen is restore_action:
            self.restore_from_trash(ids)
        elif chosen is purge_action:
            self.purge_from_trash(ids)

    def restore_from_trash(self, prompt_ids):
        if not prompt_ids:
            return
        self._edit_then_redraw(
            lambda: trash_collection.restore_from_trash(self._db, self._jobs, prompt_ids,
                                                        self._edits.restore_deleted,
                                                        self.library.reading.image_index),
            lambda restored: restored and self.go_to_generation(restored),
            leaving=prompt_ids, failed="Restore failed", could_not="Could not restore the selected item(s)",
            logged=f"Failed to restore {len(prompt_ids)} deleted item(s)")

    def _edit_then_redraw(self, edit, then, *, leaving, failed: str, could_not: str,
                          logged: str):
        picks = self._gallery_pane.picks()
        self._take_out_at_once(leaving)
        stop_spinning = spin_the_pointer()

        def back_as_they_were():
            try:
                self._gallery_pane.pick_again(picks)
            finally:
                stop_spinning()

        def redrawn(outcome):
            try:
                then(outcome)
            finally:
                stop_spinning()

        def edit_behind_the_tiles():
            try:
                outcome = edit()
            except Exception as e:
                self.refresh_off_the_window_thread(back_as_they_were)
                _say_why_it_failed(e, failed=failed, could_not=could_not, logged=logged)
                return
            self._gallery_pane.clear_selection()
            if self.library.drawn_from is not None:
                self._draw_the_toc(self.library.as_it_stands())
            self.refresh_off_the_window_thread(lambda: redrawn(outcome))
        self._after_painting(edit_behind_the_tiles)

    def purge_from_trash(self, prompt_ids):
        if not prompt_ids:
            return
        count = len(prompt_ids)
        if not self._confirm(
            f"Permanently delete {self._counted(prompt_ids)}? This cannot be undone."
        ):
            return
        self._edit_then_redraw(
            lambda: self._edits.purge_deleted(prompt_ids), lambda _outcome: None,
            leaving=prompt_ids, failed=_DELETE_FAILED, could_not="Could not permanently delete the selected item(s)",
            logged=f"Failed to permanently delete {count} item(s)")

    def _release_held_media(self, paths, *, the_item_stays: bool = False):
        """Drop every on-screen view of ``paths``: Windows won't move a file while a handle on it is open."""
        self.generate_pane.release_media(paths)
        self.slideshows.release_media(paths, the_item_stays=the_item_stays)

    def _delete_rows(self, rows):
        if not rows:
            return
        self._edit_then_redraw(
            lambda: self._edits.delete_rows(rows), lambda _outcome: self._re_aim_every_button(),
            leaving=[row["prompt_id"] for row in rows], failed=_DELETE_FAILED, could_not=_COULD_NOT_DELETE,
            logged=f"Failed to delete {len(rows)} generation(s)")

    def _undo(self):
        if not self._edits.can_undo():
            return
        returning = self._edits.undo_brings_back()
        focus = self._edits.undo()
        with self._aiming_the_buttons_once_painted():
            self._gallery_pane.clear_selection()
            if focus:
                self._show_what_came_back(focus, returning)
        if focus:
            self._once_drawn_unless_he_moved(lambda: self.go_to_generation(focus))
        self.refresh_off_the_window_thread(self._re_aim_every_button)

    def _show_what_came_back(self, focus: str, returning: tuple[str, ...]) -> None:
        back = self._db.get_generations([focus, *returning])
        if focus not in back:
            return
        key = self.library.folder_key_of(back[focus])
        rows = [row for row in back.values() if self.library.folder_key_of(row) == key]
        item = self.toc.item_for(key)
        folder = gallery.with_rows_back(
            gallery.SettingsGroup(key, "", []) if item is None else item.data(0, _GROUP_ROLE), rows)
        if item is None:
            self._gallery_pane.show_thumbnails(folder)
        else:
            item.setData(0, _GROUP_ROLE, folder)
            with self._navigation.off_the_record():
                self._show_the_folder_again(item)
        self._gallery_pane.reveal_tile(focus)
        self._show_the_versions_held(back[focus])
        press_timing.result_drawn()

    def _redo(self):
        if not self._edits.can_redo():
            return
        self._edit_then_redraw(
            self._edits.redo, lambda _outcome: self._re_aim_every_button(),
            leaving=list(self._edits.redo_takes_away()), failed="Redo failed",
            could_not="Could not redo", logged="Failed to redo")

    def _confirm(self, text: str) -> bool:
        return asked_to_delete(self, text)

    def row_for(self, prompt_id: str) -> dict | None:
        return self.library.row_for(prompt_id)

    def _on_thumbnail_clicked(self, prompt_id: str):
        with self._answering_from_the_polls_look(), self._aiming_the_buttons_once_painted():
            if self._show_generation(prompt_id):
                self._navigation.record(prompt_id)

    @contextmanager
    def _answering_from_the_polls_look(self) -> Iterator[None]:
        with one_look(self._look_for_clicks) as look:
            yield
        self._folders_clicks_listed = list(dict.fromkeys(
            [*folders_listed_in(look), *self._folders_clicks_listed]))[:_FOLDERS_A_CLICK_KEEPS_LISTED]

    def _show_generation(self, prompt_id: str) -> bool:
        row = self.row_for(prompt_id)
        if not row:
            return False
        self._select_saved_generation(row)
        self.generate_pane.load_selection(row, self.library.reading.image_rows)
        return True

    def _select_saved_generation(self, row: dict):
        self._clear_reroll_selection()
        self._selected_row = row

    def animated_preview(self, row: dict) -> str | None:
        thumb_dir = self._edits.thumb_dir
        return (gallery.animated_preview_if_made(row, self._edits.places, thumb_dir)
                if thumb_dir is not None else None)

    def follow_link(self, prompt_id: str):
        with self._answering_from_the_polls_look():
            self.search.leave()
            self.go_to_generation(prompt_id)

    def go_to_file(self, path: str):
        prompt_id = (self.library.reading.files_made.generation_of(path)
                     or self._db.generation_of_file(path))
        if prompt_id is not None:
            self.show_generation(prompt_id)

    def show_generation(self, prompt_id: str) -> None:
        if self._fun_time is not None:
            ask_for_origenerator_mode(self._fun_time.dashboard_cmd_file)
        self.follow_link(prompt_id)

    def follow_a_lock(self, prompt_id: str) -> None:
        self._after_painting(lambda: self.show_generation(prompt_id))

    def go_to_generation(self, prompt_id: str):
        prompt_id = gallery.landing_for(prompt_id, self.library.reading.rows, self.library.reading.image_index)
        item = self._folder_row_for(prompt_id)
        if item is not None:
            with self._navigation.off_the_record():
                drawn_by_the_signal = not self._tree.is_current(item)
                self._tree.setCurrentItem(item)
                if not drawn_by_the_signal:
                    self._on_folder_selected(item, None)
        revealed = self._gallery_pane.reveal_tile(prompt_id)
        went = self._went_to = (self.selected_folder_key(), prompt_id)
        self._after_painting(lambda: self._fill_in_where_it_went(went))
        logger.info("Went to %s: folder %s, %d items listed, tile shown %s",
                    prompt_id, self.selected_folder_key(),
                    len(self._gallery_pane.listed_prompt_ids()), revealed)

    def _fill_in_where_it_went(self, went: tuple[str | None, str]) -> None:
        here, prompt_id = went
        if went is self._went_to and self.selected_folder_key() == here:
            self._on_thumbnail_clicked(prompt_id)

    def _folder_row_for(self, prompt_id: str):
        leaf = self.toc.leaf_by_id.get(prompt_id)
        if leaf is not None:
            return leaf
        row = self._db.get_generation(prompt_id)
        if row is None:
            held = self.row_for(prompt_id)
            return self.toc.item_for(geometry_key(_TRASH_KEY, row_geometry(held))) if held else None
        key = self.library.folder_key_of(row)
        return self.toc.item_for(key) if key else None

    def _current_collection_key(self) -> str | None:
        key = self.toc.listed_key()
        return key if folder_collection(_base_of(key)) is not None else None

    def _clear_metadata(self):
        self._selected_row = None

    def pin_generate_tab(self):
        self.generate_pane.pin_current_tab()


def _group_workflow(group) -> str | None:
    if isinstance(group, (gallery.AllGroup, gallery.MediaGroup)):
        return None
    if isinstance(group, gallery.WorkflowGroup):
        return group.workflow_name
    rows = gallery.rows_under(group)
    return rows[0]["workflow_name"] if rows else None


class _Polled(NamedTuple):
    read: Read
    look_for_clicks: Look


class _PollFacts(NamedTuple):
    histories: dict
    backlogs: dict
    foreign: object
    executing: frozenset = frozenset()


def _fetch_poll_facts(client, targets) -> _PollFacts:
    with one_queue_read():
        return _poll_facts_from_one_queue_read(client, targets)


def _still_listed(client) -> set[str]:
    try:
        return set(client.fetch_queue())
    except Exception as e:
        logger.debug("Could not read ComfyUI's queue: %s", e)
        return set()


def _poll_facts_from_one_queue_read(client, targets) -> _PollFacts:
    histories, backlogs, executing = {}, {}, frozenset()
    if client is not None:
        listed = _still_listed(client)
        for prompt_id, state in targets:
            if state in ("queued", "running") and prompt_id not in listed:
                try:
                    histories[prompt_id] = client.fetch_history(prompt_id)
                except Exception as e:
                    logger.debug("Reconcile fetch failed for %s: %s", prompt_id, e)
            if state == "queued":
                try:
                    backlogs[prompt_id] = client.foreign_backlog(prompt_id)
                except Exception as e:
                    logger.debug("Could not read the queue position of %s: %s",
                                 prompt_id, e)
                    backlogs[prompt_id] = None
        if any(state == "queued" for _prompt_id, state in targets):
            try:
                executing = frozenset(client.executing_prompts())
            except Exception as e:
                logger.debug("Could not read what ComfyUI is making: %s", e)
    return _PollFacts(histories, backlogs, read_foreign_queue(client), executing)


