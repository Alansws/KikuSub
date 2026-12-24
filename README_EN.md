<p align="center">
  <img src="assets/app-icon.png" width="96" alt="KikuSub">
</p>

<h1 align="center">KikuSub</h1>

<p align="center">
  <strong>Free, 100% local macOS subtitle studio &amp; language-learning workbench</strong><br>
  <sub>For video creators, independent subbers, language learners, and DLsite translators · Apple Silicon local ASR, reusable style memory &amp; Agent CLI</sub>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square" alt="License: MIT"></a>
  <a href="https://github.com/Alansws/KikuSub/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Alansws/KikuSub/ci.yml?branch=main&style=flat-square&label=CI" alt="CI"></a>
  <img src="https://img.shields.io/badge/macOS-12%2B-000000?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+">
  <img src="https://img.shields.io/badge/Apple%20Silicon-arm64-555555?style=flat-square" alt="Apple Silicon">
  <a href="https://github.com/Alansws/KikuSub/releases"><img src="https://img.shields.io/badge/Release-v1.1.0-2f6feb?style=flat-square" alt="Version 1.1.0"></a>
  <a href="FAQ_EN.md"><img src="https://img.shields.io/badge/FAQ-Quickstart-brightgreen?style=flat-square" alt="FAQ"></a>
  <a href="README.md"><img src="https://img.shields.io/badge/README-中文-lightgrey?style=flat-square" alt="中文"></a>
</p>

<p align="center">
  <a href="#who-kikusub-is-for">Who It's For</a> ·
  <a href="#accurate-subtitles-without-speaking-the-language">Review & Agent</a> ·
  <a href="#consistent-translation-style">Style Library</a> ·
  <a href="#learn-languages-from-raw-media">Language Learning</a> ·
  <a href="#built-for-dlsite-translators">DLsite Ready</a> ·
  <a href="#languages--local-engines">Languages</a> ·
  <a href="#installation">Install</a> ·
  <a href="FAQ_EN.md">FAQ</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/images/workbench-dark.jpg">
  <source media="(prefers-color-scheme: light)" srcset="assets/images/workbench.jpg">
  <img src="assets/images/workbench.jpg" alt="KikuSub Review Console (auto light/dark)">
</picture>

<p align="center">
  <sub>100% local Apple Silicon inference. Your media stays on your Mac, with zero per-minute fees and <code>ffmpeg</code> bundled out of the box.</sub>
</p>

---

## Who KikuSub Is For

| Audience | Common Friction | How KikuSub Helps |
| --- | --- | --- |
| **Video Creators & Independent Subbers** | Cloud ASR charges per minute; hard to catch errors or burn clean styled subtitles | 100% local transcription, dual-engine diffing, voice-clone playback, and hardware-accelerated export |
| **Language Learners** | Raw videos have no subs; looked-up words vanish right after you close the tab | Multi-language local ASR; save any word with its **original sentence and audio clip**, highlighted whenever it reappears |
| **DLsite Translators & Localization Teams** | Clunky web translation tools, multi-track chaos, and strict rejection rules | Local multi-track collections, script forced alignment, and built-in **11-rule DLsite QA** with one-click timing fixes |

> New to KikuSub? The core workflow takes just 3 steps: **Import media (`⌘1`) → Transcribe locally (`⌘2`) → Review, translate & export (`⌘3` / `⌘8`)**. See [FAQ & Quickstart Guide](FAQ_EN.md).

---

## Accurate Subtitles Without Speaking the Language

You don't need fluency to catch transcription errors or fix timing when the workflow surfaces the exact disagreements for you:

1. **Cross-check with two engines, inspect only real diffs**
   Run two local ASR models back-to-back or re-transcribe a single line on demand. KikuSub ignores trivial punctuation differences and highlights only word-level disagreements, while grouping gaps, repeats, garbles, and timing issues into a single QA list.
2. **Verify by ear when you can't read the script**
   On any line, compare **original audio / Engine A voice-clone readout / Engine B readout** side by side to hear which version matches the speaker. Still unsure? Type what you heard as a phonetic hint and let AI arbitrate with surrounding context. On-screen text is handled via Apple Vision OCR.
3. **Collaborate with an external AI Agent while staying in control**
   The bundled `kikusub` CLI and companion Agent skill let Claude Code, Codex, or Antigravity attach directly to your running KikuSub window. Agents can inspect audio slices, work through lines you flagged as uncertain, and batch-polish translations. **Every edit syncs live to the UI and lands in the 200-step `⌘Z` undo stack with history snapshots.**
4. **Flexible AI setup, with full offline mode for sensitive media**
   Work however you prefer: copy/paste with any web AI for free (no API key required), connect an API directly, or enable **Sensitive Mode** to keep text and frames strictly local with LM Studio.

![Dual-engine diff comparison](assets/images/dual-view.jpg)

```bash
# Attach an Agent to a running KikuSub instance via CLI
kikusub open "/path/to/voice_track.wav" --pin --json
kikusub transcribe --engine qwen --dual whisper --json
kikusub uncertain list --status open --with-context 10 --json
kikusub qa timeline --align --json && kikusub qa final --json
```

---

## Consistent Translation Style

Even accurate transcripts fall flat when translated in a stiff, inconsistent tone. Re-explaining your preferences in every new chat is tedious and rarely holds up across long projects.

KikuSub turns your manual edits into a local style library that carries over across releases:

- **Save edits as reference examples (Style Library `⌘0`)**: Store `(source / initial draft / preferred translation)` triplets directly from the review console, organized into separate profiles per series or genre.
- **Context-aware few-shot recall**: Future translations automatically pull pinned examples, term preferences, and context-matched past edits into the prompt so the voice stays consistent without relying on vague style adjectives.
- **Distill patterns into reusable rules**: Analyze recurring edits locally or ask your Agent over CLI to review your style library and summarize it into reusable prompt templates.
- **Consistent glossaries**: Auto-discover character names and terminology across the script and unify them in one click. When a glossary entry conflicts with the active style profile, your style preference takes priority.

![Style Library: contrastive triplets and pinned examples](assets/images/style.jpg)

---

## Built for DLsite Translators

Built around voice dramas, ASMR, doujin games, and video localization so you don't have to fight browser-based subtitle editors:

- **Built-in 11-rule DLsite compliance QA**: Checks `1.0s–12.0s` duration limits, CPS/CPL pacing, multi-speaker `- ` newline exemptions, forbidden omission placeholders, stray tags/control characters, translator signatures, glossary mismatches, and untranslated lines, with one-click alignment repair.
- **Forced alignment for official scripts**: Drop in an existing script and generate accurate timestamps with the DLsite timing preset instead of transcribing from scratch.
- **Multi-track collections**: Group every track of a release into one collection that shares its glossary and style profile.
- **Audio & stereo awareness**: Vocal separation reduces false triggers under heavy BGM; stereo channel checks catch panned lines; non-verbal breaths and sounds are filtered with a reviewable QA toggle.
- **Fast editing & clean delivery**: Waveform seam rolling (`R` snaps seam to playhead), frame stepping, 0.25×–4× variable speed, IINA-style fullscreen, SRT/VTT/ASS/TXT export, chapter merge/split, and hardware-accelerated video export (including cover art + outer-glow hardsubs for audio-only works, with live Dock progress).

![Live preview and export](assets/images/export.jpg)

---

## Learn Languages from Raw Media

Turn unsubtitled videos, podcasts, or voice works into a practical vocabulary workflow:

- **Save any word with its original sentence and audio**: Capture words straight from a subtitle line. KikuSub automatically keeps the full sentence context, trims the source audio clip (Opus), and fills in readings.
- **Automatic re-encounter highlighting & jump-back**: Whenever a saved word appears again in a later line or another video, it highlights right inside the subtitle list and video overlay. Hover to see its meaning and encounter count, or **click to jump straight back to the card, original sentence, and audio clip**.
- **Lightweight review & portable decks**: Group word families, drill with built-in SRS flashcards, export to Anki, or generate a self-contained offline HTML study pack with progress sync-back. Your lexicon stays strictly isolated from AI translation prompts.

![Personal Lexicon](assets/images/lexicon.jpg)

---

## Languages & Local Engines

All transcription and alignment run locally on your Mac. Download only the engines you need (external drives and resumable downloads supported):

| Engine | Languages | Highlights | Size | Min RAM |
| --- | --- | --- | --- | --- |
| **Anime Whisper** | Japanese | Natural spoken flow, built-in hallucination filter, dual-review capable | ~2.8 GB | ≥ 12 GB |
| **Qwen3-ASR + CTC** | Japanese | Character-level alignment, tight timestamps, Apple Silicon MPS, dual-review capable | ~3.8 GB | ≥ 8 GB |
| **FireRedASR2-AED** *(optional)* | Chinese, 20+ dialects, ZH-EN mixed | High-accuracy Chinese ASR with punctuation, ITN & Qwen3 forced alignment | ~1.3 GB | ≥ 8 GB |
| **Parakeet-TDT v3** *(optional)* | English & 25 European languages | Auto language detection, native casing, punctuation & word timestamps | ~670 MB | ≥ 4 GB |

---

## Installation

> Current release: **v1.1.0** · See [Releases](https://github.com/Alansws/KikuSub/releases) for full release notes.

| Item | Requirement |
| --- | --- |
| **OS** | macOS 12 or later (Apple Silicon: M1 / M2 / M3 / M4) |
| **Memory** | 8 GB minimum for single engine; ≥ 12 GB recommended for dual-engine mode |
| **Storage** | 10–15 GB recommended depending on installed engines (external drives supported) |
| **Dependencies** | None (`ffmpeg` and `ffprobe` are bundled inside the app) |

**Option 1: Direct Download (Recommended)**

1. Download the latest `.dmg` from [Releases](https://github.com/Alansws/KikuSub/releases) and drag `KikuSub.app` into **Applications**.
2. On first launch, right-click → **Open**, or run once in Terminal:
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```

**Option 2: Homebrew Cask**

```bash
brew tap alansws/kikusub https://github.com/Alansws/KikuSub.git
brew install --cask kikusub
```

The setup wizard guides you through choosing a model folder (external SSDs supported) and downloading engines on demand. Built-in release update checks are available under **Preferences → Environment & Diagnostics**. Need help? Check [FAQ_EN.md](FAQ_EN.md).

---

## More Details

<details>
<summary><b>More Screenshots (Transcribe, Translate, Engines & Agent Setup)</b></summary>

<br>

**Local Transcription & Script Alignment**
![Transcribe view](assets/images/transcribe.jpg)

**Bilingual Translation (Style Calibration, Edit Capture & Keyless Web Relay)**
![Bilingual translation](assets/images/translate-view.jpg)

**Preferences: Local Engines & Hardware Overview**
![Preferences: Engines](assets/images/settings.jpg)

**Preferences: Local LLM & One-Click Agent CLI Setup**
![Preferences: Local & Agent](assets/images/settings-ai.jpg)

</details>

<details>
<summary><b>Keyboard Shortcuts (Customizable in Preferences)</b></summary>

- **Views**: `⌘1`–`⌘8` workflow views, `⌘9` Lexicon, `⌘0` Style Library, `⌘,` Preferences, `⇧⌘P` Command Palette
- **Playback & Timing**: `←` / `→` frame step, `⌘←` / `⌘→` 1s step, `1` / `3` speed (`2` pause, `⇧2` reset 1×), `Q` / `E` snap in/out, `R` roll seam to playhead, `W` split, `M` marker
- **Tools**: `⌘F` find/replace, `⌘⇧L` clean punctuation, `⌘⇧Y` lexicon lookup, `⌘B` bookmark, `⌥⌘U` uncertain flag, `⌘Z` undo

</details>

<details>
<summary><b>Build from Source</b></summary>

```text
core/       Python kernel (ASR, alignment, QA, export, lexicon, style memory)
server/     FastAPI local service (REST API, WebSocket, persistence, snapshots)
desktop/    Electron main process + Svelte 5 UI + bundled Agent skill
tools/      Checks, headless screenshots, packaging & kikusub CLI
tests/      pytest regression suite
```

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
brew install ffmpeg

cd desktop && npm install && npm run build && npm start

# Package & full check
bash tools/pack/fetch_ffmpeg.sh
bash tools/pack/rebuild.sh
bash tools/check/tier.sh l2
```

See [`AGENTS.md`](AGENTS.md), [`DESIGN.md`](DESIGN.md), and [`CONTRIBUTING.md`](CONTRIBUTING.md) for contributor guidelines.

</details>

---

## License

- KikuSub source code is licensed under the [MIT License](LICENSE).
- Speech recognition and alignment model weights follow their respective upstream licenses. Only process media you have rights to use.
- Distributed bundles include static `ffmpeg` / `ffprobe` builds from [Martin Riedl Build Server](https://ffmpeg.martin-riedl.de/) (**GPLv3**). License text and checksums live in `Contents/Resources/bin/`; source is available at [ffmpeg.org](https://ffmpeg.org/download.html).
