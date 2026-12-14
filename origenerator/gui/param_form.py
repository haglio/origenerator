from __future__ import annotations

import dataclasses
import random
from collections.abc import Callable, Iterator, Sequence

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from shared_ui.geometry import geometry_of_size
from shared_ui.icons import qt_icon
from shared_ui.spacing import BUTTON_ICON, GAP_MEDIUM, GAP_SMALL
from shared_ui.tick_control import TickControl
from shared_ui.tooltip_shape import shaped

from origenerator.base_models import loras_offered_beside
from origenerator.config import COMFYUI_INPUT_DIR, OUTPUT_PLACES
from origenerator.gallery.geometries import GEOMETRY_LABELS
from origenerator.gui import diff_text, folder_icons, icons, param_sections, tracked_prompt
from origenerator.gui.collapsible_section import CollapsibleSection
from origenerator.gui.copy_button import CopyButton, shown_while_hovered
from origenerator.gui.drop_zone import DropZone
from origenerator.gui.eliding import ElidingButton, ElidingLabel
from origenerator.gui.file_pick import pick_a_file, where_to_start
from origenerator.gui.label_cells import LabelCell, LabelColumn
from origenerator.gui.no_wheel import NoWheelSpinBox
from origenerator.gui.one_change_per_fill import OneChangePerFill
from origenerator.gui.param_fields import (
    NO_HELPERS,
    NO_TRAITS,
    NOT_KNOWN,
    FormHelpers,
    WorkflowTraits,
    field_kind,
    grey_out_of_reach,
    offer_only,
)
from origenerator.gui.param_help import (
    advice_help,
    definition_help,
    option_help,
    param_help,
    with_the_picked_lora,
)
from origenerator.gui.preset_dropdown import PresetDropdown
from origenerator.gui.prompt_boxes import PromptBoxes, mark_in_use, set_in_use
from origenerator.gui.request_exchange import RequestExchange
from origenerator.gui.scenes_editor import SPOKEN_OVER, ScenesEditor
from origenerator.gui.site_dropdowns import NO_PRICES, QUALITY, GeometryRadios, SiteDropdowns
from origenerator.gui.stylesheet import CHOSEN
from origenerator.gui.training_controls import TrainingRows
from origenerator.gui.warning_mark import WarningMark
from origenerator.gui.zone_items import FilesOnly
from origenerator.prompt_tokens import PromptReading
from origenerator.setting_advice import Advice, MissingTriggerWords
from origenerator.sites import NAMED_AS_TODAY
from origenerator.speech import CUSTOM_VOICE
from origenerator.workflows.base import ParamDef, ParamType
from origenerator.workflows.derived_size import override_size
from origenerator.workflows.lora_rows import lora_key_of, strength_without_its_lora
from origenerator.workflows.pose_transfer import POSE_TRANSFER, STRUCTURE_IMAGE, SWITCHED_ROWS

_SEED_MAX = (1 << 63) - 1
_OPPOSING_PROMPTS = (("positive_prompt", "negative_prompt"),
                     ("audio_prompt", "audio_negative_prompt"))
_SCENE_KEYS = ("positive_prompt", "negative_prompt", "scene_frames", "scene_lines",
               "frame_count")

def _speaks(values) -> bool:
    return any(str(line).strip() for line in values.get("scene_lines") or [])


def _all_speak(values) -> bool:
    lines = (values.get("scene_lines") or []) if _audio_on(values) else []
    return bool(lines) and all(str(line).strip() for line in lines)


def _pushes_the_prompt(values) -> bool:
    strengths = [values[key] for key in ("cfg", "cfg_high", "cfg_low") if key in values]
    return not strengths or any(float(strength) != 1.0 for strength in strengths)


STRENGTH_ONE_HELP = ("Prompt strength is 1, so the Negative prompt is not used. "
                     "Raise Prompt strength above 1 to use it.")
BOTH_STRENGTHS_ONE_HELP = ("Both Prompt strengths are 1, so the Negative prompt is not used. "
                           "Raise either one above 1 to use it.")
EVERY_SCENE_SPEAKS_HELP = ("Every scene has a line, so the audio is her speaking and this "
                           "prompt is not used. Clear Her lines on a scene to use it.")


AUDIO_OFF_HELP = "Enable audio is off, so this is not used. Turn on Enable audio to use it."
POSE_TRANSFER_OFF_HELP = ("Enable pose transfer is off, so this is not used. "
                          "Turn on Enable pose transfer to use it.")


def _audio_on(values) -> bool:
    return bool(values.get("enable_audio", True))


def _audio_prompt_help(values) -> str:
    return AUDIO_OFF_HELP if not _audio_on(values) else EVERY_SCENE_SPEAKS_HELP


def _strength_one_help(values) -> str:
    return STRENGTH_ONE_HELP if "cfg" in values else BOTH_STRENGTHS_ONE_HELP


_SHOWN_WHILE = {
    "voice": _speaks,
    "voice_sample": lambda values: _speaks(values) and values.get("voice") == CUSTOM_VOICE,
    "voice_sample_text": lambda values: _speaks(values) and values.get("voice") == CUSTOM_VOICE,
    "unet_s2v": _speaks,
}

_AUDIO_PROMPT_IN_USE = (lambda values: _audio_on(values) and not _all_speak(values), _audio_prompt_help)
_WITH_AUDIO_ON = (_audio_on, lambda values: AUDIO_OFF_HELP)
_IN_USE_WHILE = {
    "negative_prompt": (_pushes_the_prompt, _strength_one_help),
    "audio_prompt": _AUDIO_PROMPT_IN_USE,
    "audio_negative_prompt": _AUDIO_PROMPT_IN_USE,
    **dict.fromkeys(("scene_lines", "audio_seed", "voice", "voice_sample", "voice_sample_text"), _WITH_AUDIO_ON),
    **dict.fromkeys(SWITCHED_ROWS, (lambda values: bool(values.get(POSE_TRANSFER, True)),
                                    lambda values: POSE_TRANSFER_OFF_HELP)),
}

_DIMENSION_MAX = 8192
_DIMENSION_STEP = 16
_PADLOCK = {False: "lock", True: "unlock"}
_BUILT = object()


@dataclasses.dataclass
class _ShownSoFar:
    row_help: dict[str, tuple] = dataclasses.field(default_factory=dict)
    warned_at: dict[str, tuple[str, ...]] = dataclasses.field(default_factory=dict)
    options: dict[str, tuple] = dataclasses.field(default_factory=dict)
    recommended: tuple | None = None

_DIMENSION_KEYS = ("width", "height")


def _copy_room() -> QWidget:
    room = QWidget()
    room.setFixedSize(CopyButton("").minimumSize())
    return room


class ParamForm(QWidget):
    changed = Signal()
    text_fields_changed = Signal()
    seed_drawn = Signal(str, object)
    item_activated = Signal(str)
    _site: SiteDropdowns | None = None
    _geometry: GeometryRadios | None = None
    _tokens_left: QLabel | None = None

    def __init__(
        self,
        param_defs: list[ParamDef],
        traits: WorkflowTraits = NO_TRAITS,
        helpers: FormHelpers = NO_HELPERS,
        parent=None,
        *,
        in_steps: bool = False,
    ):
        super().__init__(parent)
        self._hosts_the_workflow_row = False
        self._lora_keys = tuple(traits.lora_keys)
        self.training = TrainingRows()
        self._heights = helpers.heights
        self._seed_history = helpers.seed_history
        self._made_with_the_structure_image = helpers.made_with_the_structure_image
        self._site_prices = helpers.site_prices or NO_PRICES
        self._items = helpers.items or FilesOnly(
            places=OUTPUT_PLACES, input_dir=COMFYUI_INPUT_DIR)
        self._item_seeds: dict[str, int] = {}
        self._item_thumbnail: str | None = None
        self._pins_reused_seed = traits.pins_reused_seed
        self._takes_requests = traits.generates_here
        self._hidden_keys = frozenset(traits.hidden_keys)
        self._hidden = {
            pd.key: pd.default for pd in param_defs if pd.key in self._hidden_keys
        }
        self._size_deriver, self._site_options = traits.size_deriver, traits.site_options
        self._size_source_key = traits.size_source
        self._unlock_btn: QToolButton | None = None
        self._dimensions_hint: QLabel | None = None
        self._dim_value_labels: dict[str, QLabel] = {}
        self._dim_stacks: dict[str, QStackedWidget] = {}
        self._widgets: dict[str, QWidget] = {}
        self._randomize_checks: dict[str, TickControl] = {}
        self._browse_buttons: dict[str, QPushButton] = {}
        self._copy_buttons: dict[str, CopyButton] = {}
        self._warning_marks: dict[str, WarningMark] = {}
        self._advice: dict[str, Advice | MissingTriggerWords] = {}
        self._labels: dict[str, ElidingLabel] = {}
        self._recommendations: dict[str, str] = {}
        self._swap_dimensions_btn: QPushButton | None = None
        self._passthrough: dict = {}
        self._sections: dict[str, CollapsibleSection] = {}
        self._request_exchange: RequestExchange | None = None
        self._request_section: CollapsibleSection | None = None
        self._present_keys: dict[str, list[str]] = {}
        self._shut_down: dict[str, str] = {}
        self._shown = _ShownSoFar()
        self._param_defs = [pd for pd in param_defs if pd.key not in self._hidden_keys]
        self._defs = {pd.key: pd for pd in self._param_defs}
        scenes_def = next((pd for pd in self._param_defs if pd.type == ParamType.SCENES), None)
        self._changes = OneChangePerFill(self.changed.emit)
        self._scenes: ScenesEditor | None = None
        self._scenes_row = scenes_def.key if scenes_def is not None else None
        if scenes_def is not None:
            self._scenes = ScenesEditor(
                scenes_def, lambda w, pd=scenes_def: grey_out_of_reach(pd, w), self._shut_down,
                lines=any(pd.key == "scene_lines" for pd in self._param_defs))
            self._scenes.changed.connect(self._changes.changed)
        self._steps = self._building()
        if not in_steps:
            self.finish_building()

    def build_a_step(self) -> bool:
        return next(self._steps, _BUILT) is not _BUILT

    def finish_building(self) -> None:
        for _step in self._steps:
            pass

    def _building(self) -> Iterator[None]:
        yield from self._build()
        self._wire_row_rules()
        for pd in self._seed_defs():
            self._draw(pd)
        for kept_up in (self._describe_seed_fields, self._explain_lora_picks, self._show_the_geometry):
            self.changed.connect(kept_up)
        self._describe_seed_fields()
        self._show_the_geometry()

    def _show_the_geometry(self) -> None:
        size = self.output_size()
        if size is None:
            self._sections["Size"].set_mark(None, "")
            return
        geometry = geometry_of_size(*size)
        tip = GEOMETRY_LABELS[geometry]
        if size[0] == size[1]:
            tip = f"Square, so it goes under {tip}"
        self._sections["Size"].set_mark(folder_icons.geometry_mark(geometry), tip)

    def _wire_row_rules(self):
        self.changed.connect(self._refresh_row_rules)
        self._refresh_row_rules()

    def _refresh_row_rules(self):
        values = {pd.key: self._read_field(pd) for pd in self._param_defs}
        for row, shows in _SHOWN_WHILE.items():
            if row in self._widgets:
                self._set_row_visible(row, shows(values))
        for row in self._widgets:
            if lora_key_of(row) in values:
                self._set_row_visible(row, not strength_without_its_lora(row, values))
        for pd in self._param_defs:
            if (pd.key in self._lora_keys and pd.options) or pd.beside_model in values:
                self._offer_options(pd, values)
        for row, (in_use, shut_down_help) in _IN_USE_WHILE.items():
            if row not in self._widgets:
                continue
            unused_because = None if in_use(values) else shut_down_help(values)
            if unused_because:
                self._shut_down[row] = unused_because
            else:
                self._shut_down.pop(row, None)
            if self._widgets[row] is not self._scenes:
                self._explain(row)
        if self._scenes is not None:
            self._scenes.reflect_use()

    def _offer_options(self, pd: ParamDef, values: dict) -> None:
        dropdown = self._widgets[pd.key]
        beside = values.get(pd.beside_model)
        asked = (beside, dropdown.currentData(), dropdown.count())
        if self._shown.options.get(pd.key) == asked:
            return
        offer_only(pd, dropdown, loras_offered_beside(beside, pd.options)
                   if pd.beside_model in values else pd.options)
        self._shown.options[pd.key] = (beside, dropdown.currentData(), dropdown.count())

    def _set_row_visible(self, key: str, visible: bool) -> None:
        title = param_sections.section_title(key)
        keys = self._present_keys.get(title, [])
        if key in keys:
            self._sections[title].content_form().setRowVisible(
                self._rows_above_keys(title) + keys.index(key), visible)
            self._show_the_sections_with_a_row_showing()

    def _build(self) -> Iterator[None]:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(GAP_MEDIUM)

        specs = [(s.title, s.collapsed) for s in param_sections.SECTIONS]
        specs.append((param_sections.OTHER_TITLE, param_sections.OTHER_COLLAPSED))
        for title, collapsed in specs:
            section = CollapsibleSection(title, collapsed=collapsed)
            section.toggled.connect(self._position_dimension_controls)
            section.warning.pressed.connect(
                lambda title=title: self.resolve_warnings(self._present_keys[title]))
            self._sections[title] = section
            self._present_keys[title] = []
            outer.addWidget(section)
            if title == param_sections.PROMPTS_TITLE and self._takes_requests and any(
                    pd.key == "positive_prompt" for pd in self._param_defs):
                outer.addWidget(self._build_request_section())
        outer.addStretch(1)

        for pd in sorted(self._param_defs, key=lambda d: param_sections.key_rank(d.key)):
            widget = self._make_widget(pd)
            self._widgets[pd.key] = widget
            if widget is self._scenes:
                if pd.type == ParamType.SCENES:
                    self._add_row(pd.key, pd.label, widget)
                continue
            if isinstance(widget, PresetDropdown):
                widget.edited.connect(lambda pd=pd: self._settle(pd))
            self._add_row(pd.key, pd.label, widget, self._make_extras(pd))
            yield
        for pd in self._param_defs:
            if pd.shown_in_seconds_at and self._widgets[pd.key] is not self._scenes:
                self._write_field(pd, pd.default)
        self._build_size_controls()
        self._announce_every_edit()
        self._oppose_the_prompts()
        self._refresh_section_visibility()
        self._site = self._site_dropdowns()

    def _build_request_section(self) -> CollapsibleSection:
        self._request_section = CollapsibleSection("Request")
        self._request_exchange = RequestExchange()
        self._request_section.content_form().addRow(self._request_exchange)
        return self._request_section

    def request_exchange(self) -> RequestExchange | None:
        return self._request_exchange

    def reads(self, key: str) -> bool:
        return key not in self._shut_down

    def request_section(self) -> CollapsibleSection | None:
        return self._request_section

    def tells_a_story(self) -> bool:
        return self._scenes is not None

    def set_prompts(self, positive: str, negative: str, *, typed: bool = False) -> None:
        for pd in self._param_defs:
            if pd.key not in ("positive_prompt", "negative_prompt"):
                continue
            said = positive if pd.key == "positive_prompt" else negative
            widget = self._widgets[pd.key]
            if typed and isinstance(widget, PromptBoxes):
                widget.edit(said)
            else:
                self._write_field(pd, said)

    def _oppose_the_prompts(self):
        for positive, negative in _OPPOSING_PROMPTS:
            boxes = self._widgets.get(positive), self._widgets.get(negative)
            if all(isinstance(each, PromptBoxes) for each in boxes):
                boxes[0].opposes(boxes[1])

    def _announce_every_edit(self):
        for pd in self._param_defs:
            widget = self._widgets[pd.key]
            if widget is self._scenes:
                continue
            edited = self._kind(pd).change_signal(widget)
            if pd.key == self._size_source_key:
                edited.connect(self._update_derived_display)
            edited.connect(self._changes.changed)

    def _add_row(self, key: str, label: str, field: QWidget, extras: Sequence[QWidget] = ()):
        title = param_sections.section_title(key)
        keys = self._present_keys[title]
        index = self._insert_index(keys, key)
        form = self._sections[title].content_form()
        label_widget = ElidingLabel(label)
        label_cell = self._label_cell(key, label_widget, form.label_column)
        if key in _DIMENSION_KEYS:
            extras, copy = [*extras, _copy_room()], None
        else:
            copy = self._copy_button(key, field)
        form.insertRow(self._rows_above_keys(title) + index, label_cell,
                       self._field_cell(field, extras, copy, label_cell))
        keys.insert(index, key)
        self._labels[key] = label_widget
        self._explain(key)

    def _explain(self, key: str) -> None:
        widget = self._widgets.get(key)
        said = (tuple(self._recommendations.get(each, "") for each in (key, *self._warned_at(key))),
                self._shut_down.get(key),
                self._read_field(self._defs[key])
                if widget is not None and key in self._lora_keys else None)
        if self._shown.row_help.get(key) == said:
            return
        self._shown.row_help[key] = said
        help_text, label = self._help(key), self._labels[key]
        if isinstance(widget, PromptBoxes):
            set_in_use(widget, label, self._shut_down.get(key), help_text)
            return
        if key in _IN_USE_WHILE and widget is not None:
            unused_because = self._shut_down.get(key)
            mark_in_use(label, not unused_because, unused_because or help_text)
            widget.setEnabled(not unused_because)
            widget.setToolTip(unused_because or help_text)
            return
        if widget is not None and help_text and key in self._lora_keys:
            help_text = with_the_picked_lora(help_text, self._read_field(self._defs[key]))
        label.setToolTip(help_text or label.text())
        if widget is not None and help_text and not isinstance(widget, DropZone):
            widget.setToolTip(help_text)

    def _explain_lora_picks(self) -> None:
        for key in self._lora_keys:
            if key in self._labels:
                self._explain(key)

    def _help(self, key: str) -> str:
        pd = self._defs.get(key)
        if pd is None:
            return param_help(key)
        return " ".join(filter(None, [
            definition_help(pd, self._recommendations.get(key, "")),
            *(advice_help(self._defs[other], self._recommendations.get(other, ""))
              for other in self._warned_at(key))]))

    def _warned_at(self, key: str) -> tuple[str, ...]:
        if key not in self._shown.warned_at:
            self._shown.warned_at[key] = tuple(
                other.key for other in self._param_defs
                if other.key != key and self._row_of(other.key) == key)
        return self._shown.warned_at[key]

    def show_readings(self, readings: dict[str, PromptReading | None]) -> None:
        for key, widget in self._widgets.items():
            if isinstance(widget, PromptBoxes):
                widget.set_reading(readings.get(key))
        if self._scenes is not None:
            self._scenes.show_readings(readings)

    def explain(self, recommendations: dict[str, str]) -> None:
        self._recommendations = dict(recommendations)
        for key in self._labels:
            self._explain(key)

    @staticmethod
    def _insert_index(present: list[str], key: str) -> int:
        rank = param_sections.key_rank(key)
        return sum(1 for k in present if param_sections.key_rank(k) < rank)

    def host_the_workflow_row(self, dropdown: QComboBox) -> None:
        self._hosts_the_workflow_row = True
        form = self._sections[param_sections.WORKFLOW_TITLE].content_form()
        label_cell = LabelCell(WarningMark(), ElidingLabel("Workflow"), form.label_column)
        copy = CopyButton(dropdown.currentText)
        self._copy_buttons["workflow"] = copy
        form.insertRow(0, label_cell, self._field_cell(dropdown, (), copy, label_cell))
        self._refresh_section_visibility()

    def _rows_above_keys(self, title: str) -> int:
        return int(self._hosts_the_workflow_row and title == param_sections.WORKFLOW_TITLE)

    def _refresh_section_visibility(self):
        self._show_the_sections_with_a_row_showing()
        self._position_dimension_controls()

    def _show_the_sections_with_a_row_showing(self) -> None:
        for title, section in self._sections.items():
            rows = self._rows_above_keys(title) + len(self._present_keys[title])
            form = section.content_form()
            section.setVisible(any(form.isRowVisible(row) for row in range(rows)))

    @staticmethod
    def _field_cell(field: QWidget, extras: Sequence[QWidget], copy: CopyButton | None,
                    label_cell: QWidget) -> QWidget:
        holder = QWidget()
        cell = QHBoxLayout(holder)
        cell.setContentsMargins(0, 0, 0, 0)
        cell.addWidget(field, 1)
        for extra in extras:
            cell.addWidget(extra)
        if copy is not None:
            cell.addWidget(copy)
            shown_while_hovered(copy, holder, label_cell)
        return holder

    def _copy_button(self, key: str, field: QWidget) -> CopyButton | None:
        words = self._words_shown_by(key, field)
        if words is None or words() is None:
            return None
        copy = CopyButton(words)
        self._copy_buttons[key] = copy
        return copy

    def _words_shown_by(self, key: str, field: QWidget) -> Callable[[], str | None] | None:
        if field is self._scenes:
            return None
        if field is self._dim_stacks.get(key):
            return lambda: field.currentWidget().text()
        kind = self._kind(self._defs[key])
        if key == QUALITY and self._tokens_left is not None:
            return lambda: " ".join(filter(None, (kind.copied(field), self._tokens_left.text())))
        return lambda: kind.copied(field)

    def _make_extras(self, pd: ParamDef) -> list[QWidget]:
        kind = self._kind(pd)
        extras: list[QWidget] = []
        if kind.randomizable:
            # Qt: a plain QCheckBox's own dark-style tick draws as a bare down-caret.
            cb = TickControl("Random")
            cb.setChecked(True)
            cb.toggled.connect(self._changes.changed)
            cb.clicked.connect(lambda checked, pd=pd: self._on_random_clicked(pd, checked))
            self._widgets[pd.key].activated.connect(lambda _row, cb=cb: cb.setChecked(False))
            self._randomize_checks[pd.key] = cb
            extras.append(cb)
        if kind.browse_filter and not kind.drops:
            browse = ElidingButton("Browse...")
            browse.clicked.connect(
                lambda _checked=False, key=pd.key: self._browse_file(key)
            )
            self._browse_buttons[pd.key] = browse
            extras.append(browse)
        if pd.key in self._lora_keys:
            extras.append(self.training.controls_for(pd.key))
        if pd.key == QUALITY and self._site_options is not None:
            self._tokens_left = QLabel()
            self._tokens_left.setObjectName("tokensLeft")
            extras.append(self._tokens_left)
        return extras

    def _label_cell(self, key: str, label: QWidget, column: LabelColumn) -> LabelCell:
        mark = WarningMark()
        mark.pressed.connect(lambda: self.resolve_warnings([key]))
        self._warning_marks[key] = mark
        return LabelCell(mark, label, column)

    def resolve_warnings(self, rows: list[str]) -> None:
        for row in rows:
            for key, found in self._advised_at([row]):
                self._take_advice(key, found)

    def _take_advice(self, key: str, found: Advice | MissingTriggerWords) -> None:
        written = found.writes or key
        widget = self._widgets.get(written)
        if isinstance(widget, PromptBoxes):
            widget.rewrite(found.fixed)
        else:
            fixed = found.fixed(self._read_field(self._defs[written]))
            if written == "frame_count" and self._scenes is not None:
                self._scenes.set_total_frames(fixed)
            else:
                self._write_field(self._defs[written], fixed)
        if found.follow_up is not None:
            self._take_advice(key, found.follow_up)

    def mark_recommended(self, choices: dict[str, tuple[str, ...]]) -> None:
        offered = tuple((key, tuple(dropdown.itemText(index) for index in range(dropdown.count())))
                        for key in choices
                        if isinstance((dropdown := self._widgets.get(key)), QComboBox))
        if self._shown.recommended == (choices, offered):
            return
        self._shown.recommended = (dict(choices), offered)
        for key, good in choices.items():
            dropdown = self._widgets.get(key)
            if isinstance(dropdown, QComboBox):
                for index in range(dropdown.count()):
                    option = dropdown.itemText(index)
                    help_text = option_help(key, option) or ""
                    recommended = option in good
                    dropdown.setItemIcon(index, icons.thumbs_up_icon() if recommended
                                         else icons.unmarked_icon())
                    dropdown.setItemData(index, shaped(help_text, lead="Recommended.")
                                         if recommended else shaped(help_text) or None,
                                         Qt.ItemDataRole.ToolTipRole)

    def set_warnings(self, advice: dict[str, Advice | MissingTriggerWords]) -> None:
        self._advice = {key: found for key, found in advice.items()
                        if self._row_of(key) in self._labels}
        for row, mark in self._warning_marks.items():
            mark.warn(self._warning(row))
        for title, section in self._sections.items():
            section.warning.warn(self._warnings_about(self._present_keys[title]))

    def _row_of(self, key: str) -> str:
        return self._scenes_row if self._scenes is not None and key in _SCENE_KEYS else key

    def _advised_at(self, rows) -> list[tuple[str, Advice | MissingTriggerWords]]:
        advised = {key: found for row in rows for key, found in self._advice.items()
                   if row in self._rows_warning(key, found)}
        return list(advised.items())

    def _rows_warning(self, key: str, found: Advice | MissingTriggerWords) -> set[str]:
        return {self._row_of(shown) for shown in (key, found.writes) if shown}

    def every_warning(self) -> str:
        return self._warnings_about(self._keys_in_order())

    def resolve_every_warning(self) -> None:
        self.resolve_warnings(self._keys_in_order())

    def _keys_in_order(self) -> list[str]:
        return [key for keys in self._present_keys.values() for key in keys]

    def _warning(self, row: str) -> str:
        return "\n".join(found.said for _key, found in self._advised_at([row]))

    def _warnings_about(self, rows: list[str]) -> str:
        return "\n".join(f"{self._labels[self._row_of(key)].text()}: {found.value_shown}. "
                         f"{found.said}" for key, found in self._advised_at(rows))

    def track_prompt_rewrites(self, made_with: dict) -> None:
        scenes = (self._scenes.fields_beside_their_texts(made_with)
                  if self._scenes is not None else [])
        for widget, was in scenes:
            tracked_prompt.track(
                widget, was if isinstance(was, str) else diff_text.live_text(widget))
        for key, widget in self._widgets.items():
            if isinstance(widget, PromptBoxes):
                was = made_with.get(key)
                widget.track(was if isinstance(was, str) else widget.value())

    def clear_prompt_rewrites(self) -> None:
        for field in self._scenes.text_fields() if self._scenes is not None else []:
            tracked_prompt.untrack(field)
        for widget in self._widgets.values():
            if isinstance(widget, PromptBoxes):
                widget.untrack()

    def text_fields(self) -> list[QPlainTextEdit]:
        scenes = self._scenes.text_fields() if self._scenes is not None else []
        return scenes + [box for widget in self._widgets.values()
                         if isinstance(widget, PromptBoxes) for box in widget.boxes()]

    def remove_unread_emphasis(self) -> None:
        for widget in self._widgets.values():
            if isinstance(widget, PromptBoxes):
                widget.remove_unread_emphasis()
        if self._scenes is not None:
            self._scenes.remove_unread_emphasis()

    def drop_zones(self) -> tuple[DropZone, ...]:
        return tuple(w for w in self._widgets.values() if isinstance(w, DropZone))

    def drop_zones_for_the_whole_tab(self) -> tuple[DropZone, ...]:
        return tuple(zone for zone in self.drop_zones() if zone is not self.structure_image_zone())

    def structure_image_zone(self) -> DropZone | None:
        zone = self._widgets.get(STRUCTURE_IMAGE)
        return zone if isinstance(zone, DropZone) else None

    def _has_param(self, key: str) -> bool:
        return key in self._defs

    def _build_swap_button(self):
        if not all(self._has_param(key) for key in _DIMENSION_KEYS):
            return
        content = self._sections["Size"].content()
        btn = QPushButton(content)
        btn.setIcon(qt_icon("flip_ends"))
        btn.setToolTip("Swap width and height")
        btn.clicked.connect(self.swap_dimensions)
        btn.adjustSize()
        self._swap_dimensions_btn = btn
        content.installEventFilter(self)

    def _center_between_dimension_rows(self, btn, top_row, lower_row):
        if self._sections["Size"].is_collapsed():
            return
        btn.adjustSize()
        content = self._sections["Size"].content()
        words = [self._labels[key] for key in _DIMENSION_KEYS]
        cells = [word.parentWidget() for word in words]
        for cell in cells:
            cell.make_room_for(btn.width() + 2 * GAP_SMALL)
        top, lower = (QRect(row.mapTo(content, QPoint(0, 0)), row.size()) for row in (top_row, lower_row))
        y = (top.center().y() + lower.center().y()) // 2 - btn.height() // 2
        words_start = min(word.mapTo(content, QPoint(0, 0)).x() for word in words)
        cells_start = min(cell.mapTo(content, QPoint(0, 0)).x() for cell in cells)
        btn.move(max(cells_start, words_start - GAP_SMALL - btn.width()), y)
        btn.raise_()

    def _position_swap_button(self):
        if self._swap_dimensions_btn is None:
            return
        top, lower = _DIMENSION_KEYS
        self._center_between_dimension_rows(
            self._swap_dimensions_btn, self._widgets[top], self._widgets[lower])

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Move):
            self._position_dimension_controls()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_dimension_controls()

    def showEvent(self, event):
        super().showEvent(event)
        self._position_dimension_controls()
        if self._site is not None:
            self._site.in_sight(True)

    def hideEvent(self, event):
        super().hideEvent(event)
        if self._site is not None:
            self._site.in_sight(False)

    def _show_site_prices(self) -> None:
        self._site.offer_what_the_site_allows()

    def _position_dimension_controls(self):
        self._position_swap_button()
        self._position_unlock_button()
        self._position_size_copy()

    def _build_size_controls(self) -> None:
        self._build_swap_button()
        self._build_derived_dimensions()
        self._build_size_copy()

    def _build_size_copy(self) -> None:
        if not all(key in self._labels for key in _DIMENSION_KEYS):
            return
        copy = CopyButton(self._size_words, self._sections["Size"].content())
        self._copy_buttons["size"] = copy
        rows = [self._dimension_row(key) for key in _DIMENSION_KEYS]
        shown_while_hovered(copy, *(part for row in rows for part in row), copy)
        for _label_cell, _holder, room in rows:
            room.installEventFilter(self)

    def _dimension_row(self, key: str) -> tuple[QWidget, QWidget, QWidget]:
        holder = self._dim_stacks.get(key, self._widgets[key]).parentWidget()
        return (self._labels[key].parentWidget(), holder,
                holder.layout().itemAt(holder.layout().count() - 1).widget())

    def _size_words(self) -> str:
        width, height = (self._dim_stacks[key].currentWidget().text() if key in self._dim_stacks
                         else self._widgets[key].text() for key in _DIMENSION_KEYS)
        return f"{width} × {height}"

    def _position_size_copy(self) -> None:
        copy = self._copy_buttons.get("size")
        if copy is None or self._sections["Size"].is_collapsed():
            return
        content = self._sections["Size"].content()
        (_cell, top, room), (_other, lower, _room) = (self._dimension_row(key)
                                                       for key in _DIMENSION_KEYS)
        middle = (top.mapTo(content, top.rect().center()).y()
                  + lower.mapTo(content, lower.rect().center()).y()) // 2
        copy.adjustSize()
        copy.move(room.mapTo(content, QPoint(0, 0)).x(), middle - copy.height() // 2)
        copy.raise_()

    def _site_dropdowns(self) -> SiteDropdowns | None:
        if self._site_options is None:
            return None
        site = SiteDropdowns(self._site_options, self._widgets, self._set_row_visible,
                             self.changed.emit, self._geometry_row(), self._site_prices,
                             self._tokens_left)
        self.changed.connect(site.offer_what_the_site_allows)
        self._site_prices.when_priced(self._show_site_prices)
        return site

    def _geometry_row(self) -> GeometryRadios | None:
        if not self._site_options.geometries:
            return None
        self._geometry = GeometryRadios(self._site_options.geometries)
        form = self._sections["Size"].content_form()
        label_cell = LabelCell(WarningMark(), ElidingLabel("Geometry"), form.label_column)
        form.addRow(label_cell, self._field_cell(self._geometry, (), None, label_cell))
        return self._geometry

    def swap_dimensions(self):
        width, height = self._widgets["width"], self._widgets["height"]
        w, h = width.value(), height.value()
        width.setValue(h)
        height.setValue(w)

    def _build_derived_dimensions(self):
        if self._size_deriver is None:
            return
        for key, label_text in (("width", "Width"), ("height", "Height")):
            spinner = NoWheelSpinBox()
            spinner.setMinimum(0)
            spinner.setMaximum(_DIMENSION_MAX)
            spinner.setSingleStep(_DIMENSION_STEP)
            spinner.setSpecialValueText(NOT_KNOWN)
            spinner.valueChanged.connect(self._changes.changed)
            self._widgets[key] = spinner
            value_label = QLabel(NOT_KNOWN)
            value_label.setObjectName("readonlyParamValue")
            self._dim_value_labels[key] = value_label
            stack = QStackedWidget()
            stack.addWidget(value_label)
            stack.addWidget(spinner)
            self._dim_stacks[key] = stack
            self._add_row(key, label_text, stack)
        self._dimensions_hint = QLabel(f"Sized from the {self._size_source()}. Unlock to override.")
        self._dimensions_hint.setObjectName("dimensionsHint")
        self._dimensions_hint.setWordWrap(True)
        self._sections["Size"].content_form().addRow(self._dimensions_hint)
        content = self._sections["Size"].content()
        btn = QToolButton(content)
        btn.setObjectName("dimensionUnlock")
        btn.setProperty(CHOSEN, True)
        btn.setCheckable(True)
        btn.setIcon(qt_icon(_PADLOCK[False]))
        btn.setIconSize(QSize(BUTTON_ICON, BUTTON_ICON))
        btn.setToolTip(self._unlock_tip(unlocked=False))
        btn.toggled.connect(self._on_dimensions_unlock_toggled)
        btn.adjustSize()
        self._unlock_btn = btn
        content.installEventFilter(self)
        self._update_derived_display()

    def _position_unlock_button(self):
        if self._unlock_btn is None:
            return
        self._center_between_dimension_rows(
            self._unlock_btn,
            self._dim_stacks["width"], self._dim_stacks["height"])

    def _dimensions_unlocked(self) -> bool:
        return self._unlock_btn is not None and self._unlock_btn.isChecked()

    def _size_source(self) -> str:
        source = self._defs.get(self._size_source_key)
        return source.label.lower() if source is not None else "image"

    def _unlock_tip(self, unlocked: bool) -> str:
        if unlocked:
            return f"Re-lock to the size derived from the {self._size_source()}"
        return f"Unlock to override the size derived from the {self._size_source()}"

    def _on_dimensions_unlock_toggled(self, unlocked: bool):
        self._unlock_btn.setIcon(qt_icon(_PADLOCK[unlocked]))
        self._unlock_btn.setToolTip(self._unlock_tip(unlocked))
        for stack in self._dim_stacks.values():
            stack.setCurrentIndex(1 if unlocked else 0)
        if not unlocked:
            self._update_derived_display()
        self._position_unlock_button()
        self._changes.changed()

    def _update_derived_display(self):
        if self._size_deriver is None or self._dimensions_unlocked():
            return
        size = self._size_deriver(self.get_values())
        for key, value in zip(("width", "height"), size or (0, 0), strict=True):
            spinner = self._widgets[key]
            blocked = spinner.blockSignals(True)
            spinner.setValue(value)
            spinner.blockSignals(blocked)
            self._dim_value_labels[key].setText(str(value) if value else NOT_KNOWN)

    def _override_dimensions(self) -> dict:
        if not self._dimensions_unlocked():
            return {}
        width = self._widgets["width"].value()
        height = self._widgets["height"].value()
        return {"width": width, "height": height} if width > 0 and height > 0 else {}

    def _apply_dimension_values(self, params: dict):
        override = override_size(params)
        self._unlock_btn.setChecked(override is not None)
        if override is not None:
            self._widgets["width"].setValue(override[0])
            self._widgets["height"].setValue(override[1])
        else:
            self._update_derived_display()

    def _browse_file(self, key: str):
        pd = self._defs[key]
        path = pick_a_file(self, pd.label, self._kind(pd).browse_filter,
                           where_to_start(str(self._read_field(pd)), pd.browse_dir))
        if path:
            self._write_field(pd, path)

    def _kind(self, pd: ParamDef):
        return field_kind(pd, self._heights, self._seed_history,
                          items=self._items, browse=self._browse_file)

    def _make_widget(self, pd: ParamDef) -> QWidget:
        if self._scenes is not None and pd.key in _SCENE_KEYS:
            return self._scenes
        widget = self._kind(pd).make(pd)
        if isinstance(widget, DropZone):
            widget.activated.connect(self.item_activated)
            if pd.key == STRUCTURE_IMAGE and self._made_with_the_structure_image is not None:
                widget.compare_with(pd.label, self._help(pd.key), self._made_with_the_structure_image)
        if isinstance(widget, PromptBoxes):
            widget.boxes_changed.connect(self.text_fields_changed)
        return widget

    def definitions(self) -> list[ParamDef]:
        return list(self._param_defs)

    def get_values(self) -> dict:
        return self._collect()

    def values_as_left(self) -> dict:
        values = self._collect()
        for key, widget in self._widgets.items():
            if isinstance(widget, PromptBoxes):
                values[key] = widget.value_as_left()
            elif widget is self._scenes and key in SPOKEN_OVER:
                values[key] = widget.story_as_left(key)
        return values

    def folds(self) -> dict[str, bool]:
        return {title: section.is_collapsed() for title, section in self._sections.items()}

    def set_folds(self, saved) -> None:
        for title, collapsed in saved.items():
            if title in self._sections and isinstance(collapsed, bool):
                self._sections[title].set_collapsed(collapsed)

    def seed_is_random(self) -> bool:
        return any(cb.isChecked() for cb in self._randomize_checks.values())

    def set_seed_random(self, is_random: bool):
        for pd in self._seed_defs():
            checkbox = self._randomize_checks[pd.key]
            if checkbox.isChecked() != is_random:
                checkbox.setChecked(is_random)
                self._follow_random(pd, is_random)

    def put_seeds(self, params: dict, *, is_random: bool) -> None:
        for pd in self._seed_defs():
            if pd.key in params:
                self._randomize_checks[pd.key].setChecked(is_random)
                self._kind(pd).write(pd, self._widgets[pd.key], params[pd.key])

    def item_seeds(self) -> dict[str, int]:
        return dict(self._item_seeds)

    def output_size(self) -> tuple[int, int] | None:
        if self._site is not None:
            return self._site.size()
        if self._size_deriver is not None:
            width, height = self._widgets["width"].value(), self._widgets["height"].value()
        else:
            values = self.get_values()
            width, height = values.get("width"), values.get("height")
        return (int(width), int(height)) if width and height else None

    def random_seed_keys(self) -> set[str]:
        return {key for key, checkbox in self._randomize_checks.items() if checkbox.isChecked()}

    def _seed_defs(self) -> list[ParamDef]:
        return [pd for pd in self._param_defs if pd.key in self._randomize_checks]

    def show_item(self, params: dict, thumbnail: str | None = None) -> None:
        self._item_seeds = {pd.key: int(params[pd.key]) for pd in self._seed_defs()
                            if params.get(pd.key) not in (None, "")}
        self._item_thumbnail = thumbnail
        self._describe_seed_fields()

    def _describe_seed_fields(self) -> None:
        size = self.output_size()
        for pd in self._seed_defs():
            self._widgets[pd.key].describe(self._item_seeds.get(pd.key), self._item_thumbnail,
                                           size)

    def roll_random_seeds(self) -> None:
        for pd in self._seed_defs():
            if self._randomize_checks[pd.key].isChecked():
                self._draw(pd)

    def _on_random_clicked(self, pd: ParamDef, checked: bool) -> None:
        drawn = self._follow_random(pd, checked)
        if drawn is not None:
            self.seed_drawn.emit(pd.key, drawn)

    def _follow_random(self, pd: ParamDef, is_random: bool) -> int | None:
        if is_random:
            return self._draw(pd)
        if pd.key in self._item_seeds:
            self._kind(pd).write(pd, self._widgets[pd.key], self._item_seeds[pd.key])
        return None

    def _draw(self, pd: ParamDef) -> int:
        seed = random.randint(0, _SEED_MAX)
        self._kind(pd).write(pd, self._widgets[pd.key], seed)
        return seed

    def _read_field(self, pd: ParamDef):
        w = self._widgets[pd.key]
        if w is self._scenes:
            if pd.key == "scene_frames":
                return w.scene_frames()
            if pd.key == "scene_lines":
                return w.lines()
            if pd.key == "frame_count":
                return w.total_frames()
            return w.story(pd.key)
        return self._kind(pd).read(pd, w)

    def _write_field(self, pd: ParamDef, value, *, carried: bool = False) -> None:
        w = self._widgets[pd.key]
        if w is self._scenes:
            if pd.key == "scene_frames":
                w.set_scene_frames(value)
            elif pd.key == "scene_lines":
                w.set_lines(value)
            elif pd.key != "frame_count":
                w.set_story(pd.key, value)
            return
        if carried and isinstance(w, PromptBoxes):
            w.carry(str(value))
            return
        self._kind(pd).write(pd, w, value)
        checkbox = self._randomize_checks.get(pd.key)
        if checkbox is not None and self._pins_reused_seed:
            checkbox.setChecked(False)

    def _settle(self, pd: ParamDef) -> None:
        self._write_field(pd, self._read_field(pd))

    def _collect(self) -> dict:
        result = dict(self._passthrough)
        result.update(self._hidden)
        for pd in self._param_defs:
            result[pd.key] = self._read_field(pd)
            result.update(dict.fromkeys(pd.also_sets, result[pd.key]))
        result.update(self._override_dimensions())
        if self._site is not None:
            result.pop(NAMED_AS_TODAY, None)
            result.update(self._site.also_says())
        return result

    def replace_values(self, params: dict):
        self.set_values({**{pd.key: pd.default for pd in self._param_defs}, **params})

    def set_values(self, params: dict, *, carried: bool = False):
        with self._changes.filling():
            self._fill(params, carried=carried)

    def _fill(self, params: dict, *, carried: bool) -> None:
        self._passthrough = {
            k: v for k, v in params.items()
            if k not in self._widgets and k not in self._hidden_keys
        }
        if (self._scenes is not None and "frame_count" in params
                and len(params.get("scene_frames") or []) <= 1):
            params = {**params, "scene_frames": [params["frame_count"]]}
        for pd in sorted(self._param_defs, key=lambda d: d.key != "positive_prompt"):
            if pd.key in params:
                self._write_field(pd, params[pd.key], carried=carried)
        for pd in self._seed_defs():
            if pd.key in params and self._randomize_checks[pd.key].isChecked():
                self._draw(pd)
        if self._size_deriver is not None:
            self._apply_dimension_values(params)
        if self._site is not None:
            self._site.filled(params)
