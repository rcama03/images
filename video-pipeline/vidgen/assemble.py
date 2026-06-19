"""Assemble styled frames + voice-over into a final video with ffmpeg.

Two stages:
  1. Render each scene image into a short clip (optionally with a Ken Burns
     pan/zoom), all sharing identical codec/fps/resolution/SAR.
  2. Join the clips (crossfade or hard cut), mux the original voice-over as the
     audio track, optionally burn in subtitles, and trim to the audio length.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .config import Config
from .scenes import Scene


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            "ffmpeg failed:\n"
            + " ".join(cmd)
            + "\n\n--- stderr ---\n"
            + proc.stderr[-4000:]
        )


def _ensure_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError(
            "ffmpeg not found on PATH. Install it (e.g. `brew install ffmpeg` or "
            "`sudo apt-get install ffmpeg`) and try again."
        )


def _kenburns_filter(scene: Scene, w: int, h: int, fps: int, frames: int) -> str:
    """Build a scale+crop+zoompan filter chain for one still image."""
    # Cover the target frame, then crop to exact size, then pan/zoom.
    cover = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1"
    step = 0.0015
    maxz = 1.18
    if scene.index % 2 == 0:
        # slow zoom in, centered
        z = f"min(zoom+{step},{maxz})"
    else:
        # slow zoom out
        z = f"if(eq(on,0),{maxz},max(zoom-{step},1.0))"
    x = "iw/2-(iw/zoom/2)"
    y = "ih/2-(ih/zoom/2)"
    zp = f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps={fps}"
    return f"{cover},{zp},format=yuv420p"


def _static_filter(w: int, h: int) -> str:
    return f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,format=yuv420p"


def _render_clip(
    image: Path, scene: Scene, cfg: Config, clip_dur: float, out: Path
) -> None:
    w, h = cfg.resolution
    fps = int(cfg.video["fps"])
    frames = max(1, round(clip_dur * fps))

    if cfg.video.get("ken_burns", True):
        vf = _kenburns_filter(scene, w, h, fps, frames)
    else:
        vf = _static_filter(w, h)

    cmd = [
        "ffmpeg", "-y",
        "-loop", "1",
        "-i", str(image),
        "-t", f"{clip_dur:.3f}",
        "-vf", vf,
        "-r", str(fps),
        "-c:v", "libx264",
        "-preset", "medium",
        "-pix_fmt", "yuv420p",
        str(out),
    ]
    _run(cmd)


def _escape_for_filter(path: Path) -> str:
    # Escaping rules for the subtitles= filter argument.
    s = str(path.resolve())
    s = s.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    return s


def assemble(
    images: list[Path],
    scenes: list[Scene],
    voiceover: str,
    cfg: Config,
    workdir: Path,
    out_path: str,
    srt_path: str | None = None,
) -> None:
    """Render clips and combine them with the voice-over into ``out_path``."""
    _ensure_ffmpeg()

    w, h = cfg.resolution
    fps = int(cfg.video["fps"])
    transition = cfg.video.get("transition", "crossfade")
    tdur = float(cfg.video.get("transition_seconds", 0.6))
    use_xfade = transition == "crossfade" and len(images) > 1
    burn_subs = bool(cfg.video.get("subtitles")) and srt_path

    clips_dir = workdir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    # --- Stage 1: render each scene to a clip -------------------------------
    clip_paths: list[Path] = []
    for image, scene in zip(images, scenes):
        # Add transition overlap to clip length so crossfades have material.
        clip_dur = scene.duration + (tdur if use_xfade else 0.0)
        clip_dur = max(clip_dur, 0.5)
        clip = clips_dir / f"clip_{scene.index:03d}.mp4"
        print(f"  rendering clip {scene.index} ({clip_dur:.2f}s)...")
        _render_clip(image, scene, cfg, clip_dur, clip)
        clip_paths.append(clip)

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    # --- Stage 2: combine + audio ------------------------------------------
    if use_xfade:
        _combine_xfade(clip_paths, scenes, voiceover, cfg, out_path, tdur, fps, w, h, burn_subs, srt_path)
    else:
        _combine_concat(clip_paths, voiceover, workdir, out_path, burn_subs, srt_path, fps)

    print(f"  wrote {out_path}")


def _video_filter_tail(burn_subs, srt_path) -> str:
    if burn_subs and srt_path:
        return f",subtitles='{_escape_for_filter(Path(srt_path))}'"
    return ""


def _combine_xfade(clip_paths, scenes, voiceover, cfg, out_path, tdur, fps, w, h, burn_subs, srt_path) -> None:
    inputs: list[str] = []
    for clip in clip_paths:
        inputs += ["-i", str(clip)]
    inputs += ["-i", voiceover]
    audio_idx = len(clip_paths)

    # Normalize every clip stream (fps/format/sar) before chaining xfade.
    filters: list[str] = []
    labels: list[str] = []
    for i in range(len(clip_paths)):
        lbl = f"v{i}"
        filters.append(f"[{i}:v]settb=AVTB,fps={fps},format=yuv420p,setsar=1[{lbl}]")
        labels.append(lbl)

    prev = labels[0]
    for i in range(1, len(labels)):
        offset = max(scenes[i].start, 0.0)
        out_lbl = f"x{i}"
        filters.append(
            f"[{prev}][{labels[i]}]xfade=transition=fade:duration={tdur}:offset={offset:.3f}[{out_lbl}]"
        )
        prev = out_lbl

    tail = _video_filter_tail(burn_subs, srt_path)
    if tail:
        filters.append(f"[{prev}]{tail.lstrip(',')}[vout]")
        vmap = "[vout]"
    else:
        vmap = f"[{prev}]"

    filter_complex = ";".join(filters)
    cmd = [
        "ffmpeg", "-y", *inputs,
        "-filter_complex", filter_complex,
        "-map", vmap,
        "-map", f"{audio_idx}:a",
        "-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest",
        out_path,
    ]
    _run(cmd)


def _combine_concat(clip_paths, voiceover, workdir, out_path, burn_subs, srt_path, fps) -> None:
    # Hard-cut concat via the concat demuxer (clips share identical params).
    list_file = workdir / "concat.txt"
    list_file.write_text("".join(f"file '{c.resolve()}'\n" for c in clip_paths))

    tail = _video_filter_tail(burn_subs, srt_path)
    cmd = [
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-i", voiceover,
        "-map", "0:v", "-map", "1:a",
    ]
    if tail:
        cmd += ["-vf", tail.lstrip(","), "-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p"]
    else:
        cmd += ["-c:v", "copy"]
    cmd += ["-c:a", "aac", "-b:a", "192k", "-shortest", out_path]
    _run(cmd)
