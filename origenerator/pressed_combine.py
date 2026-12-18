from __future__ import annotations

from typing import NamedTuple

UNSTARTED_KIND = "combine"


class PressedCombine(NamedTuple):
    image_id: str
    video_id: str | None
    category: str
    intent: str
    checked: tuple[str, ...]

    def as_asked(self) -> dict:
        return {**self._asdict(), "checked": list(self.checked)}

    @classmethod
    def from_asked(cls, asked: dict) -> PressedCombine:
        kept = {name: asked[name] for name in cls._fields if name in asked}
        return cls(**{**kept, "checked": tuple(asked.get("checked") or ())})
