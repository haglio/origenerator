from __future__ import annotations

from app_support.one_copy import ANOTHER_COPY_RUNS

from origenerator import another_copy
from origenerator.single_instance import Copies


def test_answers_that_another_copy_runs_while_one_holds_the_library(tmp_path):
    claim = Copies(tmp_path / "state").claim_the_library()
    try:
        answer = another_copy.main(copies=Copies(tmp_path / "state"))
    finally:
        claim.let_go()

    assert answer == ANOTHER_COPY_RUNS


def test_answers_that_none_runs_while_nobody_holds_the_library(tmp_path):
    assert another_copy.main(copies=Copies(tmp_path / "state")) == 0
