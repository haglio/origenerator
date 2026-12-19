from __future__ import annotations

import pytest

from origenerator.gallery import ENHANCING_WORKFLOWS
from origenerator.gallery.labels import job_kind_label


@pytest.mark.parametrize("workflow_name", ENHANCING_WORKFLOWS)
def test_an_enhance_of_an_image_or_a_video_is_a_kind_of_job_of_its_own(workflow_name):
    assert job_kind_label(workflow_name) == "Enhance"


def test_a_workflow_this_build_does_not_have_registered_has_no_kind():
    assert job_kind_label("no_such_workflow") == ""
    assert job_kind_label(None) == ""
