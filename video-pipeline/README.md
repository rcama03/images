# video-pipeline

Turn a **script + voice-over** into a **style-consistent video**.

You supply two files:

1. `script.txt` — the narration text (what the voice-over says)
2. `voiceover.(mp3|wav|m4a)` — the recorded voice-over

The pipeline then:

1. **Transcribes** the voice-over with open-source [Whisper](https://github.com/SYSTRAN/faster-whisper) to get word-level timestamps.
2. **Splits** the script into scenes and **aligns** each scene to a time range in the voice-over (so images change in sync with the narration).
3. **Generates one styled image per scene** with OpenAI `gpt-image-1`. A shared *style preamble* (and an optional reference image) keeps every frame in the same visual style.
4. **Assembles** the frames into a video with `ffmpeg` — Ken Burns pan/zoom, crossfades, optional burned-in subtitles — and muxes your original voice-over as the audio track.

Everything except image generation runs locally and free. Only `gpt-image-1` needs an API key.

---

## Requirements

- **Python 3.10+**
- **ffmpeg** on your `PATH` (`ffmpeg -version` should work)
  - macOS: `brew install ffmpeg`
  - Debian/Ubuntu: `sudo apt-get install ffmpeg`
  - Windows: https://ffmpeg.org/download.html
- An **OpenAI API key** with access to `gpt-image-1`

## Install

```bash
cd video-pipeline
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export OPENAI_API_KEY=sk-...        # or put it in a .env / your shell profile
```

> The first run downloads a Whisper model (a few hundred MB) automatically.

## Usage

```bash
python run.py \
  --script path/to/script.txt \
  --voiceover path/to/voiceover.mp3 \
  --out output/my_video.mp4 \
  --config config.example.yaml
```

Useful flags (all also settable in the YAML config):

| Flag | Default | Meaning |
|---|---|---|
| `--style-image PATH` | none | A reference image; every frame is generated to match its style (tightest consistency). |
| `--subtitles` | off | Burn word-synced subtitles into the video. |
| `--resolution 1920x1080` | `1920x1080` | Output resolution. |
| `--fps 30` | `30` | Output frame rate. |
| `--transition crossfade` | `crossfade` | `crossfade` or `none`. |
| `--whisper-model base` | `base` | `tiny`/`base`/`small`/`medium`/`large-v3` — bigger = better timing, slower. |
| `--dry-run` | off | Do timing + scene split + prompts, but **don't** call the image API. Great for checking scene breaks cheaply. |

Generated images are cached in the work directory, so re-running (e.g. to tweak transitions) won't re-pay for images you already have. Delete the work dir to force regeneration.

## How style consistency works

- A **style preamble** (in the config) is prepended to every scene prompt — e.g. *"flat vector illustration, muted pastel palette, thick outlines, soft grain"*.
- Optionally pass `--style-image`: the pipeline then uses `gpt-image-1`'s image-edit mode so each frame is rendered **to match that reference**. This is the strongest lever for a single coherent look.

## Matching a specific channel's art style

Style presets live in `styles/`. The included `styles/manhwa_finance.yaml`
reproduces the semi-realistic Korean-webtoon look common on finance/lifestyle
channels (soft cel shading, muted cinematic palette, a recurring stylized
protagonist).

The reliable way to keep **one consistent character across every video** is a
reference image:

```bash
# 1. Create your channel's character ONCE (make it your own, not a clone):
python make_character.py \
    --config styles/manhwa_finance.yaml \
    --describe "young man, late 20s, short side-parted black hair, calm confident look, grey collared shirt" \
    --out assets/my_character.png

# 2. Reuse it on every video — each frame is generated to match it:
python run.py --script s.txt --voiceover vo.mp3 --out out.mp4 \
    --config styles/manhwa_finance.yaml \
    --style-image assets/my_character.png
```

To make your own preset, copy `config.example.yaml` (or the style file) and edit
the `style_preamble` / `style_suffix` — that text is what defines the look.

> **Note on the bold thumbnail text + arrows** (e.g. "YOU QUIT."): that's a
> *thumbnail overlay* added in an image editor, not part of the generated
> frames. Keep `no on-image text` in the style prompt and add titles separately.

> **A note on style:** art styles themselves aren't copyrightable and are widely
> shared, but cloning another creator's exact character/likeness can read as a
> knock-off. Give your channel its own distinct character — it's safer and makes
> consistency easier to control.

## Defining scenes

By default the script is split into scenes on **blank lines** (paragraphs). You can also force explicit breaks with a line containing only `---`:

```
A lone lighthouse stands against a stormy sky.
---
Waves crash against the rocks below as gulls scatter.
```

Long paragraphs are further split by sentence so no single image has to cover too much narration.

## Output

- `output/my_video.mp4` — the final video
- `<workdir>/scenes.json` — the scene breakdown + timings (inspect this to debug sync)
- `<workdir>/subtitles.srt` — generated subtitles
- `<workdir>/images/` — cached generated frames
