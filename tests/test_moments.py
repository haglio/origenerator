from __future__ import annotations

import pytest

from origenerator.media import MediaType
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.moments import moments_a_second
from origenerator.workflows.parts import part_a_node_makes

_SECONDS_A_MOMENT_COVERS = {16.0: 4 / 16, 24.0: {"ltx": 8 / 24, "minimax": 17 / 5 / 24}}


def _expected(workflow) -> float:
    covers = _SECONDS_A_MOMENT_COVERS[workflow.native_fps]
    if isinstance(covers, dict):
        covers = next(seconds for family, seconds in covers.items() if workflow.name.startswith(family))
    return 1 / covers


_VIDEO_WORKFLOWS = pytest.mark.parametrize("workflow", [
    wf for wf in WORKFLOW_REGISTRY.values() if wf.output_type == MediaType.VIDEO], ids=lambda wf: wf.name)


@_VIDEO_WORKFLOWS
def test_every_video_workflow_is_previewed_at_the_speed_its_video_plays(workflow):
    params = {**workflow.default_params(), "input_image": "alpha.png", "driving_video": "beta.mp4"}

    assert moments_a_second(workflow.build_api_payload(params)) == pytest.approx(_expected(workflow))


@_VIDEO_WORKFLOWS
def test_every_sampler_of_a_video_made_in_parts_says_which_part_it_makes(workflow):
    parts = len(workflow.segment_lengths(workflow.default_params()["frame_count"] * 4))
    params = {**workflow.default_params(), "input_image": "alpha.png", "driving_video": "beta.mp4",
              "frame_count": workflow.default_params()["frame_count"] * 4}

    payload = workflow.build_api_payload(params)
    samplers = [node_id for node_id, node in payload.items() if "latent_image" in node["inputs"]]

    assert {part_a_node_makes(node_id) for node_id in samplers} == set(range(parts))
