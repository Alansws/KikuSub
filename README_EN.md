<p align="center">
  <img src="assets/app-icon.png" width="104" alt="KikuSub Logo">
</p>

<h1 align="center">KikuSub</h1>

<p align="center">
  <strong>Local-first macOS subtitle studio for Japanese anime, film, drama CDs, and raw media</strong><br>
  <sub>From on-device ASR, script forced alignment, frame-accurate waveform review, and QA v2, to 3-lane AI translation and HandBrake-grade video delivery — everything stays on your Mac.</sub>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square" alt="License: MIT"></a>
  <a href="https://github.com/Alansws/KikuSub/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Alansws/KikuSub/ci.yml?branch=main&style=flat-square&label=CI" alt="CI"></a>
  <img src="https://img.shields.io/badge/macOS-12%2B-000000?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+">
  <img src="https://img.shields.io/badge/Apple%20Silicon-arm64-555555?style=flat-square" alt="Apple Silicon">
  <img src="https://img.shields.io/badge/Version-1.1.0-2f6feb?style=flat-square" alt="Version 1.1.0">
  <a href="README.md"><img src="https://img.shields.io/badge/README-中文-lightgrey?style=flat-square" alt="Chinese README"></a>
</p>

<p align="center">
  <a href="#feature-matrix">Features</a> ·
  <a href="#workflow-tour">Workflow</a> ·
  <a href="#compounding-assets">Lexicon & Style</a> ·
  <a href="#agent-automation--zero-leak-privacy">Agent & CLI</a> ·
  <a href="#requirements--installation">Install</a> ·
  <a href="#developer-guide">Developers</a>
</p>

![KikuSub Review Console (Light Mode): video monitor, continuous-zoom waveform, bilingual subtitle tracks, and inspector](assets/images/workbench.jpg)

> Demo footage from *The Garden of Words*, showing Japanese source, Chinese translation, dual-engine diff, and frame-accurate waveform review.

---

## Why KikuSub

Subtitling **Japanese anime, films, drama CDs, and Galgame captures** usually breaks across four or five disconnected tools: generic ASR swallows whispers, fires early, and hallucinates over dense BGM, while traditional subtitle editors lack local recognition, AI review lanes, and hardware video encoding.

**KikuSub** unifies the entire pipeline inside a single **macOS Native Pro Studio** workspace:

- **Local-first by design**: Your media never leaves your Mac, there are no per-minute cloud charges, and static `ffmpeg` / `ffprobe` binaries are bundled out of the box.
- **Tuned for Japanese & complex soundscapes**: WhisperSeg / Silero segmentation, Demucs `vad_only` vocal separation, stereo speech-ear routing, and elastic coverage audits handle whispers and heavy BGM alike.
- **Bounded, undoable AI collaboration**: Polishing, re-segmenting, and translation are delivered as diff proposals guarded by source-fingerprint digests and a 50-step unified undo stack — supporting manual web AI, local LM Studio / Ollama, direct APIs, and full external Agent automation.
- **Compounds across projects**: Personal Lexicon, Glossary, Style Calibration, and Prompt Hub persist independently with live WebSocket sync and snapshot rollbacks.

```mermaid
flowchart LR
    A["01 Prepare<br/>Managed Ingest · Multi-Engine ASR<br/>Script Forced Alignment"] --> B["02 Review<br/>Frame Waveform · QA v2<br/>Dual-Engine Diff · Report v2"]
    B --> C["03 Deliver<br/>3-Lane AI · Parallel Translation<br/>VideoToolbox Export"]
    D["Compounding Assets<br/>Lexicon · Glossary · Style · Prompts"] -.-> B
    D -.-> C
    E["Automation<br/>kikusub CLI + Agent Skill + Sensitive Mode"] -.-> A
    E -.-> B
    E -.-> C
```

---

## Feature Matrix

| Area | Highlights |
| --- | --- |
| **Ingest & Project Lifecycle** | Final Cut Pro–style ingest (**Leave in Place / APFS `clonefile` zero-overhead Copy / Ask**); **continuous autosave, playhead persistence, zero-bleed project switching**; safe reset/delete (never touches source media); 480p proxy with 8 GiB LRU eviction & **multi-file batch queue** |
| **Multi-Engine ASR & Acoustics** | Dual flagship Japanese engines — **Anime Whisper** (natural dialogue) and **Qwen3-ASR + CTC** (character-level timing) — plus optional **FireRedASR2-AED** (Chinese + ForcedAligner) and **Parakeet-TDT v3** (English + 25 EU languages); **dual-engine sequential mode** (≥12 GB RAM), **stereo-aware coverage audit & VAD-verified speech-ear routing**, range transcription, and script forced alignment |
| **Review Console & Fullscreen** | Video monitor + continuous-zoom waveform + **50-step unified history**; **IINA-style fullscreen playback** (OS cursor bridge & Dock avoidance); 0.25×–4× continuous speed, frame stepping, magnetic snapping, **decoupled chapter ranges vs. point markers**; **OmniVoice** zero-shot voice cloning & **Apple Vision** on-screen OCR |
| **QA v2 & Report v2** | Denoised **QA v2** (drops noisy similarity heuristics while keeping objective garble/repeat sentinels & acoustic gaps); **11-kind timeline QA** (DLsite default, one-click 0ms snap); media-identity persistent queue & **50-cue chunked review**; **Report v2** project health & persistent receipt lifecycle (no more restart 404s) |
| **3-Lane AI & Automation** | **Lock-axis Polish** (1:1 locked + `digest` guard), **Reshape** (re-segment & re-time), **Parallel Translation** (gap-fill untouched lines + `banned_zh` post-lint); manual web copy-paste, local LM Studio / Ollama, direct API, and **bundled Agent Skill + `kikusub` CLI** |
| **Compounding Assets** | **Personal Lexicon (`⌘9`)** 3-view studio (Library / Word Family / FSRS-6 SRS + Opus audio slices + offline interactive HTML review pack & AnkiConnect / TSV); **Glossary** (single-pass longest-match `plan_apply`); **Style Calibration (`⌘0`)** with strict group isolation & dynamic prompt injection; **live WebSocket sync (`⌘R`) & snapshot rollback (`kikusub backup`)** |
| **Video & Subtitle Delivery** | Live 1:1 subtitle overlay, waveform trimming, multi-chapter merge or split export; General / Style / Encoding inspector; HandBrake-style quality-first / bitrate-first control, **VideoToolbox zero-copy HW encode**, HLG/HDR → Rec.709, audio-with-cover static HD video; **macOS Dock dual-capsule progress & ETA** |

---

## Workflow Tour

### 01 · Prepare: Local Transcription Built for Japanese Acoustics

![Transcribe view: output target, waveform range, local engines, glossary, and script forced alignment](assets/images/transcribe.jpg)

- **Three-axis job orchestration**: Choose output (**Main / Second Opinion / Both**), scope (full media or dragged waveform range), and engine. Canceling saves completed cues automatically.
- **Built for dense BGM & whispers**: Uses **WhisperSeg** by default (or Silero) with **Demucs** `vad_only` vocal separation — detection hears clean vocals while ASR still reads the original mix to preserve Japanese unvoiced consonants.
- **Stereo coverage & speech-ear routing**: Stereo-aware coverage audits detect elastic multi-hit gaps and burst clusters, routing panned/uncorrelated segments through VAD-verified speech-ear selection.
- **Existing script forced alignment**: Import and clean an official script or transcript to align accurate timestamps directly without re-transcribing.
- **Dual-engine sequential mode**: On ≥12 GB Macs, run both flagship engines in sequence — Main fills the console, Second Opinion populates the read-only diff column, and missed high-energy spans route to QA.

---

### 02 · Review: Frame-Accurate Waveform, Dark Mode & Dual-Engine Diff

![KikuSub Review Console (Dark Mode): low-glare studio surface for long review sessions](assets/images/workbench-dark.jpg)

- **Dual themes, 4 OKLCH palettes, independent cue fonts**: Switch Light/Dark, 4 color palettes, and Gothic/Mincho subtitle fonts independently.
- **Pro editing feel**: `←`/`→` frame stepping, `Q`/`E` snap in/out, `W` split, `1`/`3` continuous playback speed (0.25×–4×), `M` point markers decoupled from chapter ranges, and an **IINA-style fullscreen player**.
- **QA v2 & 11-kind timeline checks**: Drops high-false-positive similarity noise to focus on objective signals (acoustic gaps, garble/kana-repeat sentinels, ensemble rescues) alongside unified 11-kind timeline checks (CPS / CPL / line breaks / overlaps / short gaps / glossary / untranslated) with one-click 0ms snap.
- **Report v2 project health**: Persistent receipt lifecycle replaces RAM-only debug logs, summarizing export readiness, bilingual coverage, and open QA v2 items anytime — even after restarting the app.

![Dual-engine diff: read-only line-by-line comparison highlighting real lexical differences](assets/images/dual-view.jpg)

- **Lexical-only diff highlighting**: Ignores trivial punctuation variance so real word disagreements stand out instantly.
- **Single-cue AI arbitration**: Enter what you heard in kana or mixed romaji hints to infer the right Japanese line, or copy a context-windowed prompt for any external web LLM.
- **OmniVoice cloning & Apple Vision OCR**: Clone a character voice from 3–10 seconds of audio for auditory comparison, and scan on-screen caption cards silently via Apple Vision.

---

### 03 · Polish & Translate: Three Clear AI Lanes

![AI Polish (Lock-axis mode): A/B line-by-line diff guarded by source digest](assets/images/polish-view.jpg)

Every AI edit arrives as a **reviewable proposal** before touching your workspace, with full single-step `⌘Z` undo:

1. **Lock-axis Polish (`⌘5`)**: Preserves cue count and timestamps 1:1, protected by a source `digest` fingerprint.
2. **Reshape (`⌘6`)**: Explicitly allows re-segmenting, merging, splitting, and adjusting timestamps.
3. **Parallel Translation (`⌘7`)**: Writes to an independent translation track without touching Japanese source or timing; gap-fill translates only missing lines, checked by `banned_zh` post-lint.

![Bilingual Translation: independent parallel track with recalled style examples](assets/images/translate-view.jpg)

- **Three access modes**: Zero-key **manual batching** (split at largest silence gaps), local **LM Studio / Ollama** for strict privacy, or direct APIs (confirmation dialog before send, instant cancel keeping completed chunks).

---

### 04 · Deliver: HandBrake-Grade Rate Control & Dock Progress

![Export view: live 1:1 subtitle overlay, waveform trim, and General/Style/Encoding inspector](assets/images/export.jpg)

- **Live 1:1 preview & chapter merge/split**: Trim via `I`/`O` or waveform handles; merge selected chapters into one file or split per chapter with zeroed timestamps and embedded chapter markers. Pure-audio projects export crisp low-bitrate HD video with cover art.
- **General / Style / Encoding inspector**: Burn-in / soft subs / lossless remux, social aspect ratios (9:16, 16:9, 3:4, 4:5, 1:1), quality-first (0–100 slider) vs. bitrate-first control, custom presets, and size estimation.
- **Hardware speed & live Dock telemetry**: Default **VideoToolbox zero-copy HW encode** and automatic **HLG/HDR → Rec.709**; long tasks report dual-capsule progress and smooth ETA right on the macOS Dock icon.

---

## Compounding Assets

Four global assets live in the bottom library section with **version fingerprints, live WebSocket sync (`⌘R`), and persistent snapshot rollbacks (`kikusub backup`)**.

<details open>
<summary><b>Personal Lexicon (⌘9) — Strictly for human lookup & SRS memory</b></summary>

![Personal Lexicon: neutral demo cards with auto romaji, audio clips, and grid view](assets/images/lexicon.jpg)

- **3-view workbench**: Library / Word Family tree / **FSRS-6 adaptive review**, with its own 50-step undo stack; single-click opens the drawer instantly, double-click edits inline.
- **Audio slices & offline review packs**: Generates offline romaji and Opus source clips; exports to **AnkiConnect**, **Anki TSV**, or a **single-file interactive HTML review pack** (3 themes, 4 quiz modes, embedded audio, lossless progress re-import).
- **Strict boundary**: Never auto-replaces subtitles and never gets injected into AI prompts.

</details>

<details open>
<summary><b>Style Calibration (⌘0) — Turn your editing taste into reusable constraints</b></summary>

![Style Calibration: isolated groups of (source | AI draft | ideal) triples with hit counts and rule distillation](assets/images/style.jpg)

- **Isolated groups**: Stores `(source | AI draft | ideal)` triples, supports whole-film diff harvesting, bulk move/copy, and an independent 50-step undo stack.
- **Dynamic prompt injection**: Automatically recalls pinned and relevant examples per translation batch and distills them into reusable prompt templates.

</details>

---

## Agent Automation & Zero-Leak Privacy

Install the bundled **`kikusub` CLI** and **`kikusub-subtitle` Skill** in one click from the floating **MacWhisper-style Preferences (`⌘,`) → Local & Agent**.

![Preferences (Local & Agent): manage bundled CLI, Agent Skill, and local LM Studio](assets/images/settings-ai.jpg)

- **Attached live control**: External agents (Antigravity, Claude Code, Codex) attach directly to the running desktop app, sync GUI state live, and create undo checkpoints before every batch edit.
- **50-cue chunked review loop**: `cues --with-b` attaches pending acoustic gaps for the active window, `insert`/`rescue` sync QA state automatically, and atomic `qa final` verifies readiness.
- **Zero-leak sensitive mode**: `kikusub mode sensitive` enforces redaction and blocks outbound remote URLs in code, pairing with local **LM Studio** for a fully offline loop.

---

## Native Preferences & Storage Hygiene

![Preferences (Engines): Apple Silicon hardware probe, model footprint, and engine benchmarks](assets/images/settings.jpg)

- **MacWhisper dual-pane Preferences (`⌘,`)**: Floating, draggable window with 4 groups × 8 tabs and live search, displaying Apple Silicon status, model disk usage, and measured engine benchmarks.
- **Quit safety & 3-tier cleanup**: Checks active background jobs and flushes renderer state on quit, then presents a structured cleanup sheet — managed media libraries and project snapshots are never auto-deleted.
- **Lossless sidecar slimming**: Verified unused dependencies and redundant corpora are pruned from the frozen sidecar bundle to keep installs leaner.

---

## Requirements & Installation

> Current version: **v1.1.0** (Apple Silicon / macOS 12+). See [Releases](https://github.com/Alansws/KikuSub/releases) for full release notes.

| Requirement | Details |
| --- | --- |
| **Hardware & OS** | Apple Silicon Mac (M1 / M2 / M3 / M4), macOS 12 or later |
| **Memory** | 8 GB minimum for single-engine ASR (Anime Whisper ~6.7 GB / Qwen3-ASR ~5.1 GB); ≥12 GB for dual-engine mode |
| **Disk Space** | ~15 GB recommended (core dual Japanese models ~6.6 GB + proxy & export cache) |
| **Dependencies** | **None**: static `ffmpeg` / `ffprobe` and `kikusub` CLI are bundled inside the `.app` |

### Quick Install

1. Download the latest release from [Releases](https://github.com/Alansws/KikuSub/releases) and drag `KikuSub.app` into **Applications**.
2. The app is ad-hoc signed. On first launch, right-click → **Open**, or run once in Terminal:
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```
3. Follow the onboarding wizard to pick a models directory (external drives supported) and download your preferred engines with resume and mirror support (`HF_ENDPOINT` overrides the default endpoint).

---

## Developer Guide

<details>
<summary><b>Optional Engines & Keyboard Shortcuts</b></summary>

- **Optional engines** (disabled by default; download in **Preferences → Engines**):
  - **FireRedASR2-AED** (~1.35 GB, with FireRedPunc): primary Chinese engine, paired with **Qwen3-ForcedAligner-0.6B** (~1.85 GB, MPS) for millisecond alignment and ITN normalization.
  - **Parakeet-TDT v3** (~670 MB): English & 25 European languages on ONNX CPU.
- **Common shortcuts** (fully customizable in the Shortcuts panel):
  - Navigation: `⌘1`…`⌘8` workflow views, `⌘9` Lexicon, `⌘0` Style Calibration, `⌘,` Preferences, `⇧⌘P` Command Palette
  - Playback & editing: `←`/`→` frame step, `⌘←`/`⌘→` 1s step, `1`/`3` continuous speed (`2` pause, `⇧2` 1×), `⇧Space` audition cue, `Q`/`E` snap in/out, `W` split, `N` snap, `M` point marker
  - Tools: `⌘F` find/replace, `⌘⇧L` clean punctuation, `⌘⇧J` clean fillers, `⌘⇧Y` lexicon lookup, `⌘B`/`⇧⌘B` bookmark, `⌥⌘U` flag cue, `⌘Z` 50-step unified undo

</details>

<details>
<summary><b>Repository Layout, Development, Packaging & Gates</b></summary>

```text
core/       Pure Python algorithm kernel (no UI / web imports): VAD, ASR, alignment, QA v2, Report v2, lexicon, style & export
server/     FastAPI local sidecar: REST / WebSocket / media Range streaming, persistence & snapshot rollback
desktop/    Electron main process + Svelte 5 renderer (macOS Native Pro Studio UI & bundled Agent Skill)
tools/      Tiered gates (tier.sh), headless screenshot regressions (shots/), eval suite (eval/), pack scripts (pack/), CLI (kikusub/)
assets/     App icon source, social preview card & README screenshots
tests/      pytest regression suite (boundary guards, dual-runtime fixtures & core regressions)
```

**Run from source**

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
brew install ffmpeg                    # Required for dev mode

cd desktop && npm install && npm run build && npm start
```

> Engineering conventions, design system, and contributor guidelines live in [`AGENTS.md`](AGENTS.md), [`DESIGN.md`](DESIGN.md), [`CONTRIBUTING.md`](CONTRIBUTING.md), and [`desktop/README.md`](desktop/README.md).

**Build `.app` & run quality gates**

```bash
bash tools/pack/fetch_ffmpeg.sh        # First-time static ffmpeg / ffprobe fetch
bash tools/pack/rebuild.sh             # Build sidecar + renderer, assemble & ad-hoc sign (headless)
bash tools/pack/verify_bundled_ffmpeg.sh

source .venv/bin/activate
bash tools/check/tier.sh l0            # Static guards (~6s)
bash tools/check/tier.sh l2            # Full pre-merge gate (pytest + ruff + tsc + svelte-check + test:main)
```

</details>

---

## License

- KikuSub source code is licensed under the [MIT License](LICENSE).
- AI speech recognition, forced alignment, and voice cloning model weights are governed by their respective upstream licenses. Only process media you have legal rights to use.
- Distributed `.app` bundles include static `ffmpeg` / `ffprobe` builds from [Martin Riedl Build Server](https://ffmpeg.martin-riedl.de/) (**GPLv3**); full license text, source info, and `sha256` checksums ship inside `Contents/Resources/bin/`. Upstream source is available at [ffmpeg.org](https://ffmpeg.org/download.html).
