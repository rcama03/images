"""Transcribe the voice-over into word-level timestamps using faster-whisper."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class Transcript:
    words: list[Word]
    segments: list[tuple[float, float, str]]  # (start, end, text) for subtitles
    duration: float
    language: str


def transcribe(
    audio_path: str,
    model_name: str = "base",
    language: str | None = None,
) -> Transcript:
    """Run Whisper and return word-level timing.

    Downloads the model on first use. Runs on CPU by default.
    """
    # Imported lazily so --dry-run and unit tests don't require the heavy dep.
    from faster_whisper import WhisperModel

    model = WhisperModel(model_name, device="auto", compute_type="default")

    segments_iter, info = model.transcribe(
        audio_path,
        language=language,
        word_timestamps=True,
        vad_filter=True,
    )

    words: list[Word] = []
    segments: list[tuple[float, float, str]] = []
    duration = 0.0

    for seg in segments_iter:
        seg_text = seg.text.strip()
        if seg_text:
            segments.append((seg.start, seg.end, seg_text))
        for w in seg.words or []:
            token = w.word.strip()
            if not token:
                continue
            words.append(Word(text=token, start=w.start, end=w.end))
            duration = max(duration, w.end)

    # Fall back to detected media duration if available.
    duration = max(duration, getattr(info, "duration", 0.0) or 0.0)

    return Transcript(
        words=words,
        segments=segments,
        duration=duration,
        language=getattr(info, "language", language or "unknown"),
    )
