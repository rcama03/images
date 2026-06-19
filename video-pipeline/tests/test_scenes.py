"""Tests for scene splitting and time alignment (no external deps required)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vidgen.scenes import build_scenes, split_script  # noqa: E402
from vidgen.transcribe import Transcript, Word  # noqa: E402


def test_split_on_blank_lines():
    text = "First scene here.\n\nSecond scene here.\n\nThird one."
    chunks = split_script(text, max_words_per_scene=45)
    assert chunks == ["First scene here.", "Second scene here.", "Third one."]


def test_split_on_explicit_marker():
    text = "Alpha beta.\n---\nGamma delta."
    chunks = split_script(text, max_words_per_scene=45)
    assert chunks == ["Alpha beta.", "Gamma delta."]


def test_long_paragraph_splits_by_sentence():
    long = " ".join(f"word{i}" for i in range(30)) + ". " + " ".join(f"tok{i}" for i in range(30)) + "."
    chunks = split_script(long, max_words_per_scene=20)
    assert len(chunks) >= 2


def _fake_transcript(words_with_times):
    words = [Word(text=w, start=s, end=e) for w, s, e in words_with_times]
    return Transcript(words=words, segments=[], duration=words[-1].end, language="en")


def test_alignment_assigns_real_times():
    script = "hello world.\n\ngoodbye now."
    # Voice-over transcript reads the same words, with timestamps.
    transcript = _fake_transcript([
        ("hello", 0.0, 0.5),
        ("world", 0.5, 1.0),
        ("goodbye", 3.0, 3.5),
        ("now", 3.5, 4.0),
    ])
    scenes = build_scenes(script, transcript, max_words_per_scene=45, min_seconds_per_scene=0.1)
    assert len(scenes) == 2
    assert scenes[0].start == 0.0
    # second scene should begin around the "goodbye" timestamp
    assert 2.5 <= scenes[1].start <= 3.5
    # scenes are time-ordered and non-overlapping
    assert scenes[0].end <= scenes[1].start + 0.001


def test_proportional_fallback_when_no_match():
    script = "completely different text here.\n\nnothing matches at all here."
    transcript = _fake_transcript([
        ("xyz", 0.0, 1.0),
        ("qrs", 1.0, 2.0),
        ("lmn", 2.0, 6.0),
    ])
    scenes = build_scenes(script, transcript, max_words_per_scene=45, min_seconds_per_scene=0.1)
    assert len(scenes) == 2
    # falls back to spanning the full duration
    assert scenes[-1].end == transcript.duration


if __name__ == "__main__":
    import traceback

    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception:  # noqa: BLE001
                failures += 1
                print(f"FAIL {name}")
                traceback.print_exc()
    raise SystemExit(1 if failures else 0)
