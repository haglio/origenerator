from __future__ import annotations


class RequestNotes:
    def __init__(self) -> None:
        self._being_said = ""
        self._being_worked_out = ""
        self._request = None

    @property
    def staying(self) -> str:
        return self._being_said or self._being_worked_out

    def dictating(self, note: str) -> None:
        self._being_said = note

    def working(self, note: str, request) -> None:
        self._being_worked_out, self._request = note, request

    def answered(self, request) -> None:
        if request is self._request:
            self._being_worked_out, self._request = "", None
