"""Run: .venv/bin/python tests/test_wordcheck.py  (no models needed)"""
from coach.wordcheck import _variants, morphology_hint


def test_variants_undo_whisper_grammar_fixes():
    assert "sink" in _variants("sinks")      # "ship sink slowly" -> Whisper "sinks"
    assert "walk" in _variants("walked")
    assert _variants("walked")[0] == "walked"


def test_morphology_hints():
    assert "-s" in morphology_hint("books", "book")
    assert "-ed" in morphology_hint("play", "played")
    assert "walked" in morphology_hint("walks", "walked")
    assert morphology_hint("sank", "sink") is None   # different word, generic message


if __name__ == "__main__":
    test_variants_undo_whisper_grammar_fixes()
    test_morphology_hints()
    print("ok")
