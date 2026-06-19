"""Split the script into scenes and align each scene to a time range.

Timing comes from the voice-over transcript (word-level timestamps). The script
text is matched against the transcript with a sequence alignment so that each
scene gets the real start/end time of the narration that belongs to it. If
alignment quality is poor (e.g. the script and VO differ a lot), we fall back to
distributing scenes proportionally by word count across the audio duration.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher

from .transcribe import Transcript

_WORD_RE = re.compile(r"[a-z0-9']+")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


@dataclass
class Scene:
    index: int
    text: str
    start: float
    end: float

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def _normalize(token: str) -> str:
    m = _WORD_RE.findall(token.lower())
    return "".join(m)


def split_script(text: str, max_words_per_scene: int) -> list[str]:
    """Split raw script text into scene-sized chunks.

    Splits on explicit ``---`` lines, then blank lines (paragraphs), then by
    sentence if a chunk is still longer than ``max_words_per_scene``.
    """
    # Explicit breaks first.
    blocks: list[str] = []
    for part in re.split(r"(?m)^\s*---\s*$", text):
        blocks.extend(p for p in re.split(r"\n\s*\n", part))

    chunks: list[str] = []
    for block in blocks:
        block = " ".join(block.split())
        if not block:
            continue
        if len(block.split()) <= max_words_per_scene:
            chunks.append(block)
            continue
        # Too long: split by sentence, then greedily pack into chunks.
        sentences = [s.strip() for s in _SENTENCE_RE.split(block) if s.strip()]
        current: list[str] = []
        count = 0
        for sent in sentences:
            n = len(sent.split())
            if current and count + n > max_words_per_scene:
                chunks.append(" ".join(current))
                current, count = [], 0
            current.append(sent)
            count += n
        if current:
            chunks.append(" ".join(current))

    return chunks


def _aligned_times(
    script_tokens: list[str],
    trans_tokens: list[str],
    trans_words,
) -> dict[int, float]:
    """Map each script token index -> a timestamp, via sequence alignment.

    Only matched tokens get a direct timestamp; callers interpolate the rest.
    """
    matcher = SequenceMatcher(None, script_tokens, trans_tokens, autojunk=False)
    times: dict[int, float] = {}
    for a, b, size in matcher.get_matching_blocks():
        for k in range(size):
            si, ti = a + k, b + k
            times[si] = trans_words[ti].start
    return times


def build_scenes(
    script_text: str,
    transcript: Transcript,
    max_words_per_scene: int = 45,
    min_seconds_per_scene: float = 1.5,
) -> list[Scene]:
    """Produce time-aligned scenes from the script and the VO transcript."""
    chunks = split_script(script_text, max_words_per_scene)
    if not chunks:
        return []

    duration = transcript.duration or (
        transcript.words[-1].end if transcript.words else 0.0
    )

    # Build a flat list of script tokens, remembering which scene each belongs to.
    scene_of_token: list[int] = []
    script_tokens: list[str] = []
    for ci, chunk in enumerate(chunks):
        for raw in chunk.split():
            norm = _normalize(raw)
            if norm:
                script_tokens.append(norm)
                scene_of_token.append(ci)

    trans_tokens = [_normalize(w.text) for w in transcript.words]
    have_timing = bool(trans_tokens) and bool(script_tokens)

    token_time: dict[int, float] = {}
    match_ratio = 0.0
    if have_timing:
        token_time = _aligned_times(script_tokens, trans_tokens, transcript.words)
        match_ratio = len(token_time) / len(script_tokens)

    # If alignment is too weak, distribute proportionally by word count instead.
    if match_ratio < 0.4 or not have_timing:
        return _proportional_scenes(chunks, duration, min_seconds_per_scene)

    # First matched timestamp at or after each scene's first token = scene start.
    starts: list[float] = []
    n_tokens = len(script_tokens)
    for ci in range(len(chunks)):
        # index of the first token belonging to scene ci
        first = next(i for i, s in enumerate(scene_of_token) if s == ci)
        t = _nearest_forward_time(first, n_tokens, token_time)
        starts.append(t if t is not None else (starts[-1] if starts else 0.0))

    # Make starts monotonic and within bounds.
    starts[0] = 0.0
    for i in range(1, len(starts)):
        if starts[i] < starts[i - 1]:
            starts[i] = starts[i - 1]

    scenes: list[Scene] = []
    for i, chunk in enumerate(chunks):
        start = starts[i]
        end = starts[i + 1] if i + 1 < len(starts) else duration
        scenes.append(Scene(index=i, text=chunk, start=start, end=max(end, start)))

    _enforce_minimum(scenes, duration, min_seconds_per_scene)
    return scenes


def _nearest_forward_time(start_idx, n_tokens, token_time) -> float | None:
    for i in range(start_idx, n_tokens):
        if i in token_time:
            return token_time[i]
    return None


def _proportional_scenes(
    chunks: list[str], duration: float, min_seconds: float
) -> list[Scene]:
    total_words = sum(len(c.split()) for c in chunks) or 1
    scenes: list[Scene] = []
    cursor = 0.0
    for i, chunk in enumerate(chunks):
        share = len(chunk.split()) / total_words
        dur = duration * share if duration else min_seconds
        scenes.append(Scene(index=i, text=chunk, start=cursor, end=cursor + dur))
        cursor += dur
    if duration:
        scenes[-1].end = duration
    _enforce_minimum(scenes, duration, min_seconds)
    return scenes


def _enforce_minimum(scenes: list[Scene], duration: float, min_seconds: float) -> None:
    """Nudge scene boundaries so no scene is shorter than ``min_seconds``."""
    for i, sc in enumerate(scenes):
        if sc.duration < min_seconds:
            sc.end = sc.start + min_seconds
            # push subsequent starts if needed
            if i + 1 < len(scenes) and scenes[i + 1].start < sc.end:
                scenes[i + 1].start = sc.end
    if duration and scenes:
        scenes[-1].end = max(scenes[-1].end, duration)


def scenes_to_dicts(scenes: list[Scene]) -> list[dict]:
    return [asdict(s) for s in scenes]


def write_srt(transcript: Transcript, path: str) -> None:
    """Write subtitles from the transcript segments."""

    def fmt(t: float) -> str:
        h = int(t // 3600)
        m = int((t % 3600) // 60)
        s = int(t % 60)
        ms = int((t - int(t)) * 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    lines: list[str] = []
    for i, (start, end, text) in enumerate(transcript.segments, start=1):
        lines.append(str(i))
        lines.append(f"{fmt(start)} --> {fmt(end)}")
        lines.append(text)
        lines.append("")

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
