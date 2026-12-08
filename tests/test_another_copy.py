from __future__ import annotations

from app_support.one_copy import ANOTHER_COPY_RUNS

from origenerator import another_copy, app_link
from origenerator.single_instance import Copies


class Claim:
    def __init__(self) -> None:
        self.let_go_of = False

    def let_go(self) -> None:
        self.let_go_of = True


class HeldCopies:
    def __init__(self, *, he_ends_the_other: bool, closing: bool = False) -> None:
        self.claim = Claim() if he_ends_the_other else None
        self.closing = closing
        self.asked = 0

    def one_holds_the_library(self) -> bool:
        return True

    def one_is_closing(self) -> bool:
        return self.closing

    def claim_the_library_if_asked_to_end_the_other(self) -> Claim | None:
        self.asked += 1
        return self.claim


def test_with_the_library_free_the_launch_goes_on_without_asking(tmp_path):
    assert another_copy.main(copies=Copies(tmp_path / "state")) == 0


def test_once_he_keeps_the_other_copy_it_answers_that_it_runs_on():
    copies = HeldCopies(he_ends_the_other=False)

    assert (another_copy.main(copies=copies), copies.asked) == (ANOTHER_COPY_RUNS, 1)


def test_once_he_ends_the_other_copy_it_lets_the_library_go_for_origenerator_to_claim():
    copies = HeldCopies(he_ends_the_other=True)

    assert (another_copy.main(copies=copies), copies.claim.let_go_of) == (0, True)


def test_a_copy_already_closing_is_left_to_origenerator_to_wait_out():
    copies = HeldCopies(he_ends_the_other=False, closing=True)

    assert (another_copy.main(copies=copies), copies.asked) == (0, 0)


def test_a_launch_made_for_a_click_is_left_to_hand_the_click_over(monkeypatch):
    monkeypatch.setenv(app_link.CARRIED_IN, "1")
    copies = HeldCopies(he_ends_the_other=False)

    assert (another_copy.main(copies=copies), copies.asked) == (0, 0)
