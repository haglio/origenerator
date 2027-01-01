from __future__ import annotations

import io

from PIL import Image

from origenerator.workflows.moments import WAN_MOMENTS_A_SECOND

_MOMENT_MARK = (1).to_bytes(4, "big")
_MARK_AT, _MOMENT_AT, _IMAGE_AT = slice(8, 12), slice(12, 16), 32
_WEBP_ANIMATION_AT = slice(30, 34)
_QUALITY = 80
_THE_LAST_PARTS_FINAL_FRAME = 0


class MovingPreview:
    def __init__(self) -> None:
        self._job = ""
        self._parts: dict[int, dict[int, bytes]] = {}
        self.begins(WAN_MOMENTS_A_SECOND)

    def begins(self, moments_a_second: float, *, job: str = "", part: int = 0) -> None:
        self._moments_a_second = moments_a_second
        earlier = self._parts if job == self._job else {}
        self._job = job
        self._images: dict[int, bytes] = {}
        self._parts = {at: made for at, made in earlier.items() if at < part} | {part: self._images}
        self._fresh = False

    def take(self, message: bytes) -> bool:
        if message[_MARK_AT] != _MOMENT_MARK:
            return False
        self._images[int.from_bytes(message[_MOMENT_AT], "big")] = message[_IMAGE_AT:]
        self._fresh = True
        return True

    def taken_this_step(self) -> bytes | None:
        if not self._fresh:
            return None
        self._fresh = False
        first, *rest = [Image.open(io.BytesIO(image)) for image in self._every_moment_once()]
        made = io.BytesIO()
        first.save(made, "WEBP", save_all=True, loop=0, method=0, quality=_QUALITY,
                   append_images=[image if image.size == first.size else image.resize(first.size)
                                  for image in rest],
                   duration=round(1000 / self._moments_a_second))
        return made.getvalue()

    def _every_moment_once(self) -> list[bytes]:
        opening_part = min(self._parts)
        return [image for part, images in sorted(self._parts.items())
                for moment, image in sorted(images.items())
                if part == opening_part or moment != _THE_LAST_PARTS_FINAL_FRAME]


def moves(frame: bytes) -> bool:
    return frame[_WEBP_ANIMATION_AT] == b"ANIM"
