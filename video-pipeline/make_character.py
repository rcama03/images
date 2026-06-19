#!/usr/bin/env python3
"""Generate a reusable CHARACTER SHEET reference image.

Run this once to create your channel's recurring character in the chosen style.
Then pass the result to `run.py --style-image <file>` on every video so every
frame matches the same character and look.

Example:
  export OPENAI_API_KEY=sk-...
  python make_character.py \
      --config styles/manhwa_finance.yaml \
      --describe "young East Asian man, late 20s, short side-parted black hair, \
calm confident look, light grey collared shirt" \
      --out assets/my_character.png
"""

from __future__ import annotations

import argparse
import base64
from pathlib import Path

from vidgen.config import load_config
from vidgen.images import _call_with_retry  # reuse retry/backoff


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Generate a character-sheet reference image.")
    p.add_argument("--config", required=True, help="Style preset YAML (provides the style preamble)")
    p.add_argument("--describe", required=True, help="Short description of YOUR character")
    p.add_argument("--out", default="assets/character.png", help="Where to save the reference")
    p.add_argument(
        "--pose",
        default="front-facing character reference sheet, neutral standing pose, "
        "plain soft studio background, full body and a head close-up",
        help="Framing/pose instruction for the sheet",
    )
    args = p.parse_args(argv)

    cfg = load_config(args.config)
    prompt = "\n\n".join(
        x for x in [
            cfg.style_preamble,
            f"Character: {args.describe}",
            args.pose,
            cfg.style_suffix,
        ] if x
    )

    from openai import OpenAI

    client = OpenAI()
    print("Generating character sheet... (this defines the look for all videos)")
    resp = _call_with_retry(
        lambda: client.images.generate(
            model=cfg.image["model"],
            prompt=prompt,
            size=cfg.image["size"],
            quality=cfg.image["quality"],
            n=1,
        )
    )

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(base64.b64decode(resp.data[0].b64_json))
    print(f"Saved -> {out}")
    print(f"\nNow use it on every video:\n  python run.py --script s.txt --voiceover vo.mp3 \\\n"
          f"      --config {args.config} --style-image {out} --out out.mp4")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
