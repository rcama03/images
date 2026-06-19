"""Configuration loading and merging.

Config precedence (lowest -> highest): built-in defaults, YAML file, CLI flags.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DEFAULTS: dict[str, Any] = {
    "style_preamble": "Cohesive illustrated style, cinematic composition, no text, no watermarks.",
    "style_suffix": "Consistent art style across the whole series of images.",
    "style_image": None,
    "image": {
        "model": "gpt-image-1",
        "size": "1536x1024",
        "quality": "high",
    },
    "video": {
        "resolution": "1920x1080",
        "fps": 30,
        "transition": "crossfade",
        "transition_seconds": 0.6,
        "ken_burns": True,
        "subtitles": False,
    },
    "whisper": {
        "model": "base",
        "language": None,
    },
    "scenes": {
        "max_words_per_scene": 45,
        "min_seconds_per_scene": 1.5,
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge ``override`` into a copy of ``base``."""
    out = copy.deepcopy(base)
    for key, value in override.items():
        if value is None:
            continue
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


@dataclass
class Config:
    raw: dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULTS))

    # --- convenience accessors ---
    @property
    def style_preamble(self) -> str:
        return (self.raw.get("style_preamble") or "").strip()

    @property
    def style_suffix(self) -> str:
        return (self.raw.get("style_suffix") or "").strip()

    @property
    def style_image(self) -> str | None:
        return self.raw.get("style_image")

    @property
    def image(self) -> dict[str, Any]:
        return self.raw["image"]

    @property
    def video(self) -> dict[str, Any]:
        return self.raw["video"]

    @property
    def whisper(self) -> dict[str, Any]:
        return self.raw["whisper"]

    @property
    def scenes(self) -> dict[str, Any]:
        return self.raw["scenes"]

    @property
    def resolution(self) -> tuple[int, int]:
        w, h = str(self.video["resolution"]).lower().split("x")
        return int(w), int(h)


def load_config(path: str | None, cli_overrides: dict[str, Any] | None = None) -> Config:
    """Load YAML config (if any) and apply CLI overrides on top of defaults."""
    merged = copy.deepcopy(DEFAULTS)

    if path:
        data = yaml.safe_load(Path(path).read_text()) or {}
        if not isinstance(data, dict):
            raise ValueError(f"Config file {path} must contain a mapping at the top level.")
        merged = _deep_merge(merged, data)

    if cli_overrides:
        merged = _deep_merge(merged, cli_overrides)

    return Config(raw=merged)
