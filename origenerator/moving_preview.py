from __future__ import annotations

import io

from PIL import Image

_MOMENT_MARK = (1).to_bytes(4, "big")
_MARK_AT, _MOMENT_AT, _IMAGE_AT = slice(8, 12), slice(12, 16), 32
_USUAL_MOMENTS_A_SECOND = 4.0
_WEBP_ANIMATION_AT = slice(30, 34)
_QUALITY = 80


class MovingPreview:
    def __init__(self) -> None:
        self.begins(_USUAL_MOMENTS_A_SECOND)

    def begins(self, moments_a_second: float) -> None:
        self._moments_a_second = moments_a_second
        self._images: dict[int, bytes] = {}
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
        first, *rest = [Image.open(io.BytesIO(image)) for _at, image in sorted(self._images.items())]
        made = io.BytesIO()
        first.save(made, "WEBP", save_all=True, append_images=rest, loop=0, method=0,
                   quality=_QUALITY, duration=round(1000 / self._moments_a_second))
        return made.getvalue()


def moves(frame: bytes) -> bool:
    return frame[_WEBP_ANIMATION_AT] == b"ANIM"
