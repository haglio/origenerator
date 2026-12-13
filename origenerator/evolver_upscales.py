from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app_support import library_layout
from app_support.video_names import SOUND_MARK, UPSCALE_SUFFIX

from origenerator.media import MediaType, media_type_from_filename
from origenerator.one_look import is_file, stat_of
from origenerator.reorganized_homes import enhanced_and_made_by_a_model

ORIENTATIONS = ("landscape", "portrait")


@dataclass(frozen=True)
class EvolverUpscales:
    by_stem: dict[str, Path]

    @classmethod
    def scan(cls, upscaled_dir, source: str) -> EvolverUpscales:
        return cls({stem: path for filed_under, path in filed_upscales(upscaled_dir)
                    if filed_under == source and (stem := original_stem(path)) is not None})

    @classmethod
    def of_the_library(cls, places, upscaled_dir, source: str) -> EvolverUpscales:
        if places.reorganized_library is not None:
            return cls.among_the_enhanced(places.reorganized_library, source)
        return cls.scan(upscaled_dir, source)

    @classmethod
    def among_the_enhanced(cls, library, source: str) -> EvolverUpscales:
        return cls({stem: path for path in enhanced_and_made_by_a_model(library, source)
                    if (stem := original_stem(path)) is not None})

    def upscale_of(self, video) -> Path | None:
        video = Path(video)
        return next(iter(self._made_from(video, [video.stem])), None)

    def upscales_with_or_without_sound(self, video) -> list[Path]:
        video = Path(video)
        silent = video.stem.removesuffix(SOUND_MARK)
        return self._made_from(video, [silent, silent + SOUND_MARK])

    def _made_from(self, video: Path, stems: list[str]) -> list[Path]:
        if media_type_from_filename(video.name) != MediaType.VIDEO:
            return []
        return [self.by_stem[stem] for stem in stems if stem in self.by_stem and is_file(self.by_stem[stem])]


def filed_upscales(upscaled_dir) -> list[tuple[str, Path]]:
    filed = []
    for orientation in ORIENTATIONS:
        folder = Path(upscaled_dir) / orientation
        sources = sorted(p for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else []
        for source in sources:
            filed.extend((source.name, path) for path in _filed_in(source))
    return filed


def filed_under(upscaled_dir, video) -> str | None:
    try:
        orientation, source, *_inside = Path(video).relative_to(upscaled_dir).parts
    except ValueError:
        return None
    return source if orientation in ORIENTATIONS and _inside else None


def _filed_in(source: Path) -> list[Path]:

    return sorted(source.iterdir())


def original_stem(path) -> str | None:
    path = Path(path)
    if not _is_filed_as_enhanced(path) or not path.stem.endswith(UPSCALE_SUFFIX):
        return None
    return path.stem.removesuffix(UPSCALE_SUFFIX)


def _is_filed_as_enhanced(path: Path) -> bool:
    filed = library_layout.place_filed_at(path)
    if filed is not None:
        return filed.stage == library_layout.ENHANCED
    return path.parent.parent.name in ORIENTATIONS


def filed_at(upscale) -> datetime | None:
    try:
        upscaled = stat_of(upscale)
    except OSError:
        return None
    return datetime.fromtimestamp(getattr(upscaled, "st_birthtime", upscaled.st_mtime), UTC)
