from __future__ import annotations

from dataclasses import dataclass

from app_support import haglio_settings
from app_support.gallery_records import IMAGE, VIDEO, recorded_block
from app_support.site_pages import page_address

from origenerator.media import MediaType

SETTING = "site_pages"
NAMED_AS_TODAY = "site_names_as_of_today"
DURATION = "duration"


def size_of(resolution: str) -> tuple[int, int] | None:
    width, _, height = str(resolution).partition("x")
    return (int(width), int(height)) if width.isdigit() and height.isdigit() else None


def seconds_of(duration: str) -> float:
    number = str(duration).split(" ", 1)[0]
    return float(number) if number.replace(".", "", 1).isdigit() else 0.0


def lies_down(resolution: str) -> bool | None:
    size = size_of(resolution)
    return None if size is None or size[0] == size[1] else size[0] > size[1]


def _pages_of(site: str) -> dict:
    try:
        pages = haglio_settings.value(SETTING, site)
    except haglio_settings.MissingSetting:
        return {}
    return pages if isinstance(pages, dict) else {}


def options_setting(made: MediaType) -> str:
    return f"{made}_options"


def makes(site: str, made: MediaType) -> bool:
    return bool(_pages_of(site).get(made))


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
        return tuple(quality for quality in self.qualities if self.sizes_under(model, quality))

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

    @property
    def one_size_each_way(self) -> bool:
        offered = [sizes for named in self.told.get("sizes", {}).values() for sizes in named.values()]
        return bool(offered) and all(
            sorted(lies_down(size) is True for size in sizes.values()) == [False, True]
            and None not in map(lies_down, sizes.values()) for sizes in offered)

    def named_today(self, model: str) -> str:
        return self.told.get("renamed_models", {}).get(model, model)

    def as_named_today(self, params: dict) -> dict:
        if params.get(NAMED_AS_TODAY) or "model" not in params:
            return params
        return {**params, "model": self.named_today(str(params["model"]))}

    def as_its_form_takes(self, params: dict) -> dict:
        today = self.as_named_today(params)
        model = str(today.get("model") or "")
        if self.knows(model) and not self.styles_under(model):
            return {key: value for key, value in today.items() if key != "style"}
        return today

    def shape_offered(self, params: dict) -> str:
        shape, resolution = str(params.get("aspect_ratio") or ""), str(params.get("resolution") or "")
        offered = self.sizes_under(str(params.get("model") or ""), str(params.get("quality") or ""))
        if not offered or shape in offered:
            return shape
        return next((each for each, size in offered.items() if lies_down(size) == lies_down(resolution)),
                    shape)

    def duration_asked(self, params: dict) -> str:
        offered = self.durations_under(str(params.get("model") or ""))
        return str(params.get(DURATION) or (offered[0] if offered else ""))


def options_for(site: str, made: MediaType) -> SiteOptions | None:
    told = _pages_of(site).get(options_setting(made))
    return SiteOptions(told) if isinstance(told, dict) and makes(site, made) else None


def address_asking_for(site: str, made: MediaType, params: dict) -> str:
    pages = _pages_of(site)
    options = options_for(site, made)
    asked = options.as_its_form_takes(params) if options is not None else params
    block = recorded_block(asked, made)
    if made == MediaType.VIDEO:
        record = {"video": block if options is None else {
            **block, "aspect_ratio": options.shape_offered(asked), DURATION: options.duration_asked(asked)}}
    else:
        record = {"source_image": block}
    return page_address(record, image_page=pages.get(IMAGE, ""), video_page=pages.get(VIDEO, ""),
                        submit=True)
