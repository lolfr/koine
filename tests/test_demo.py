"""The static demo is built from the real dialects (patois/) with canned state:
it must pass the grammar guard, and an unreachable source must stay silent."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import render_demo  # noqa: E402
from validate import validate_stream  # noqa: E402


def test_demo_stream_passes_the_grammar_guard():
    cards, grammar = render_demo.build_cards()
    errs, _warns = validate_stream(cards, grammar)
    assert errs == []
    assert {c["source"] for c in cards} == {"infra", "self", "ai", "external"}


def test_unreachable_dialect_emits_nothing():
    cards, _ = render_demo.build_cards()
    ids = {c["id"] for c in cards}
    assert "infra.rnr.services" not in ids          # rnr-ops has no fixture -> silence
    assert "syncbox.tv" in ids                      # syncbox has one -> a card
