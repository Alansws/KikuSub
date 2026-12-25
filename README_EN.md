<div align="center">

<img src="assets/app-icon.png" width="88" alt="KikuSub">

<h1>KikuSub</h1>

<p>
  <strong>Offline subtitle studio for Apple Silicon Macs: cross-check two local engines to catch mishearings, remember your translation style, and let AI listen to raw audio to fix homophones.</strong>
</p>

<p>
  <a href="README.md">简体中文</a> ·
  <strong>English</strong> ·
  <a href="README_JA.md">日本語</a>
</p>

<p>
  <a href="https://github.com/Alansws/KikuSub/releases/latest"><img src="https://img.shields.io/github/v/release/Alansws/KikuSub?style=flat-square&color=2f6feb&label=Download" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/macOS_12%2B-Apple_Silicon-111827?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+ Apple Silicon">
  <img src="https://img.shields.io/badge/100%25_Local-No_API_Key_Required-16a34a?style=flat-square" alt="Offline and Free">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-4b5563?style=flat-square" alt="License: MIT"></a>
</p>

<p>
  <a href="#real-world-benchmark">Benchmark</a> ·
  <a href="#core-workflow">Workflow</a> ·
  <a href="#ai-agent-collaboration">Agent Mode</a> ·
  <a href="#installation">Install</a> ·
  <a href="#local-engines--requirements">Engines</a> ·
  <a href="FAQ_EN.md">FAQ</a>
</p>

<br>

<img src="assets/images/hero-demo-en.gif" alt="KikuSub 15-second demo: dual-engine diff check, 3-way audio compare, live AI audio verification with undo" width="100%">

<sub>100% local Apple Silicon inference. Your media stays on your Mac, with no per-minute fees and <code>ffmpeg</code> bundled out of the box. Full desktop GUI—no coding or API keys required.</sub>

</div>

<br>

### Use Cases

- **🎙️ Japanese Translators, Fansubbers & Audio Drama Creators (Primary)**: Cross-check two local Japanese ASR engines so you only review real word-level disagreements, keep character voice and terminology consistent across episodes, run 11-point DLsite QA, and keep sensitive media 100% offline.
- **🤖 AI-Assisted Creators (Optional Power Mode)**: Attach macOS Gemini, Claude Code, Codex, or Antigravity straight to your live window so Agents listen to flagged audio clips and write fixes back into the 200-step `⌘Z` undo stack.
- **📚 Raw-Media Language Learners (Bonus)**: Transcribe unsubtitled local videos or podcasts offline, mine vocabulary with clipped original audio, and review with built-in SRS or Anki export.

<details>
<summary>View full Review Console screenshot (auto light / dark mode)</summary>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/images/workbench-dark.jpg">
  <source media="(prefers-color-scheme: light)" srcset="assets/images/workbench.jpg">
  <img src="assets/images/workbench.jpg" alt="KikuSub Review Console (auto light and dark mode)" width="100%">
</picture>

</details>

<br>

## Real-World Benchmark

Measured locally on **Apple M4 Pro** using a full feature anime film (**The Garden of Words**, 45m 52s, 1080p FLAC Japanese audio, zero cloud APIs):

| Mode | Wall Time | Speed | Backend Peak RSS | Output Summary |
| :--- | :---: | :---: | :---: | :--- |
| **Single Engine** (Qwen3-ASR + CTC align) | **2m 58s** | ~15.5× real-time | 2.39 GB | 524 timed cues |
| **Dual Engine** (+ Anime Whisper second pass) | **6m 45s total** | ~6.8× real-time | 3.10 GB | 185 exact matches + **111** punctuation-only diffs filtered; **116** real diffs surfaced |

**Real mishearings caught from the same run (verified against raw audio):**

| Timestamp | Single-Engine Mishearing | Dual-Engine / Ear-Verified Fix | Why It Matters |
| :---: | :--- | :--- | :--- |
| `11:24` | Qwen3: `お前、何事だと思ってんのよ` | `お前、何時だと思ってんのよ` | Anime Whisper caught homophone (*"what big deal"* → *"what time do you think it is"*) |
| `30:36` | Qwen3: `最初に君に言った歌の回収歌` | `最初に君に言った歌の返し歌` | Anime Whisper saved key tanka term (*"collection song"* → *"reply poem"*) |
| `30:53` | Whisper: `許可書に載ってました` | `教科書に載ってました` | Qwen3 caught Whisper's homophone (*"permit"* → *"textbook"*) |
| `06:09` | Qwen3 `小鼻して` / Whisper `古庭慣れして` | `子離れしてほしいぜ` | Both engines guessed differently, flagging the line instantly so a 1-second listen fixed it |

<br>

## Core Workflow

### 1. Dual-Engine Cross-Check & 3-Way Audio Compare

The slowest part of proofing subtitles isn't fixing typos—it's listening through the whole track just to find where ASR slipped. KikuSub runs two local engines back-to-back, filters punctuation noise, and surfaces only word-level disagreements. Audition **original speech / current text TTS / second-engine TTS** (with zero-shot voice cloning) right in place, and extract on-screen text via Apple Vision OCR.

![Dual-engine word-level diff review and 3-way audio compare](assets/images/dual-view.jpg)

### 2. Reusable Style Memory & Glossary

Save revised cues as `source / raw / preferred` triplets organized by project or series. Future batches automatically apply pinned examples and wording preferences without re-pasting long prompts, while the glossary scans and unifies names and terms across the project.

![Style Memory library with pinned examples](assets/images/style.jpg)

### 3. Precision Timing, Hardware Export & DLsite QA

Scroll-wheel seam rolling, `R` to snap seams to the playhead, frame stepping, and 0.25×–4× review. Export SRT / VTT / ASS / TXT or hardware-accelerated hardsub / softsub video, plus built-in 11-point DLsite QA, official script alignment, vocal separation, and stereo checks.

![Live preview and hardware-accelerated export](assets/images/export.jpg)

<br>

## AI Agent Collaboration

> **No terminal or API key required**: Every feature above works point-and-click in the desktop UI, including a key-free **copy to web AI → paste back** relay workflow.

If you already use **Gemini on macOS, Claude Code, Codex, or Antigravity**, you can enable the bundled `kikusub` CLI and Agent skill in one click under **Preferences → Local & Agent**:

| Listen to Original Audio | Works with Any Agent or Offline | Live Sync with Full Undo |
| :--- | :--- | :--- |
| Multimodal Agents with audio input (such as Gemini) clip flagged timestamps directly from your media, listen to catch homophones, and write fixes back. | Text-only Agents automate dual-engine triage, glossary checks, and translation. Enable **Sensitive Mode** to keep private media 100% offline via LM Studio. | Every Agent edit updates the open GUI and live activity drawer immediately, backed by the unified **200-step `⌘Z` undo stack** and persistent checkpoints. |

<br>

**Full screen recording (click to play):** Flagging 2 uncertain cues → Gemini clips & listens to raw audio → Live green updates in KikuSub + `⌘Z` undo

https://github.com/user-attachments/assets/4ec02951-7d17-462b-a326-40430e0b9315

<details>
<summary>CLI example for Agent & automation users (optional)</summary>

```bash
# Attach to the running KikuSub window and delegate review steps
kikusub open "/path/to/media.mp4" --pin --json
kikusub transcribe --engine qwen --dual whisper --json
kikusub uncertain list --status open --with-context 10 --json
kikusub qa timeline --align --json && kikusub qa final --json
```

</details>

<br>

## Bonus: Language Learning from Raw Media

Watching unsubtitled local videos or podcasts? Transcribe offline and collect vocabulary as you go—preserving sentence context, reading, and clipped original audio. Saved words highlight live in future videos with one-click replay, backed by built-in SRS flashcards, Anki export, and offline HTML packs.

![Personal Lexicon with SRS flashcards](assets/images/lexicon.jpg)

<br>

## Installation

Requires **macOS 12 or later on Apple Silicon (M1 / M2 / M3 / M4)**. `ffmpeg` is bundled—no external dependencies required.

### Option 1: Direct Download (Recommended)

1. Download the latest `.dmg` from [Releases](https://github.com/Alansws/KikuSub/releases/latest) and drag `KikuSub.app` into Applications.
2. On first launch, if macOS Gatekeeper blocks the unsigned open-source build, right-click → **Open**, or run once in Terminal:
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```
3. The first-run wizard lets you choose a model folder (external drives supported) and **download only the language engines you actually need**.

### Option 2: Homebrew

```bash
brew tap alansws/kikusub https://github.com/Alansws/KikuSub.git
brew install --cask kikusub
```

See [FAQ_EN.md](FAQ_EN.md) for quickstart and troubleshooting.

<br>

## Local Engines & Requirements

All speech recognition and alignment run locally. Models download on demand with resume support and external drive storage—you only need ~2.8–3.8 GB for a single Japanese engine.

| Engine | Languages | Highlights | Size | Rec. RAM |
| :--- | :--- | :--- | :---: | :---: |
| **Anime Whisper** | Japanese | Natural spoken flow, hallucination filtering, great for anime & audio drama | ~2.8 GB | ≥ 12 GB |
| **Qwen3-ASR + CTC** | Japanese | Character-level alignment, tight timing, Apple Silicon MPS | ~3.8 GB | ≥ 8 GB |
| **FireRedASR2-AED** *(optional)* | Chinese, 20+ dialects, ZH/EN | High-accuracy Chinese ASR with punctuation, ITN & alignment | ~1.3 GB | ≥ 8 GB |
| **TranscribePsy2-0.6B** *(optional)* | English + 25 European languages | Fine-tuned upgrade over Parakeet-TDT v3, auto language detection, native casing, punctuation & word timestamps | ~670 MB | ≥ 4 GB |

> Recommended hardware: 8 GB RAM minimum (12 GB+ for dual-engine workflows). Disk space depends on selected models (~4–5 GB for a single engine; 10–15 GB if installing multiple engines).

<br>

## More Details

<details>
<summary>More screenshots (Transcription & Local Engine Preferences)</summary>

<br>

**Local Transcription & Script Alignment** — Single/dual engines, vocal separation, and forced script alignment

![Local Transcription and Script Alignment](assets/images/transcribe.jpg)

**Hardware & Engine Overview** — Automatic Apple Silicon MPS detection and local model status

![Preferences: Local Hardware Acceleration and Engine Overview](assets/images/settings.jpg)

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
