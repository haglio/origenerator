from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QComboBox

from origenerator.sites import NAMED_AS_TODAY, SiteOptions

MODEL, STYLE, QUALITY = "model", "style", "quality"
WIDTH_ROW, HEIGHT_ROW = "resolution", "aspect_ratio"


def size_of(resolution: str) -> tuple[int, int] | None:
    width, _, height = str(resolution).partition("x")
    return (int(width), int(height)) if width.isdigit() and height.isdigit() else None


def _lies_down(resolution: str) -> bool | None:
    size = size_of(resolution)
    return None if size is None or size[0] == size[1] else size[0] > size[1]


def _offer(dropdown: QComboBox, shown_and_kept: list[tuple[str, str]], chosen: int) -> None:
    offered = [(dropdown.itemText(row), dropdown.itemData(row)) for row in range(dropdown.count())]
    if offered == shown_and_kept and dropdown.currentIndex() == chosen:
        return
    with QSignalBlocker(dropdown):
        dropdown.clear()
        for shown, kept in shown_and_kept:
            dropdown.addItem(shown, kept)
        dropdown.setCurrentIndex(chosen)


class SiteDropdowns:
    def __init__(self, options: SiteOptions, dropdowns: dict[str, QComboBox],
                 show_row: Callable[[str, bool], None], changed: Callable[[], None]):
        self._options, self._show_row, self._changed = options, show_row, changed
        self._model, self._style, self._quality = (dropdowns[key] for key in (MODEL, STYLE, QUALITY))
        self._width, self._height = dropdowns[WIDTH_ROW], dropdowns[HEIGHT_ROW]
        self._named_as_today = True
        self._model.activated.connect(self._on_model_picked)
        self._quality.activated.connect(lambda _row: self._follow_the_model_and_quality())
        self._width.activated.connect(self._height.setCurrentIndex)
        self._height.activated.connect(self._width.setCurrentIndex)
        self.offer_what_the_site_allows()

    def filled(self, params: dict) -> None:
        if MODEL in params:
            self._name_models_as(bool(params.get(NAMED_AS_TODAY)), str(params[MODEL] or ""))
        self.offer_what_the_site_allows()

    def also_says(self) -> dict:
        return {NAMED_AS_TODAY: True} if self._named_as_today else {}

    def size(self) -> tuple[int, int] | None:
        return size_of(self._width.currentData() or "")

    def swap(self) -> None:
        lying = _lies_down(self._width.currentData() or "")
        for row in range(self._width.count()):
            other = _lies_down(self._width.itemData(row) or "")
            if lying is not None and other is not None and other != lying:
                self._width.setCurrentIndex(row)
                self._height.setCurrentIndex(row)
                return

    def offer_what_the_site_allows(self) -> None:
        model = self._model_today()
        if not self._options.knows(model):
            return
        styles = self._options.styles_under(model)
        self._show_row(STYLE, bool(styles))
        if styles:
            held = self._style.currentData() or ""
            offered = [*styles, *([] if held in styles else [held])]
            _offer(self._style, [(style, style) for style in offered], offered.index(held))
        self._offer_sizes(self._width.currentData() or "", self._height.currentData() or "")

    def _offer_sizes(self, resolution: str, shape: str) -> None:
        allowed = self._options.sizes_under(self._model_today(), self._quality.currentData() or "")
        if not allowed:
            return
        pairs = list(allowed.items())
        if (shape, resolution) not in pairs:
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
        allowed = self._options.sizes_under(model, self._quality.currentData() or "")
        if allowed:
            shape = self._height.currentData() or ""
            if shape not in allowed:
                lying = _lies_down(self._width.currentData() or "")
                shape = next((s for s, kept in allowed.items() if _lies_down(kept) == lying),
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
