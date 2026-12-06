from __future__ import annotations

from dataclasses import dataclass, field

from funestra.hud_placement import HudCorner
from funestra.modes import read_mode

from origenerator.slideshow_buttons import HAS_THE_OSR2, HUD_CORNER


@dataclass
class HudPlaces:
    corners: dict[str, HudCorner] = field(default_factory=dict)
    minimized: dict[str, bool] = field(default_factory=dict)
    has_osr2: dict[str, bool] = field(default_factory=dict)


def place_of(places: HudPlaces, orientation: str) -> tuple[HudCorner, bool]:
    return (places.corners.get(orientation, HudCorner.UPPER_LEFT), places.minimized.get(orientation, False))


def has_the_osr2(places: HudPlaces, orientation: str) -> bool:
    return places.has_osr2.get(orientation, False)


def told(places: HudPlaces, orientation: str, action: str, argument: str) -> None:
    if action == HUD_CORNER:
        places.corners[orientation] = read_mode(HudCorner, argument, place_of(places, orientation)[0])
    elif action == HAS_THE_OSR2:
        places.has_osr2[orientation] = argument == "1"
    else:
        places.minimized[orientation] = argument == "1"


def moved(places: HudPlaces, orientation: str, direction: str) -> None:
    places.corners[orientation] = place_of(places, orientation)[0].toward(direction)


def collapsed(places: HudPlaces, orientation: str, minimized: bool) -> None:
    places.minimized[orientation] = minimized


def put_in(places: HudPlaces, orientation: str, corner: HudCorner) -> None:
    places.corners[orientation] = corner


def opened_in(places: HudPlaces, orientation: str, corner: HudCorner) -> None:
    places.corners[orientation] = corner
    places.minimized[orientation] = False


def as_saved(places: HudPlaces) -> dict:
    saved = {}
    for orientation in sorted(places.corners.keys() | places.minimized.keys()):
        corner, minimized = place_of(places, orientation)
        saved[orientation] = {"corner": corner, "minimized": minimized}
    return saved


def restore(places: HudPlaces, saved: object) -> None:
    for orientation, place in (saved.items() if isinstance(saved, dict) else ()):
        if isinstance(place, dict):
            places.corners[orientation] = read_mode(HudCorner, place.get("corner"), HudCorner.UPPER_LEFT)
            places.minimized[orientation] = place.get("minimized") is True
