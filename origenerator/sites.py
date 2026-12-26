from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from app_support import haglio_settings
from app_support.gallery_records import IMAGE, VIDEO, recorded_block
from app_support.site_pages import page_address
from shared_ui.geometry import LANDSCAPE, PORTRAIT, geometry_of_size

from origenerator.media import MediaType
from origenerator.one_look import once_a_look

SETTING = "site_pages"
NAMED_AS_TODAY = "site_names_as_of_today"
DURATION = "duration"
SITE_ACTIONS = ("site_action_1", "site_action_2")
SQUARE = "square"
GEOMETRIES = (PORTRAIT, SQUARE, LANDSCAPE)
VIDEO_FROM_AN_IMAGE = "video_from_image"
_NAME_OF_WHAT_A_SITE_MADE = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)


def size_of(resolution: str) -> tuple[int, int] | None:
    width, _, height = str(resolution).partition("x")
    return (int(width), int(height)) if width.isdigit() and height.isdigit() else None


def seconds_of(duration: str) -> float:
    number = str(duration).split(" ", 1)[0]
    return float(number) if number.replace(".", "", 1).isdigit() else 0.0


def geometry_of(resolution: str) -> str | None:
    size = size_of(resolution)
    if size is None:
        return None
    return SQUARE if size[0] == size[1] else geometry_of_size(*size)


@once_a_look
def _pages_of(site: str) -> dict:
    try:
        pages = haglio_settings.value(SETTING, site)
    except haglio_settings.MissingSetting:
        return {}
    return pages if isinstance(pages, dict) else {}


def options_setting(made: MediaType, *, from_an_image: bool = False) -> str:
    return f"{VIDEO_FROM_AN_IMAGE}_options" if from_an_image else f"{made}_options"


def makes(site: str, made: MediaType) -> bool:
    return bool(_pages_of(site).get(made))


def makes_videos_from_images(site: str) -> bool:
    return (makes(site, MediaType.IMAGE) and bool(_pages_of(site).get(VIDEO_FROM_AN_IMAGE))
            and options_for(site, MediaType.VIDEO, from_an_image=True) is not None)


@dataclass(frozen=True)
class SiteOptions:
    told: dict

    @property
    def models(self) -> tuple[str, ...]:
        return tuple(self.told.get("models", {}))

    @property
    def qualities(self) -> tuple[str, ...]:
        return tuple(self.told.get("quality", ()))

    @property
    def creativities(self) -> tuple[str, ...]:
        return tuple(self.told.get("creativity", ()))

    def qualities_under(self, model: str) -> tuple[str, ...]:
        if not self.knows(model):
            return self.qualities
        named = self.told.get("models", {}).get(model, {}).get("sizes")
        return tuple(quality for quality in self.qualities
                     if quality in self.told.get("sizes", {}).get(named, {}))

    def durations_under(self, model: str) -> tuple[str, ...]:
        return tuple(self.told.get("durations", {}).get(model, ()))

    @property
    def durations(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(each for under in self.told.get("durations", {}).values()
                                   for each in under))

    def duration_nearest(self, seconds: float) -> str:
        return min(self.durations, key=lambda each: abs(seconds_of(each) - seconds), default="")

    def knows(self, model: str) -> bool:
        return model in self.told.get("models", {})

    def styles_under(self, model: str) -> tuple[str, ...]:
        named = self.told.get("models", {}).get(model, {}).get("styles")
        return tuple(self.told.get("styles", {}).get(named, ()))

    def sizes_under(self, model: str, quality: str) -> dict[str, str]:
        named = self.told.get("models", {}).get(model, {}).get("sizes")
        return dict(self.told.get("sizes", {}).get(named, {}).get(quality, {}))

    def size_under(self, model: str, quality: str, geometry: str | None) -> str:
        return next((size for size in self.sizes_under(model, quality).values()
                     if geometry_of(size) == geometry), "")

    @property
    def geometries(self) -> tuple[str, ...]:
        offered = {geometry_of(size) for named in self.told.get("sizes", {}).values()
                   for sizes in named.values() for size in sizes.values()}
        return tuple(geometry for geometry in GEOMETRIES if geometry in offered)

    def actions_under(self, model: str) -> tuple[str, ...]:
        return tuple(self.told.get("actions", {}).get(model, ()))

    def action_named_today(self, action: str) -> str:
        return self.told.get("renamed_actions", {}).get(action, action)

    def named_today(self, model: str) -> str:
        return self.told.get("renamed_models", {}).get(model, model)

    def as_named_today(self, params: dict) -> dict:
        if params.get(NAMED_AS_TODAY) or "model" not in params:
            return params
        return {**params, "model": self.named_today(str(params["model"]))}

    def quality_named_today(self, model: str, quality: str) -> str:
        named = self.told.get("models", {}).get(model, {}).get("sizes")
        return self.told.get("renamed_qualities", {}).get(named, {}).get(quality, quality)

    def as_its_form_takes(self, params: dict) -> dict:
        today = self.as_named_today(params)
        model = str(today.get("model") or "")
        if "quality" in today:
            today = {**today, "quality": self.quality_named_today(model, str(today["quality"] or ""))}
        if self.knows(model) and not self.styles_under(model):
            return {key: value for key, value in today.items() if key != "style"}
        return today

    def geometry_offered(self, params: dict) -> str:
        geometry, resolution = str(params.get("aspect_ratio") or ""), str(params.get("resolution") or "")
        offered = self.sizes_under(str(params.get("model") or ""), str(params.get("quality") or ""))
        if not offered or geometry in offered:
            return geometry
        return next((each for each, size in offered.items() if geometry_of(size) == geometry_of(resolution)),
                    geometry)

    def duration_asked(self, params: dict) -> str:
        offered = self.durations_under(str(params.get("model") or ""))
        return str(params.get(DURATION) or (offered[0] if offered else ""))


def options_for(site: str, made: MediaType, *, from_an_image: bool = False) -> SiteOptions | None:
    pages = _pages_of(site)
    told = pages.get(options_setting(made, from_an_image=from_an_image))
    return SiteOptions(told) if isinstance(told, dict) and pages.get(made) else None


def address_pricing(site: str, made: MediaType, model: str, quality: str, duration: str = "") -> str:
    return address_asking_for(site, made, {"model": model, "quality": quality, DURATION: duration},
                              submit=False)


def address_asking_for(site: str, made: MediaType, params: dict, *,
                       from_an_image: bool = False, submit: bool = True) -> str:
    pages = _pages_of(site)
    options = options_for(site, made, from_an_image=from_an_image)
    asked = options.as_its_form_takes(params) if options is not None else params
    block = recorded_block(asked, made)
    if made == MediaType.VIDEO:
        block = {**block, **_naming_its_site_actions(asked)}
        record = {"video": block if options is None else {
            **block, DURATION: options.duration_asked(asked),
            "aspect_ratio": "" if from_an_image else options.geometry_offered(asked)}}
    else:
        record = {"source_image": block}
    return page_address(record, image_page=pages.get(IMAGE, ""), video_page=pages.get(VIDEO, ""),
                        submit=submit)


def asking_for_a_video_from(site: str, image_made_at: str, params: dict) -> tuple[str, str] | None:
    named = _NAME_OF_WHAT_A_SITE_MADE.search(image_made_at)
    if named is None:
        return None
    _page, _, asked = address_asking_for(site, MediaType.VIDEO, params, from_an_image=True).partition("#")
    return _pages_of(site)[VIDEO_FROM_AN_IMAGE].format(image=named.group(0)), asked


def site_actions_said_by(recorded: str | None,
                         named_today: Callable[[str], str] = str) -> dict[str, str]:
    said = {named_today(part.strip()) for part in (recorded or "").split(",") if part.strip()}
    return dict(zip(SITE_ACTIONS, sorted(said - {""}), strict=False))


def site_actions_joined(params: dict) -> str | None:
    return ", ".join(site_actions_said_by(
        ",".join(str(params.get(key) or "") for key in SITE_ACTIONS)).values()) or None


def without_site_actions(params: dict) -> dict:
    return {key: value for key, value in params.items() if key not in SITE_ACTIONS}


def filed_by_its_site_actions(params: dict) -> dict:
    return {**without_site_actions(params), **site_actions_said_by(site_actions_joined(params))}


def _naming_its_site_actions(params: dict) -> dict:
    joined = site_actions_joined(params)
    return {"action": joined} if joined else {}
