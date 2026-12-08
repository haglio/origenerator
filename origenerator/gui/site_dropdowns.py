from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QButtonGroup, QComboBox, QHBoxLayout, QRadioButton, QWidget
from shared_ui.spacing import BUTTON_GROUP_GAP

from origenerator.sites import DURATION, NAMED_AS_TODAY, SiteOptions, lies_down, size_of

MODEL, STYLE, QUALITY, CREATIVITY = "model", "style", "quality", "creativity"
WIDTH_ROW, HEIGHT_ROW = "resolution", "aspect_ratio"


def _offer(dropdown: QComboBox, shown_and_kept: list[tuple[str, str]], chosen: int) -> None:
    offered = [(dropdown.itemText(row), dropdown.itemData(row)) for row in range(dropdown.count())]
    if offered == shown_and_kept and dropdown.currentIndex() == chosen:
        return
    with QSignalBlocker(dropdown):
        dropdown.clear()
        for shown, kept in shown_and_kept:
            dropdown.addItem(shown, kept)
        dropdown.setCurrentIndex(chosen)


def _offer_holding(dropdown: QComboBox, allowed: tuple[str, ...], held: str, *,
                   kept_as: Callable[[str], str] = str) -> None:
    offered = [*allowed, *([] if held in allowed else [held])]
    _offer(dropdown, [(each, kept_as(each)) for each in offered], offered.index(held))


def _offer_only_the_sites_and_the_one_held(dropdown: QComboBox, the_sites: tuple[str, ...]) -> None:
    with QSignalBlocker(dropdown):
        for row in reversed(range(dropdown.count())):
            if row != dropdown.currentIndex() and dropdown.itemText(row) not in the_sites:
                dropdown.removeItem(row)


class ShapeRadios(QWidget):
    picked = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._standing, self._lying = QRadioButton("Portrait"), QRadioButton("Landscape")
        self._either = QButtonGroup(self)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(BUTTON_GROUP_GAP)
        for lying, radio in self._by_lying().items():
            self._either.addButton(radio)
            row.addWidget(radio)
            radio.clicked.connect(lambda _checked, lying=lying: self.picked.emit(lying))
        row.addStretch(1)

    def _by_lying(self) -> dict[bool, QRadioButton]:
        return {False: self._standing, True: self._lying}

    def show_shape(self, lying: bool | None, sizes: dict[bool, str]) -> None:
        self._either.setExclusive(False)
        for way, radio in self._by_lying().items():
            radio.setChecked(way is lying)
            radio.setEnabled(way in sizes or way is lying)
            size = size_of(sizes.get(way, ""))
            radio.setToolTip(f"{size[0]} × {size[1]}" if size else "")
        self._either.setExclusive(True)

    def lies_down(self) -> bool | None:
        return next((way for way, radio in self._by_lying().items() if radio.isChecked()), None)

    def press(self, lying: bool) -> None:
        self._by_lying()[lying].click()


class SiteDropdowns:
    def __init__(self, options: SiteOptions, dropdowns: dict[str, QComboBox],
                 show_row: Callable[[str, bool], None], changed: Callable[[], None],
                 shape: ShapeRadios | None = None):
        self._options, self._show_row, self._changed = options, show_row, changed
        self._shape = shape
        self._model, self._style, self._quality = (dropdowns[key] for key in (MODEL, STYLE, QUALITY))
        self._width, self._height = dropdowns[WIDTH_ROW], dropdowns[HEIGHT_ROW]
        self._duration = dropdowns.get(DURATION)
        self._creativity = dropdowns.get(CREATIVITY)
        self._named_as_today = True
        show_row(CREATIVITY, bool(options.creativities))
        self._model.activated.connect(self._on_model_picked)
        self._quality.activated.connect(lambda _row: self._follow_the_model_and_quality())
        self._width.activated.connect(self._height.setCurrentIndex)
        self._height.activated.connect(self._width.setCurrentIndex)
        if not options.shows_width_and_height:
            show_row(WIDTH_ROW, False)
            show_row(HEIGHT_ROW, False)
        if shape is not None:
            shape.picked.connect(self._on_shape_picked)
        self.offer_what_the_site_allows()

    def filled(self, params: dict) -> None:
        if MODEL in params:
            self._name_models_as(bool(params.get(NAMED_AS_TODAY)), str(params[MODEL] or ""))
        _offer_only_the_sites_and_the_one_held(self._model, self._options.models)
        if self._creativity is not None:
            _offer_only_the_sites_and_the_one_held(self._creativity, self._options.creativities)
        self.offer_what_the_site_allows()

    def also_says(self) -> dict:
        return {NAMED_AS_TODAY: True} if self._named_as_today else {}

    def size(self) -> tuple[int, int] | None:
        return size_of(self._width.currentData() or "")

    def swap(self) -> None:
        lying = lies_down(self._width.currentData() or "")
        if lying is not None:
            self._lie(not lying)

    def _lie(self, lying: bool) -> None:
        for row in range(self._width.count()):
            if lies_down(self._width.itemData(row) or "") is lying:
                self._width.setCurrentIndex(row)
                self._height.setCurrentIndex(row)
                return

    def _on_shape_picked(self, lying: bool) -> None:
        if lies_down(self._width.currentData() or "") is not lying:
            self._lie(lying)
        self._show_shape()
        self._changed()

    def _show_shape(self) -> None:
        if self._shape is None:
            return
        offered = self._options.sizes_under(self._model_today(), self._quality.currentData() or "")
        self._shape.show_shape(lies_down(self._width.currentData() or ""),
                               {lies_down(size): size for size in offered.values()})

    def offer_what_the_site_allows(self) -> None:
        model = self._model_today()
        if not self._options.knows(model):
            return
        styles = self._options.styles_under(model)
        self._show_row(STYLE, bool(styles))
        if styles:
            _offer_holding(self._style, styles, self._style.currentData() or "")
        self._offer_qualities(model)
        self._offer_durations(model)
        self._offer_sizes(self._width.currentData() or "", self._height.currentData() or "")
        self._show_shape()

    def _offer_qualities(self, model: str) -> None:
        held = self._quality.currentData() or ""
        today = self._options.quality_named_today(model, held)
        _offer_holding(self._quality, self._options.qualities_under(model), today,
                       kept_as=lambda each: held if each == today else each)

    def _offer_durations(self, model: str) -> None:
        if self._duration is None:
            return
        offered = self._options.durations_under(model)
        self._show_row(DURATION, bool(offered))
        if offered:
            shortest = self._options.durations[0]
            _offer_holding(self._duration, offered, self._duration.currentData() or shortest,
                           kept_as=lambda each: "" if each == shortest else each)

    def _offer_sizes(self, resolution: str, shape: str) -> None:
        allowed = self._options.sizes_under(self._model_today(), self._quality.currentData() or "")
        pairs = list(allowed.items())
        if not (shape or resolution):
            if not pairs:
                return
        elif (shape, resolution) not in pairs:
            pairs.append((shape, resolution))
        chosen = pairs.index((shape, resolution))
        sizes = [size_of(kept) for _shape, kept in pairs]
        _offer(self._width, [(str(size[0]) if size else kept, kept)
                             for size, (_shape, kept) in zip(sizes, pairs, strict=True)], chosen)
        _offer(self._height, [(str(size[1]) if size else shape, shape)
                              for size, (shape, _kept) in zip(sizes, pairs, strict=True)], chosen)

    def _on_model_picked(self, row: int) -> None:
        if not self._named_as_today:
            self._name_models_as(True, self._model.itemText(row))
        self._follow_the_model_and_quality()

    def _follow_the_model_and_quality(self) -> None:
        model = self._model_today()
        styles = self._options.styles_under(model)
        if styles and (self._style.currentData() or "") not in styles:
            _offer(self._style, [(style, style) for style in styles], 0)
        qualities = self._options.qualities_under(model)
        if qualities and self._options.quality_named_today(
                model, self._quality.currentData() or "") not in qualities:
            _offer(self._quality, [(quality, quality) for quality in qualities], 0)
        if self._duration is not None and (
                self._duration.currentText() not in self._options.durations_under(model)):
            self._duration.setCurrentIndex(-1)
        allowed = self._options.sizes_under(model, self._quality.currentData() or "")
        if allowed:
            shape = self._height.currentData() or ""
            if shape not in allowed:
                lying = lies_down(self._width.currentData() or "")
                shape = next((s for s, kept in allowed.items() if lies_down(kept) == lying),
                             next(iter(allowed)))
            self._offer_sizes(allowed[shape], shape)
        self.offer_what_the_site_allows()
        self._changed()

    def _model_today(self) -> str:
        return self._model.currentText() if not self._named_as_today else (
            self._model.currentData() or "")

    def _name_models_as(self, today: bool, model: str) -> None:
        self._named_as_today = today or self._options.named_today(model) == model
        with QSignalBlocker(self._model):
            for row in range(self._model.count()):
                self._model.setItemData(row, self._model.itemText(row))
            shown = model if self._named_as_today else self._options.named_today(model)
            row = self._model.findText(shown)
            if row < 0:
                self._model.addItem(shown, shown)
                row = self._model.count() - 1
            if not self._named_as_today:
                self._model.setItemData(row, model)
            self._model.setCurrentIndex(row)
