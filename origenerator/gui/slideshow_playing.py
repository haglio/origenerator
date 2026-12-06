from __future__ import annotations

from dataclasses import dataclass

from origenerator.gui.frame_files import FrameFiles


@dataclass(frozen=True)
class Playing:
    items: object
    start: object = None
    shuffle: object = None
    hud: object = None
    actions: object = None
    versions: object = None
    opening: object = None
    locked: bool = False


@dataclass(frozen=True)
class Seat:
    orientation: str
    channel: object
    frames: FrameFiles


@dataclass(frozen=True)
class Hosting:
    clip_seconds: object = None
    messages: object = None
    shown: object = None
    clock: object = None


NO_HOSTING = Hosting()
