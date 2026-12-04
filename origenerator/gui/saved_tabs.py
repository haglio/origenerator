from __future__ import annotations

from typing import NamedTuple

from origenerator.generation_config import ConfigSnapshot
from origenerator.media import ItemType
from origenerator.workflows import workflow_named


class SavedTab(NamedTuple):
    config: ConfigSnapshot
    launched_runs: list[str]
    layout: dict
    title: str | None = None
    mark: tuple[str | None, ItemType | None] = (None, None)
    entry: dict | None = None


def saved_entry(config: ConfigSnapshot, launched_runs: list[str], layout: dict, title: str,
                mark: tuple[str | None, ItemType | None]) -> dict:
    thumbnail, made = mark
    return {"config": config.to_dict(), "launched_runs": launched_runs, "layout": layout,
            "title": title, "mark": {"thumbnail": thumbnail, "made": made}}


def _mark_of(entry: dict) -> tuple[str | None, ItemType | None]:
    mark = entry.get("mark")
    if not isinstance(mark, dict):
        return None, None
    thumbnail, made = mark.get("thumbnail"), mark.get("made")
    return (thumbnail if isinstance(thumbnail, str) and thumbnail else None,
            ItemType(made) if made in set(ItemType) else None)


def parse_tabs_state(state) -> tuple[list[SavedTab], int]:
    if not isinstance(state, dict):
        return [], 0
    raw_tabs = state.get("tabs")
    restored = []
    for entry in raw_tabs if isinstance(raw_tabs, list) else []:
        if not isinstance(entry, dict):
            continue
        snapshot = ConfigSnapshot.from_dict(entry.get("config") or {})
        if workflow_named(snapshot.workflow_name) is None:
            continue
        launched = entry.get("launched_runs")
        layout = entry.get("layout")
        title = entry.get("title")
        restored.append(SavedTab(
            snapshot,
            [run for run in launched if isinstance(run, str) and run]
            if isinstance(launched, list) else [],
            layout if isinstance(layout, dict) else {},
            title if isinstance(title, str) and title else None,
            _mark_of(entry),
            entry,
        ))
    current = state.get("current", 0)
    return restored, current if isinstance(current, int) else 0
