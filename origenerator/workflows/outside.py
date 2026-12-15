from __future__ import annotations

import json
from enum import StrEnum

from app_support.gallery_records import PLACES

from origenerator import sites
from origenerator.display_names import shown_name
from origenerator.media import MediaType
from origenerator.stored_params import parse_params
from origenerator.workflows.base import ParamDef, ParamType, WorkflowTemplate

OUTSIDE_MODEL_KEYS = ("model",)
OUTSIDE_LORA_KEYS = ("style",)
START_IMAGE = "input_image"

class VideoKind(StrEnum):
    IMAGE_TO_VIDEO = "I2V"
    TEXT_TO_VIDEO = "T2V"


_PREFIXES = {
    (MediaType.VIDEO, None): "outside:",
    (MediaType.VIDEO, VideoKind.IMAGE_TO_VIDEO): "outside image-to-video:",
    (MediaType.VIDEO, VideoKind.TEXT_TO_VIDEO): "outside text-to-video:",
    (MediaType.IMAGE, None): "outside image:",
}


PUBLISHED_PREFIXES = (("video", (MediaType.VIDEO, None)),
                      ("image_to_video", (MediaType.VIDEO, VideoKind.IMAGE_TO_VIDEO)),
                      ("text_to_video", (MediaType.VIDEO, VideoKind.TEXT_TO_VIDEO)),
                      ("image", (MediaType.IMAGE, None)))


def published_prefixes() -> dict[str, str]:
    return {kind: _PREFIXES[made_and_kind] for kind, made_and_kind in PUBLISHED_PREFIXES}


def outside_workflow(source: str, made: MediaType = MediaType.VIDEO,
                     kind: VideoKind | None = None) -> str:
    return _PREFIXES[made, kind] + source


def outside_parts(workflow_name: str | None) -> tuple[str, MediaType, VideoKind | None] | None:
    for (made, kind), prefix in _PREFIXES.items():
        if workflow_name and workflow_name.startswith(prefix):
            return workflow_name.removeprefix(prefix), made, kind
    return None


def outside_source(workflow_name: str | None) -> str | None:
    parts = outside_parts(workflow_name)
    return parts[0] if parts is not None else None


_MADE_ON_THEIR_SITE = ((MediaType.IMAGE, None), (MediaType.VIDEO, VideoKind.TEXT_TO_VIDEO))
_WITH_A_SITES_OPTIONS = (*_MADE_ON_THEIR_SITE, (MediaType.VIDEO, VideoKind.IMAGE_TO_VIDEO))


MADE_ELSEWHERE_TIP = "Another site made this — Origenerator can't remake it"


class MadeElsewhereWorkflow(WorkflowTemplate):
    why_it_cannot_be_made_again = MADE_ELSEWHERE_TIP
    selectable = False
    generates_here = False
    output_node_id = ""

    def default_params(self) -> dict:
        return {pd.key: pd.default for pd in self.param_definitions()}

    def build_api_payload(self, params: dict) -> dict:
        raise NotImplementedError(f"{self.display_name} was not made here, and ComfyUI never runs it")


class OutsideWorkflow(MadeElsewhereWorkflow):
    version = "outside"
    model_keys = OUTSIDE_MODEL_KEYS
    lora_keys = OUTSIDE_LORA_KEYS
    keyed_only_when_on = (sites.DURATION,)

    def __init__(self, source: str, made: MediaType = MediaType.VIDEO,
                 kind: VideoKind | None = None):
        self.name = outside_workflow(source, made, kind)
        self.source = source
        self.output_type = made
        self.kind = kind
        if made == MediaType.VIDEO:
            self.loras_keyed_only_when_named = sites.SITE_ACTIONS
            self.lora_keys = sites.SITE_ACTIONS
            self.said_with_no_lora = "(no site action)"

    @property
    def display_name(self) -> str:
        site = shown_name(self.source)
        return f"{self.kind} {site}" if self.kind else site

    def param_definitions(self) -> list[ParamDef]:
        recorded = {*PLACES[self.output_type].values(), sites.DURATION, *self.lora_keys,
                    *((START_IMAGE,) if self.starts_from_an_image() else ())}
        return [pd for pd in (
            ParamDef("positive_prompt", "Positive prompt", ParamType.STR, "", multiline=True),
            ParamDef("negative_prompt", "Negative prompt", ParamType.STR, "", multiline=True),
            ParamDef(START_IMAGE, "Start image", ParamType.IMAGE, ""),
            ParamDef("seed", "Seed", ParamType.SEED, None),
            *self._settings_rows(),
            *(ParamDef(key, f"Site action {nth}", self._kind_of_a_setting_row, "", options=[])
              for nth, key in enumerate(sites.SITE_ACTIONS, start=1)),
        ) if pd.key in recorded]

    @property
    def _kind_of_a_setting_row(self) -> ParamType:
        return ParamType.STR if self.site_options is None else ParamType.DROPDOWN

    def as_filed(self, params: dict) -> dict:
        if self.output_type != MediaType.VIDEO:
            return params
        return sites.filed_by_its_site_actions(params)

    def _settings_rows(self) -> tuple[ParamDef, ...]:
        options = self.site_options
        if options is None:
            return (ParamDef("model", "Model", ParamType.STR, ""),
                    ParamDef("style", "LoRA", ParamType.STR, ""),
                    ParamDef("creativity", "Creativity", ParamType.STR, ""),
                    ParamDef("resolution", "Resolution", ParamType.STR, ""),
                    ParamDef("aspect_ratio", "Aspect ratio", ParamType.STR, ""),
                    ParamDef("quality", "Quality", ParamType.STR, ""))
        return (ParamDef("model", "Model", ParamType.DROPDOWN, "", options=list(options.models)),
                ParamDef("style", "Style", ParamType.DROPDOWN, "", options=[]),
                ParamDef("creativity", "Creativity", ParamType.DROPDOWN, "",
                         options=list(options.creativities)),
                ParamDef("resolution", "Width", ParamType.DROPDOWN, "", options=[]),
                ParamDef("aspect_ratio", "Height", ParamType.DROPDOWN, "", options=[]),
                ParamDef("quality", "Quality", ParamType.DROPDOWN, "",
                         options=list(options.qualities)),
                *((ParamDef(sites.DURATION, "Duration", ParamType.DROPDOWN, "", options=[]),)
                  if options.durations else ()))

    @property
    def site_options(self) -> sites.SiteOptions | None:
        if (self.output_type, self.kind) not in _WITH_A_SITES_OPTIONS:
            return None
        return sites.options_for(self.source, self.output_type,
                                 from_an_image=self.starts_from_an_image())

    @property
    def site_that_made_its_images(self) -> str | None:
        return self.source if self.output_type == MediaType.IMAGE else None

    @property
    def makes_on_its_site(self) -> bool:
        if self.starts_from_an_image():
            return sites.makes_videos_from_images(self.source)
        return ((self.output_type, self.kind) in _MADE_ON_THEIR_SITE
                and sites.makes(self.source, self.output_type))

    def filed_by(self, recorded: str | None, site_action: str | None) -> str | None:
        options = self.site_options
        site_actions = self._site_actions_said_by(site_action, options)
        if options is None and not site_actions:
            return recorded
        params = parse_params(recorded)
        return json.dumps({**(options.as_named_today(params) if options else params),
                           **site_actions})

    def _site_actions_said_by(self, site_action: str | None,
                              options: sites.SiteOptions | None) -> dict:
        if self.output_type != MediaType.VIDEO:
            return {}
        return sites.site_actions_said_by(
            site_action, options.action_named_today if options else str)

    def what_only_its_file_says(self, row: dict) -> dict:
        return {**self._duration_of(row),
                **self._site_actions_said_by(row.get("action"), self.site_options)}

    def _duration_of(self, row: dict) -> dict:
        options, seconds = self.site_options, row.get("video_seconds")
        if options is None or not options.durations or not seconds:
            return {}
        nearest = options.duration_nearest(seconds)
        return {} if nearest == options.durations[0] else {sites.DURATION: nearest}

    def pins_reused_seed(self) -> bool:
        return True

    def kept_apart_by(self, params: dict) -> dict:
        return {} if params.get("positive_prompt") else {START_IMAGE: params.get(START_IMAGE)}

    def starts_from_an_image(self) -> bool:
        return self.kind == VideoKind.IMAGE_TO_VIDEO
