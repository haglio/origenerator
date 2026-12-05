from __future__ import annotations

import logging
import random
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

from funestra.radio import Radio, Tuner, radio_file_for, write_radio

from origenerator.config import RADIO_FOLDERS, RADIO_STATIONS
from origenerator.media import VIDEO_EXTS

logger = logging.getLogger(__name__)

FULL_LEVEL = 100


def find_videos(folders: Iterable[Path]) -> list[Path]:
    return sorted(
        path for folder in folders if folder.is_dir() for path in folder.rglob("*")
        if path.suffix.lower() in VIDEO_EXTS and path.is_file()
    )


def deal_stations(videos: Sequence[Path], count: int, *,
                  shuffle: Callable[[list], None] = random.shuffle) -> list[list[Path]]:
    if not videos:
        return []
    order = list(videos)
    shuffle(order)
    if len(order) >= count:
        return [order[station::count] for station in range(count)]
    return [order[station % len(order):] + order[:station % len(order)]
            for station in range(count)]


def _open_a_station(videos: Sequence[Path]):
    from funestra.mpv_engine import MpvStation  # noqa: PLC0415

    from origenerator.funestras_engine import offer_the_copy_beside_the_checkouts  # noqa: PLC0415

    offer_the_copy_beside_the_checkouts()
    return MpvStation.opened(videos)


class OrigeneratorRadio:
    def __init__(self, *, folders: Iterable[Path] = RADIO_FOLDERS, stations: int = RADIO_STATIONS,
                 open_station: Callable[[Sequence[Path]], object] = _open_a_station,
                 shuffle: Callable[[list], None] = random.shuffle) -> None:
        self._folders = tuple(folders)
        self._count = stations
        self._shuffle = shuffle
        self._stations = Radio(open_station, together=True)
        self._on = False
        self._frozen = False
        self._held_by: _HeldByASlideshow | None = None

    def start(self) -> None:
        if self._on:
            return
        videos = find_videos(self._folders)
        if not videos:
            logger.info("Origenerator Radio: no videos in its %d folders, staying silent", len(self._folders))
            return
        self._on = True
        dealt = deal_stations(videos, self._count, shuffle=self._shuffle)
        self._stations.take(dealt)
        self._tune()
        logger.info("Origenerator Radio: %d stations over %d videos", len(dealt), len(videos))

    def stop(self) -> None:
        self._on = False
        self._stations.close()

    def set_frozen(self, frozen: bool) -> None:
        self._frozen = frozen
        self._tune()

    def held_by_a_slideshow(self) -> Tuner:
        self._held_by = _HeldByASlideshow(self)
        return self._held_by

    def _heard_through(self, holder: _HeldByASlideshow, *, image: bool | None,
                       level: int | None, paused: bool) -> None:
        if holder is self._held_by:
            self._stations.tick(image=image, level=level, paused=paused or self._frozen)

    def _let_go_by(self, holder: _HeldByASlideshow) -> None:
        if holder is self._held_by:
            self._held_by = None
            self._tune()

    def _tune(self) -> None:
        if self._held_by is None:
            self._stations.tick(image=True, level=FULL_LEVEL, paused=self._frozen)


class _HeldByASlideshow:
    def __init__(self, radio: OrigeneratorRadio) -> None:
        self._radio = radio

    def tick(self, *, image: bool | None, level: int | None, paused: bool) -> None:
        self._radio._heard_through(self, image=image, level=level, paused=paused)

    def close(self) -> None:
        self._radio._let_go_by(self)


def deal_to_the_funestras(playlists: Mapping[str, Path], *, folders: Iterable[Path] = RADIO_FOLDERS,
                          stations: int = RADIO_STATIONS,
                          shuffle: Callable[[list], None] = random.shuffle) -> list[Path]:
    if not playlists:
        return []
    dealt = deal_stations(find_videos(folders), stations * len(playlists), shuffle=shuffle)
    written = []
    for index, playlist in enumerate(playlists.values()):
        path = radio_file_for(playlist)
        write_radio(path, dealt[index * stations:(index + 1) * stations])
        written.append(path)
    return written
