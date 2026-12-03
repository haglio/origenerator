from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QToolButton, QWidget
from shared_ui.flow_layout import FlowLayout
from shared_ui.icon_button import fill_square_with_icon
from shared_ui.spacing import BUTTON_GAP, BUTTON_GROUP_GAP, BUTTON_ROW_GAP, BUTTON_SIZE

from origenerator import ui_scale
from origenerator.gui import icons
from origenerator.gui.link_tip import LinkTip, link
from origenerator.gui.lit_buttons import lit_by_what_it_shows, lit_switch, tool_button
from origenerator.gui.widget_size import narrowest_on_fewest_rows

GROUP_TIP = "Group the selected folders into a collection of your own"
POPULATE_TIP = "Populate: repeatedly generate variations of this folder until toggled off"


def populate_elsewhere_tip(folders: int) -> str:
    where = "another folder" if folders == 1 else f"{folders} other folders"
    return (f"{POPULATE_TIP}<br>Populate is running in {where} · "
            f"{link('populate', 'Go to Populating')}")


class Button(NamedTuple):
    enabled: bool = True
    visible: bool = True
    tip: str = ""
    checked: bool | None = None


class OfferedPress:
    def __init__(self, offer: Callable[[], Button]):
        self._offer = offer

    def isHidden(self) -> bool:  # noqa: N802 -- read where a QToolButton's is
        return not self._offer().visible

    def isEnabled(self) -> bool:  # noqa: N802 -- read where a QToolButton's is
        return self._offer().enabled

    def toolTip(self) -> str:  # noqa: N802 -- read where a QToolButton's is
        return self._offer().tip


class ButtonStates(NamedTuple):
    back: Button
    forward: Button
    undo: Button
    redo: Button
    group: Button
    favorite: Button
    enhance: Button
    delete: Button
    slideshow: Button
    populate: Button
    populate_tip: str = ""


class ButtonHandlers(NamedTuple):
    go_back: Callable[[], None]
    go_forward: Callable[[], None]
    undo: Callable[[], None]
    redo: Callable[[], None]
    start_slideshow: Callable[[], None]
    toggle_populate: Callable[[bool], None]
    go_to_populating_folder: Callable[[str], None]
    favorite: Callable[[bool], None]
    enhance: Callable[[bool], None]
    group: Callable[[], None]
    delete: Callable[[], None]


class GalleryPaneButtons(QWidget):
    def __init__(self, handlers: ButtonHandlers, *, hosted: bool):
        super().__init__()
        policy = self.sizePolicy()
        policy.setHeightForWidth(True)  # Qt's column above gives it the rows it asks for only with this
        self.setSizePolicy(policy)
        self.back = tool_button(icons.back_icon(), "Back", handlers.go_back)
        self.forward = tool_button(icons.forward_icon(), "Forward", handlers.go_forward)
        self.undo = tool_button(icons.undo_icon(), "Undo", handlers.undo)
        self.redo = tool_button(icons.redo_icon(), "Redo", handlers.redo)
        self.slideshow = lit_by_what_it_shows(
            icons.slideshow_icon(), "Play this folder as a slideshow",
            handlers.start_slideshow)
        self.slideshow.hide()
        self.populate = lit_switch(
            icons.populate_icon(),
            POPULATE_TIP,
            handlers.toggle_populate,
        )
        self.populate_tip = LinkTip(self.populate)
        self.populate_tip.link_activated.connect(handlers.go_to_populating_folder)
        self.favorite = lit_switch(icons.star_switch_icon(), "Favorite", handlers.favorite)
        self.enhance = lit_switch(icons.enhance_icon(), "Enhance", handlers.enhance)
        self.group = tool_button(
            icons.custom_collection_icon(), GROUP_TIP, handlers.group)
        self.group.hide()
        self.delete = tool_button(icons.delete_icon(), "Delete", handlers.delete)
        layout = FlowLayout(self)
        self._groups: list[tuple[QToolButton, ...]] = []
        for listed in (
            (self.back, self.forward),
            (self.undo, self.redo),
            (self.group,),
            (self.favorite, self.enhance, self.delete),
            (self.slideshow, self.populate),
        ):
            layout.add_group(listed)
            self._groups.append(listed)
        self._draw_at_the_huds_scale(hosted=hosted)

    def sizeHint(self) -> QSize:
        wide = narrowest_on_fewest_rows(self)
        return QSize(wide, self.heightForWidth(wide))

    def _draw_at_the_huds_scale(self, *, hosted: bool) -> None:
        layout = self.layout()
        layout.setSpacing(ui_scale.landing_at_the_huds_scale(BUTTON_GAP, hosted=hosted))
        layout.set_row_spacing(ui_scale.landing_at_the_huds_scale(BUTTON_ROW_GAP, hosted=hosted))
        layout.set_group_spacing(ui_scale.landing_at_the_huds_scale(BUTTON_GROUP_GAP, hosted=hosted))
        square = ui_scale.landing_at_the_huds_scale(BUTTON_SIZE, hosted=hosted)
        for buttons in self._groups:
            for button in buttons:
                fill_square_with_icon(button, size=square)

    def become_hosted(self) -> None:
        self._draw_at_the_huds_scale(hosted=True)

    def become_standalone(self) -> None:
        self._draw_at_the_huds_scale(hosted=False)

    def apply(self, state: ButtonStates) -> None:
        for button, stands in (
            (self.back, state.back),
            (self.forward, state.forward),
            (self.undo, state.undo),
            (self.redo, state.redo),
            (self.group, state.group),
            (self.favorite, state.favorite),
            (self.enhance, state.enhance),
            (self.delete, state.delete),
            (self.slideshow, state.slideshow),
            (self.populate, state.populate),
        ):
            button.setEnabled(stands.enabled)
            button.setVisible(stands.visible)
            button.setToolTip(stands.tip)
            if stands.checked is not None and button.isChecked() != stands.checked:
                button.blockSignals(True)
                button.setChecked(stands.checked)
                button.blockSignals(False)
        self.populate_tip.set_html(state.populate_tip)
