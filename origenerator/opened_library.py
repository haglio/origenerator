from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from origenerator.output_places import OutputFolders, OutputPlaces


@dataclass(frozen=True)
class Library:
    db: object
    client: object
    places: OutputPlaces
    thumb_dir: Path
    inbox: object
    in_flight: frozenset[str] | None = None


def reconnect_to_running_generations(library: Library, logger) -> None:
    from origenerator.inflight import reconcile_in_flight  # noqa: PLC0415

    try:
        reconcile_in_flight(library.db, library.client,
                            OutputFolders(library.places, library.thumb_dir), among=library.in_flight)
    except Exception as e:
        logger.warning("Reconcile of in-flight generations failed: %s", e)
