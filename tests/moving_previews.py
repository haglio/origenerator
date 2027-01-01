from __future__ import annotations

import io
import struct

from PIL import Image

from origenerator.moving_preview import MovingPreview

_PREVIEW_EVENT = struct.pack(">I", 1)
_JPEG_FORMAT = struct.pack(">I", 1)


def jpeg_of(color, size=(6, 10)) -> bytes:
    made = io.BytesIO()
    Image.new("RGB", size, color).save(made, "JPEG")
    return made.getvalue()


def sent_at_a_moment(moment: int, jpeg: bytes) -> bytes:
    return (_PREVIEW_EVENT + _JPEG_FORMAT + struct.pack(">II", 1, moment)
            + struct.pack("16p", b"12") + jpeg)


def moving_frame(colors, *, moments_a_second: float = 4, size=(6, 10)) -> bytes:
    preview = MovingPreview()
    preview.begins(moments_a_second)
    for moment, color in enumerate(colors):
        preview.take(sent_at_a_moment(moment, jpeg_of(color, size)))
    return preview.taken_this_step()
