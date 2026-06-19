"""Generate one style-consistent image per scene with OpenAI gpt-image-1.

Two modes:
  * prompt mode    - a shared style preamble is prepended to every scene prompt.
  * reference mode - a style image is supplied; each frame is generated to match
                     it via the image-edit endpoint (tightest style consistency).

Images are cached on disk by a hash of (prompt + style settings), so re-running
the pipeline does not re-pay for frames that already exist.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
from pathlib import Path

from .config import Config
from .scenes import Scene


def _prompt_for(scene: Scene, cfg: Config) -> str:
    parts = [cfg.style_preamble, f"Scene: {scene.text}", cfg.style_suffix]
    return "\n\n".join(p for p in parts if p)


def _cache_key(prompt: str, cfg: Config, ref: str | None) -> str:
    h = hashlib.sha256()
    h.update(prompt.encode())
    h.update(json.dumps(cfg.image, sort_keys=True).encode())
    if ref:
        h.update(Path(ref).read_bytes())
    return h.hexdigest()[:16]


def _save_b64_png(b64: str, path: Path) -> None:
    path.write_bytes(base64.b64decode(b64))


def _call_with_retry(fn, *, attempts: int = 4):
    """Call an OpenAI request with exponential backoff on transient errors."""
    delay = 2.0
    last_exc: Exception | None = None
    for _ in range(attempts):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - surface after retries
            last_exc = exc
            time.sleep(delay)
            delay *= 2
    raise RuntimeError(f"Image API failed after {attempts} attempts: {last_exc}")


def generate_images(
    scenes: list[Scene],
    cfg: Config,
    workdir: Path,
    style_image: str | None = None,
) -> list[Path]:
    """Generate (or load from cache) one PNG per scene. Returns paths in order."""
    from openai import OpenAI

    client = OpenAI()
    images_dir = workdir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    ref = style_image or cfg.style_image
    size = cfg.image["size"]
    model = cfg.image["model"]
    quality = cfg.image["quality"]

    out_paths: list[Path] = []
    for scene in scenes:
        prompt = _prompt_for(scene, cfg)
        key = _cache_key(prompt, cfg, ref)
        out = images_dir / f"scene_{scene.index:03d}_{key}.png"

        if out.exists():
            out_paths.append(out)
            print(f"  [scene {scene.index}] cached -> {out.name}")
            continue

        print(f"  [scene {scene.index}] generating ({'reference' if ref else 'prompt'} mode)...")

        if ref:
            def _do(prompt=prompt, ref=ref):
                with open(ref, "rb") as fh:
                    return client.images.edit(
                        model=model, image=fh, prompt=prompt, size=size
                    )
        else:
            def _do(prompt=prompt):
                return client.images.generate(
                    model=model, prompt=prompt, size=size, quality=quality, n=1
                )

        resp = _call_with_retry(_do)
        _save_b64_png(resp.data[0].b64_json, out)
        out_paths.append(out)

    return out_paths
