from __future__ import annotations

from collections import ChainMap, defaultdict
from collections.abc import Mapping

from origenerator import timing
from origenerator.gallery.output import is_in_progress


class JobRows:
    def __init__(self, rows: list[dict]):
        self.in_progress: list[dict] = []
        self._by_id: Mapping[str | None, dict] = {}
        self._ended: dict[str | None, list[dict]] = defaultdict(list)
        self._typical: dict[str, float | None] = {}
        by_id = {}
        for row in rows:
            by_id[row.get("prompt_id")] = row
            if is_in_progress(row):
                self.in_progress.append(row)
            else:
                self._ended[row.get("workflow_name")].append(row)
        self._by_id = by_id
        for workflow_name in {row.get("workflow_name") or "" for row in self.in_progress}:
            self.typical_seconds(workflow_name)

    def row_for(self, prompt_id: str | None) -> dict | None:
        return self._by_id.get(prompt_id)

    def holds_all(self, prompt_ids) -> bool:
        return all(prompt_id in self._by_id for prompt_id in prompt_ids)

    def typical_seconds(self, workflow_name: str) -> float | None:
        if workflow_name not in self._typical:
            self._typical[workflow_name] = timing.estimate_seconds(
                timing.recent_durations_among(self._ended.get(workflow_name, []), workflow_name))
        return self._typical[workflow_name]

    def with_fresh(self, fresh: dict[str, dict]) -> JobRows:
        listed = [fresh.get(row.get("prompt_id"), row) for row in self.in_progress]
        new = [row for prompt_id, row in fresh.items() if prompt_id not in self._by_id]
        return self._read_over(fresh, [row for row in listed + new if is_in_progress(row)])

    def with_in_flight(self, rows: list[dict]) -> JobRows:
        return self._read_over({row["prompt_id"]: row for row in rows}, rows)

    def _read_over(self, fresh: dict[str, dict], in_progress: list[dict]) -> JobRows:
        over = JobRows([])
        over.in_progress = in_progress
        over._by_id = ChainMap(fresh, self._by_id)
        over._ended, over._typical = self._ended, self._typical
        return over
