from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QButtonGroup, QComboBox, QHBoxLayout, QLabel, QRadioButton, QWidget
from shared_ui.spacing import BUTTON_GROUP_GAP

from origenerator.gui.param_fields import refill
from origenerator.sites import (
    DURATION,
    LANDSCAPE,
    NAMED_AS_TODAY,
    PORTRAIT,
    SITE_ACTIONS,
    SQUARE,
    SiteOptions,
    geometry_of,
    size_of,
)
from origenerator.workflows.model_files import NO_LORA, shown_with_what_is_held

MODEL, STYLE, QUALITY, CREATIVITY = "model", "style", "quality", "creativity"
NO_SITE_ACTION = ""
WIDTH_ROW, HEIGHT_ROW = "resolution", "aspect_ratio"
_GEOMETRY_WORDS = {PORTRAIT: "Portrait", SQUARE: "Square", LANDSCAPE: "Landscape"}


def _offer(dropdown: QComboBox, shown_and_kept: list[tuple[str, str]], chosen: int) -> None:
    offered = [(dropdown.itemText(row), dropdown.itemData(row)) for row in range(dropdown.count())]
    if offered == shown_and_kept and dropdown.currentIndex() == chosen:
        return

    def offer_them_again() -> None:
        for shown, kept in shown_and_kept:
            dropdown.addItem(shown, kept)
        dropdown.setCurrentIndex(chosen)

    refill(dropdown, offer_them_again)


def _offer_holding(dropdown: QComboBox, allowed: tuple[str, ...], held: str, *,
                   kept_as: Callable[[str], str] = str, shown_as: Callable[[str], str] = str) -> None:
    offered = shown_with_what_is_held(allowed, held)
    _offer(dropdown, [(shown_as(each), kept_as(each)) for each in offered], offered.index(held))


def _words_of(size: tuple[int, int] | None) -> str:
    return f"{size[0]} × {size[1]}" if size else ""


def _as_a_cost(tokens: int) -> str:
    if not tokens:
        return "free"
    return f"{tokens:,} token" if tokens == 1 else f"{tokens:,} tokens"


class _NoPrices:
    def costs(self, _model: str, _duration: str) -> dict[str, int]:
        return {}

    def tokens_left(self) -> int | None:
        return None

    def ask(self, _model: str, _duration: str, _qualities: tuple[str, ...]) -> None:
        pass

    def when_priced(self, _show: Callable[[], None]) -> None:
        pass


NO_PRICES = _NoPrices()


def _offer_only_the_sites_and_the_one_held(dropdown: QComboBox, the_sites: tuple[str, ...]) -> None:
    with QSignalBlocker(dropdown):
        for row in reversed(range(dropdown.count())):
            if row != dropdown.currentIndex() and dropdown.itemText(row) not in the_sites:
                dropdown.removeItem(row)


class GeometryRadios(QWidget):
    picked = Signal(str)

    def __init__(self, geometries: tuple[str, ...], parent=None):
        super().__init__(parent)
        self._radios = {geometry: QRadioButton(_GEOMETRY_WORDS[geometry]) for geometry in geometries}
        self._any = QButtonGroup(self)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(BUTTON_GROUP_GAP)
        for geometry, radio in self._radios.items():
            self._any.addButton(radio)
            row.addWidget(radio)
            radio.clicked.connect(lambda _checked, geometry=geometry: self.picked.emit(geometry))
        row.addStretch(1)

    def show_geometry(self, held: str | None, sizes: dict[str, str]) -> None:
        self._any.setExclusive(False)
        for geometry, radio in self._radios.items():
            radio.setChecked(geometry == held)
            radio.setEnabled(geometry in sizes or geometry == held)
            radio.setToolTip(_words_of(size_of(sizes.get(geometry, ""))))
        self._any.setExclusive(True)

    def press(self, geometry: str) -> None:
        self._radios[geometry].click()


class SiteDropdowns:
    def __init__(self, options: SiteOptions, dropdowns: dict[str, QComboBox],
                 show_row: Callable[[str, bool], None], changed: Callable[[], None],
                 geometry: GeometryRadios | None = None, prices=NO_PRICES,
                 tokens_left: QLabel | None = None):
        self._options, self._show_row, self._changed = options, show_row, changed
        self._geometry, self._prices, self._tokens_left = geometry, prices, tokens_left
        self._model, self._style, self._quality = (dropdowns[key] for key in (MODEL, STYLE, QUALITY))
        self._width, self._height = dropdowns[WIDTH_ROW], dropdowns[HEIGHT_ROW]
        self._duration = dropdowns.get(DURATION)
        self._creativity = dropdowns.get(CREATIVITY)
        self._site_actions = {key: dropdowns[key] for key in SITE_ACTIONS if key in dropdowns}
        self._named_as_today, self._in_sight = True, False
        self._recorded_model, self._recorded_as_named_today, self._recorded_quality = "", True, ""
        show_row(CREATIVITY, bool(options.creativities))
        self._model.activated.connect(self._on_model_picked)
        self._quality.activated.connect(lambda _row: self._follow_the_model_and_quality())
        show_row(WIDTH_ROW, False)
        show_row(HEIGHT_ROW, False)
        if geometry is not None:
            geometry.picked.connect(self._on_geometry_picked)
        self.offer_what_the_site_allows()

    def filled(self, params: dict) -> None:
        if MODEL in params:
            self._recorded_model = str(params[MODEL] or "")
            self._recorded_as_named_today = bool(params.get(NAMED_AS_TODAY))
            self._name_models_as(self._recorded_as_named_today, self._recorded_model)
        self._recorded_quality = str(params.get(QUALITY) or "")
        _offer_only_the_sites_and_the_one_held(self._model, self._options.models)
        if self._creativity is not None:
            _offer_only_the_sites_and_the_one_held(self._creativity, self._options.creativities)
        self.offer_what_the_site_allows()

    def in_sight(self, shown: bool) -> None:
        self._in_sight = shown
        self._ask_for_prices()

    def _ask_for_prices(self) -> None:
        model = self._model_today()
        if self._in_sight and self._options.knows(model):
            self._prices.ask(model, self._duration_shown(), self._options.qualities_under(model))

    def also_says(self) -> dict:
        return {NAMED_AS_TODAY: True} if self._named_as_today else {}

    def size(self) -> tuple[int, int] | None:
        return size_of(self._width.currentData() or "")

    def _turn(self, geometry: str) -> None:
        for row in range(self._width.count()):
            if geometry_of(self._width.itemData(row) or "") == geometry:
                self._width.setCurrentIndex(row)
                self._height.setCurrentIndex(row)
                return

    def _geometry_held(self) -> str | None:
        return geometry_of(self._width.currentData() or "")

    def _on_geometry_picked(self, geometry: str) -> None:
        if self._geometry_held() != geometry:
            self._turn(geometry)
        self._show_geometry()
        self._changed()

    def _show_geometry(self) -> None:
        if self._geometry is None:
            return
        offered = self._options.sizes_under(self._model_today(), self._quality_today())
        self._geometry.show_geometry(self._geometry_held(), {geometry_of(size): size for size in offered.values()})

    def _quality_today(self) -> str:
        return self._options.quality_named_today(self._model_today(), self._quality.currentData() or "")

    def offer_what_the_site_allows(self) -> None:
        self._show_tokens_left()
        model = self._model_today()
        if not self._options.knows(model):
            return
        styles = self._options.styles_under(model)
        self._show_row(STYLE, bool(styles))
        if styles:
            _offer_holding(self._style, styles, self._style.currentData() or "")
        self._offer_qualities(model)
        self._offer_durations(model)
        self._offer_site_actions(model)
        self._offer_sizes(self._width.currentData() or "", self._height.currentData() or "")
        self._show_geometry()
        self._ask_for_prices()

    def _offer_site_actions(self, model: str) -> None:
        offered = (NO_SITE_ACTION, *self._options.actions_under(model))
        for key, dropdown in self._site_actions.items():
            held = dropdown.currentData() or NO_SITE_ACTION
            self._show_row(key, len(offered) > 1 or held != NO_SITE_ACTION)
            _offer_holding(dropdown, offered, held, shown_as=lambda each: each or NO_LORA)

    def _drop_site_actions_not_under(self, model: str) -> None:
        offered = (NO_SITE_ACTION, *self._options.actions_under(model))
        for dropdown in self._site_actions.values():
            if (dropdown.currentData() or NO_SITE_ACTION) not in offered:
                _offer(dropdown, [(each or NO_LORA, each) for each in offered], 0)

    def _offer_qualities(self, model: str) -> None:
        held = self._quality.currentData() or ""
        today = self._options.quality_named_today(model, held)
        _offer_holding(self._quality, self._options.qualities_under(model), today,
                       kept_as=lambda each: self._quality_kept_for(model, each, held),
                       shown_as=lambda each: self._as_offered(model, each))

    def _quality_kept_for(self, model: str, named_today: str, held: str) -> str:
        today = self._options.quality_named_today
        return next((old for old in (self._recorded_quality, held)
                     if old and today(model, old) == named_today), named_today)

    def _as_offered(self, model: str, quality: str) -> str:
        size = _words_of(size_of(self._options.size_under(model, quality, self._geometry_held())))
        shown = f"{quality} ({size})" if size else quality
        cost = self._prices.costs(model, self._duration_shown()).get(quality)
        return shown if cost is None else f"{shown}, {_as_a_cost(cost)}"

    def _show_tokens_left(self) -> None:
        if self._tokens_left is None:
            return
        left = self._prices.tokens_left()
        self._tokens_left.setText("" if left is None else f"of {left:,} left")
        self._tokens_left.setVisible(left is not None)

    def _duration_shown(self) -> str:
        return self._duration.currentText() if self._duration is not None else ""

    def _offer_durations(self, model: str) -> None:
        if self._duration is None:
            return
        offered = self._options.durations_under(model)
        self._show_row(DURATION, bool(offered))
        if offered:
            shortest = self._options.durations[0]
            _offer_holding(self._duration, offered, self._duration.currentData() or shortest,
                           kept_as=lambda each: "" if each == shortest else each)

    def _offer_sizes(self, resolution: str, geometry: str) -> None:
        allowed = self._options.sizes_under(self._model_today(), self._quality.currentData() or "")
        pairs = list(allowed.items())
        if not (geometry or resolution):
            if not pairs:
                return
        elif (geometry, resolution) not in pairs:
            pairs.append((geometry, resolution))
        chosen = pairs.index((geometry, resolution))
        sizes = [size_of(kept) for _geometry, kept in pairs]
        _offer(self._width, [(str(size[0]) if size else kept, kept)
                             for size, (_geometry, kept) in zip(sizes, pairs, strict=True)], chosen)
        _offer(self._height, [(str(size[1]) if size else geometry, geometry)
                              for size, (geometry, _kept) in zip(sizes, pairs, strict=True)], chosen)

    def _on_model_picked(self, row: int) -> None:
        picked = self._model.itemText(row)
        is_the_recorded_one = (not self._recorded_as_named_today
                               and self._options.named_today(self._recorded_model) == picked)
        if is_the_recorded_one or not self._named_as_today:
            self._name_models_as(not is_the_recorded_one,
                                 self._recorded_model if is_the_recorded_one else picked)
        self._follow_the_model_and_quality()

    def _follow_the_model_and_quality(self) -> None:
        model = self._model_today()
        styles = self._options.styles_under(model)
        if styles and (self._style.currentData() or "") not in styles:
            _offer(self._style, [(style, style) for style in styles], 0)
        qualities = self._options.qualities_under(model)
        if qualities and self._options.quality_named_today(
                model, self._quality.currentData() or "") not in qualities:
            _offer(self._quality, [(self._as_offered(model, quality), quality)
                                   for quality in qualities], 0)
        if self._duration is not None and (
                self._duration.currentText() not in self._options.durations_under(model)):
            self._duration.setCurrentIndex(-1)
        self._drop_site_actions_not_under(model)
        allowed = self._options.sizes_under(model, self._quality.currentData() or "")
        if allowed:
            geometry = self._height.currentData() or ""
            if geometry not in allowed:
                geometry = next((s for s, kept in allowed.items() if geometry_of(kept) == self._geometry_held()),
                             next(iter(allowed)))
            self._offer_sizes(allowed[geometry], geometry)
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
