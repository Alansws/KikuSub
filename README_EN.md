<p align="center">
  <img src="assets/app-icon.png" width="96" alt="KikuSub">
</p>

<h1 align="center">KikuSub</h1>

<p align="center">
  <strong>Local-first macOS subtitle studio for Japanese anime, film, and audio drama</strong><br>
  <sub>Transcribe, align, review, translate with AI, and export — all on your Mac.</sub>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square" alt="License: MIT"></a>
  <a href="https://github.com/Alansws/KikuSub/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Alansws/KikuSub/ci.yml?branch=main&style=flat-square&label=CI" alt="CI"></a>
  <img src="https://img.shields.io/badge/macOS-12%2B-000000?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+">
  <img src="https://img.shields.io/badge/Apple%20Silicon-arm64-555555?style=flat-square" alt="Apple Silicon">
  <img src="https://img.shields.io/badge/Version-1.1.0-2f6feb?style=flat-square" alt="Version 1.1.0">
  <a href="README.md"><img src="https://img.shields.io/badge/README-中文-lightgrey?style=flat-square" alt="中文"></a>
</p>

![KikuSub Review Console](assets/images/workbench.jpg)

---

## Features

KikuSub brings the full subtitle workflow into one native macOS app. Your media stays on your Mac, there are no per-minute fees, and `ffmpeg` is bundled out of the box.

| | Area | What it does |
| --- | --- | --- |
| **Transcribe** | Multi-engine local ASR | Built-in Anime Whisper & Qwen3-ASR, plus optional Chinese and European language engines |
| **Align** | Script forced alignment | Import an existing script to generate accurate timestamps without re-transcribing |
| **Review** | Frame-accurate console | Frame stepping, snapping, continuous speed, 200-step undo & milestones, and fullscreen playback |
| **Check** | Automatic quality checks | Flags gaps, garbled text, repeats, and timing issues, with side-by-side dual-engine diff |
| **AI Assist** | Polish, reshape & translate | Preview every change before applying; works with web LLMs, local models, or APIs |
| **Library** | Lexicon & translation style | Vocabulary deck with audio clips and spaced review; reusable translation examples |
| **Export** | Subtitles & video delivery | Live subtitle overlay, chapter merge/split, hardware encoding, and Dock progress |
| **Automate** | CLI & Agent integration | Connect Claude Code or similar tools, with an offline privacy mode |

---

## Workflow Tour

**Import & Transcribe** → **Review & Check** → **AI Polish & Translate** → **Export**

### 1. Local Transcription & Alignment

![Transcribe view](assets/images/transcribe.jpg)

- Transcribe full media or a selected range; canceling keeps completed lines.
- Vocal separation assists speech detection by default, cutting BGM false positives and early cues.
- Stereo-aware analysis checks both channels on panned audio to catch missed lines.
- On Macs with ≥ 12 GB RAM, run two engines back-to-back for main lines and reference diffs.

---

### 2. Review Console, Dark Mode & Dual-Engine Diff

![Dark mode review console](assets/images/workbench-dark.jpg)

- **Light & dark themes** with 4 color palettes, caption style presets, independent Gothic/Mincho subtitle fonts, and real-time lexicon highlighting.
- **Fast editing**: frame step, split, multi-cue resplit, snap in/out, 5-preset & 0.25×–4× playback speed, and IINA-style fullscreen.
- **Quality checks**: surfaces acoustic gaps, garbled lines, repeats, pacing issues, overlaps, and inconsistent names with one-click snap.
- **Handy tools**: zero-shot voice cloning comparison, Apple Vision on-screen text OCR, 3-state uncertain flagging with note popover, and single-line audio export.

![Dual-engine diff](assets/images/dual-view.jpg)

- Compare two transcription engines line by line while ignoring trivial punctuation differences.
- Enter what you heard as a quick hint to let AI resolve ambiguous lines using context.

---

### 3. AI Polish, Reshape & Translation

![AI Polish](assets/images/polish-view.jpg)

Every AI edit shows up as a preview before touching your project, with one-step undo:

- **Polish (`⌘5`)**: keeps line count and timestamps locked while improving text and punctuation.
- **Reshape (`⌘6`)**: re-segments sentence length and timing when needed.
- **Translate (`⌘7`)**: writes to a separate translation track; fill only untranslated lines anytime.

![Bilingual translation](assets/images/translate-view.jpg)

- **Three ways to run**: copy/paste with any web AI (no API key needed), connect local LM Studio / Ollama for privacy, or call APIs directly with instant cancel.

---

### 4. Preview & Export

![Export view](assets/images/export.jpg)

- Live 1:1 subtitle overlay on the video preview; drag on the waveform to trim.
- Merge selected chapters into one file or split each chapter into its own output.
- Hardcode subtitles, mux soft tracks, lossless remux, or pair audio with auto-inherited cover art for HD video, with 6 built-in subtitle style presets synced across GUI and CLI.
- Quality-first or bitrate-first controls, Apple hardware encoding, and Dock icon progress with ETA.

---

## Lexicon & Style Library

![Personal Lexicon](assets/images/lexicon.jpg)

- **Personal Lexicon (`⌘9`)**: auto-generates romaji and trims source audio clips, with word families, spaced repetition, Anki export, and offline HTML review packs. Strictly for study — never modifies subtitles or prompts.

![Style Calibration](assets/images/style.jpg)

- **Style Library (`⌘0`)**: save `(source / AI draft / your edit)` examples in separate groups; future translations automatically reference them or distill them into reusable templates.

---

## Preferences & Automation

![Preferences: Engines](assets/images/settings.jpg)

- Searchable two-pane preferences window (`⌘,`) showing hardware acceleration, disk usage, and engine stats.
- Continuous autosave with isolated projects; optional temp cache cleanup on quit without touching source media.

![Preferences: Local & Agent](assets/images/settings-ai.jpg)

- Install the bundled `kikusub` CLI and companion skill in one click from **Local & Agent** so tools like Antigravity, Claude Code, or Codex can help process subtitles, with one-click rollback to any milestone from the Agent drawer.
- Sensitive mode enforces offline redaction paired with local LM Studio.

---

## Installation

> Current version: **v1.1.0** · See [Releases](https://github.com/Alansws/KikuSub/releases) for release notes.

| Item | Requirement |
| --- | --- |
| **OS** | macOS 12 or later (Apple Silicon: M1 / M2 / M3 / M4) |
| **Memory** | 8 GB minimum for single engine; ≥ 12 GB for dual-engine mode |
| **Storage** | ~15 GB recommended (Japanese models + cache) |
| **Dependencies** | None — `ffmpeg` is bundled inside the app |

1. Download the latest release from [Releases](https://github.com/Alansws/KikuSub/releases) and drag `KikuSub.app` into **Applications**.
2. On first launch, right-click → **Open**, or run once in Terminal:
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```
3. Follow the setup wizard to choose a models folder (external drives supported) and download models with resume support.

---

## Developer Guide

<details>
<summary><b>Optional Engines & Shortcuts</b></summary>

- **Optional engines** (download in **Preferences → Engines**):
  - **FireRedASR2-AED** (~1.35 GB): Chinese ASR, paired with Qwen3-ForcedAligner (~1.85 GB) for precise timing.
  - **Parakeet-TDT v3** (~670 MB): English & 25 European languages.
- **Common shortcuts** (customizable):
  - Views: `⌘1`–`⌘8`, `⌘9` Lexicon, `⌘0` Style Library, `⌘,` Preferences, `⇧⌘P` Command Palette
  - Playback & editing: `←`/`→` frame step, `⌘←`/`⌘→` 1s step, `1`/`3` speed (`2` pause, `⇧2` 1×), `Q`/`E` snap in/out, `W` split, `M` marker
  - Tools: `⌘F` find/replace, `⌘⇧L` clean punctuation, `⌘⇧Y` lexicon lookup, `⌘B` bookmark, `⌥⌘U` flag, `⌘Z` undo

</details>

<details>
<summary><b>Layout, Dev Setup & Packaging</b></summary>

```text
core/       Python kernel (ASR, alignment, checks, export, lexicon, style)
server/     FastAPI local service (API, WebSocket, persistence, snapshots)
desktop/    Electron main process + Svelte 5 UI + bundled skill
tools/      Checks, headless screenshots, packaging & kikusub CLI
assets/     Icon, social preview & README screenshots
tests/      pytest test suite
```

```bash
# Run from source
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
brew install ffmpeg

cd desktop && npm install && npm run build && npm start

# Build & test
bash tools/pack/fetch_ffmpeg.sh
bash tools/pack/rebuild.sh
bash tools/check/tier.sh l2
```

See [`AGENTS.md`](AGENTS.md), [`DESIGN.md`](DESIGN.md), [`CONTRIBUTING.md`](CONTRIBUTING.md), and [`desktop/README.md`](desktop/README.md) for guidelines.

</details>

---

## License

- KikuSub source code is released under the [MIT License](LICENSE).
- Speech and alignment model weights follow their respective upstream licenses. Only process media you have rights to use.
- Distributed bundles include static `ffmpeg` / `ffprobe` builds from [Martin Riedl Build Server](https://ffmpeg.martin-riedl.de/) (**GPLv3**); license text and checksums live in `Contents/Resources/bin/`. Source: [ffmpeg.org](https://ffmpeg.org/download.html).
