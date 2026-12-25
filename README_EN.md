<div align="center">

<img src="assets/app-icon.png" width="92" alt="KikuSub">

<h1>KikuSub</h1>

<p>
  <strong>Local-first macOS subtitle studio with real-time AI Agent collaboration.</strong>
</p>

<p>
  <a href="README.md">简体中文</a> ·
  <strong>English</strong> ·
  <a href="README_JA.md">日本語</a>
</p>

<p>
  <a href="https://github.com/Alansws/KikuSub/releases"><img src="https://img.shields.io/github/v/release/Alansws/KikuSub?style=flat-square&color=2f6feb&label=Release" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/macOS_12%2B-Apple_Silicon-111827?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+ Apple Silicon">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-4b5563?style=flat-square" alt="License: MIT"></a>
</p>

<p>
  <a href="#core-workflow">Features</a> ·
  <a href="#real-time-agent-collaboration">Agent Workflow</a> ·
  <a href="#installation">Install</a> ·
  <a href="#local-engines--requirements">Engines</a> ·
  <a href="FAQ_EN.md">FAQ</a>
</p>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/images/workbench-dark.jpg">
  <source media="(prefers-color-scheme: light)" srcset="assets/images/workbench.jpg">
  <img src="assets/images/workbench.jpg" alt="KikuSub Review Console (auto light and dark mode)" width="100%">
</picture>

<sub>100% local Apple Silicon inference. Your media stays on your Mac, with no per-minute fees and <code>ffmpeg</code> bundled out of the box.</sub>

</div>

<br>

## Core Workflow

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="assets/images/dual-view.jpg" alt="Dual-engine word-level diff review and 3-way audio compare" width="100%">
      <br><br>
      <strong>Dual-Engine Cross-Check &amp; Audio Comparison</strong><br>
      Run two local engines back-to-back, filter punctuation noise, and surface only real word-level differences. Audition <strong>original speech / current text TTS / second-engine TTS</strong> side by side (with zero-shot voice cloning), and extract on-screen text via Apple Vision OCR.
    </td>
    <td width="50%" valign="top">
      <img src="assets/images/style.jpg" alt="Style Memory library with pinned examples" width="100%">
      <br><br>
      <strong>Reusable Style Memory &amp; Glossary</strong><br>
      Save revised cues as <code>source / raw / preferred</code> triplets organized by project or series. Future batches automatically apply pinned examples and wording preferences without re-pasting long prompts, while the glossary scans and unifies names and terms.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="assets/images/lexicon.jpg" alt="Personal Lexicon with SRS flashcards" width="100%">
      <br><br>
      <strong>Language Learning from Raw Media</strong><br>
      Transcribe unsubtitled videos locally and collect vocabulary as you watch—preserving sentence context, reading, and clipped audio. Saved words highlight live in future videos with one-click replay, backed by built-in SRS flashcards, Anki export, and offline HTML packs.
    </td>
    <td width="50%" valign="top">
      <img src="assets/images/export.jpg" alt="Live preview and hardware-accelerated export" width="100%">
      <br><br>
      <strong>Precision Timing, Export &amp; DLsite Support</strong><br>
      Scroll-wheel seam rolling, <code>R</code> to snap seams to the playhead, frame stepping, and 0.25×–4× review. Export SRT / VTT / ASS / TXT or hardware-accelerated hardsub / softsub video, plus built-in 11-point DLsite QA, official script alignment, vocal separation, and stereo checks.
    </td>
  </tr>
</table>

<br>

## Real-Time Agent Collaboration

KikuSub ships with the `kikusub` CLI and a bundled Agent skill so external Agents (**Gemini on macOS, Claude Code, Codex, Antigravity**) can attach directly to your running window:

| Listen to Original Audio | Works with Any Agent or Offline | Live Sync with Full Undo |
| :--- | :--- | :--- |
| Multimodal Agents with audio input (such as Gemini) clip flagged timestamps directly from your media, listen to catch homophones, and write fixes back. | Text-only Agents automate dual-engine triage, glossary checks, and translation. Enable **Sensitive Mode** to keep private media 100% offline via LM Studio. | Every Agent edit updates the open GUI and live activity drawer immediately, backed by the unified **200-step `⌘Z` undo stack** and persistent checkpoints. |

<br>

https://github.com/user-attachments/assets/4ec02951-7d17-462b-a326-40430e0b9315

```bash
# Attach to the running KikuSub window and delegate review steps
kikusub open "/path/to/media.mp4" --pin --json
kikusub transcribe --engine qwen --dual whisper --json
kikusub uncertain list --status open --with-context 10 --json
kikusub qa timeline --align --json && kikusub qa final --json
```

> One-click CLI and skill setup is built into **Preferences → Local & Agent**. A key-free **copy to web AI → paste back** relay workflow is also supported.

<br>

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

<br>

## Local Engines & Requirements

All speech recognition and alignment run locally. Models download on demand with resume support and external drive storage.

| Engine | Languages | Highlights | Size | Rec. RAM |
| :--- | :--- | :--- | :---: | :---: |
| **Anime Whisper** | Japanese | Natural spoken flow, hallucination filtering, dual-check ready | ~2.8 GB | ≥ 12 GB |
| **Qwen3-ASR + CTC** | Japanese | Character-level alignment, tight timing, Apple Silicon MPS | ~3.8 GB | ≥ 8 GB |
| **FireRedASR2-AED** *(optional)* | Chinese, 20+ dialects, ZH/EN | High-accuracy Chinese ASR with punctuation, ITN & alignment | ~1.3 GB | ≥ 8 GB |
| **Parakeet-TDT v3** *(optional)* | English + 25 European languages | Auto language detection, native casing, punctuation & word timestamps | ~670 MB | ≥ 4 GB |

> Recommended hardware: 8 GB RAM minimum (12 GB+ for dual-engine workflows), 10–15 GB free disk space depending on selected models.

<br>

## More Details

<details>
<summary>More screenshots (Transcription & Local Engine Preferences)</summary>

<br>

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="assets/images/transcribe.jpg" alt="Local Transcription and Script Alignment" width="100%">
      <br>
      <sub><strong>Local Transcription &amp; Script Alignment</strong> · Single/dual engines, vocal separation &amp; forced alignment</sub>
    </td>
    <td width="50%" valign="top">
      <img src="assets/images/settings.jpg" alt="Preferences: Local Hardware Acceleration and Engine Overview" width="100%">
      <br>
      <sub><strong>Hardware &amp; Engine Overview</strong> · Automatic Apple Silicon MPS detection &amp; model status</sub>
    </td>
  </tr>
</table>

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
