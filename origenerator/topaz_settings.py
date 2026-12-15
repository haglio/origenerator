from __future__ import annotations

import re
from pathlib import Path

from app_support import video_probe

_INTERPOLATION = re.compile(r"(?P<model>\S+) for (?P<fps>\d+) fps interpolation")
_UPSCALE = re.compile(r"(?P<model>\S+)(?: in (?P<mode>\w+) mode)?(?: with (?P<with>.+?))? for "
                      r"(?:(?P<factor>\S+) )?upscale(?: of the generated frames)?(?: (?P<toward>toward .+))?")
_NOTE = re.compile(r"(?P<said>.*?) \((?P<note>[^)]*)\)")
_SENTENCES = (
    (re.compile(r"Framerate changed to (?P<fps>\d+) using (?P<model>\S+)(?P<duplicates> replacing duplicate frames)?"),
     lambda found: [("Interpolation", f"{found['model']} to {found['fps']} fps"
                     + (", replacing duplicate frames" if found["duplicates"] else ""))]),
    (re.compile(r"Processed using (?P<model>\S+) replacing duplicate frames"),
     lambda found: [("Interpolation", f"{found['model']}, replacing duplicate frames")]),
    (re.compile(r"Enhanced using (?P<upscaler>[^;]+)(?:; (?P<settings>.*))?"),
     lambda found: [("Upscaler", found["upscaler"]),
                    *(_setting(part) for part in (found["settings"] or "").split("; ") if part)]),
    (re.compile(r"Changed resolution to (?P<size>\S+)"), lambda found: [("Scale", found["size"])]),
    (re.compile(r"(?P<factor>\S+) upscale"), lambda found: [("Scale", found["factor"])]),
)
_SETTING = re.compile(r"(?:and )?(?P<name>.+?)(?: at |: | )(?P<value>\S+)$")
_FIRST = ("Interpolation", "Upscaler", "Mode", "Scale")


def settings_rows(tag: str) -> list[tuple[str, str]]:
    tag = tag.strip().strip('"').strip()
    if not tag:
        return []
    return _from_its_window(tag) or _from_evolver(tag) or [("Topaz", tag)]


def settings_of(video: Path) -> list[tuple[str, str]]:
    return settings_rows(video_probe.WHILE_HE_WAITS.format_entries(Path(video), "format_tags=videoai"))


def _from_its_window(tag: str) -> list[tuple[str, str]] | None:
    rows = []
    for sentence in tag.removesuffix(".").split(". "):
        said = next(((read, found) for pattern, read in _SENTENCES
                     if (found := pattern.fullmatch(sentence)) is not None), None)
        if said is None:
            return None
        rows += said[0](said[1])
    return _in_order(rows)


def _from_evolver(tag: str) -> list[tuple[str, str]] | None:
    if not tag.startswith("Processed using "):
        return None
    work, _comma, also = tag.removeprefix("Processed using ").partition(", ")
    noted = _NOTE.fullmatch(work)
    if noted is not None:
        work, also = noted["said"], also or noted["note"]
    interpolation = upscale = None
    for part in work.split(" and "):
        interpolation = interpolation or _INTERPOLATION.fullmatch(part)
        upscale = upscale or _UPSCALE.fullmatch(part)
    if upscale is None and interpolation is None:
        return None
    rows = []
    if interpolation is not None:
        rows.append(("Interpolation", f"{interpolation['model']} to {interpolation['fps']} fps"))
    if upscale is not None:
        rows.append(("Upscaler", upscale["model"]))
        if upscale["mode"]:
            rows.append(("Mode", upscale["mode"]))
        rows.append(("Scale", upscale["toward"] or upscale["factor"] or ""))
        if upscale["with"]:
            rows.append(_setting(upscale["with"]))
    if also:
        rows.append(("Also", also[0].upper() + also[1:]))
    return rows


def _in_order(rows: list[tuple[str, str]]) -> list[tuple[str, str]]:
    first = [row for name in _FIRST for row in rows if row[0] == name]
    return first + [row for row in rows if row[0] not in _FIRST]


def _setting(said: str) -> tuple[str, str]:
    found = _SETTING.fullmatch(said.strip())
    if found is None:
        return ("Topaz", said)
    name = found["name"]
    return (name[0].upper() + name[1:], found["value"])
