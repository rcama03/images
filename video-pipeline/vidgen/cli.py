"""Command-line orchestration for the video pipeline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import load_config
from .scenes import build_scenes, scenes_to_dicts, split_script, write_srt
from .transcribe import Transcript, Word


def _build_overrides(args: argparse.Namespace) -> dict:
    """Translate CLI flags into the nested config-override structure."""
    video: dict = {}
    if args.resolution:
        video["resolution"] = args.resolution
    if args.fps:
        video["fps"] = args.fps
    if args.transition:
        video["transition"] = args.transition
    if args.subtitles:
        video["subtitles"] = True

    whisper: dict = {}
    if args.whisper_model:
        whisper["model"] = args.whisper_model

    overrides: dict = {}
    if video:
        overrides["video"] = video
    if whisper:
        overrides["whisper"] = whisper
    if args.style_image:
        overrides["style_image"] = args.style_image
    return overrides


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="video-pipeline",
        description="Turn a script + voice-over into a style-consistent video.",
    )
    p.add_argument("--script", required=True, help="Path to the narration script (.txt)")
    p.add_argument("--voiceover", required=True, help="Path to the voice-over audio file")
    p.add_argument("--out", default="output/video.mp4", help="Output video path")
    p.add_argument("--config", default=None, help="YAML config file")
    p.add_argument("--workdir", default=None, help="Work/cache dir (default: <out>.work)")
    p.add_argument("--style-image", default=None, help="Reference image for style matching")
    p.add_argument("--resolution", default=None, help="e.g. 1920x1080")
    p.add_argument("--fps", type=int, default=None)
    p.add_argument("--transition", choices=["crossfade", "none"], default=None)
    p.add_argument("--subtitles", action="store_true", help="Burn word-synced subtitles")
    p.add_argument("--whisper-model", default=None, help="tiny|base|small|medium|large-v3")
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Transcribe + split + plan prompts, but do NOT call the image API or render.",
    )
    args = p.parse_args(argv)

    script_path = Path(args.script)
    vo_path = Path(args.voiceover)
    if not script_path.exists():
        p.error(f"script not found: {script_path}")
    if not vo_path.exists():
        p.error(f"voice-over not found: {vo_path}")

    cfg = load_config(args.config, _build_overrides(args))

    workdir = Path(args.workdir) if args.workdir else Path(str(args.out) + ".work")
    workdir.mkdir(parents=True, exist_ok=True)

    script_text = script_path.read_text(encoding="utf-8")

    # --- 1. Transcribe ------------------------------------------------------
    if args.dry_run:
        print("[1/4] (dry-run) skipping transcription; scenes timed proportionally")
        transcript = Transcript(words=[], segments=[], duration=0.0, language="n/a")
    else:
        print(f"[1/4] transcribing {vo_path.name} with whisper '{cfg.whisper['model']}'...")
        from .transcribe import transcribe

        transcript = transcribe(
            str(vo_path),
            model_name=cfg.whisper["model"],
            language=cfg.whisper["language"],
        )
        print(f"      {len(transcript.words)} words, {transcript.duration:.1f}s, lang={transcript.language}")

    # --- 2. Scene split + timing -------------------------------------------
    print("[2/4] splitting script into scenes...")
    if args.dry_run:
        chunks = split_script(script_text, cfg.scenes["max_words_per_scene"])
        from .scenes import _proportional_scenes  # noqa: PLC2701 - intentional reuse

        scenes = _proportional_scenes(chunks, transcript.duration, cfg.scenes["min_seconds_per_scene"])
    else:
        scenes = build_scenes(
            script_text,
            transcript,
            max_words_per_scene=cfg.scenes["max_words_per_scene"],
            min_seconds_per_scene=cfg.scenes["min_seconds_per_scene"],
        )

    if not scenes:
        print("No scenes produced — is the script empty?", file=sys.stderr)
        return 1

    (workdir / "scenes.json").write_text(json.dumps(scenes_to_dicts(scenes), indent=2))
    print(f"      {len(scenes)} scenes -> {workdir / 'scenes.json'}")
    for s in scenes:
        print(f"        scene {s.index}: {s.start:6.2f}-{s.end:6.2f}s  {s.text[:60]!r}")

    srt_path = None
    if transcript.segments:
        srt_path = str(workdir / "subtitles.srt")
        write_srt(transcript, srt_path)

    if args.dry_run:
        print("[dry-run] stopping before image generation and rendering.")
        return 0

    # --- 3. Generate images -------------------------------------------------
    print("[3/4] generating styled images with gpt-image-1...")
    from .images import generate_images

    images = generate_images(scenes, cfg, workdir, style_image=args.style_image)

    # --- 4. Assemble --------------------------------------------------------
    print("[4/4] assembling video with ffmpeg...")
    from .assemble import assemble

    assemble(
        images=images,
        scenes=scenes,
        voiceover=str(vo_path),
        cfg=cfg,
        workdir=workdir,
        out_path=str(args.out),
        srt_path=srt_path,
    )

    print(f"\nDone -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
