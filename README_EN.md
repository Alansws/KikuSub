<div align="center">

<img src="assets/app-icon.png" width="88" alt="KikuSub">

<h1>KikuSub</h1>

<p>
  <strong>An open-source Japanese subtitle workbench for Apple Silicon Macs: deeply tuned dual-engine local transcription paired with native AI Agent collaboration to turn unsubtitled videos into professional-grade bilingual subtitles.</strong>
</p>

<p>
  <a href="https://kikusub.alansws.dpdns.org"><strong>Website</strong></a> ·
  <a href="README.md">简体中文</a> ·
  <strong>English</strong> ·
  <a href="README_JA.md">日本語</a>
</p>

<p>
  <a href="https://github.com/Alansws/KikuSub/releases/latest"><img src="https://img.shields.io/github/v/release/Alansws/KikuSub?style=flat-square&color=2f6feb&label=Release" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/macOS_12%2B-Apple_Silicon-111827?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+ Apple Silicon">
  <img src="https://img.shields.io/badge/Offline_%26_Free-No_API_Key-16a34a?style=flat-square" alt="Offline and Free">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-4b5563?style=flat-square" alt="License: MIT"></a>
</p>

<p>
  <a href="#why-not-a-plain-single-whisper-wrapper">Dual-Engine</a> ·
  <a href="#real-world-benchmark">Benchmark</a> ·
  <a href="#native-ai-agent-collaboration">AI Agent</a> ·
  <a href="#learn-japanese-from-videos-you-actually-want-to-watch">Watch &amp; Learn</a> ·
  <a href="#practical-workflow-for-long-form-subtitling">Workflow &amp; Export</a> ·
  <a href="#installation">Download</a>
</p>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/images/workbench-dark.jpg">
  <source media="(prefers-color-scheme: light)" srcset="assets/images/workbench.jpg">
  <img src="assets/images/workbench.jpg" alt="KikuSub Review Workbench (adapts to light and dark mode)" width="100%">
</picture>

<sub>100% local transcription and alignment on Apple Silicon—your media never leaves your Mac, with zero per-minute fees and bundled <code>ffmpeg</code> ready out of the box.</sub>

</div>

<br>

## Why Not a Plain Single-Whisper Wrapper

Most subtitle apps simply wrap a generic Whisper model. Run one on real Japanese media and the gaps show up immediately: rigid or broken segment boundaries, missed lines, and subtle homophone errors that are hard to spot—while exposing raw ASR parameters that most users have no way to tune.

KikuSub was built from the ground up around **the real failure modes of Japanese speech**, with every parameter pre-tuned out of the box:

- **Japanese-tuned segmentation**: Ships with iteratively tuned **WhisperSeg VAD** segmentation presets—drop a video in and get clean, natural timing without fiddling with thresholds.
- **Complementary Dual-Engine Architecture (Qwen3-ASR + Anime Whisper)**: KikuSub supports fast single-engine transcription, but our recommended setup runs both local engines together. Across extensive side-by-side testing, **Qwen3-ASR (multimodal LLM backbone + CTC forced alignment)** and **Anime Whisper (acoustic model fine-tuned on conversational and anime Japanese)** fail on different words—when one mishears a homophone or proper noun, the other typically catches it.

![Transcription setup: single-engine or dual-engine out of the box](assets/images/transcribe.jpg)

Once both engines finish, KikuSub automatically surfaces only the lines with meaningful word-level disagreements, instead of forcing you to hunt through hundreds of cues manually.

![Dual-engine cross-review: automatically focuses word-level divergences](assets/images/dual-view.jpg)

<br>

## Real-World Benchmark

Measured 100% locally on an **Apple M4 Pro** using the full film ***The Garden of Words* (45m 52s, 1080p FLAC Japanese audio)** with zero cloud calls:

| Run | Elapsed Time | Speed | Peak Backend RAM | Output |
| :--- | :---: | :---: | :---: | :--- |
| **Single Engine** (Qwen3-ASR + CTC alignment) | **2m 58s** | ~15.5× realtime | 2.39 GB | 524 cues |
| **Dual Engine Cross-Review** (+ Anime Whisper track B) | **6m 45s total** | ~6.8× realtime | 3.10 GB | Auto-skipped 185 identical cues &amp; **111** punctuation-only diffs; focused **116** real divergences |

**Real homophone rescues caught in this run (verified against original audio):**

| Time | Single-Engine Mishearing | Dual-Engine / Audio-Verified Fix | Note |
| :---: | :--- | :--- | :--- |
| `11:24` | Qwen3: `お前、何事だと思ってんのよ` | `お前、何時だと思ってんのよ` | Anime Whisper rescued the homophone ("what big deal" → "what time") |
| `30:36` | Qwen3: `最初に君に言った歌の回収歌` | `最初に君に言った歌の返し歌` | Anime Whisper rescued the key term ("collection song" → *kaeshiuta* reply poem) |
| `30:53` | Whisper: `許可書に載ってました` | `教科書に載ってました` | Qwen3 rescued the homophone in reverse ("permit" → "textbook") |
| `06:09` | Qwen3 `小鼻して` / Whisper `古庭慣れして` | `子離れしてほしいぜ` | Both engines diverged into different wrong words—flagged immediately and fixed in one listen |

<br>

## Native AI Agent Collaboration

The first question most people ask about dual-engine output is: **Do I have to compare two subtitle tracks line by line myself?**

**No.** That is the core architectural difference between KikuSub and traditional subtitle editors—we built a full `kikusub` CLI and bundled **Skill specification** specifically for **AI Agent collaboration**.

Drop your video into KikuSub and talk to your AI Agent. Once it reads the bundled Skill guide, it drives the entire workflow end to end:

1. Runs dual-engine transcription to produce two complementary Japanese tracks;
2. Compares divergences segment by segment, patches missed lines, and cleans up line breaks;
3. Exports short original audio clips on homophones or uncertain lines and listens directly to verify the exact wording;
4. Translates alongside proofreading into consistent bilingual subtitles, syncing every change live to the desktop UI.

### What to Expect Across Different AI Clients

To set clear expectations on output quality:

- **For professional-grade subtitle accuracy**: Use an **audio-native multimodal model &amp; client** (such as **Gemini**, **Antigravity**, or **Codex** with audio workflows) to drive `kikusub` CLI. Listening directly to the original audio clip is what resolves ambiguous homophones, quiet speech, and fast colloquial contractions.
- **With text-only clients (such as Claude Code, DeepSeek, etc.)**: Because the model cannot hear the audio, occasional homophones that cannot be resolved from context alone won't get an ear-check, so final precision is slightly below audio-native review. Even so, backed by dual-engine cross-checking, context reasoning, and glossary rules, the result is still far cleaner than typical single-Whisper transcripts and plenty smooth for everyday watching.

<details>
<summary>How to connect CLI &amp; Skill</summary>

Enable the `kikusub` CLI and bundled Skill in **Preferences → Local &amp; Agent**, then prompt your Agent in plain language—for example:

> "Follow KikuSub's Skill guide to run dual-engine transcription on the open video, verify divergences, and produce bilingual subtitles."

```bash
# Typical pipeline driven automatically by your Agent (no manual typing needed)
kikusub open "/path/to/video.mp4" --json
kikusub transcribe --engine qwen --dual whisper --json
kikusub export-windows --out /tmp/clips --from-time 00:00 --window 50 --json
kikusub qa timeline --align --json && kikusub qa final --json
```

</details>

<br>

## Learn Japanese from Videos You Actually Want to Watch

Even if you **don't know Japanese at all**, you can drop an unsubtitled video into KikuSub, let your AI Agent generate bilingual subtitles that rival professional fansubs (and often beat rough pre-made subtitles), and start watching right away.

- **Double-click for fullscreen playback**: Built-in playback engine lets you double-click the video pane to watch fullscreen without switching to an external player.
- **Pick up vocabulary naturally**: Tweak the occasional phrasing as you watch so your style preferences adapt to your taste, and save unfamiliar words into **Personal Lexicon cards** complete with the original sentence, reading, and audio clip—learning directly from content you enjoy instead of dry word lists.

![Personal Lexicon: save vocabulary cards with original sentences and audio clips](assets/images/lexicon.jpg)

<br>

## Practical Workflow for Long-Form Subtitling

Classic tools like **Aegisub**, **Subtitle Edit**, and **Arctime** excel at manual waveform timing and typesetting, but long-form proofing across 40-minute to 2-hour videos still has daily friction points that KikuSub addresses directly:

- **Review Checkpoints**: Drop a checkpoint whenever you pause a long project; reopen KikuSub later and jump straight back to where you left off.
- **Custom Chapters &amp; Live Progress**: Split a film freely into chapters with live counts of total cues and translated progress per chapter—also handy for letting an AI Agent work chapter by chapter.
- **End-to-End Delivery**: Export SRT / VTT / ASS / TXT (monolingual or bilingual), or burn hardsubs / mux softsubs with Apple hardware acceleration inside the same app.

![Export and video encoding: subtitles and hard/soft-subbed videos in one place](assets/images/export.jpg)

<br>

## Installation

Requires **macOS 12 or later (Apple Silicon: M1 / M2 / M3 / M4)**. Bundles `ffmpeg` with zero external dependencies.

### Option 1: Direct Download (Recommended)

1. Download the `.dmg` from [Latest Releases](https://github.com/Alansws/KikuSub/releases/latest) and drag `KikuSub.app` into **Applications**.
2. Because the app is ad-hoc signed (not Apple-notarized), right-click `KikuSub.app` → **Open** on first launch, or run once in Terminal:
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```
3. The first-run wizard lets you pick a model directory (external drives supported) and **download only the engines you need**.

### Option 2: Homebrew

```bash
brew tap alansws/kikusub https://github.com/Alansws/KikuSub.git
brew install --cask kikusub
```

See [FAQ.md](FAQ.md) for common installation and usage questions.

<br>

## Local Engines &amp; Hardware Requirements

All transcription and alignment run locally. Models download on demand with resume support and optional external-drive storage. For single-engine Japanese work, one model (~2.8–3.8 GB) is enough to start.

| Engine | Languages | Strengths | Size | Recommended RAM |
| :--- | :--- | :--- | :---: | :---: |
| **Anime Whisper** | Japanese | Fine-tuned on colloquial &amp; anime Japanese speech | ~2.8 GB | ≥ 12 GB |
| **Qwen3-ASR + CTC** | Japanese | Multimodal LLM + character-level forced alignment; strong kanji &amp; timing | ~3.8 GB | ≥ 8 GB |
| **FireRedASR2-AED** *(optional)* | Chinese, dialects, ZH/EN mix | High-accuracy Chinese ASR with punctuation &amp; alignment | ~1.3 GB | ≥ 8 GB |
| **TranscribePsy2-0.6B** *(optional)* | English &amp; 25 European languages | Auto language ID, native casing, punctuation &amp; word timestamps | ~670 MB | ≥ 4 GB |

> Hardware guidance: 8 GB RAM minimum for single-engine; 12 GB+ recommended for dual-engine. Reserve ~7 GB disk space for both Japanese engines.

<br>

<details>
<summary>Run &amp; Build from Source</summary>

```text
core/       Python core (transcription, alignment, QA, export, lexicon, style library)
server/     Local FastAPI service (API, WebSocket, persistence & history snapshots)
desktop/    Electron main process + Svelte 5 renderer + bundled Agent Skill
tools/      Check scripts, headless capture, packaging scripts & kikusub CLI
tests/      pytest automated regression suite
```

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
brew install ffmpeg

cd desktop && npm install && npm run build && npm start

# Package & full test gate
bash tools/pack/fetch_ffmpeg.sh
bash tools/pack/rebuild.sh
bash tools/check/tier.sh l2
```

See [`AGENTS.md`](AGENTS.md), [`DESIGN.md`](DESIGN.md), and [`CONTRIBUTING.md`](CONTRIBUTING.md) for contributor guidelines.

</details>

---

## License

- Source code is licensed under the [MIT License](LICENSE).
- Speech and alignment model weights remain subject to their upstream licenses; please only process media you have the right to use.
- Bundles static `ffmpeg` / `ffprobe` (GPLv3) from [Martin Riedl Build Server](https://ffmpeg.martin-riedl.de/), with license and checksum files under `Contents/Resources/bin/` and source at [ffmpeg.org](https://ffmpeg.org/download.html).
