from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app_support import library_layout
from app_support.video_names import SOUND_MARK, UPSCALE_SUFFIX

from origenerator.media import MediaType, media_type_from_filename
from origenerator.one_look import is_file, stat_of
from origenerator.reorganized_homes import enhanced_and_made_by_a_model


@dataclass(frozen=True)
class EvolverUpscales:
    by_stem: dict[str, Path]

    @classmethod
    def scan(cls, library: Path) -> EvolverUpscales:
        return cls({stem: path for path in enhanced_and_made_by_a_model(library, library_layout.ORIGENERATOR)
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


def original_stem(path) -> str | None:
    path = Path(path)
    filed = library_layout.place_filed_at(path)
    if filed is None or filed.stage != library_layout.ENHANCED or not path.stem.endswith(UPSCALE_SUFFIX):
        return None
    return path.stem.removesuffix(UPSCALE_SUFFIX)


def filed_at(upscale) -> datetime | None:
    try:
        upscaled = stat_of(upscale)
    except OSError:
        return None
    return datetime.fromtimestamp(getattr(upscaled, "st_birthtime", upscaled.st_mtime), UTC)
