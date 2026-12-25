<p align="center">
  <img src="assets/app-icon.png" width="88" alt="KikuSub">
</p>

<h1 align="center">KikuSub</h1>

<p align="center">
  <strong>Local-first macOS subtitle studio with real-time AI Agent collaboration.</strong>
</p>

<p align="center">
  <a href="https://github.com/Alansws/KikuSub/releases"><img src="https://img.shields.io/github/v/release/Alansws/KikuSub?style=flat-square&color=2f6feb&label=Release" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/macOS_12%2B-Apple_Silicon-111827?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+ Apple Silicon">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-4b5563?style=flat-square" alt="License: MIT"></a>
  <a href="README.md"><img src="https://img.shields.io/badge/中文-README-6b7280?style=flat-square" alt="中文 README"></a>
</p>

<p align="center">
  <a href="#installation">Install</a> ·
  <a href="#real-time-agent-collaboration">Agent Workflow</a> ·
  <a href="#core-workflow">Features</a> ·
  <a href="#local-engines--requirements">Engines</a> ·
  <a href="FAQ_EN.md">FAQ</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/images/workbench-dark.jpg">
  <source media="(prefers-color-scheme: light)" srcset="assets/images/workbench.jpg">
  <img src="assets/images/workbench.jpg" alt="KikuSub Review Console (auto light/dark)">
</picture>

<p align="center">
  100% local Apple Silicon inference. Your media stays on your Mac, with no per-minute fees and <code>ffmpeg</code> bundled out of the box.
</p>

---

## Installation

Requires **macOS 12 or later on Apple Silicon (M1 / M2 / M3 / M4)**. No external dependencies required.

**Homebrew (Recommended)**

```bash
brew tap alansws/kikusub https://github.com/Alansws/KikuSub.git
brew install --cask kikusub
```

**Direct Download**

Download the latest `.dmg` from [Releases](https://github.com/Alansws/KikuSub/releases/latest) and drag `KikuSub.app` into Applications. If macOS Gatekeeper blocks the first launch, right-click → **Open**, or run once in Terminal:

```bash
xattr -dr com.apple.quarantine /Applications/KikuSub.app
```

The first-run setup guides you to pick a model folder (external drives supported) and download only the language engines you need. See [FAQ_EN.md](FAQ_EN.md) for quickstart and troubleshooting.

---

## Real-Time Agent Collaboration

KikuSub ships with the `kikusub` CLI and a bundled Agent skill so external Agents (such as **Gemini on macOS, Claude Code, Codex, or Antigravity**) can attach directly to your running window:

- **Direct audio listening for multimodal Agents**: Agents that accept audio input (like Gemini) can clip flagged timestamps straight from your media, listen to the original speech to catch homophone errors, and write corrected lines back.
- **Works with any Agent, or 100% offline**: Text-only Agents still automate dual-engine triage, glossary checks, and translation. For private or sensitive media, enable **Sensitive Mode** to keep frames and text strictly local via LM Studio.
- **Live GUI sync with full undo**: Every Agent edit appears immediately in the open editor and live activity drawer, backed by the unified **200-step `⌘Z` undo stack** and checkpoints.

![Gemini listening to original audio and writing fixes live into KikuSub with full undo](assets/images/agent-demo.gif)

```bash
# Attach to the running KikuSub window and delegate review steps
kikusub open "/path/to/media.mp4" --pin --json
kikusub transcribe --engine qwen --dual whisper --json
kikusub uncertain list --status open --with-context 10 --json
kikusub qa timeline --align --json && kikusub qa final --json
```

> One-click CLI and skill setup is built into **Preferences → Local & Agent**. A key-free **copy to web AI → paste back** relay mode is also supported.

---

## Core Workflow

### 1. Dual-Engine Cross-Check & Audio Comparison

Single ASR models miss lines or confuse homophones. KikuSub runs two local engines back-to-back, filters punctuation noise, and surfaces only real word-level differences.

Select any cue to compare **original audio / current text TTS / second-engine TTS** side by side (with zero-shot voice cloning), making it easy to verify accuracy by ear even when you are not fluent in the source language. On-screen text can be extracted with Apple Vision OCR.

![Dual-engine word-level diff review](assets/images/dual-view.jpg)

### 2. Reusable Style Memory & Glossary

Inconsistent tone and terminology hurt readability more than typos. KikuSub turns your edits into a local style library:

- Save any revised cue as a `source / raw translation / preferred translation` example, organized by project or series.
- Future batches automatically retrieve pinned examples and word preferences so translations stay consistent without re-pasting long prompts.
- Scan and unify character names and terms across the project; when a glossary entry conflicts with an active style preference, style wins.

![Style Memory library](assets/images/style.jpg)

### 3. Language Learning from Raw Media

Transcribe unsubtitled videos or podcasts locally and collect vocabulary as you watch:

- Highlight words to create cards that automatically keep the source sentence, clipped audio, and reading.
- Whenever a saved word reappears in any future video, it highlights live in both the cue list and video overlay. Click it to jump back and replay the original line.
- Built-in SRS flashcards with Anki export and standalone offline HTML review packs. Completely isolated from AI translation.

![Personal Lexicon](assets/images/lexicon.jpg)

### 4. Precision Timing, Export & DLsite Support

- **Fast timing edits**: Scroll-wheel seam rolling, `R` to snap boundaries to the playhead, frame stepping, 0.25×–4× speed control, and fullscreen review.
- **Flexible delivery**: Export SRT / VTT / ASS / TXT, or render hardsub, softsub, and clean muxed videos with Apple hardware acceleration, outer-glow subtitle presets, and automatic cover art for audio tracks.
- **Built for DLsite translators**: Built-in 11-point DLsite QA rules with one-click timing fixes, multi-track collections sharing glossaries and style profiles, forced alignment for existing official scripts, vocal separation, and stereo channel coverage checks.

![Live preview and export](assets/images/export.jpg)

---

## Local Engines & Requirements

All speech recognition and alignment run locally. Models download on demand with resume support and external drive storage.

| Engine | Languages | Highlights | Size | Rec. RAM |
| --- | --- | --- | --- | --- |
| **Anime Whisper** | Japanese | Natural spoken flow, hallucination filtering, dual-check ready | ~2.8 GB | ≥ 12 GB |
| **Qwen3-ASR + CTC** | Japanese | Character-level alignment, tight timing, Apple Silicon MPS | ~3.8 GB | ≥ 8 GB |
| **FireRedASR2-AED** *(optional)* | Chinese, 20+ dialects, ZH/EN | High-accuracy Chinese ASR with punctuation, ITN & alignment | ~1.3 GB | ≥ 8 GB |
| **Parakeet-TDT v3** *(optional)* | English + 25 European languages | Auto language detection, native casing, punctuation & word timestamps | ~670 MB | ≥ 4 GB |

> Recommended hardware: 8 GB RAM minimum (12 GB+ for dual-engine workflows), 10–15 GB free disk space depending on selected models.

---

## More Details

<details>
<summary>More screenshots (Transcription & Local Engine Preferences)</summary>

<br>

**Local Transcription & Script Alignment**
![Transcription view](assets/images/transcribe.jpg)

**Preferences: Local Hardware Acceleration & Engine Overview**
![Preferences: Engines](assets/images/settings.jpg)

</details>

<details>
<summary>Keyboard Shortcuts (Customizable in Preferences)</summary>

- **Navigation**: `⌘1`–`⌘8` main workflow views, `⌘9` Lexicon, `⌘0` Style Library, `⌘,` Preferences, `⇧⌘P` Command Palette
- **Playback & Timing**: `←` / `→` frame step, `⌘←` / `⌘→` 1s step, `1` / `3` speed (`2` pause, `⇧2` reset 1×), `Q` / `E` set in/out, `R` snap seam to playhead, `W` split, `M` marker
- **Tools**: `⌘F` find & replace, `⌘⇧L` clean punctuation, `⌘⇧Y` quick lexicon lookup, `⌘B` bookmark, `⌥⌘U` flag uncertain cue, `⌘Z` undo

</details>

<details>
<summary>Run & Build from Source</summary>

```text
core/       Python core engine (ASR, alignment, QA, export, lexicon, style memory)
server/     FastAPI local backend (API, WebSocket, persistence, history snapshots)
desktop/    Electron main process + Svelte 5 renderer + bundled Agent skill
tools/      Check scripts, headless screenshot suite, packaging scripts, kikusub CLI
tests/      pytest automated regression suite
```

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
brew install ffmpeg

cd desktop && npm install && npm run build && npm start

# Package & full verification
bash tools/pack/fetch_ffmpeg.sh
bash tools/pack/rebuild.sh
bash tools/check/tier.sh l2
```

See [`AGENTS.md`](AGENTS.md), [`DESIGN.md`](DESIGN.md), and [`CONTRIBUTING.md`](CONTRIBUTING.md) for development conventions.

</details>

---

## License

- Source code is licensed under the [MIT License](LICENSE).
- Speech and alignment model weights follow their respective upstream licenses; please process only media you have rights to use.
- Packaged builds bundle static `ffmpeg` / `ffprobe` binaries (**GPLv3**) from [Martin Riedl Build Server](https://ffmpeg.martin-riedl.de/), with license and checksum files in `Contents/Resources/bin/` and source at [ffmpeg.org](https://ffmpeg.org/download.html).
