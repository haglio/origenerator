from __future__ import annotations

import json
from pathlib import Path

from origenerator import evolver_agreement
from origenerator.evolver_export import PARTIAL_MARKER


def _evolver(root: Path, *, marker=PARTIAL_MARKER) -> Path:
    checkout = root / "evolver"
    checkout.mkdir(parents=True, exist_ok=True)
    (checkout / "evolver_contract.json").write_text(json.dumps({
        "partial_marker": marker,
    }), encoding="utf-8")
    return checkout


class TestWhenEvolverIsBeside:
    def test_one_marker_on_both_sides_is_nothing_to_say(self, tmp_path: Path):
        checkout = _evolver(tmp_path)

        assert evolver_agreement.disagreements(checkout) == ()

    def test_a_marker_that_moved_is_a_half_written_clip_ingested(self, tmp_path: Path):
        checkout = _evolver(tmp_path, marker=".writing.")

        said = evolver_agreement.disagreements(checkout)

        assert len(said) == 1
        assert ".writing." in said[0]
        assert ".partial." in said[0]


class TestWhenThereIsNoEvolver:
    def test_no_checkout_beside_this_one_is_not_a_disagreement(self, tmp_path: Path):
        assert evolver_agreement.disagreements(tmp_path / "evolver") == ()

    def test_a_checkout_with_no_published_document_says_nothing(self, tmp_path: Path):
        bare = tmp_path / "evolver"
        bare.mkdir()

        assert evolver_agreement.disagreements(bare) == ()

    def test_an_unreadable_document_is_reported_rather_than_raised(self, tmp_path: Path):
        checkout = _evolver(tmp_path)
        (checkout / "evolver_contract.json").write_text("{not json", encoding="utf-8")

        said = evolver_agreement.disagreements(checkout)

        assert len(said) == 1
        assert "evolver_contract.json" in said[0]
