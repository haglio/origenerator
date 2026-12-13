from __future__ import annotations

from pathlib import Path

from origenerator.output_places import OutputPlaces


def places_in(folder, *, trash: Path | None = None) -> OutputPlaces:
    saves = Path(folder)
    return OutputPlaces(comfyui=saves, library=saves.with_name(f"{saves.name} library"), trash=trash)
