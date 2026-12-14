from __future__ import annotations

from types import MappingProxyType

from funestra.keys import ALT, CTRL, SHIFT, meaning
from PySide6.QtCore import Qt

KEYS_BY_THE_NAME_A_FUNESTRA_GIVES = MappingProxyType({
    "left": Qt.Key.Key_Left, "right": Qt.Key.Key_Right, "up": Qt.Key.Key_Up,
    "down": Qt.Key.Key_Down, "escape": Qt.Key.Key_Escape, "return": Qt.Key.Key_Return,
    "enter": Qt.Key.Key_Enter, "home": Qt.Key.Key_Home, "space": Qt.Key.Key_Space,
    ";": Qt.Key.Key_Semicolon, ",": Qt.Key.Key_Comma, ".": Qt.Key.Key_Period,
    "-": Qt.Key.Key_Minus, "=": Qt.Key.Key_Equal,
    **{letter: Qt.Key(ord(letter.upper())) for letter in "abcdefghijklmnopqrstuvwxyz"},
    **{digit: Qt.Key(ord(digit)) for digit in "0123456789"},
})
_NAME_OF = {key: name for name, key in KEYS_BY_THE_NAME_A_FUNESTRA_GIVES.items()}


def modifiers_held(event) -> dict[str, bool]:
    modifiers = event.modifiers()
    return {"shifted": bool(modifiers & Qt.KeyboardModifier.ShiftModifier),
            "ctrl": bool(modifiers & Qt.KeyboardModifier.ControlModifier),
            "alt": bool(modifiers & Qt.KeyboardModifier.AltModifier)}


def meaning_of(key, *, shifted: bool = False, ctrl: bool = False, alt: bool = False) -> str | None:
    name = _NAME_OF.get(key)
    held = [part for part, on in ((SHIFT, shifted), (CTRL, ctrl), (ALT, alt)) if on]
    return None if name is None else meaning(name, held)
