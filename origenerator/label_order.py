from __future__ import annotations


def label_order(label: str) -> tuple[bool, str]:
    return label.startswith("("), label.casefold()
