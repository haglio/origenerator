from __future__ import annotations

import logging
import os
import shutil
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from app_support import library_layout, library_trash
from app_support.file_channel import retried_while_held

from origenerator.file_numbers import NUMBERED, next_number, numbered

logger = logging.getLogger(__name__)


def nothing_noted(*_files: Path) -> None:
    pass


_MOVE_ATTEMPTS = 12
_MOVE_RETRY_DELAY = 0.15


@dataclass
class TrashedBatch:
    moves: list[tuple[Path, Path]]
    subdir: Path | None
    out_of_play: list[tuple[Path, Path]] = field(default_factory=list)

    def restore(self) -> dict[str, str]:
        renamed = self._renamed_where_taken()
        for original, trashed in self.moves:
            _out_of_the_trash(trashed, renamed.get(original, original))
        self._discard_subdir()
        for original, held in self.out_of_play:
            if held.is_file() and not original.exists():
                _out_of_the_trash(held, original)
        return {original.name: back.name for original, back in renamed.items()}

    def _renamed_where_taken(self) -> dict[Path, Path]:
        families: dict[tuple[str, str], list[tuple[Path, Path]]] = defaultdict(list)
        for original, trashed in self.moves:
            if match := NUMBERED.match(original.name):
                families[(match["stem"], match["counter"])].append((original, trashed))
        held = Trash(self.subdir.parent).held_names() if self.subdir is not None else set()
        renamed: dict[Path, Path] = {}
        for (stem, _counter), family in families.items():
            if not any(original.exists() and original != trashed for original, trashed in family):
                continue
            number = next_number(stem, {original.parent for original, _ in family}, held)
            renamed.update({original: original.with_name(numbered(original.name, stem, number))
                            for original, _ in family})
        return renamed

    def purge(self) -> None:
        for trashed in self.trashed_files():
            if library_trash.where_it_was(trashed) is not None:
                library_trash.delete_for_good(trashed)
        if self.subdir is not None:
            shutil.rmtree(self.subdir, ignore_errors=True)

    def empty(self, *, keeping: Path | None) -> None:
        for _original, trashed in self.moves:
            if trashed == keeping:
                continue
            if library_trash.where_it_was(trashed) is None:
                trashed.unlink(missing_ok=True)
            else:
                library_trash.delete_for_good(trashed)

    def trashed_files(self) -> list[Path]:
        return [trashed for _original, trashed in self.moves]

    def waiting_out_of_play(self) -> list[Path]:

        return [held for _played, held in self.out_of_play]

    def holding(self, original: Path) -> Path | None:
        return next((trashed for was, trashed in self.moves if was == Path(original)), None)

    def record(self) -> dict:
        played = {_OUT_OF_PLAY: _as_recorded(self.out_of_play)} if self.out_of_play else {}
        return {
            "moves": _as_recorded(self.moves),
            "subdir": str(self.subdir) if self.subdir is not None else None,
            **played,
        }

    @classmethod
    def from_record(cls, record: dict) -> TrashedBatch:
        subdir = (record or {}).get("subdir")
        return cls(
            moves=_as_read((record or {}).get("moves")),
            subdir=Path(subdir) if subdir else None,
            out_of_play=_as_read((record or {}).get(_OUT_OF_PLAY)),
        )

    def _discard_subdir(self) -> None:
        if self.subdir is not None and self.subdir.exists():
            shutil.rmtree(self.subdir, ignore_errors=True)


class Trash:
    def __init__(self, root: Path, *, library: Path | None = None):
        self.root = Path(root)
        self._library = library

    @classmethod
    def of(cls, places) -> Trash:
        return cls(places.trash, library=places.library)

    def store(self, paths) -> TrashedBatch:
        paths = [Path(p) for p in paths]
        if not paths:
            return TrashedBatch(moves=[], subdir=None)
        subdir = self.root / uuid.uuid4().hex
        subdir.mkdir(parents=True, exist_ok=True)
        batch = TrashedBatch(moves=[], subdir=subdir)
        try:
            for i, path in enumerate(paths):
                batch.moves.append((path, _into_the_trash(path, subdir / _held_as(i, path.name))))
        except OSError:
            batch.restore()
            raise
        return batch

    def store_each(self, groups) -> list[TrashedBatch]:
        stored: list[TrashedBatch] = []
        try:
            stored.extend(self.store(paths) for paths in groups)
        except OSError:
            for batch in stored:
                batch.restore()
            raise
        return stored

    def held_names(self) -> set[str]:
        return ({_name_before(held) for batch in self._batches() for held in os.listdir(batch)}
                | self._names_in_the_library_s_trash())

    def _names_in_the_library_s_trash(self) -> set[str]:
        if self._library is None:
            return set()
        trash = Path(self._library, library_layout.ITEMS, library_layout.TRASH)
        return {name for kept_in in library_layout.everywhere_filed(trash)
                for _where, _folders, names in os.walk(kept_in) for name in names}

    def purge_orphans(self, keep, *, worked_on: Callable[..., None] = nothing_noted) -> int:
        held = {_spelled_alike(path) for path in keep if path}
        orphans = [batch for batch in self._batches() if _spelled_alike(batch) not in held]
        for batch in orphans:
            worked_on(*(path for path in Path(batch).rglob("*") if path.is_file()))
            shutil.rmtree(batch, ignore_errors=True)
        return len(orphans)

    def _batches(self) -> list[str]:
        try:
            with os.scandir(self.root) as entries:
                return [entry.path for entry in entries if entry.is_dir()]
        except OSError:
            return []


def _into_the_trash(path: Path, held_by_the_app: Path) -> Path:
    filed = library_layout.place_filed_at(path)
    if filed is None or filed.stage == library_layout.INBOX:
        _move(path, held_by_the_app)
        return held_by_the_app
    if library_trash.where_it_was(path) is not None:
        return path
    return _while_held(lambda: library_trash.to_the_trash(path))


def _out_of_the_trash(trashed: Path, back: Path) -> None:
    if trashed == back:
        return
    if library_trash.where_it_was(trashed) == back:
        _while_held(lambda: library_trash.restore(trashed))
        return
    back.parent.mkdir(parents=True, exist_ok=True)
    _move(trashed, back)


def _spelled_alike(path) -> str:
    return os.path.normcase(os.path.abspath(path))


def take_out_of_play(video: Path) -> tuple[Path, Path]:
    return video, _while_held(lambda: library_trash.to_the_trash(video))


_OUT_OF_PLAY = "out_of_play"


def _as_recorded(moves: list[tuple[Path, Path]]) -> list[list[str]]:

    return [[str(was), str(now)] for was, now in moves]


def _as_read(recorded) -> list[tuple[Path, Path]]:
    return [(Path(was), Path(now)) for was, now in recorded or []]


def _held_as(index: int, name: str) -> str:
    return f"{index}_{name}"


def _name_before(held: str) -> str:
    return held.partition("_")[2]


def _move(src: Path, dest: Path) -> None:
    if os.path.lexists(dest):
        raise FileExistsError(f"Something else is at {dest} now")
    # Retry briefly: Qt's media backend closes a source on its own thread a beat after release, and Windows AV scanners or the indexer can lock any file
    try:
        _while_held(lambda: shutil.move(str(src), str(dest)))
    except OSError:
        if Path(src).exists():
            Path(dest).unlink(missing_ok=True)
        raise


def _while_held(move):
    return retried_while_held(move, attempts=_MOVE_ATTEMPTS, delay_s=_MOVE_RETRY_DELAY)
