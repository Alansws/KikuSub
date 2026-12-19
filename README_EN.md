<p align="center">
  <img src="assets/app-icon.png" width="108" alt="KikuSub Icon">
</p>

<h1 align="center">KikuSub</h1>

<p align="center">
  <strong>A Local-First macOS Subtitle Workbench for Japanese Film, Anime, Audio Dramas &amp; Raw Video</strong><br>
  <sub>From local ASR and forced script alignment to frame-accurate waveform review, AI polish/translation, and chaptered bilingual video delivery — all on your Mac.</sub>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square" alt="License: MIT"></a>
  <a href="https://github.com/Alansws/KikuSub/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Alansws/KikuSub/ci.yml?branch=main&style=flat-square&label=CI" alt="CI"></a>
  <img src="https://img.shields.io/badge/macOS-12%2B-000000?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+">
  <img src="https://img.shields.io/badge/Apple%20Silicon-arm64-555?style=flat-square" alt="Apple Silicon">
  <img src="https://img.shields.io/badge/version-1.1.0-2f6feb?style=flat-square" alt="v1.1.0">
  <a href="README.md"><img src="https://img.shields.io/badge/Docs-%E4%B8%AD%E6%96%87-lightgrey?style=flat-square" alt="Chinese"></a>
</p>

![KikuSub review desk: video monitor, zoomable waveform timeline, bilingual subtitle lane and right inspector](assets/images/workbench.jpg)

> Demo footage from *The Garden of Words*, showing Japanese source lines, Chinese translation, and frame-accurate waveform review.

---

## Why KikuSub

When subtitling **Japanese anime, dramas, films, Galgame captures, or voice dramas**, generic transcription tools and legacy timing editors each fall short: generic ASR swallows quiet breaths, fires cues early, and hallucinates over dense BGM; traditional editors scatter transcription, proofing, AI translation, and encoding across four or five separate apps.

**KikuSub** brings the entire workflow into one native-feeling **macOS Native Pro Studio** desktop workbench built for Apple Silicon — your media never leaves your machine, with zero per-minute billing.

### Capability Overview

| Stage | Highlights |
| --- | --- |
| **Import & Library** | Drag in video, audio, or subtitles; Final Cut Pro-style import policies (**Leave in place / Copy to managed library via APFS zero-extra-space clonefile / Ask every time**), one-click Consolidate, and safe **Reset / Delete Project** (never touches original media); lightweight 480p viewing proxies for MKV/HEVC with an 8 GiB LRU cache |
| **Transcribe & Script Align** | Dual Japanese engines — **Anime Whisper** (natural conversational flow) and **Qwen3-ASR + CTC** (per-syllable timing), plus optional **FireRedASR2-AED** (Chinese + forced alignment) and **Parakeet-TDT v3** (25+ European languages); WhisperSeg/Silero VAD, Demucs vocal separation, dual-engine sequential runs, and **existing-script forced alignment** |
| **Review & Verification** | Video monitor + continuously zoomable waveform + **50-step unified undo**; QA queue and **11-kind Timeline QC** (unified DLsite Audio default standard, one-click 0 ms snapping, and CLI `kikusub qa timeline`); dual-engine row-by-row diff and single-line AI arbitration (mixed romaji clue extraction + one-click external AI prompt copy); local OmniVoice zero-shot voice cloning & macOS Apple Vision on-screen OCR |
| **Three AI Lanes & Agent CLI** | **Locked-axis polish** (1:1 timecode protection), **Re-segment polish** (redraw cue boundaries), and **Bilingual translation** (parallel track); works via free external web copy-paste, local LM Studio/Ollama, direct API, or full external-agent automation via the bundled **Skill + `kikusub` CLI** |
| **Cross-Film Compounding** | **Personal Lexicon (`⌘9`)** three-view workbench (Library / Word Families / FSRS-6 SRS Review + Opus source audio clips + standalone offline interactive HTML study pack & AnkiConnect / TSV export); **Glossary** and **Style Calibration Library (`⌘0`)** turn your post-edit corrections into strictly isolated, dynamically recalled translation constraints |
| **Video & Subtitle Delivery** | Interactive monitor + waveform trim + multi-chapter merge or per-chapter split export; streamlined 3-subtab video inspector (`General / Style / Encode`), HandBrake-style quality/bitrate control, VideoToolbox zero-copy encoding, default container chapter points, audio-only static cover video, and unified **macOS Dock dual-capsule progress with ETA** across all long tasks |

---

## End-to-End Workflow

The sidebar follows the real production sequence (**Prepare → Review → Deliver**), with four cross-film resource libraries at the bottom (**Personal Lexicon `⌘9`**, **Glossary**, **Style Calibration `⌘0`**, and **Prompt Hub**) and a draggable floating **Preferences window (`⌘,`, MacWhisper-style 4-group × 8-tab layout with live search)** in the toolbar. Light/dark appearance, four dual-mode palettes (Clear Cobalt / Rose Pine / Everforest / Darkroom Amber), and subtitle typography (Sans / Mincho) are fully orthogonal.

### 1. Transcription & Forced Script Alignment

![Transcribe view: engine picker, scenario toggles and existing-script forced alignment; expert parameters stay collapsed](assets/images/transcribe.jpg)

- **Two Japanese engines built for different jobs**: Anime Whisper excels at natural dialogue and long-form continuity; Qwen3-ASR with CTC alignment pins cue boundaries to the exact spoken onset for fine timing and mastering. Both run locally on Apple Silicon.
- **Tuned for dense BGM, breaths, and onset drift**: defaults to WhisperSeg VAD (low false triggers on music/ambience, with Silero available), optional Demucs vocal separation (by default feeding VAD only so ASR hears un-degraded Japanese voiceless consonants), and silence-boundary onset repair.
- **Forced alignment for existing scripts**: already have a Japanese script or transcript? Import and clean it directly in the Transcribe page's **Script Alignment** card to run two-stage forced alignment and produce an accurate timeline without re-transcribing.
- **Dual-engine sequential runs & range transcription**: on Macs with ≥ 12 GB RAM, run primary and secondary engines back-to-back in a single job — primary lands in Review, secondary populates the comparison column, and missing credible lines feed into the QA queue. Range transcription defaults to replacing only the selected span, and cancelling mid-run preserves completed segments.

### 2. Review Console & Dual-Engine Verification

![Dual-engine review: side-by-side comparison ignoring punctuation noise, with inline audition and one-click adoption](assets/images/dual-view.jpg)

- **Tightly coupled video, waveform, and table**: click to seek, drag past 4 px to select; frame-step (`←` / `→`) at native FPS, set In/Out (`Q` / `E`), split (`W`), use stepless playback speed (`1` / `2` / `3`, 0.25×–4×), and add or merge cues directly from the waveform.
- **QA queue & Timeline QC**: flags quiet lines, non-verbal breaths, and secondary-engine catches; includes shared frontend/backend **11-kind Timeline QC** (unified DLsite Audio default standard covering CPS, min/max duration, multi-speaker newline rules, character compliance, overlaps, short gaps, glossary consistency, untranslated lines, and CPL), with one-click 0 ms snapping and CLI `kikusub qa timeline`.
- **Dual-engine diff + misheard-clue AI arbitration**: compare two transcripts with punctuation noise filtered out. When neither engine nails a quiet or fast line, type what you heard (kana or mixed romaji hints) and let AI infer the most plausible Japanese using surrounding context — or click **Copy for External AI** (with configurable context radius) to paste into any web LLM without an API key.
- **Built for long proofing sessions**:
  - **Proofing bookmark (`⌘B` / `⇧⌘B`)**: one persistent "how far I've proofed" watermark per film, also surfaced on the Import page.
  - **Uncertain flags (`⌥⌘U`) & lossless single-line WAV export**: flag tricky lines for isolated review or export any cue as lossless PCM WAV (0.5 s default padding).
  - **Voice cloning & on-screen OCR**: audition lines with macOS system voices or zero-shot local **OmniVoice** cloning from a 3–10 s character sample; capture on-screen title cards via native **Apple Vision** without spawning visible windows.
  - **Decoupled chapters & cue points**: drop zero-width cue points (`M`) or create range chapters freely without splitting existing chapters.

### 3. Three AI Lanes: Lock the Timeline First

![Locked-axis polish: review script A, reference B, and AI draft compared row by row before applying](assets/images/polish-view.jpg)

All AI changes arrive as reviewable proposals — never silent overwrites — and revert in a single `⌘Z`:

1. **Locked-axis polish (`⌘5`)**: edits Japanese text only while keeping cue count and timecodes strictly 1:1, guarded by a source fingerprint (`digest`) so stale proposals can never land on modified cues.
2. **Re-segment polish (`⌘6`)**: explicitly permits redrawing cue splits and timecodes when segmentation itself needs work.
3. **Bilingual translation (`⌘7`)**: writes to an independent parallel track, leaving source text and timing untouched; supports filling only untranslated lines without touching accepted translations.

![Bilingual translation: parallel track workflow with pre-send style calibration preview](assets/images/translate-view.jpg)

- **One shared chunking engine**: splits long films into ~150-line batches at the widest silence gaps; changing batch size re-cuts batches without truncating your selected range.
- **Flexible execution channels**: defaults to **External manual** when no API key is set (copy batched prompts, paste back with automatic alignment); route to local **LM Studio / Ollama** for offline privacy; or configure direct API access (with pre-flight confirmation and instant cancellation that preserves completed chunks).
- **External Agent control (Skill + CLI)**: install the bundled skill and `kikusub` CLI in one click under *Settings → Agent & AI* so external agents (Claude Code, Codex, etc.) can drive transcription, gap scanning, polishing, translation, and export with automatic undo checkpoints and strict sensitive-media isolation (`kikusub mode sensitive`).

![Settings → Agent & AI: external agent setup, local LLM configuration, and direct API settings](assets/images/settings-ai.jpg)

### 4. Compounding Assets: Personal Lexicon & Style Calibration

![Personal lexicon: Library, Word Families, and SRS Review views with automatic romaji and source audio clips](assets/images/lexicon.jpg)

- **Personal Lexicon (`⌘9` / `⌘⇧Y` quick lookup)**: a three-view workbench (**Library / Families / Review**) with its own 50-step undo stack. Capturing a term generates offline romaji and slices an Opus clip from the source line; organize parent/derived word-family trees, practice with a built-in **FSRS-6** 4-rating SRS reviewer, push cards via **AnkiConnect**, and export a **standalone offline interactive HTML study pack** (3 themes, 4 quiz modes, embedded audio, lossless progress sync back into KikuSub) or **Anki TSV**. Strictly for human reference — **never auto-replaces subtitles or enters AI prompts**.
- **Style Calibration Library (`⌘0`)**: captures your translation edits as `(source | AI draft | preferred translation)` triples in strictly isolated groups (with single-line capture, whole-film harvest, batch move/copy across groups, and independent 50-step undo). On subsequent translations, relevant examples are dynamically recalled within a character budget, and can be distilled into reusable V2 prompt templates.

![Style calibration: contrastive triples, term preferences and per-film pass rate with one-click rule distillation](assets/images/style.jpg)

### 5. Pro Video & Subtitle Delivery

![Export view: live subtitle preview, waveform trimming and 3-subtab inspector](assets/images/export.jpg)

- **Interactive monitor, zoomable waveform & chapter merge/split**: set In/Out (`I` / `O`), drag waveform handles, or pick chapter bands; multiple chapters merge into one video by default or split into per-chapter files with rebased subtitles and container chapters. Audio-only projects can bind a static cover image to produce ultra-low-bitrate HD captioned video.
- **Streamlined 3-subtab video inspector (`General / Style / Encode`)**:
  - **General**: burned-in hard subs, soft-subtitle MP4/MKV, or fast lossless remux; source/translation/bilingual track selection; container chapter points enabled by default; short-video aspect ratios (9:16, 16:9, 3:4, 4:5, 1:1 with crop / blurred background / letterbox) and automatic iPhone portrait orientation handling.
  - **Style**: 6 built-in typography presets with live 1:1 frame preview; bilingual SRT writes source and translation as distinct cues on the same timeline.
  - **Encode**: HandBrake-style **Quality-first** default (0–100 slider mapped to `-crf` / `-q:v`) with size estimation and custom export presets, plus **Bitrate-first** mode; zero-copy **VideoToolbox** hardware encode/decode, automatic **HLG/HDR → Rec.709** tone mapping, and 3 CPU profiles (`Quiet / Balanced / Max`).
- **Unified macOS Dock dual-capsule progress**: transcription, script alignment, proxy generation, and export all report floating-point progress and smoothed ETA to the Dock icon, with pause/resume and sleep prevention.

### 6. Workspace Persistence, Managed Media Library & Storage Governance

- **Final Cut Pro-style media import & project lifecycle**: choose **Leave in place** (default), **Copy to library** (uses macOS APFS `clonefile` on the same volume for instant copy with zero extra initial space so projects survive moving/deleting originals), or **Ask every time**; right-click any project on the Import page to **Consolidate**, **Reset**, or **Delete Project** (clears snapshots and sidecar caches without ever touching original media).
- **Continuous autosave & active-job quit guard**: cues, translations, chapters, bookmarks, uncertain flags, export settings, AI drafts, and playhead position persist automatically with zero cross-project leakage; quitting checks active background jobs, flushes renderer state cleanly, and presents a structured cleanup dialog (checked = clean) where workspace snapshots and the managed media library are always protected.

![Settings view: hardware acceleration, model management and storage governance](assets/images/settings.jpg)

---

## Requirements & Installation

> Current version **v1.1.0** (Apple Silicon / macOS 12+); release notes are on [Releases](https://github.com/Alansws/KikuSub/releases).

- **Hardware**: Apple Silicon (M1 / M2 / M3 / M4) Mac, macOS 12 or later
- **Memory**: 8 GB minimum for single-engine transcription (Anime Whisper peaks ~6.7 GB; Qwen3-ASR ~5.1 GB); 12 GB+ required for dual-engine sequential runs
- **Disk space**: 15 GB recommended (both main Japanese models total ~6.6 GB, plus proxy cache and exports)
- **Zero prerequisites**: release builds bundle static audio/video binaries — **no Homebrew or manual ffmpeg install needed**

### Install

1. Download the latest build from [Releases](https://github.com/Alansws/KikuSub/releases) and drag `KikuSub.app` into Applications.
2. **First-launch approval**: builds are ad-hoc signed and not notarized. Right-click the app and choose *Open*, or run once in Terminal:
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```
3. **First-run wizard**: pick a model directory (external drives supported) and download your preferred engine(s) with resume support (set `HF_ENDPOINT` to switch endpoints).

---

## Advanced & Developer Guide

<details>
<summary><b>Optional Engines & Key Shortcuts</b></summary>

- **Optional engines** (disabled by default; enable in *Settings → Engines & Models*):
  - **FireRedASR2-AED** (~1.35 GB, with FireRedPunc): Chinese primary engine paired by default with **Qwen3-ForcedAligner-0.6B** (~1.85 GB, MPS accelerated) for millisecond forced alignment, Chinese ITN normalization, and multi-threaded batched decoding.
  - **Parakeet-TDT v3** (~670 MB): English + 25 European languages on ONNX CPU.
- **Key shortcuts** (fully customizable via `⌘K`):
  - Navigation: `⌘1`…`⌘8` workflow views, `⌘9` Personal Lexicon, `⌘0` Style Calibration, `⌘,` Preferences
  - Playback & timing: `←` / `→` frame step, `⌘←` / `⌘→` 1 s step, `1` / `3` stepless speed (`2` pause, `⇧2` reset 1×), `⇧Space` audition line, `Q` / `E` set In/Out, `W` split, `N` snap, `M` insert cue point
  - Proofing tools: `⌘F` find & replace, `⌘⇧L` bulk punctuation cleanup, `⌘⇧J` strip leading fillers, `⌘⇧Y` lexicon lookup, `⌘B` / `⇧⌘B` proofing bookmark, `⌥⌘U` uncertain flag, `⌘Z` 50-step unified undo

</details>

<details>
<summary><b>Architecture, Building from Source & Testing</b></summary>

**Repository layout**

```text
core/       Pure Python algorithm core (no UI/web framework imports): VAD, ASR, script alignment, segmentation, proposal validation, lexicon, style memory, storage, export planning
server/     FastAPI local sidecar: REST, WebSocket, media streaming, workspace persistence
desktop/    Electron main process + Svelte 5 renderer (macOS Native Pro Studio UI + bundled Agent skill)
tools/      Tiered verification (tier.sh), windowless screenshot regression (shots/), evaluation harness (eval/), packaging (pack/), CLI (kikusub/)
assets/     App icon source, social preview, and public README screenshots
tests/      pytest regression suite (including cross-runtime parity fixtures and P0 regression markers)
```

**Run from source**

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt
brew install ffmpeg                    # required for local development only

cd desktop && npm install && npm run build && npm start
```

> Engineering rules, UI design tokens, and windowless verification standards are in [`AGENTS.md`](AGENTS.md), [`DESIGN.md`](DESIGN.md), and [`CONTRIBUTING.md`](CONTRIBUTING.md); desktop shell internals are documented in [`desktop/README.md`](desktop/README.md).

**Build standalone `.app` & run verification gates**

```bash
bash tools/pack/fetch_ffmpeg.sh        # first build: download bundled static ffmpeg / ffprobe
bash tools/pack/rebuild.sh             # build sidecar + renderer, assemble and ad-hoc sign .app (windowless)
bash tools/pack/verify_bundled_ffmpeg.sh

source .venv/bin/activate
bash tools/check/tier.sh l0            # static guards (~6s)
bash tools/check/tier.sh l2            # full pre-merge gate (pytest + ruff + tsc + svelte-check + test:main)
```

</details>

---

## License

- KikuSub source code is licensed under the [MIT License](LICENSE).
- AI speech, alignment, and voice-cloning model weights remain subject to their respective upstream licenses; only process media you are authorized to use.
- Packaged `.app` releases bundle static `ffmpeg` / `ffprobe` binaries from [Martin Riedl Build Server](https://ffmpeg.martin-riedl.de/) (FFmpeg 9.1, **GPLv3**). Full license text, attribution, and sha256 verification metadata are stored in `Contents/Resources/bin/`; upstream source is at [ffmpeg.org](https://ffmpeg.org/download.html).
