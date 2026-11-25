from __future__ import annotations

from dataclasses import dataclass

from app_support import haglio_settings
from app_support.gallery_records import IMAGE, VIDEO, recorded_block
from app_support.site_pages import page_address

from origenerator.media import MediaType

SETTING = "site_pages"
IMAGE_OPTIONS = "image_options"
NAMED_AS_TODAY = "site_names_as_of_today"


def _pages_of(site: str) -> dict:
    try:
        pages = haglio_settings.value(SETTING, site)
    except haglio_settings.MissingSetting:
        return {}
    return pages if isinstance(pages, dict) else {}


def makes_images(site: str) -> bool:
    return bool(_pages_of(site).get(IMAGE))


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

    def knows(self, model: str) -> bool:
        return model in self.told.get("models", {})

    def styles_under(self, model: str) -> tuple[str, ...]:
        named = self.told.get("models", {}).get(model, {}).get("styles")
        return tuple(self.told.get("styles", {}).get(named, ()))

    def sizes_under(self, model: str, quality: str) -> dict[str, str]:
        named = self.told.get("models", {}).get(model, {}).get("sizes")
        return dict(self.told.get("sizes", {}).get(named, {}).get(quality, {}))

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


def image_options(site: str) -> SiteOptions | None:
    told = _pages_of(site).get(IMAGE_OPTIONS)
    return SiteOptions(told) if isinstance(told, dict) and makes_images(site) else None


def address_asking_for_an_image(site: str, params: dict) -> str:
    pages = _pages_of(site)
    options = image_options(site)
    asked = options.as_its_form_takes(params) if options is not None else params
    return page_address({"source_image": recorded_block(asked, MediaType.IMAGE)},
                        image_page=pages[IMAGE], video_page=pages.get(VIDEO, ""), submit=True)
