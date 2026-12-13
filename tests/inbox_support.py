from __future__ import annotations

from pathlib import Path

from origenerator import evolver_export


class InboxThatKeepsAList:
    def __init__(self, refuses: Exception | None = None) -> None:
        self.handed: list[Path] = []
        self._refuses = refuses

    def hand_over(self, video) -> Path:
        if self._refuses is not None:
            raise self._refuses
        self.handed.append(Path(video))
        return Path(video)


def handed_to_evolver(monkeypatch, *, refuses: Exception | None = None) -> list[Path]:
    inbox = InboxThatKeepsAList(refuses)
    monkeypatch.setattr(evolver_export.EvolverInbox, "hand_over", lambda _inbox, video: inbox.hand_over(video))
    return inbox.handed
