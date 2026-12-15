from __future__ import annotations

from pathlib import Path

from PIL import Image

_FRAMES_READ_RATHER_THAN_SOUGHT = 200


class VideoFrames:
    def __init__(self, path: Path):
        import cv2  # noqa: PLC0415 (heavy; only a video needs it)
        self._cv2 = cv2
        self._capture = cv2.VideoCapture(str(path))
        self.count = max(0, int(self._capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0))
        self.fps = float(self._capture.get(cv2.CAP_PROP_FPS) or 0.0)
        self._standing_at = 0

    def __enter__(self) -> VideoFrames:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        self._capture.release()

    def raw_frame_at(self, index: int):
        if not 0 <= index < self.count:
            return None
        if index < self._standing_at or index - self._standing_at > _FRAMES_READ_RATHER_THAN_SOUGHT:
            self._capture.set(self._cv2.CAP_PROP_POS_FRAMES, index)
            self._standing_at = index
        for _ in range(index - self._standing_at):
            self._capture.grab()
        read, frame = self._capture.read()
        self._standing_at = index + 1
        return frame if read else None

    def frame_at(self, index: int) -> Image.Image | None:
        frame = self.raw_frame_at(index)
        if frame is None:
            return None
        return Image.fromarray(self._cv2.cvtColor(frame, self._cv2.COLOR_BGR2RGB))
