from __future__ import annotations

import dataclasses
import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

from app_support.gallery_rows import made_here
from funestra.zoom_to_fit import zoom_leaving_vr_alone
from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from shared_ui.colors import TEXT_PRIMARY, YELLOW
from shared_ui.flow_layout import FlowLayout
from shared_ui.geometry import geometry_of_size
from shared_ui.icons import icon_then_text, qt_icon
from shared_ui.message_label import set_marked_text
from shared_ui.spacing import BUTTON_GAP, BUTTON_ROW_GAP, GAP_MEDIUM, MARGIN_STANDARD

from origenerator import (
    alert,
    evolver_export,
    gallery,
    request_settings,
)
from origenerator.box_breaks import unboxed
from origenerator.comfyui_client import ComfyUIClient
from origenerator.config import (
    COMFYUI_INPUT_DIR,
    LIBRARY_ROOT,
    OUTPUT_PLACES,
    THUMB_DIR,
)
from origenerator.content import with_its_article
from origenerator.db import Database, NewSeedUse
from origenerator.deferred import defer
from origenerator.export_lane import UNSEND_CAPTION, lane_for
from origenerator.gallery import (
    EnhanceSettings,
    config_folder_key,
    config_folder_name,
    displayed_versions,
    enhance_params_for,
    item_type_of,
    media_type_of_row,
    output_file_path,
    prompts_differ_from,
    resolve_preview,
    settings_signature,
    version_matching_settings,
    workflow_output_type,
)
from origenerator.gallery.geometries import PORTRAIT
from origenerator.gallery.labels import item_type_labels
from origenerator.gallery.source_image import start_images_among
from origenerator.generation_config import (
    ConfigSnapshot,
    configs_match,
    item_a_request_remakes,
    merge_denormalized,
    what_a_request_makes,
    would_reproduce_a_completed_run,
)
from origenerator.generation_state import GenerationStatus, made_by_no_model
from origenerator.gui.action_button import ActionButton
from origenerator.gui.action_row import ActionRow
from origenerator.gui.change_tip import Compared
from origenerator.gui.collapsible_section import line_up_the_labels
from origenerator.gui.combination import Combination
from origenerator.gui.corner_buttons import enhance_state
from origenerator.gui.drawn_images import as_qimage
from origenerator.gui.drop_zone import DropZone, DropZones
from origenerator.gui.eliding import ElidingLabel
from origenerator.gui.enhancements import (
    Dating,
    Enhancements,
    EnhanceOffer,
    RunningEnhancement,
)
from origenerator.gui.forms_ahead import FormsAhead
from origenerator.gui.generate_button import (
    DEFAULT_CAPTION,
    RANDOM_SEED_CAPTION,
    GenerateButton,
    refused_over_prompts,
)
from origenerator.gui.how_many import GenerateWithHowMany, HowManyDropdown
from origenerator.gui.inflight import (
    ALREADY_MAKING_ONE_TIP,
    CANCEL_TEXT,
    WaitNote,
    cancel_tooltip,
    foreign_jobs_tooltip,
)
from origenerator.gui.item_area import ItemArea
from origenerator.gui.lit_foreign_jobs import lit_foreign_jobs
from origenerator.gui.lora_offers import LoraOffers
from origenerator.gui.metadata_section import MetadataSection, wrappable
from origenerator.gui.mini_toc import (
    GENERATION_SETTINGS,
    ITEM_INFO,
    MiniToc,
    beside_its_mini_toc,
    line_up,
    scroll_floor,
)
from origenerator.gui.modify_batch import ModifyBatch
from origenerator.gui.no_wheel import NoWheelDropdown
from origenerator.gui.one_change_per_fill import OneChangePerFill
from origenerator.gui.panes import PaneSplitter, pane
from origenerator.gui.param_form import (
    FormHelpers,
    ParamForm,
    WorkflowTraits,
)
from origenerator.gui.prompt_marks import RESOLVE_DUPLICATES
from origenerator.gui.related_media import RelatedLookups, RelatedMedia, structure_image_named_by
from origenerator.gui.request_aims import RequestAim, RequestAims
from origenerator.gui.request_answering import RequestAnswerer
from origenerator.gui.saved_tabs import SavedTab
from origenerator.gui.viewport import Viewport
from origenerator.gui.warning_mark import WarningMark
from origenerator.gui.zone_items import ZoneFolders, ZoneItems
from origenerator.item_names import ItemNames
from origenerator.library_views import NO_VIEWS, LibraryViews, TabViews
from origenerator.media import ItemType, MediaType, ShownFile
from origenerator.one_look import looking_once, one_look
from origenerator.prompt_checks import duplicate_things
from origenerator.prompt_tokens import prompt_readings
from origenerator.published_actions import set_many_actions
from origenerator.regeneration import (
    told_why_it_cannot_be_made_again,
    workflow_gone,
)
from origenerator.seed_history import SeedHistory, SeedUse, SeedUseKind, seed_history
from origenerator.setting_advice import (
    fresh_settings,
    made_with_files_not_installed,
    named_models,
    not_installed,
    not_installed_advice,
    not_offered_advice,
    recommendations,
    recommended_choices,
    setting_advice,
    spoken_list,
    structure_shape_advice,
    trigger_word_advice,
)
from origenerator.timing import estimate_label, recent_durations_among
from origenerator.workflows import (
    RETIRED_WORKFLOW_NAMES,
    WORKFLOW_REGISTRY,
    grouped_by_item_type,
    offered_workflows,
    workflow_named,
)
from origenerator.workflows.base import ParamType
from origenerator.workflows.derived_size import input_image_file

logger = logging.getLogger(__name__)

_HOW_TO_SEE_THE_POSE_TRANSFERRED = ("To see what these settings look like with this pose transferred, "
                                    "click the Generate button.")


@dataclasses.dataclass
class StartedFromAnImage:
    made: ItemType
    image_id: str | None
    shown: Combination | None

_CAPTION_DELAY_MS = 250
TYPICAL_TIME = "Typical time"
_RANDOM_SEED_TIP = (
    "These settings have already been generated with this exact seed, so "
    "Generate draws a fresh one rather than re-creating the same file. "
    "Change a setting to generate something else instead."
)
_FLOOR_CAP = 330

_MODIFIED_MESSAGE = "(not yet generated with modifications)"

_WAITING_NOTE = WaitNote("Waiting for preview…")

_MODIFY_BATCH_GUARD = "Rewrite the prompt first"

_GO_TO_FOLDER_TIP = "Go to the folder this item is in"

class _BeingMade(NamedTuple):
    key: str | None
    row: dict | None
    shown_before: dict | None
    note: WaitNote | None = None
    source: Combination | None = None


def _prompt_id_of(made: _BeingMade) -> str | None:
    return (made.row or {}).get("prompt_id")


def _same_item(one: dict | None, other: dict | None) -> bool:
    return (one or {}).get("prompt_id") == (other or {}).get("prompt_id")


def _nothing_to_start_from(missing_inputs: list[str]) -> str:
    named = with_its_article(spoken_list(missing_inputs, "and"))
    return f"Nothing to start from — pick {named} first"


def _lost_workflow_note(workflow_name: str) -> str:
    retired = RETIRED_WORKFLOW_NAMES.get(workflow_name)
    made_with = (f"{retired}, which has been retired," if retired
                 else "a workflow Origenerator doesn't have,")
    return (f"This was made with {made_with} so no new ones can be made. "
            "Select a workflow above to make something new.")


def _select_a_workflow_first(workflow_name: str) -> str:
    return f"{workflow_gone(workflow_name)} — select a workflow first"


def _pick_installed_ones_first(names: list[str]) -> str:
    shown = named_models(names)
    if len(names) == 1:
        return f"{shown} isn't installed anymore — pick an installed one first"
    return f"{shown} aren't installed anymore — pick installed ones first"


class GenerateTab(DropZones):
    title_changed = Signal(str)
    form_edited = Signal()
    user_edited = Signal()
    prompt_fields_changed = Signal()
    link_clicked = Signal(str)
    item_action_requested = Signal(str, str)
    context_menu_requested = Signal(str, QPoint)
    go_to_folder_requested = Signal(str)
    generate_requested = Signal(str, list)
    turn_generate_requested = Signal(str, dict, dict, bool)
    turn_cancel_requested = Signal(str)
    modify_batch_requested = Signal(str, str, dict)
    cancel_requested = Signal()
    how_many_chosen = Signal(int)
    request_auto_generate_chosen = Signal(bool)
    displayed_changed = Signal()
    enhance_requested = Signal(str)
    versions_delete_requested = Signal(str, list)
    fix_change_requested = Signal(str, str, str, str, bool)
    enhance_again_requested = Signal(str, str)
    train_requested = Signal(str)
    trash_requested = Signal(str)
    actions_saved = Signal(str, object)

    def __init__(self, client: ComfyUIClient | None, db: Database,
                 *, fun_time=None, inbox: evolver_export.EvolverInbox | None = None,
                 views: TabViews = NO_VIEWS, built_at_once: bool = True,
                 parent: QWidget | None = None):
        super().__init__(parent=parent)
        self._heights = views.heights
        self._site_prices = views.site_prices
        self._labels = OneChangePerFill(lambda: line_up_the_labels(self))
        self._advice = OneChangePerFill(self._show_advice)
        self._inbox = inbox or evolver_export.EvolverInbox()
        self._client = client
        self._db = db
        self._library = views.library or LibraryViews(db)
        self._library_as_it_stands = LibraryViews(db)
        self._names = views.names or ItemNames(db)
        self._animated_preview = views.animated_preview or (
            lambda row: gallery.animated_preview_if_made(row, OUTPUT_PLACES, THUMB_DIR))
        self._param_form: ParamForm | None = None
        self._generating = False
        self._making_one = None
        self._launched_runs: dict[str, dict | None] = {}
        self._being_made: _BeingMade | None = None
        self._displayed_row: dict | None = None
        self._pending_enhancement: RunningEnhancement | None = None
        self._enhance_settings = EnhanceSettings()
        self._displayed_config: ConfigSnapshot | None = None
        self._modify_batch: ModifyBatch | None = None
        self._settings_source: tuple[str, str | None, str, tuple[str, ...]] = ("", None, "", ())
        self._started_from: StartedFromAnImage | None = None
        self._source_video_row: dict | None = None
        self.lora_offers = LoraOffers(lambda: self._param_form,
                                      lambda: workflow_named(self._form_workflow_key),
                                      train=self.train_requested.emit,
                                      trash=self.trash_requested.emit)
        self._forms_ahead = FormsAhead(
            self, lambda key, definitions: self._fresh_form_of(key, definitions, in_steps=True),
            lambda key: workflow_named(key).param_definitions(), lambda: WORKFLOW_REGISTRY,
            self._in_sight_and_built)
        self._caption_timer = QTimer(self)
        self._caption_timer.setSingleShot(True)
        self._caption_timer.setInterval(_CAPTION_DELAY_MS)
        self._caption_timer.timeout.connect(self._apply_generate_caption)
        self._fun_time = fun_time
        self._loading_config = 0
        self._fresh_form = False
        self._form_checkpoint = None
        self._start_image_shown: str | None = None
        self._autoshow_held = False
        self._request_aim: RequestAim | None = None
        self._turn_being_made: int | None = None
        self._request_auto_generate = False
        self._request_aims = (views.request_aims if views.request_aims is not None
                              else RequestAims(parent=self))
        self._request_aims.answered.connect(self._on_request_answered)
        self._request_aims.loading.connect(self._on_request_loading)
        self._requests = views.requests or RequestAnswerer(db, None, client, parent=self)
        self._go_to_folder = self._go_to_folder_action()
        self._can_go_to_folder = None
        self._built = False
        self._ui_parts = self._building_ui()
        if built_at_once:
            for _part in self.building_its_ui():
                pass

    def _go_to_folder_action(self) -> QAction:
        action = QAction("Go to folder", self)
        action.setToolTip(_GO_TO_FOLDER_TIP)
        action.setVisible(False)
        action.triggered.connect(self._on_go_to_folder)
        return action

    def building_its_ui(self) -> Iterator[None]:
        yield from self._ui_parts

    @contextmanager
    def _loading(self):
        self._loading_config += 1
        try:
            yield
        finally:
            self._loading_config -= 1

    @contextmanager
    def _not_showing_the_folders_newest(self):
        self._autoshow_held = True
        try:
            yield
        finally:
            self._autoshow_held = False

    def _note_user_edit(self):
        if not self._loading_config:
            self.user_edited.emit()

    def _building_ui(self) -> Iterator[None]:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, MARGIN_STANDARD, 0, MARGIN_STANDARD)
        not_yet_placed = _parts_that_go_with_the_tab(self)
        self._build_viewport()
        self._media_split.setParent(not_yet_placed)
        yield
        self._item_scroll, item_body = _scrolling_column()
        self._settings_scroll, settings_body = _scrolling_column()
        self._item_scroll.setParent(not_yet_placed)
        self._settings_scroll.setParent(not_yet_placed)
        self._build_saved_generation_block(item_body)
        yield
        self._build_related_media(item_body)
        item_body.addStretch(1)
        self._build_workflow_dropdown(settings_body)
        settings_body.addStretch(1)
        yield
        self._settings_pane = self._build_settings_pane()
        self._settings_pane.setParent(not_yet_placed)
        yield
        ItemArea(self._item_pane,
                 (self._metadata_section, self._related, self._enhancements),
                 self._settings_split,
                 dragged=lambda: self._settings_split.dragged_sizes() is not None)
        self._media_split.addWidget(self._settings_pane)
        self._media_split.hold_still(self._fun_time is not None)
        layout.addWidget(self._media_split, 1)
        not_yet_placed.deleteLater()
        self._media_side_by_side = False
        self._media_shared = False
        self._media_border: list[int] | None = None
        self._settings_border_sizes: list[int] | None = None
        yield
        self._on_workflow_changed()
        self._built = True
        if self.isVisible():
            self._came_into_sight()

    def _in_sight_and_built(self) -> bool:
        return self._built and self.isVisible()

    def _build_viewport(self) -> Viewport:
        self._viewport = Viewport(show_scrubber=True, zoom=zoom_leaving_vr_alone(LIBRARY_ROOT, ()))
        self._viewport.action_triggered.connect(self.item_action_requested)
        self._viewport.context_requested.connect(self.context_menu_requested)
        self._media_split = PaneSplitter(Qt.Orientation.Vertical)
        self._viewport_pane, self._viewport_column = pane()
        self._viewport_column.setContentsMargins(MARGIN_STANDARD, 0, MARGIN_STANDARD, 0)
        self._viewport_column.addWidget(self._viewport)
        self._media_split.addWidget(self._viewport_pane)
        self._viewport.media_resized.connect(self._reflow_for_the_media)
        return self._viewport

    def _build_saved_generation_block(self, body: QVBoxLayout) -> None:
        self._metadata_section = MetadataSection()
        self._metadata_section.hide()
        body.addWidget(self._metadata_section)
        self._action = ActionRow(self._metadata_section.form())
        self._action.changed.connect(self._save_actions)
        self._action.told.connect(self.actions_saved)
        self._cannot_remake_note = QLabel()
        self._cannot_remake_note.setObjectName("cannotRemakeNote")
        self._cannot_remake_note.setWordWrap(True)
        self._metadata_section.add_note(self._cannot_remake_note)
        self._estimate_label = ElidingLabel()
        self._estimate_label.setObjectName("mutedLabel")
        self._metadata_section.add_line(TYPICAL_TIME, self._estimate_label)

    def _reflect_metadata(self) -> None:
        self._metadata_section.setVisible(self._metadata_section.has_content())
        self._labels.changed()

    def _save_actions(self, side: str, actions_by_id: dict) -> None:
        self.actions_saved.emit(side, set_many_actions(self._db, side, actions_by_id).after)

    def hear_actions(self, side: str, actions_by_id: dict) -> None:
        self._action.hear(side, actions_by_id)

    def _build_workflow_dropdown(self, body: QVBoxLayout) -> None:
        self._form_workflow_key = None
        self._bare_form: ParamForm | None = None
        self._workflow_dropdown = NoWheelDropdown()
        self._workflow_dropdown.setPlaceholderText("Select a workflow…")
        self._offer_workflows(makes=None, holding=None)
        self._workflow_dropdown.currentIndexChanged.connect(self._on_workflow_changed)
        self._workflow_dropdown.currentIndexChanged.connect(self._note_user_edit)
        self._workflow_warning = WarningMark()
        self._workflow_warning.pressed.connect(self._resolve_every_warning)
        self._no_settings_note = QLabel()
        self._no_settings_note.setObjectName("mutedLabel")
        self._no_settings_note.setWordWrap(True)
        self._no_settings_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._no_settings_note.hide()
        body.addWidget(self._no_settings_note, 1)
        self._settings_column = body
        self._form_host = QWidget()
        self._form_host_column = QVBoxLayout(self._form_host)
        self._form_host_column.setContentsMargins(0, 0, 0, 0)
        body.addWidget(self._form_host)

    def _build_related_media(self, body: QVBoxLayout) -> None:
        self._related = RelatedMedia(RelatedLookups(
            video_rows=self._video_rows,
            row_of=self._db.get_generation,
            held_rows=lambda: self._library.now().held_rows,
            readings=lambda: self._library.now().readings,
            name_of=self._names.of, animated_preview=self._animated_preview,
            request_of=self._db.get_request,
            requests_about=self._db.requests_about))
        self._related.link_clicked.connect(self.link_clicked)
        body.addWidget(self._related)
        self._enhancements = Enhancements()
        self._listed_versions = []
        self._fixes_not_yet_recorded: dict[tuple, dict] = {}
        self._enhancements.version_selected.connect(self._show_version)
        self._enhancements.enhance_requested.connect(self._on_enhance_requested)
        self._enhancements.delete_requested.connect(self._on_versions_delete_requested)
        self._enhancements.fix_change_requested.connect(
            lambda position, part, what, to: self._ask_of_the_version(
                position, self.fix_change_requested, part, what, to))
        self._enhancements.enhance_again_requested.connect(
            lambda position: self._ask_of_the_version(position, self.enhance_again_requested))
        body.addWidget(self._enhancements)

    def _build_settings_pane(self) -> QWidget:
        settings_pane = QWidget()
        column = QVBoxLayout(settings_pane)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, MARGIN_STANDARD, 0, MARGIN_STANDARD)
        buttons.setSpacing(BUTTON_GAP)
        buttons.addWidget(ActionButton(self._go_to_folder, name="goToFolderButton"), 0,
                          Qt.AlignmentFlag.AlignTop)
        buttons.addLayout(self._build_button_row(), 1)
        self._viewport_column.addLayout(buttons)
        self._settings_split = PaneSplitter(Qt.Orientation.Vertical)
        settings_side = beside_its_mini_toc(GENERATION_SETTINGS, self._settings_scroll,
                                            mark=self._workflow_warning)
        self._item_pane = beside_its_mini_toc(ITEM_INFO, self._item_scroll)
        line_up((settings_side.findChild(MiniToc), self._item_pane.findChild(MiniToc)))
        self._settings_split.addWidget(settings_side)
        self._settings_split.addWidget(self._item_pane)
        self._settings_split.setStretchFactor(0, 2)
        self._settings_split.setStretchFactor(1, 1)
        self._settings_split.hold_still(self._fun_time is not None)
        column.addWidget(self._settings_split, 1)
        return settings_pane

    def _build_button_row(self) -> FlowLayout:
        btn_row = FlowLayout(spacing=BUTTON_GAP, row_spacing=BUTTON_ROW_GAP,
                             align_right=True)
        self._lane_button = QPushButton()
        self._lane_button.clicked.connect(
            lambda _checked=False: self._on_send(self._offered_lane))
        btn_row.addWidget(self._lane_button)
        self._sent_row = self._build_sent_row()
        btn_row.addWidget(self._sent_row)
        self._offered_lane = None
        self._update_lane_button(None)
        self._cancel_btn = QPushButton(CANCEL_TEXT)
        self._cancel_btn.setObjectName("cancelBtn")
        self._cancel_btn.clicked.connect(self.cancel_requested)
        self._cancel_btn.hide()
        self._generate_btn = GenerateButton()
        self._generate_btn.clicked.connect(self._on_generate)
        self._how_many = HowManyDropdown()
        self._how_many.chosen.connect(self.how_many_chosen)
        btn_row.addWidget(self._cancel_btn)
        self._generate_pair = GenerateWithHowMany(self._generate_btn, self._how_many)
        btn_row.addWidget(self._generate_pair)
        return btn_row

    def _build_sent_row(self) -> QWidget:
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(BUTTON_GAP)
        self._sent_note = QLabel()
        self._unsend_button = QPushButton(UNSEND_CAPTION)
        self._unsend_button.setIcon(qt_icon("cross"))
        self._unsend_button.clicked.connect(
            lambda _checked=False: self._on_unsend(self._offered_lane))
        line.addWidget(self._sent_note)
        line.addWidget(self._unsend_button)
        return row

    def showEvent(self, event):
        super().showEvent(event)
        if self._built:
            self._came_into_sight()

    def _came_into_sight(self) -> None:
        self._forms_ahead.came_into_sight()
        if not self._media_shared:
            self._media_shared = True
            defer(self, self._give_the_preview_five_eighths)

    def _give_the_preview_five_eighths(self) -> None:
        split = self._media_split
        whole = sum(split.sizes())
        if whole and split.dragged_sizes() is None and not self._media_side_by_side:
            split.setSizes([whole * 5 // 8, whole - whole * 5 // 8])

    def minimumSizeHint(self):
        """Qt takes an explicit setMinimumWidth in place of this hint, not alongside it, so none is set here or on the wrapper."""
        hint = super().minimumSizeHint()
        hint.setWidth(min(self._contents_floor(), _FLOOR_CAP))
        return hint

    def _contents_floor(self) -> int:
        return max(scroll_floor(self._item_scroll), scroll_floor(self._settings_scroll))

    def _can_generate(self) -> bool:
        return (self._client is not None
                and workflow_named(self._workflow_dropdown.currentData()) is not None
                and self._why_generate_is_blocked() is None)

    def _sync_generate(self) -> None:
        self._generate_pair.setEnabled(self._can_generate())
        blocked = self._why_generate_is_blocked()
        if blocked:
            self._generate_btn.setToolTip(blocked)
        note = self._why_the_item_cannot_be_remade()
        set_marked_text(self._cannot_remake_note, wrappable(note or ""), mark="warning" if note else "",
                        color=YELLOW)
        self._metadata_section.show_line(self._cannot_remake_note, note is not None)
        self._reflect_metadata()

    def _why_generate_is_blocked(self) -> str | None:
        workflow = workflow_named(self._workflow_dropdown.currentData())
        if workflow is not None and workflow.makes_on_its_site:
            return None
        if workflow is not None and not workflow.generates_here:
            return workflow.why_it_cannot_be_made_again
        told = self._told_why_the_shown_item_cannot_be_remade()
        if told is not None:
            return told
        lost = self._lost_workflow()
        if lost is not None:
            return _select_a_workflow_first(lost)
        models = list(self._models_not_installed().values())
        images = self._missing_inputs()
        return ((_pick_installed_ones_first(models) if models else None)
                or (_nothing_to_start_from(images) if images else None)
                or (ALREADY_MAKING_ONE_TIP if self._folder_is_making_one() else None))

    def _told_why_the_shown_item_cannot_be_remade(self) -> str | None:
        shown = self._displayed_row
        if shown is None or shown.get("workflow_name") != self._workflow_dropdown.currentData():
            return None
        return told_why_it_cannot_be_made_again(shown)

    def _why_the_item_cannot_be_remade(self) -> str | None:
        lost = self._lost_workflow()
        if lost is not None:
            return _lost_workflow_note(lost)
        shown = self._displayed_row
        if shown is None or shown.get("workflow_name") != self._workflow_dropdown.currentData():
            return None
        models = list(self._models_not_installed().values())
        return made_with_files_not_installed(models) if models else None

    def _lost_workflow(self) -> str | None:
        shown = self._displayed_row
        if shown is None or self._workflow_dropdown.currentData() is not None:
            return None
        workflow_name = shown.get("workflow_name") or ""
        return None if workflow_named(workflow_name) is not None else workflow_name

    def _models_not_installed(self) -> dict[str, str]:
        wf = workflow_named(self._form_workflow_key)
        if wf is None or self._param_form is None:
            return {}
        return not_installed(self._param_form.get_values(), self._param_form.definitions(),
                             (*wf.model_keys, *wf.lora_keys))

    def set_how_many(self, count: int) -> None:
        self._how_many.set_how_many(count)

    def set_request_auto_generate(self, on: bool) -> None:
        self._request_auto_generate = on
        exchange = self._param_form.request_exchange() if self._param_form else None
        if exchange is not None:
            exchange.set_auto_generate(on)

    def set_making_one_check(self, is_making_one) -> None:
        self._making_one = is_making_one

    def reread_generate_button(self) -> None:
        self._sync_generate()
        self.refresh_generate_caption()

    def _folder_is_making_one(self) -> bool:
        return self._making_one is not None and self._making_one(self.current_config())

    def _missing_inputs(self) -> list[str]:
        wf = workflow_named(self._workflow_dropdown.currentData())
        if wf is None or self._param_form is None:
            return []
        return wf.missing_inputs(self._param_form.get_values())

    def _on_workflow_changed(self):
        with one_look():
            self._switch_to_the_picked_workflow()

    def _switch_to_the_picked_workflow(self):
        self._forget_settings_source()
        self._end_modify_batch()
        self._fresh_form = False
        key = self._workflow_dropdown.currentData()
        wf = workflow_named(key)
        if wf is not None:
            self._offer_workflows(makes=wf.output_type, holding=key)
            edited = self._edited_form_values()
            self._install_form(
                self._forms_ahead.take(key) or self._fresh_form_of(key, wf.param_definitions()))
            self._form_workflow_key = key
            defaults = wf.default_params()
            carried_over = {
                k: v for k, v in edited.items()
                if k in defaults and v != defaults[k]
            }
            if carried_over:
                self._param_form.set_values(carried_over, carried=True)
                self._param_form.put_seeds(carried_over, is_random=False)
            self._put_the_held_image_in(wf)
            checkpoint = self._param_form.get_values().get("checkpoint")
            if not self._loading_config:
                self._rebase_on_the_model(None, checkpoint, keep=edited)
                self._fresh_form = True
            self._form_checkpoint = checkpoint
            self.lora_offers.offer()
        else:
            self._clear_form()
        self._say_why_there_are_no_settings(wf.why_it_has_no_settings if wf is not None else None)
        self._advice.changed()
        self._refresh_estimate()
        self.refresh_generate_caption()
        self._sync_generate()
        self._emit_title()
        self.show_recent_preview()

    def _fresh_form_of(self, key: str, definitions, *, in_steps: bool = False) -> ParamForm:
        wf = workflow_named(key)
        deriver = wf.derived_display_size if wf.derives_size_from_input else None
        form = ParamForm(
            definitions,
            WorkflowTraits(size_deriver=deriver,
                           size_source=wf.derived_size_source,
                           hidden_keys=wf.enhance_keys(),
                           pins_reused_seed=wf.pins_reused_seed(),
                           lora_keys=wf.lora_keys,
                           generates_here=wf.generates_here,
                           site_options=wf.site_options),
            FormHelpers(heights=self._heights,
                        seed_history=SeedHistory(self._seed_uses, self._looping_preview),
                        items=self._zone_items(),
                        made_with_the_structure_image=self._made_with_the_structure_image,
                        site_prices=self._site_prices(wf) if self._site_prices and wf.site_options
                        else None),
            parent=self._form_host, in_steps=in_steps)
        form.hide()
        return form

    def _made_with_the_structure_image(self, held: str) -> Compared:
        role = "Image with structure applied"
        shown = self._shown_row() or {}
        if structure_image_named_by(shown) != held:
            return Compared(role, explanation=_HOW_TO_SEE_THE_POSE_TRANSFERRED)
        return Compared(role, shown.get("thumbnail_path"), self._names.of(shown.get("prompt_id")))

    def _say_why_there_are_no_settings(self, why: str | None) -> None:
        self._no_settings_note.setText(why or "")
        self._no_settings_note.setVisible(why is not None)
        self._form_host.setVisible(why is None)
        space_under_the_form = self._settings_column.count() - 1
        self._settings_column.setStretch(space_under_the_form, int(why is None))

    def _edited_form_values(self) -> dict:
        prior = workflow_named(self._form_workflow_key)
        if self._param_form is None or prior is None:
            return {}
        values = self._param_form.get_values()
        fresh = fresh_settings(prior.default_params(), values.get("checkpoint"))
        drawn = self._param_form.random_seed_keys()
        return {
            k: v for k, v in values.items()
            if k not in drawn and (k not in fresh or v != fresh[k])
        }

    def _follow_the_model(self):
        if self._param_form is None:
            return
        before = self._form_checkpoint
        self._form_checkpoint = self._param_form.get_values().get("checkpoint")
        if self._fresh_form and not self._loading_config and before != self._form_checkpoint:
            self._rebase_on_the_model(before, self._form_checkpoint)

    def _rebase_on_the_model(self, before, after, keep=()):
        defaults = workflow_named(self._form_workflow_key).default_params()
        old, new = fresh_settings(defaults, before), fresh_settings(defaults, after)
        following = {k: new[k] for k, v in self._param_form.get_values().items()
                     if k in old and k not in keep and v == old[k] != new[k]}
        with self._loading():
            self._param_form.set_values(following)

    def _show_advice(self):
        form = self._param_form
        if form is not None:
            values = form.get_values()
            definitions = form.definitions()
            workflow = workflow_named(self._form_workflow_key)
            lora_keys = workflow.lora_keys if workflow is not None else ()
            form.set_warnings({**trigger_word_advice(values, lora_keys,
                                                     in_scenes=form.tells_a_story()),
                               **setting_advice(values, definitions),
                               **structure_shape_advice(values, definitions),
                               **self._file_advice(values, definitions, workflow)})
            form.show_readings(prompt_readings(self._form_workflow_key, values))
            form.mark_recommended(recommended_choices(values))
            form.explain(recommendations(values))
        self._workflow_warning.warn(form.every_warning() if form is not None else "")

    def _file_advice(self, values: dict, definitions, workflow) -> dict:
        if workflow is None:
            return {}
        defaults = workflow.default_params()
        return {**not_offered_advice(values, definitions,
                                     (*workflow.model_keys, *workflow.lora_keys), defaults,
                                     workflow.display_name),
                **not_installed_advice(self._models_not_installed(), definitions, defaults,
                                       in_scenes=self._param_form.tells_a_story())}

    def _resolve_every_warning(self):
        self._param_form.resolve_every_warning()

    def _drop_bare_form(self) -> None:
        if self._bare_form is not None:
            self._form_host_column.removeWidget(self._bare_form)
            self._bare_form.setParent(None)
            self._bare_form.deleteLater()
            self._bare_form = None

    def _detach_form(self):
        if self._param_form is None:
            return
        self._form_host_column.removeWidget(self._param_form)
        self._param_form.hide()
        self._param_form.deleteLater()
        self._param_form = None

    def _clear_form(self):
        had_form = self._param_form is not None
        if self._bare_form is None:
            self._bare_form = ParamForm([])
            self._bare_form.host_the_workflow_row(self._workflow_dropdown)
            self._form_host_column.addWidget(self._bare_form)
        self._detach_form()
        self._form_workflow_key = None
        if had_form:
            self.prompt_fields_changed.emit()

    def _install_form(self, form: ParamForm):
        self._detach_form()
        self._drop_bare_form()
        self._param_form = form
        self._param_form.host_the_workflow_row(self._workflow_dropdown)
        self._param_form.changed.connect(self.form_edited)
        self._param_form.text_fields_changed.connect(self.prompt_fields_changed)
        self._param_form.changed.connect(self._note_user_edit)
        self._param_form.changed.connect(self._follow_the_model)
        self._param_form.changed.connect(self._follow_the_start_image)
        self._param_form.changed.connect(self._advice.changed)
        self._param_form.changed.connect(self.refresh_modified_message)
        self._param_form.changed.connect(self._mark_prompt_edits)
        self._param_form.changed.connect(self.refresh_generate_caption)
        self._param_form.changed.connect(self._sync_generate)
        self._param_form.seed_drawn.connect(self._record_drawn_seed)
        self._param_form.item_activated.connect(self.link_clicked)
        if form.request_exchange() is not None:
            form.request_exchange().asked.connect(self._on_request_asked)
            form.request_exchange().request_cancel_asked.connect(self._on_request_canceled)
            form.request_exchange().generate_asked.connect(self._generate_from_turn)
            form.request_exchange().cancel_asked.connect(self.turn_cancel_requested)
            form.request_exchange().item_activated.connect(self.link_clicked)
            form.request_exchange().set_auto_generate(self._request_auto_generate)
            form.request_exchange().auto_generate_chosen.connect(
                self.request_auto_generate_chosen)
        self.lora_offers.form_replaced()
        self._form_host_column.addWidget(self._param_form)
        self._param_form.show()
        self.prompt_fields_changed.emit()

    def lora_value(self, key: str):
        return self._param_form.get_values().get(key) if self._param_form is not None else None

    def pick_lora(self, key: str, lora: str) -> bool:
        wf = workflow_named(self._form_workflow_key)
        if self._param_form is None or wf is None or key not in wf.lora_keys:
            return False
        self._param_form.set_values({key: lora})
        return True

    def prompt_fields(self) -> list:
        return self._param_form.text_fields() if self._param_form is not None else []

    def _emit_title(self):
        self.title_changed.emit(self.title())

    def _refresh_estimate(self):
        wf = workflow_named(self._workflow_dropdown.currentData())
        shown = wf is not None and wf.generates_here
        if shown:
            self._estimate_label.setText(estimate_label(
                recent_durations_among(self._library.now().rows, wf.name)))
        self._metadata_section.show_line(self._estimate_label, shown)
        self._reflect_metadata()

    def refresh_generate_caption(self):
        self._caption_timer.start()

    def _apply_generate_caption(self):
        self._generate_pair.offer_how_many(self._modify_batch is None)
        if self._modify_batch is not None:
            self._generate_btn.set_caption(self._modify_batch.caption())
            self._generate_btn.setToolTip(self._modify_batch.tooltip())
            return
        wf = workflow_named(self._workflow_dropdown.currentData())
        config = self.current_config()
        duplicate = (
            wf is not None and self._can_generate()
            and (self._would_remake_what_it_shows()
                 or (config.seed_is_random
                     and self._shown_run_the_form_still_holds() is not None)
                 or would_reproduce_a_completed_run(
                     self._library.now().rows, wf, config.params,
                     seed_is_random=config.seed_is_random,
                 ))
        )
        self._generate_btn.set_caption(
            RANDOM_SEED_CAPTION if duplicate else DEFAULT_CAPTION)
        self._generate_btn.setToolTip(
            self._why_generate_is_blocked() or (_RANDOM_SEED_TIP if duplicate else ""))

    def _on_generate(self):
        if not self._can_generate() or refused_over_prompts(
                self._generate_btn, self.prompt_fields(), self._param_form.remove_unread_emphasis):
            return
        key = self._workflow_dropdown.currentData()
        if self._modify_batch is not None:
            if self._modify_batch.is_unchanged(self.current_config()):
                self._generate_btn.flash_guard(_MODIFY_BATCH_GUARD)
                return
            self.modify_batch_requested.emit(self._modify_batch.folder_key, key,
                                             self._param_form.values_as_left())
            return
        if self._would_remake_what_it_shows():
            self.use_random_seed()
        batch = self._batch_of(self._how_many.how_many())
        if workflow_named(key).makes_on_its_site:
            batch = [self._leaving_a_random_seed_to_the_site(params) for params in batch]
        self.generate_requested.emit(key, batch)
        self._param_form.roll_random_seeds()

    def _leaving_a_random_seed_to_the_site(self, params: dict) -> dict:
        return {key: value for key, value in params.items()
                if key not in self._param_form.random_seed_keys()}

    def _batch_of(self, how_many: int) -> list[dict]:
        batch = [self._param_form.values_as_left()]
        while len(batch) < how_many:
            if self._param_form.random_seed_keys():
                self._param_form.roll_random_seeds()
            else:
                self.use_random_seed()
            batch.append(self._param_form.values_as_left())
        return batch

    def set_settings_source(self, category: str, video_prompt_id: str | None,
                            intent: str, checked: tuple[str, ...] = ()) -> None:
        self._settings_source = (category or "", video_prompt_id or None, intent, tuple(checked))
        self._source_video_row = self._db.get_generation(video_prompt_id) if video_prompt_id else None
        self._related.show_row(self._the_row_generate_would_make(), self._image_rows())

    def _the_row_generate_would_make(self) -> dict:
        return {"workflow_name": self._workflow_dropdown.currentData(),
                "params_json": json.dumps(self._param_form.get_values()),
                "source_video": self._settings_source[1]}

    def settings_source(self) -> tuple[str, str | None, str, tuple[str, ...]]:
        return self._settings_source

    def _prompts_differ_from_source(self) -> bool:
        workflow = workflow_named(self._workflow_dropdown.currentData())
        return (self._source_video_row is not None and workflow is not None
                and self._param_form is not None
                and prompts_differ_from(self._param_form.get_values(),
                                        self._source_video_row, workflow))

    def hold_image(self, image_id: str, still: str | None, made: ItemType) -> None:
        self._started_from = StartedFromAnImage(made, image_id,
                                                Combination(still, video_to_pick=True))
        self._offer_workflows(makes=made.filed_as, holding=None)
        self.show_combination(self._started_from.shown)

    def _put_the_held_image_in(self, workflow) -> None:
        box = next((pd.key for pd in workflow.param_definitions()
                    if pd.type == ParamType.IMAGE), None)
        started = self._started_from
        if started is None or started.image_id is None or box is None:
            return
        self._param_form.set_values({box: started.image_id})
        started.image_id = None

    def _forget_settings_source(self) -> None:
        self._settings_source = ("", None, "", ())
        self._source_video_row = None

    def _mark_prompt_edits(self) -> None:
        if self._live_source() is None:
            self._viewport.mark_prompt_edited(self._prompts_differ_from_source())

    def _live_source(self) -> Combination | None:
        return self._being_made.source if self._being_made is not None else None

    def show_combination(self, combination: Combination) -> None:
        if self._live_source() is None:
            combination = combination._replace(
                prompt_edited=self._prompts_differ_from_source())
        self._viewport.show_combination(combination)
        self._reflow_for_the_media()

    def launched_runs(self) -> list[str]:
        return list(self._launched_runs)

    def note_launched(self, origin: str, made_of: dict | None = None):
        self._launched_runs[origin] = made_of
        if made_of is not None:
            self._mark_prompts()

    def forget_launched(self, origins=None):
        ended = [self._launched_runs.pop(origin) for origin in self.launched_runs()
                 if origins is None or origin in origins]
        if any(made_of is not None for made_of in ended):
            self._mark_prompts()

    def set_generating(self, generating: bool, *, populating: bool = False):
        self._cancel_btn.setToolTip(cancel_tooltip(populating))
        if generating == self._generating:
            return
        self._generating = generating
        self._cancel_btn.setVisible(generating)

    def use_random_seed(self):
        if self._param_form is not None:
            with self._loading():
                self._param_form.set_seed_random(True)

    def _set_displayed_row(self, row: dict | None) -> None:
        self._displayed_row = row
        if self._param_form is not None:
            self._param_form.show_item(merge_denormalized(row) if row is not None else {},
                                       (row or {}).get("thumbnail_path"))

    def _seed_uses(self, key: str) -> list[SeedUse]:
        return seed_history(self._db.seed_history_rows(), key, self._db.list_seed_uses(),
                            makes=self._makes())

    def _looping_preview(self, item: str) -> str | None:
        row = self._db.get_generation(item)
        return self._animated_preview(row) if row else None

    def _zone_items(self) -> ZoneItems:
        return ZoneItems(
            self._db, self._names, self._library,
            ZoneFolders(places=OUTPUT_PLACES, input_dir=COMFYUI_INPUT_DIR, thumb_dir=THUMB_DIR),
            moving_preview=self._animated_preview, parent=self.window)

    def _record_drawn_seed(self, key: str, seed: int) -> None:
        width, height = self._param_form.output_size() or (None, None)
        self._db.record_seed_use(NewSeedUse(kind=SeedUseKind.DRAWN, seed_key=key, seed=seed,
                                 media_type=self._makes(), width=width, height=height))

    def _makes(self) -> MediaType | None:
        return workflow_output_type(self._workflow_dropdown.currentData())

    def _image_rows(self):
        return self._library.now().image_rows

    def workflow_and_signature(self, image_index: dict | None = None,
                               ) -> tuple[str, str] | None:
        key = self._workflow_dropdown.currentData()
        wf = workflow_named(key)
        if wf is None or self._param_form is None:
            return None
        params_json = json.dumps(self._param_form.get_values())
        if image_index is None:
            image_index = self._library.now().image_config_index
        shown = self._shown_run_the_form_still_holds(params_json, image_index) or {}
        return key, settings_signature(key, params_json, image_index,
                                       workflow_version=shown.get("workflow_version"))

    def _shown_run_the_form_still_holds(self, params_json: str | None = None,
                                       image_index: dict | None = None) -> dict | None:
        row = self._displayed_row
        workflow_name = self._workflow_dropdown.currentData()
        if row is None or self._param_form is None or not workflow_name:
            return None
        if (row.get("workflow_name") or "") != workflow_name:
            return None
        if params_json is None:
            params_json = json.dumps(self._param_form.get_values())
        if image_index is None:
            image_index = self._library.now().image_config_index
        holds_it = (settings_signature(workflow_name, params_json, image_index)
                    == settings_signature(workflow_name, row.get("params_json"), image_index))
        return row if holds_it else None

    def settings_folder_key(self) -> str | None:
        key = self.workflow_and_signature()
        if key is None or self._recent_matching_row() is None:
            return None
        return config_folder_key(*key)

    def refresh_media_layout(self) -> None:
        self._reflow_for_the_media()

    def become_hosted(self, session) -> None:
        self._fun_time = session
        self._reflow_for_the_media()

    def become_standalone(self) -> None:
        self._fun_time = None
        self._stand_the_media(beside=False)

    def _reflow_for_the_media(self) -> None:
        if self._fun_time is None:
            return
        self._stand_the_media(beside=self._media_is_portrait())

    def _stand_the_media(self, *, beside: bool) -> None:
        if beside == self._media_side_by_side:
            return
        self._media_side_by_side = beside
        sizes = self._media_split.sizes()
        if beside:
            self._media_split.setOrientation(Qt.Orientation.Horizontal)
            self._media_split.insertWidget(0, self._settings_pane)
        else:
            self._media_split.setOrientation(Qt.Orientation.Vertical)
            self._media_split.insertWidget(0, self._viewport_pane)
        self._media_split.setStretchFactor(0, 3 if beside else 0)
        self._media_split.setStretchFactor(1, 4 if beside else 0)
        if sum(sizes) > 0:
            self._media_split.setSizes(sorted(sizes, reverse=True))

    def _media_is_portrait(self) -> bool:
        size = self._viewport.media_size()
        return bool(size) and geometry_of_size(*size) == PORTRAIT

    def show_recent_preview(self):
        if self._autoshow_held or self._being_made is not None:
            return
        if self._started_from is not None and self._started_from.shown is not None:
            self.show_combination(self._started_from.shown)
            return
        row = self._recent_matching_row()
        if row is not None and resolve_preview(row, OUTPUT_PLACES) is not None:
            self._display_result(row, self._image_rows())
            return
        self._show_no_item()

    def _show_no_item(self) -> None:
        self._forget_watch()
        self._show_the_start_image()
        self._set_displayed_row(None)
        self._hide_footer()
        self._arm_preview_actions()
        self._note_displayed_config()
        self._emit_title()

    def _follow_the_start_image(self) -> None:
        showing_an_item = self._displayed_row is not None or self._being_made is not None
        if (showing_an_item or self._autoshow_held
                or self._picked_start_image() == self._start_image_shown):
            return
        self._show_the_start_image()

    def _show_the_start_image(self) -> None:
        self._start_image_shown = self._picked_start_image()
        start_image = input_image_file(self._start_image_shown)
        if start_image is None:
            self._viewport.clear()
        else:
            self._viewport.show_image(start_image)

    def _picked_start_image(self) -> str | None:
        return self._param_form.get_values().get("input_image") if self._param_form is not None else None

    def _recent_matching_row(self) -> dict | None:
        library = self._library.now()
        matching = library.in_settings(self.workflow_and_signature(library.image_config_index))
        return matching[0] if matching else None

    def current_config(self) -> ConfigSnapshot:
        if self._param_form is None:
            return ConfigSnapshot(self._workflow_dropdown.currentData(), {}, False)
        return ConfigSnapshot(
            self._workflow_dropdown.currentData(),
            self._param_form.get_values(),
            self._param_form.seed_is_random(),
        )

    def is_blank(self) -> bool:
        return self._workflow_dropdown.currentData() is None and self._displayed_row is None

    def title(self) -> str:
        if self._modify_batch is not None:
            return self._modify_batch.title()
        return self.name() or "New generation"

    def name(self) -> str:
        if self._modify_batch is not None:
            return self._modify_batch.label
        name = self._item_name()
        if not name:
            key = self.workflow_and_signature()
            if key is not None:
                name = config_folder_name(*key, self._db.folder_meta_map())
        return name

    def _item_name(self) -> str:
        return self._names.of(self.shown_item())

    def _shown_row(self) -> dict | None:
        if self._being_made is not None:
            return self._being_made.row
        return self._displayed_row

    def reread_name(self) -> None:
        if self._displayed_row is not None:
            self._metadata_section.show_name(self._item_name())
            self._reflect_metadata()
        for zone in self.reaches():
            zone.reread_name()

    def reaches(self) -> tuple[DropZone, ...]:
        return () if self._param_form is None else self._param_form.drop_zones()

    def catches(self) -> tuple[DropZone, ...]:
        return () if self._param_form is None else self._param_form.drop_zones_for_the_whole_tab()

    def tab_mark_source(self) -> tuple[str | None, ItemType | None]:
        row = self._shown_row()
        workflow = workflow_named(self._workflow_dropdown.currentData())
        made = item_type_of(row) if row is not None else workflow and workflow.item_type
        return (row or {}).get("thumbnail_path"), made

    def prefill(self, workflow_name: str, params: dict):
        with self._loading():
            self._fresh_form = False
            self._end_modify_batch()
            self._forget_watch()
            self._started_from = None
            workflow = workflow_named(workflow_name)
            if workflow is not None:
                self._offer_workflows(makes=workflow.output_type, holding=workflow_name)
                self._workflow_dropdown.setCurrentIndex(self._workflow_dropdown.findData(workflow_name))
            if self._param_form:
                self._param_form.clear_prompt_rewrites()
                self._param_form.replace_values(params)
            self.show_recent_preview()

    def _offer_workflows(self, *, makes: MediaType | None, holding: str | None) -> None:
        dropdown = self._workflow_dropdown
        current = dropdown.currentData()
        offered = [workflow for workflow in offered_workflows(makes=makes)
                   if self._started_from is None or self._started_from.made is workflow.item_type]
        if holding is not None and holding not in {workflow.name for workflow in offered}:
            offered.append(workflow_named(holding))
        headings = item_type_labels()
        rows = [row for item_type, group in grouped_by_item_type(offered)
                for row in [(headings[item_type], None),
                            *((workflow.display_name, workflow.name) for workflow in group)]]
        if rows == [(dropdown.itemText(index), dropdown.itemData(index))
                    for index in range(dropdown.count())]:
            return
        blocked = dropdown.blockSignals(True)
        try:
            dropdown.clear()
            for text, name in rows:
                if name is None:
                    dropdown.add_heading(text)
                else:
                    dropdown.addItem(text, name)
            dropdown.setCurrentIndex(dropdown.findData(current) if current is not None else -1)
        finally:
            dropdown.blockSignals(blocked)

    def restoring(self, saved: SavedTab) -> Iterator[None]:
        yield from self._forms_ahead.building(saved.config.workflow_name)
        yield
        with self._not_showing_the_folders_newest():
            self.restore_config(saved.config)
        yield
        self.show_recent_preview()
        yield
        self.restore_layout(saved.layout)
        for origin in saved.launched_runs:
            self.note_launched(origin)

    def restore_config(self, snapshot: ConfigSnapshot):
        with self._loading():
            self.prefill(snapshot.workflow_name, snapshot.params)
            if self._param_form:
                self._param_form.set_seed_random(snapshot.seed_is_random)
                self._param_form.put_seeds(snapshot.params, is_random=snapshot.seed_is_random)

    def saved_layout(self) -> dict:
        if self._fun_time is None:
            self._media_border = self._media_split.dragged_sizes() or self._media_border
            self._settings_border_sizes = (self._settings_split.dragged_sizes()
                                           or self._settings_border_sizes)
        return {"folds": self._param_form.folds() if self._param_form else {},
                "enhancement_levels_folded": self._enhancements.is_collapsed(),
                "details_folded": self._metadata_section.is_folded(),
                "related_folds": self._related.folds(),
                "media_border": self._media_border,
                "settings_border": self._settings_border_sizes}

    def restore_layout(self, saved) -> None:
        if not isinstance(saved, dict):
            return
        folds = saved.get("folds")
        if self._param_form and isinstance(folds, dict):
            self._param_form.set_folds(folds)
        if isinstance(saved.get("enhancement_levels_folded"), bool):
            self._enhancements.set_collapsed(saved["enhancement_levels_folded"])
        if isinstance(saved.get("details_folded"), bool):
            self._metadata_section.set_folded(saved["details_folded"])
        if isinstance(saved.get("related_folds"), dict):
            self._related.set_folds(saved["related_folds"])
        self._media_border = saved.get("media_border")
        self._settings_border_sizes = saved.get("settings_border")
        if self._fun_time is None:
            self._media_split.take_dragged_sizes(self._media_border)
            self._settings_split.take_dragged_sizes(self._settings_border_sizes)

    def open_modify_batch(self, folder_key: str, label: str, workflow_name: str,
                          params: dict, thumbnails: list) -> None:
        with self._not_showing_the_folders_newest():
            self.prefill(workflow_name, params)
        self._modify_batch = ModifyBatch(
            folder_key=folder_key, label=label, count=len(thumbnails),
            opened_on=self.current_config(),
        )
        self._hide_footer()
        self._set_displayed_row(None)
        self._note_displayed_config()
        self._viewport.show_folder([ShownFile(path, MediaType.IMAGE) for path in thumbnails])
        self._reflow_for_the_media()
        self._mark_prompts()
        self._apply_generate_caption()
        self._emit_title()

    def modify_batch_folder(self) -> str | None:
        return None if self._modify_batch is None else self._modify_batch.folder_key

    def _end_modify_batch(self) -> None:
        if self._modify_batch is None:
            return
        self._modify_batch = None
        self._mark_prompts()
        self._apply_generate_caption()

    @looking_once
    def show_saved_generation(self, row: dict, image_rows: list[dict]):
        with self._labels.filling(), self._advice.filling():
            self._point_elsewhere(row)
            self._display_result(row, image_rows)

    def show_running_generation(self, row: dict):
        self._point_elsewhere(row)
        self._become_the_item_being_made(None, row)
        self._viewport.clear()

    def _point_elsewhere(self, row: dict):
        self.forget_launched()
        self._forget_watch()
        self._forget_settings_source()
        self._set_displayed_row(None)
        self._end_modify_batch()
        workflow_name = row.get("workflow_name", "")
        with self._not_showing_the_folders_newest():
            workflow = workflow_named(workflow_name)
            if workflow is not None:
                self.prefill(workflow_name, {**merge_denormalized(row),
                                             **workflow.what_only_its_file_says(row)})
            else:
                with self._loading():
                    self._workflow_dropdown.setCurrentIndex(-1)
                    self._offer_workflows(makes=media_type_of_row(row), holding=None)

    def show_completed_result(self, row: dict, image_rows: list[dict]):
        if self._modify_batch is not None:
            return
        with self._labels.filling():
            self._display_result(row, image_rows, made_with=merge_denormalized(row))

    def refresh_displayed(self, row: dict, image_rows: list[dict]):
        shown = self._displayed_row
        if shown is None or shown.get("prompt_id") != row.get("prompt_id"):
            return
        self._display_result(row, image_rows)

    def show_fixes_changed(self, prompt_id: str, filename: str, shown) -> None:
        position = self._position_listed(prompt_id, filename)
        if position is None:
            return
        if shown is not None:
            self._fixes_not_yet_recorded[(prompt_id, filename)] = shown.file
            self._listed_versions[position] = dataclasses.replace(
                self._listed_versions[position], file=shown.file)
        self._enhancements.show_fixes(position, self._listed_versions[position])
        if shown is None:
            return
        if shown.image is not None:
            redrawn = as_qimage(shown.image)
            self._enhancements.pick(position)
            self._enhancements.show_redrawn(position, redrawn)
            self._viewport.show_redrawn(shown.path, redrawn, prompt_id)
            self._arm_preview_actions()
        elif not self._viewport.is_showing_any([shown.path]):
            self._enhancements.pick_and_show(position)

    def pointer_is_on_the_fixes(self) -> bool:
        return self._enhancements.pointer_is_on_the_fixes()

    def _with_the_fixes_not_yet_recorded(self, row: dict, versions: list) -> list:
        chosen = self._fixes_not_yet_recorded
        return [dataclasses.replace(version, file=chosen[key]) if key in chosen else version
                for version in versions
                for key in [(row.get("prompt_id"), version.file.get("filename"))]]

    def take_fixes_recorded(self, row: dict) -> None:
        self._fixes_not_yet_recorded = {
            key: file for key, file in self._fixes_not_yet_recorded.items()
            if key[0] != row.get("prompt_id")}
        shown = self._displayed_row
        if shown is None or shown.get("prompt_id") != row.get("prompt_id"):
            return
        self._displayed_row = row
        recorded = {version.file.get("filename"): version for version in displayed_versions(row)}
        for position, listed in enumerate(self._listed_versions):
            version = recorded.get(listed.file.get("filename"))
            if version is not None:
                self._listed_versions[position] = version
                self._enhancements.show_fixes(position, version)

    def _position_listed(self, prompt_id: str, filename: str) -> int | None:
        shown = self._displayed_row
        if shown is None or shown.get("prompt_id") != prompt_id:
            return None
        return next((position for position, version in enumerate(self._listed_versions)
                     if version.file.get("filename") == filename), None)

    def show_finished_media(self, row: dict):
        if resolve_preview(row, OUTPUT_PLACES) is not None:
            self._display_result(row, self._image_rows())

    def watched_key(self) -> str | None:
        return self._being_made.key if self._being_made is not None else None

    def watch_folder(self, key: str, being_made: dict | None, frame: bytes | None = None,
                     note: WaitNote | None = None, made_from: Combination | None = None):
        self._become_the_item_being_made(key, being_made)
        if frame:
            self.show_live_frame(frame)
        elif made_from is not None and (made_from.image or made_from.source_video):
            self.show_live_source(made_from)
        else:
            self.show_live_wait(note)

    def _become_the_item_being_made(self, key: str | None, row: dict | None) -> None:
        made = self._being_made
        if made is not None and _same_item(made.row, row):
            self._being_made = made._replace(key=key)
            return
        before = made.shown_before if made is not None else self._displayed_row
        self._being_made = _BeingMade(key, row, before)
        if self._started_from is not None:
            self._started_from.shown = None
        self._set_displayed_row(None)
        self._hide_footer()
        if row is not None:
            self._show_what_is_known_of(row, self._image_rows())
        self._arm_preview_actions()
        self._note_displayed_config(being_made=row)
        self._emit_title()

    def show_live_source(self, made_from: Combination):
        made = self._being_made
        if made is None or made_from == made.source:
            return
        self._being_made = made._replace(note=None, source=made_from)
        lone_image = None if made_from.source_video else Path(made_from.image or "")
        if lone_image is not None and lone_image.is_file():
            self._viewport.show_frame(lone_image.read_bytes(), generation=_prompt_id_of(made))
        else:
            self.show_combination(made_from)

    def show_live_frame(self, frame: bytes, prompt_id: str | None = None):
        made = self._being_made
        if made is None:
            return
        self._being_made = made._replace(note=None, source=None)
        self._viewport.show_frame(frame, generation=prompt_id or _prompt_id_of(made))

    def show_live_wait(self, note: WaitNote | None):
        made, note = self._being_made, note or _WAITING_NOTE
        if made is None or note == made.note:
            return
        self._being_made = made._replace(note=note, source=None)
        self._viewport.show_message(
            lit_foreign_jobs(note.text, note.foreign, icon=self._viewport.fontMetrics().height()),
            live=True, tooltip=foreign_jobs_tooltip(note.foreign))

    def is_awaiting_frame(self) -> bool:
        return self._being_made is not None and self._being_made.note is not None

    def stop_watching(self):
        if self._being_made is None:
            return
        before = self._being_made.shown_before
        self._forget_watch()
        still_there = self._db.get_generation(before["prompt_id"]) if before else None
        if still_there is not None:
            self._display_result(still_there, self._image_rows(),
                                 made_with=merge_denormalized(still_there))
        else:
            self.show_recent_preview()

    def _forget_watch(self):
        self._being_made = None

    def _display_result(self, row: dict, image_rows: list[dict],
                        made_with: dict | None = None):
        arriving = (self._displayed_row is None
                    or self._displayed_row.get("prompt_id") != row.get("prompt_id"))
        self._forget_watch()
        self._set_displayed_row(row)
        preview = resolve_preview(row, OUTPUT_PLACES)
        if preview is not None:
            self._show_on_the_viewport(*preview, row)
        else:
            self._viewport.clear()
        self._show_footer(row, image_rows, preview)
        self._arm_preview_actions()
        if arriving:
            self._note_displayed_config(made_with)
        else:
            self.refresh_modified_message()
        self._sync_generate()
        self._emit_title()
        self.displayed_changed.emit()

    def _arm_preview_actions(self, prompt_id: str | None = None):
        if prompt_id is None and self._displayed_row is not None:
            prompt_id = self._displayed_row["prompt_id"]
        row = self._db.get_generation(prompt_id) if prompt_id is not None else None
        if row is None:
            self._viewport.set_actions(None)
            return
        self._viewport.set_actions(
            row["prompt_id"], favorite=bool(row.get("favorite")),
            enhance=enhance_state(row, self._enhance_settings),
            kind=gallery.item_type_of(row),
        )

    def reconcile_preview(self, live_ids):
        shown = self._displayed_row
        if shown is not None and shown.get("prompt_id") not in live_ids:
            self._show_no_item()
        self._reread_corners()

    def _reread_corners(self):
        armed = self._viewport.actions_id()
        if armed is not None:
            self._arm_preview_actions(armed)

    def _note_displayed_config(self, made_with: dict | None = None, *,
                               being_made: dict | None = None):
        self._displayed_config = (
            self._item_config(made_with) if self._displayed_row is not None else None
        )
        if self._param_form is not None:
            self._aim_the_request(self._displayed_row, being_made=being_made)
            self._mark_prompts()
        self.refresh_modified_message()

    def _mark_prompts(self) -> None:
        if self._param_form is None:
            return
        marked_against = self._marked_against()
        with self._loading():
            if marked_against is None:
                self._param_form.clear_prompt_rewrites()
            else:
                self._param_form.track_prompt_rewrites(marked_against)

    def _marked_against(self) -> dict | None:
        if pressed := [made_of for made_of in self._launched_runs.values() if made_of is not None]:
            return pressed[-1]
        if self._modify_batch is not None:
            return self._modify_batch.opened_on.params
        return None if self._displayed_config is None else self._settings_shown().params

    def _settings_shown(self) -> ConfigSnapshot:
        return self._displayed_config or self._item_config()

    def _aim_the_request(self, row: dict | None, *, being_made: dict | None = None) -> None:
        exchange = self._param_form.request_exchange()
        if exchange is None:
            self._request_aim = None
            return
        making_what_it_launched = row is None and being_made is not None and bool(
            self._launched_runs)
        self._param_form.request_section().setVisible(
            self._request_aim is not None if making_what_it_launched
            else row is not None and self._displayed_config is not None)
        if making_what_it_launched:
            return
        row = row or being_made
        if row is None:
            self._request_aim = None
            return
        prompt_id = row["prompt_id"]
        params = self._settings_shown().params
        shown = (params.get("positive_prompt") or "", params.get("negative_prompt") or "")
        aim = (self._request_aims.of(prompt_id) or self._aim_carried_onto(prompt_id, shown)
               or RequestAim(prompt_id, shown))
        aim.earlier = list(self._db.requests.exchange_of(prompt_id))
        aim.asked_into = self._db.requests.items_asked_into(prompt_id)
        aim.started_on = self._db.requests.started_on(prompt_id) if aim.earlier else prompt_id
        aim.forget_what_never_came(self._still_there)
        self._request_aims.keep(aim)
        self._request_aim = aim
        self._turn_being_made = None
        exchange.set_thumbnail_of(self._thumbnail_of)
        exchange.set_generate_offered(self._turn_makes_a_new_image)
        exchange.set_remade_by(self._item_a_turn_remakes)
        exchange.show_exchange(aim.every_turn(), started_on=aim.started_on, asking=aim.asking,
                               showing=prompt_id, loading=aim.loading)
        if aim.turns:
            self._param_form.set_prompts(aim.turns[-1].new_positive, aim.turns[-1].new_negative,
                                         typed=True)

    def _aim_carried_onto(self, prompt_id: str, shown: tuple[str, str]) -> RequestAim | None:
        was = self._request_aim
        if was is None or not (was.turns or was.asking):
            return None
        made_by_a_turn = was.turns_up_to(prompt_id)
        if made_by_a_turn is None and prompt_id not in self._launched_runs:
            return None
        self._request_aims.forget(was.prompt_id)
        was.carried_onto(prompt_id, shown, len(self._db.requests.turns_of(prompt_id))
                         if made_by_a_turn is None else made_by_a_turn)
        return was

    def _thumbnail_of(self, prompt_id: str) -> str | None:
        return (self._db.get_generation(prompt_id) or {}).get("thumbnail_path")

    def asked(self) -> dict | None:
        aim = self._request_aim
        if aim is None or not aim.turns:
            return None
        return self._asked_up_to(len(aim.every_turn()) - 1)

    def _asked_up_to(self, index: int) -> dict | None:
        aim = self._request_aim
        turns = aim.every_turn()[aim.last_made(index) + 1:index + 1]
        if not turns:
            return None
        source = aim.made_before(index)
        old = (aim.shown if source == aim.prompt_id
               else (turns[0].old_positive, turns[0].old_negative))
        return {"asked": turns[-1].said, "source_prompt_id": source,
                "old_positive": old[0], "old_negative": old[1], "turns": list(turns)}

    def _turn_launch(self, index: int) -> tuple[str, dict, dict] | None:
        aim = self._request_aim
        if aim is None or index >= len(aim.every_turn()):
            return None
        turn = aim.every_turn()[index]
        if index < len(aim.earlier):
            item = self._db.get_generation(aim.asked_into[index]) or {}
            workflow, params = item.get("workflow_name") or "", gallery.parse_params(
                item.get("params_json"))
        else:
            workflow = self._workflow_dropdown.currentData()
            params = aim.values[index - len(aim.earlier)]
        asked = self._asked_up_to(index)
        if not workflow or asked is None:
            return None
        return workflow, {**params, "positive_prompt": turn.new_positive,
                          "negative_prompt": turn.new_negative}, asked

    def _turn_request(self, index: int) -> tuple | None:
        launch = self._turn_launch(index)
        workflow = workflow_named(launch[0]) if launch is not None else None
        if workflow is None:
            return None
        return (self._library_as_it_stands.now().rows, workflow, launch[1],
                self._db.get_generation(launch[2]["source_prompt_id"]))

    def _turn_makes_a_new_image(self, index: int) -> bool:
        request = self._turn_request(index)
        return request is not None and what_a_request_makes(*request) is not None

    def _item_a_turn_remakes(self, index: int) -> str | None:
        request = self._turn_request(index)
        remade = item_a_request_remakes(*request) if request is not None else None
        return remade["prompt_id"] if remade is not None else None

    def _generate_from_turn(self, index: int) -> None:
        launch = self._turn_launch(index)
        if launch is None or self._refused_over_duplicates(index, launch[1]):
            return
        self._turn_being_made = index
        self.turn_generate_requested.emit(
            *launch, self._request_aim.is_nearest_the_end_of_the_made(index))

    def _refused_over_duplicates(self, index: int, params: dict) -> bool:
        refused = any(duplicate_things(unboxed(params.get(key) or ""))
                      for key in ("positive_prompt", "negative_prompt")
                      if self._param_form.reads(key))
        if refused:
            self._param_form.request_exchange().refuse_generate(index, RESOLVE_DUPLICATES)
        return refused

    def _still_there(self, prompt_id: str) -> bool:
        row = self._db.get_generation(prompt_id)
        return row is not None and row.get("status") != GenerationStatus.ERROR

    def note_in_flight(self, readings: dict) -> None:
        exchange = self._param_form.request_exchange() if self._param_form else None
        if exchange is None:
            return
        if self._request_aim is not None:
            for index in self._request_aim.forget_what_never_came(self._still_there):
                exchange.mark_made(index, "")
        exchange.note_in_flight(readings)

    def note_turn_made(self, prompt_id: str) -> None:
        aim, index = self._request_aim, self._turn_being_made
        self._turn_being_made = None
        if aim is None or index is None:
            return
        if index < len(aim.earlier):
            group = aim.asked_into[index]
            self._db.requests.mark_made(group, aim.asked_into[:index].count(group), prompt_id)
        aim.note_made(index, prompt_id)
        self._param_form.request_exchange().mark_made(index, prompt_id)

    def _on_request_asked(self, words: str) -> None:
        aim = self._request_aim
        if aim is None or not words:
            return
        then = self._request_aims.awaiting(aim, words, self._param_form.get_values())
        self._param_form.request_exchange().add_turn(words)
        params = self.current_config().params
        self._requests.ask(
            aim.prompt_id, (params.get("positive_prompt") or "", params.get("negative_prompt") or ""),
            words, settings=request_settings.settings_to_tell(self._param_form.definitions(), params),
            in_scenes=self._param_form.tells_a_story(), since=tuple(aim.turns),
            weights=workflow_named(self._form_workflow_key).prompts_take_weights,
            owner=self._request_aims, then=then, loading=self._request_aims.loading_of(aim))

    def _on_request_canceled(self) -> None:
        aim = self._request_aim
        if aim is not None and aim.asking is not None:
            self._request_aims.cancel(aim)
            self._param_form.request_exchange().canceled()

    def _on_request_loading(self, aim: RequestAim) -> None:
        if aim is self._request_aim:
            self._param_form.request_exchange().loading_the_model()

    def _on_request_answered(self, aim: RequestAim, revision) -> None:
        if aim is not self._request_aim:
            return
        exchange = self._param_form.request_exchange()
        if revision is None:
            exchange.failed()
            return
        if revision.settings:
            self._param_form.set_values({**self._param_form.get_values(), **dict(revision.settings)})
        if revision.changed:
            self._param_form.set_prompts(revision.positive, revision.negative, typed=True)
        exchange.answered(aim.turns[-1])

    def _item_config(self, made_with: dict | None = None) -> ConfigSnapshot:
        current = self.current_config()
        if self._param_form is None:
            return current
        params = {key: (made_with or {}).get(key, value)
                  for key, value in current.params.items()}
        return ConfigSnapshot(current.workflow_name,
                              {**params, **self._param_form.item_seeds()},
                              seed_is_random=False)

    def refresh_modified_message(self):
        modified = (self._displayed_config is not None
                    and not self._would_remake_what_it_shows())
        self._viewport.set_message(_MODIFIED_MESSAGE if modified else None)

    def _would_remake_what_it_shows(self) -> bool:
        return (self._displayed_config is not None
                and configs_match(self._displayed_config, self.current_config()))

    def _hide_footer(self):
        self._metadata_section.clear_facts()
        self._action.clear()
        self._reflect_metadata()
        self._related.clear()
        self._enhancements.hide()
        self._pending_enhancement = None
        self._update_lane_button(None)

    def _show_footer(self, row: dict, image_rows: list[dict], preview):
        self.reread_folder_buttons()
        self._show_what_is_known_of(row, image_rows)
        self._refresh_versions()
        self._update_lane_button(preview)

    def _show_what_is_known_of(self, row: dict, image_rows: list[dict]) -> None:
        self._metadata_section.show_row(row, self._upscale_of(row),
                                        self._names.of(row.get("prompt_id")))
        start = start_images_among(image_rows)(row)
        self._action.show_row(row, self._db.get_generation(start["prompt_id"]) if start else None)
        self._reflect_metadata()
        self._related.show_row(row, image_rows)

    def displayed_row(self) -> dict | None:
        return self._displayed_row

    def shown_item(self) -> str | None:
        return (self._shown_row() or {}).get("prompt_id")

    def set_pending_enhancement(self, pending: RunningEnhancement | None):
        if pending == self._pending_enhancement:
            return
        was_running = self._pending_enhancement is not None
        self._pending_enhancement = pending
        if pending is not None:
            frame = pending.frame
            if frame:
                self._viewport.show_frame(frame, enhancing=True)
        elif was_running:
            self._restore_preview()
        if self._enhancements.update_pending(pending):
            return
        self._refresh_versions()

    def _restore_preview(self):
        row = self._displayed_row
        preview = resolve_preview(row, OUTPUT_PLACES) if row else None
        if preview is None:
            self._viewport.clear()
            return
        self._show_on_the_viewport(*preview, row)
        self._arm_preview_actions()
        self.refresh_modified_message()

    def _show_on_the_viewport(self, path, media_type: str, row: dict) -> None:
        self._viewport.show_media(path, media_type, row["prompt_id"], past_black_margins=made_by_no_model(row))

    def set_fullscreen_factory(self, make):
        self._viewport.set_fullscreen_factory(make)

    def set_pause_or_play(self, pause_or_play) -> None:
        self._viewport.set_pause_or_play(pause_or_play)

    def set_setter_host(self, host) -> None:
        self._action.set_setter_host(host)

    def set_enhance_settings(self, settings: EnhanceSettings):
        if settings == self._enhance_settings:
            return
        self._enhance_settings = settings
        self._refresh_versions()
        self._reread_corners()

    def _on_enhance_requested(self):
        if self._displayed_row is not None:
            self.enhance_requested.emit(self._displayed_row["prompt_id"])

    def _on_go_to_folder(self):
        if self._displayed_row is not None:
            self.go_to_folder_requested.emit(self._displayed_row["prompt_id"])

    def set_folder_check(self, can_go) -> None:
        self._can_go_to_folder = can_go

    def reread_folder_buttons(self) -> None:
        row, can_go = self._displayed_row, self._can_go_to_folder
        self._go_to_folder.setVisible(
            row is not None and can_go is not None and can_go(row))

    def _on_versions_delete_requested(self, positions: list):
        row = self._displayed_row
        if row is None:
            return
        versions = self._listed_versions
        names = [versions[p].file.get("filename") for p in positions
                 if 0 <= p < len(versions)]
        if names:
            self.versions_delete_requested.emit(row["prompt_id"], names)

    def _ask_of_the_version(self, position: int, asked, *what):
        row = self._displayed_row
        if row is not None and 0 <= position < len(self._listed_versions):
            asked.emit(row["prompt_id"], self._listed_versions[position].file.get("filename"), *what)

    def _refresh_versions(self):
        row = self._displayed_row
        if row is None:
            self._listed_versions = []
            self._enhancements.show_versions([])
            return
        if media_type_of_row(row) != MediaType.IMAGE:
            self._listed_versions = displayed_versions(row, self._upscale_of(row))
            self._enhancements.show_versions(
                [(version, row.get("thumbnail_path")) for version in self._listed_versions],
                dating=Dating.of(row),
                deletable=False,
            )
            return
        self._listed_versions = self._with_the_fixes_not_yet_recorded(
            row, displayed_versions(row))
        self._enhancements.show_versions(
            [(version, self._version_path(version)) for version in self._listed_versions],
            self._pending_enhancement, self._add_row_for(row),
            Dating.of(row),
        )

    def _upscale_of(self, row: dict) -> Path | None:
        if media_type_of_row(row) != MediaType.VIDEO:
            return None
        preview = resolve_preview(row, OUTPUT_PLACES)
        if preview is None:
            return None
        return self._library.now().upscales.upscale_of(preview[0])

    def _add_row_for(self, row: dict) -> EnhanceOffer:
        params = enhance_params_for(row, self._enhance_settings)
        return EnhanceOffer(params or {},
                            version_matching_settings(row, self._enhance_settings))

    @staticmethod
    def _version_path(version) -> Path:
        return output_file_path(version.file, OUTPUT_PLACES)

    def _show_version(self, position: int):
        if self._displayed_row is None or not 0 <= position < len(self._listed_versions):
            return
        path = self._version_path(self._listed_versions[position])
        if path.exists():
            self._show_on_the_viewport(path, media_type_of_row(self._displayed_row), self._displayed_row)
            self._arm_preview_actions()
            self.refresh_modified_message()

    def _video_rows(self) -> list[dict]:
        return self._library.now().video_rows

    def _update_lane_button(self, preview):
        row = self._displayed_row or {}
        is_video = preview is not None and preview[1] == MediaType.VIDEO and made_here(row)
        lane = self._offered_lane = lane_for(row) if is_video else None
        sent = is_video and bool(row.get(lane.flag))
        self._lane_button.setVisible(is_video and not sent)
        self._sent_row.setVisible(sent)
        if not is_video:
            return
        self._lane_button.setText(lane.send_caption)
        self._lane_button.setToolTip(
            lane.withdrawn_tooltip if row.get(lane.unsent_flag) else lane.tooltip)
        self._sent_note.setText(icon_then_text("check", lane.sent_caption, color=TEXT_PRIMARY,
                                               size=self._sent_note.fontMetrics().height()))
        self._unsend_button.setToolTip(lane.unsend_tooltip)

    def _on_send(self, lane):
        if not self._displayed_row or self._displayed_row.get(lane.flag):
            return
        path = self._displayed_video_path()
        if path is None:
            return
        try:
            lane.send(path, self._displayed_row["prompt_id"], db=self._db,
                      inbox=self._inbox)
        except Exception as e:
            logger.exception("Failed to send %s to %s", path, lane.name)
            alert.error(lane.failure_title, lane.failure_body(e), a_session_can_work_on=True)
            return
        self._redraw_lane_button()

    def _on_unsend(self, lane):
        if not self._displayed_row or not self._displayed_row.get(lane.flag):
            return
        lane.unmark(self._db, self._displayed_row["prompt_id"])
        self._redraw_lane_button()

    def _redraw_lane_button(self):
        prompt_id = self._displayed_row["prompt_id"]
        self._set_displayed_row(self._db.get_generation(prompt_id) or self._displayed_row)
        path = self._displayed_video_path()
        self._update_lane_button(None if path is None else (path, MediaType.VIDEO))

    def _displayed_video_path(self) -> Path | None:
        if not self._displayed_row:
            return None
        preview = resolve_preview(self._displayed_row, OUTPUT_PLACES)
        if preview is None or preview[1] != MediaType.VIDEO:
            return None
        return preview[0]

    def release_media(self, paths) -> None:
        self._viewport.release_media(paths)

    def set_in_front(self, in_front: bool) -> None:
        self._viewport.set_behind(not in_front)

    def follow_slideshows(self, slideshow_playing) -> None:
        self._viewport.follow(slideshow_playing)

    def video_on_screen(self) -> str | None:
        return self._viewport.video_on_screen()



def _parts_that_go_with_the_tab(tab: QWidget) -> QWidget:
    holder = QWidget(tab)
    holder.hide()
    return holder


def _scrolling_column() -> tuple[QScrollArea, QVBoxLayout]:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    host = QWidget()
    column = QVBoxLayout(host)
    column.setContentsMargins(MARGIN_STANDARD, MARGIN_STANDARD, MARGIN_STANDARD, 0)
    column.setSpacing(GAP_MEDIUM)
    scroll.setWidget(host)
    return scroll, column

