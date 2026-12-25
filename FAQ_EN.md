# KikuSub FAQ & Quickstart Guide

> Plain-language answers to the most common installation, model download, AI setup, and troubleshooting questions. 中文版见 [FAQ.md](FAQ.md).

---

## 1. Installation & First Launch

### Q1: macOS says "KikuSub cannot be opened because the developer cannot be verified" or "is damaged"
KikuSub is an independent open-source app and is not yet notarized with a paid Apple Developer account, so macOS Gatekeeper blocks it on the first launch.

**How to open it (pick either option):**
1. **Easiest**: Find `KikuSub` in your Applications folder, **right-click → Open**, and click **Open** again in the confirmation dialog (only needed once).
2. **If macOS says the app "is damaged"**: Open **Terminal**, run the command below once, and then open KikuSub normally:
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```

### Q2: Does KikuSub support Windows or Intel Macs?
Currently KikuSub supports **Apple Silicon Macs (M1 / M2 / M3 / M4)** running **macOS 12 or later**, as local speech inference and hardware video encoding rely directly on Apple Silicon. Windows and Intel Macs are not supported yet.

### Q3: Do I need to install `ffmpeg` or Python separately?
**No.** Everything—including `ffmpeg`, `ffprobe`, and the local Python runtime—is bundled inside `KikuSub.app`.

---

## 2. 3-Step Quickstart

KikuSub packs many pro tools, but the everyday workflow only takes three steps:

1. **Import media (`⌘1`)**: Drag and drop a video, audio file, or existing subtitle into the window.
2. **Transcribe locally (`⌘2`)**: Pick a local speech engine for your language (Japanese, Chinese, English & 25 European languages) and start transcription—or drop in an existing script to force-align timestamps automatically.
3. **Review, translate & export (`⌘3` / `⌘7` / `⌘8`)**:
   - Fine-tune text and timing on the waveform in **Review (`⌘3`)**;
   - Add bilingual subtitles in **Translate (`⌘7`)**;
   - Export SRT / VTT / ASS / TXT or burn styled subtitles into video in **Export (`⌘8`)**.

---

## 3. Models & Hardware

### Q4: Can I store speech models on an external SSD?
**Yes.** You can choose any folder (including an external drive) during the first-run setup wizard, or change it anytime under **Settings → Engines & Storage**. All model downloads support resuming if interrupted.

### Q5: How much RAM do I need?
**8 GB RAM** works smoothly for single-engine transcription (e.g., Qwen3-ASR, FireRedASR2, or TranscribePsy2). For **dual-engine cross-checking** or local voice-clone playback, **12 GB RAM or more** is recommended.

---

## 4. AI Translation & Privacy

### Q6: Can I use AI translation without paying for an API key?
**Yes.** KikuSub supports three modes:
1. **Free Web Relay (No API Key)**: KikuSub splits your subtitles into clean chunks with ready-made prompts—copy to ChatGPT / Gemini / Claude in your browser, then paste the response back to auto-align.
2. **Direct API**: Plug in your own OpenAI-compatible or Gemini API key for automated batch processing.
3. **100% Offline Sensitive Mode**: Connect to a local LM Studio model so neither media nor text ever leaves your Mac.

### Q7: Do my video or audio files ever leave my Mac?
**Never.** Transcription, vocal separation, alignment, waveform rendering, Apple Vision OCR, and video encoding all run 100% locally.

---

## 5. Reporting Issues

If you hit a crash, freeze, or export glitch:
1. Open **Settings (`⌘,`) → Environment & Diagnostics** and click **Export Diagnostic Bundle** (creates a `.zip` file).
2. The bundle is automatically scrubbed of API keys, private file paths, and sensitive titles.
3. Open the **Issues** tab on GitHub, pick **Bug Report**, and drag the `.zip` into the issue description.
