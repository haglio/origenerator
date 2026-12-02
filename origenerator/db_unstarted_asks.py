from __future__ import annotations

import json

from origenerator.db_connection import Store


class UnstartedAskStore(Store):
    def record_unstarted(self, kind: str, asked: dict) -> int:
        with self._connect() as conn:
            return conn.execute(
                "INSERT INTO unstarted_asks (kind, asked_json) VALUES (?, ?)",
                (kind, json.dumps(asked)),
            ).lastrowid

    def forget_unstarted(self, number: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM unstarted_asks WHERE id = ?", (number,))

    def unstarted(self, kind: str) -> list[tuple[int, dict]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, asked_json FROM unstarted_asks WHERE kind = ? ORDER BY id", (kind,)
            ).fetchall()
        return [(row["id"], json.loads(row["asked_json"])) for row in rows]
