<p align="center">
  <img src="assets/app-icon.png" width="112" alt="KikuSub logo">
</p>

<h1 align="center">KikuSub</h1>

<p align="center">
  The local subtitle workbench for Japanese film, TV and raw video — built for your Mac.<br>
  <sub>From recognition and listening-based fixes to a finished bilingual video, all on your Mac.</sub>
</p>

<p align="center">
  Apple Silicon native · your audio and video stay on your machine · download and go · free and open source
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square" alt="License: MIT"></a>
  <a href="https://github.com/Alansws/KikuSub/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Alansws/KikuSub/ci.yml?branch=main&style=flat-square&label=CI" alt="CI"></a>
  <img src="https://img.shields.io/badge/macOS-12%2B-000000?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+">
  <img src="https://img.shields.io/badge/Apple%20Silicon-arm64-555?style=flat-square" alt="Apple Silicon">
  <img src="https://img.shields.io/badge/version-1.1.0-2f6feb?style=flat-square" alt="v1.1.0">
  <a href="README.md"><img src="https://img.shields.io/badge/Docs-%E4%B8%AD%E6%96%87-lightgrey?style=flat-square" alt="Chinese"></a>
</p>

![KikuSub review desk: video preview, waveform timeline, subtitle lane and the correction panel on the right](assets/images/workbench.jpg)

> The footage is a *The Garden of Words* demo clip, showing the Japanese source, Chinese translation and frame-by-frame waveform review.

The interface follows a **macOS Native Pro Studio** desktop visual language: four workflow navigation stages (Prepare / Review / Source / Deliver) ordered the way the work happens, plus three utility entries at the bottom of the sidebar — **personal lexicon (`⌘9`)**, **style calibration (`⌘0`)**, and **settings (`⌘,`)**. Paper-white surfaces sit over a light studio canvas by day and neutral charcoal by night. **Four dual-mode palettes** (Clear Cobalt / Rose Pine / Everforest / Darkroom Amber) — each tuned independently for light and dark — switch with one click inside the draggable floating Preferences window (`⌘,`) under Appearance, keeping light/dark, palette, and cue font (sans / Mincho) orthogonal.

---

## What KikuSub is for

Plenty of tools turn speech into text, but they tend to stall in three places when the material is Japanese anime, drama, film or a Galgame recording: breathy interjections get swallowed, subtitles pop up two seconds early, and unless your Japanese is good, you are staring at a wall of kana with no way to check it. KikuSub is built around those three problems.

### 1. Made for Japanese dialogue: with background music, breaths and fast speech, the timeline still lands on the first syllable

![Transcribe: choose a recognition mode and common scenario switches; expert parameters stay collapsed](assets/images/transcribe.jpg)

- **Two main Japanese models, each doing its own job**: Anime Whisper is strong on long conversations and natural flow, the right first pass for a full script; Qwen3-ASR pins each syllable's start and end for the fine timing and final masters where the timeline matters most. Both run locally.
- **Fixes both early subtitles and swallowed words**: silence boundaries are calibrated for the quiet interjections and dense BGM typical of Japanese film and TV, pulling a drifting cue start back to where the character actually speaks, so a single breath does not become a two- or three-second blank cue.
- **Flags what it isn't sure about**: lines that are too quiet, possibly missing, or only a breath or laugh are collected in the QA queue, so you can audition and patch them one by one instead of accepting a made-up line. The same panel also runs a **timeline QC**: reading speed (separate thresholds for Chinese, Japanese and English), too-short / too-long lines, overlaps and sub-frame gaps are listed, and overlaps / gaps can be aligned to a 0 ms join in one click (`⌘Z` undoes it).

### 2. Your Japanese doesn't have to be perfect: two engines check each other, and a "misheard" hint lets AI restore the line

![Dual-engine review: two recognition results compared row by row, irrelevant punctuation differences ignored, with inline audition and adoption](assets/images/dual-view.jpg)

- **Hear each line twice, and only look at the real disagreements**: the other engine's transcript sits in a second column. Commas, ellipses and other irrelevant punctuation differences are filtered out by default, so only lines where the words genuinely differ get highlighted. Click once to audition the original and swap in the other version; changed your mind? `⌘Z`.
- **Can't hear it? Just describe it**: when neither engine gets a breathy word right — or the whole line is blank — type what you heard (a misheard kana or romaji hint, e.g. "sounds like sugoi / very quiet") into the side panel, and the AI uses three lines of context on each side to recover the most plausible Japanese.
- **You always make the call**: AI corrections, polish and translations arrive as side-by-side proposals; nothing overwrites your script on its own. If you are working with sensitive dialogue or want a fully offline run, point single-line correction at local LM Studio / Ollama and no cloud service is involved.

### 3. Three AI lanes, each with one job: locked-axis polish, re-segment polish, bilingual translation

![Locked-axis polish: A is the current review-desk script, B is the other engine's reference, and the AI draft is compared line by line — nothing lands until you accept](assets/images/polish-view.jpg)

- **Lock the axis first, then talk about wording**: "Locked-axis polish" and "Re-segment polish" live as two modes inside the same AI Polish view (`⌘5`/`⌘6`) — locked-axis polish changes text only (cue count and timecodes stay 1:1) and returns you to the review desk line by line; only when the segmentation itself is wrong do you switch to "Re-segment polish", which explicitly allows changing cue count and timecodes; "Bilingual translation" (`⌘7`) rides a parallel track with the source and timeline untouched.
- **One bar tells you what is being changed**: all three lanes share the same work bar — template, range, time-anchored segmentation, and this batch all sit on one line (150 lines per batch by default; long films are cut at the target size near the widest silence). **Changing the batch size only re-cuts the batches — it never truncates the processing range.** Paid API calls confirm before starting and can be cancelled in under a second (preserving partial proposals from completed chunks); the bottom bar always shows "changed N · accepted N", and one `⌘Z` reverts the whole batch.
- **Check before you send**: the translate page's "preview calibration" lists which style examples this batch would carry (pinned / dynamically recalled / term preferences, and the character budget), so you can confirm nothing unwanted travels with the prompt.
- **It works with no API key**: with no key configured the app defaults to the "External manual" lane — copy the prompt to any web model and paste the reply back; alignment is automatic. Point the whole chain at local LM Studio / Ollama to keep it offline.

### 4. From subtitles to a chaptered bilingual video in one app

![Export: subtitles only, burned-in hard subs or soft-subtitle packaging, with six built-in styles previewed live on the video](assets/images/export.jpg)

- **Interactive monitor, zoomable waveform & multi-chapter merge/split**: scrub video and smoothly zoomable audio waveforms directly in Export; press `I` / `O`, drag on the waveform, or click chapter bands to select ranges; multiple selected chapters merge into a single video by default or switch to per-chapter split export (automatically rebasing subtitles and container chapters), with live 1:1 hard-sub/ASS preview across all modes; audio-only projects can also bind a static cover image to render high-efficiency captioned video.
- **Short-video publishing ready**: automatically honors portrait rotation metadata (never stretching vertical iPhone footage into landscape), supports 9:16 / 16:9 / 3:4 / 4:5 / 1:1 aspect ratios with crop / blurred background / letterbox fit modes, short-side resolution targeting, automatic HLG/HDR-to-Rec.709 tone mapping, and H.264 / H.265 encoding.
- **Quality you actually control (HandBrake-style)**: the inspector is streamlined into two tabs (`Export video | Export subtitles`). "Quality first" is the default — one 0–100 slider (mapped to `-crf` for software and `-q:v` for hardware encoders) lets complex scenes take the bitrate they need, with one-click size estimation and reusable custom export presets; switch to "Bitrate first" when you must hit a size, and type an **average** bitrate (not constant — peaks can still spike).
- **Selectable CPU budget & live Dock progress**: zero-copy hardware VideoToolbox decode/encode by default (with smoothed ETA, pause/resume, and dual-capsule progress on the macOS Dock icon) and three CPU profiles (`Quiet` / `Balanced` / `Max`), alongside burned-in hard subs, soft-subtitle MP4, fast lossless remux, and container chapters.
- **Real bilingual output and ready-made styles**: six built-in font presets previewed directly on the current video frame; bilingual SRT writes source and translation as separate cues on the same timeline so re-importing never merges them.
- **Download and go, no command line**: the packaged app bundles all required audio/video components — no Homebrew or manual ffmpeg setup needed.

### 5. It learns your taste: personal lexicon + style calibration

![Personal lexicon: Japanese term or chunk, automatic romaji, and my own Chinese gloss across three views and word-family trees](assets/images/lexicon.jpg)

- **The personal lexicon (`⌘9`) is a three-view workbench (`Library | Families | Review`)**: collect misheard forms and chunks across films with **Japanese term/chunk, automatic romaji, gloss, multi-film examples, and tags**, backed by its own 50-step `⌘Z` undo stack. Fast inline capture (offline macOS tokenizer for kanji romaji), card/list views, `normal / hide gloss / hide Japanese` recall masks, and a shared detail drawer.
- **Word-family trees, source audio clips & offline interactive study packs**: build parent/derived word-family trees with offline family discovery; capture automatically slices an Opus audio clip from the source line (0600 permissions) for playback in the drawer or during the built-in 4-rating SRS review stage; export a **standalone interactive HTML study pack** (3 themes, 4 quiz modes, families, lookup, offline audio, and idempotent progress sync back into KikuSub) or **Anki TSV**.
- **It is for your eyes only — never injected into prompts**: select text in the review desk or right-click a row to add it, and `⌘⇧Y` opens a lookup that finds the same card by kana, romaji, wrong form or Chinese gloss **without moving the current line**. The lexicon never auto-replaces text and is never sent to any AI request; to shape translation taste, use the style library below.
- **The style library (`⌘0`) turns "the lines you rewrote" into a hard constraint**: lines you edit after AI first-pass translation become `(source | AI draft | my preferred translation)` contrastive triples (from the review desk, the translate page's "harvest differences", or the whole-film harvest sheet), with **strictly isolated groups**, multi-select bulk actions, and an independent 50-step undo stack. On the next translation, up to 12 are recalled per batch (pinned goldens first, capped at 5, plus a character budget) and injected chunk by chunk; "Distill style rules" turns samples into a V2 prompt template.

![Style calibration: contrastive triples, term preferences and per-film pass rate, grouped and one click away from a distilled rule set](assets/images/style.jpg)

---

## One film, end to end

| 1. Import | 2. Transcribe | 3. Review & translate | 4. Export |
| --- | --- | --- | --- |
| Drag in video, audio or existing subtitles. For MKV / HEVC files the browser engine cannot play, one click in the black frame builds a lightweight viewing proxy | Pick "Japanese natural dialogue" or "Per-syllable precise timeline", and enable "strong BGM / song vocal separation" or just transcribe a range as needed. Detailed parameters stay in a drawer at the bottom until you need them | Drag the waveform in the review desk to adjust timing, or switch to dual-engine review and the three AI lanes (locked-axis polish / re-segment polish / bilingual translation) for proofreading, re-segmentation and Chinese translation | Trim In/Out on video & waveform or pick chapters (merge or split per chapter), pick aspect ratio, short-side resolution, H.264/H.265, HDR-to-Rec.709 and CPU budget, and export finished video or subtitles |

![Translate: the translation rides a parallel track, leaving the source and timeline untouched; accept it and proofread line by line in the review desk](assets/images/translate-view.jpg)

---

## Compared with the usual routes

| | **KikuSub** | Traditional subtitle editors (Aegisub etc.) | Online AI subtitle sites |
| --- | --- | --- | --- |
| Japanese speech and breaths | Two engines tuned for Japanese film + onset alignment | All manual typing and timing | General models; breaths and quiet lines get dropped |
| Rescuing an unclear line | Second-engine comparison + misheard-kana hints with context | Slow it down and guess | Edit by hand in a web form |
| Review experience | Video + zoomable waveform + 50-step unified undo + QA queue | Dated UI, fiddly waveform and video setup | Mostly a plain table; frame-accurate timing is hard |
| AI polish / translation | Locked-axis polish (keeps cue count and timecodes), re-segment polish (may change the timeline) and bilingual translation as three separate lanes; cloud API, local LLM, or free copy-paste to a web AI | Export the text and wrestle with prompts | Upload your footage / audio to someone's server |
| Gets better over time | A personal lexicon (`⌘9`) for vocabulary and a style library that records the lines you rewrote and injects them per batch, so the next film lands closer on the first pass | Whatever you happen to remember, or old project files | No memory across films |
| Interface | Four dual-mode palettes (independently tuned light/dark), orthogonal light/dark and cue-font axes; built for long solo sessions and keyboard-first work | Single theme; dark mode usually bolted on | One fixed web skin |
| Privacy and cost | Fully local, free and open source; no account, no per-minute billing | Free | Billed per minute; your media leaves your machine |

![Settings: hardware acceleration status, per-model disk usage and measured performance at a glance](assets/images/settings.jpg)

---

## Download and use

> Current version **v1.1.0** (Apple Silicon / macOS 12+); per-release changes are in [Releases](https://github.com/Alansws/KikuSub/releases).

### Requirements

- **Computer**: Apple Silicon (M1 / M2 / M3 / M4) Mac, macOS 12 or later
- **Disk space**: 15 GB recommended (the two main Japanese models total about 6.6 GB, plus proxy cache and rendered videos)
- **Memory**: 8 GB is enough for single-engine transcription (Anime Whisper peaks around 6.7 GB, Qwen3-ASR around 5.1 GB). A "dual-engine sequential run" requires 12 GB or more; with less, it is refused before the job starts rather than running out of memory halfway.
- **No prerequisites**: the release build bundles its audio/video components — **no Homebrew or ffmpeg install needed**.

### Installation

1. Download the latest release from [Releases](https://github.com/Alansws/KikuSub/releases) and drag `KikuSub.app` into Applications.
2. **First-launch approval**: the app is ad-hoc signed and not notarized. If macOS blocks the first launch, right-click the app icon and choose Open, or run this once in Terminal:
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```
3. **Choose a model**: first launch asks where to store models and recommends one main Japanese model to get started (downloads use a mirror by default on mainland networks and support resume; set `HF_ENDPOINT` to connect to Hugging Face directly).

---

## Advanced features and developer docs

If you are a heavy-tuning fansub user, run local LLMs, or want to build from source and contribute, expand the sections below.

<details>
<summary><b>Transcription and listening details (VAD, vocal separation, dual-engine runs, optional Chinese engines)</b></summary>

- **Choose between two segmenters**: WhisperSeg by default, which has very few false detections on background music and ambience (~114 MB download on first use), or Silero 20s. The expert drawer exposes every tuning parameter — threshold, silence detection, merge gap, n-gram repetition suppression and more (18 of them for Anime Whisper) — plus several presets bound to each engine.
- **Vocal separation (Demucs)**: for singing-only or noisy live audio, enable separation. By default only the separated vocal drives segmentation while recognition still hears the original to preserve Japanese voiceless consonants; switch to "recognise the separated track" when singing completely covers the voice. Long films are chunked to cap peak memory.
- **Dual-engine sequential run**: on machines with ≥ 12 GB RAM, one job can run the primary and secondary engines one after the other. The primary script goes to the review desk, the secondary to the comparison column, and credible lines missing from the primary are sent to the QA queue automatically (up to 50).
- **Ranges and resume**: transcribe only a chosen time range while keeping the film's absolute timeline (the default "replace selection" leaves the rest of the subtitles untouched). Cancel mid-run and the finished part is written to `*.part_cancelled.srt`.
- **Optional Chinese & European engines**: FireRedASR2-AED (~1.35 GB, with FireRedPunc punctuation restoration) for Chinese and Parakeet-TDT v3 (~670 MB, English + 25 European languages) are built in, disabled by default; download and enable them under Settings → Engines & models. FireRed defaults to **Qwen3-ForcedAligner-0.6B (~1.85 GB, MPS accelerated)** for millisecond-level forced alignment, along with Chinese ITN normalization, 4-thread batched decoding, short-video trailing punctuation stripping, and Chinese glossary-aware polish prompts.
- Engine capability notes live in [`core/engines.py`](core/engines.py); segmentation and alignment evaluation tools are in [`tools/eval/score_srt.py`](tools/eval/score_srt.py).

</details>

<details>
<summary><b>Review desk productivity (shortcuts, voice-clone read-aloud, chapter markers)</b></summary>

- **Smooth viewing and precise editing**: click to seek; drag more than 4 px to start a selection. Click a table row or a cue block to select its time range; `Esc` clears only the time selection and keeps the current row. Zoom and playhead position are remembered per film (last 50).
- **Common shortcuts**: `←` / `→` step by frame at the real frame rate, `⌘←` / `⌘→` step by one second, `Q` / `E` set in / out, `W` split the subtitle, `⇧Space` audition the current line, `N` snap to the nearest edge, `⌘F` find and replace, `⌘⇧L` clean up punctuation in bulk, `⌘⇧J` strip leading fillers, `⌘⇧Y` open the personal lexicon, `⌘B` / `⇧⌘B` set / jump to the proofing bookmark, `M` insert a cue point, `⌘1`…`⌘8` switch work views, `⌘9` open the lexicon, `⌘0` open style calibration, `⌘,` open settings, `⌘K` rebinds everything.
- **Stepless playback speed (`1` / `3`)**: a speed capsule sits permanently in the transport bar. `1` / `3` step down / up by 0.1 and start playing, hold `⇧` to move 0.5 at a time (`⇧1` / `⇧3`), `2` pauses while keeping the rate, `⇧2` resets to 1×. Click the capsule for a logarithmic slider and nine presets across 0.25×–4×. 0.7× to catch a breathy word, 1.3× to skim — no more dragging the playhead back and forth.
- **Punctuation clean-up for the source, the translation, or both**: the Japanese track drops redundant punctuation, leading ellipses and trailing em dashes; the translated track trims line edges, collapses repeats such as `，，`, and replaces **mid-sentence breathing commas with a double ideographic space** (`来，乖乖…` → `来　　乖乖…`, leaving thousands separators, decimals and English commas alone), keeping `!?` intact (the two rule sets never apply to each other). Choosing "both" is one commit, and one `⌘Z` reverts both tracks.
- **Strip leading fillers (`⌘⇧J`)**: ASR tends to open lines with breathy particles such as あっ / あー / んっ that carry no meaning. Nothing is filtered silently here — the panel **lists every hit with a before/after comparison** and you tick the ones to strip. Only the leading token goes, and **no timecode is touched** (estimating a new start from the character ratio always clips a syllable); one commit is one `⌘Z`. The default tier is "safe" (pure breath and oral clicks only); "include sensitive" additionally covers うん / いや / あの, which may be a real answer or a demonstrative, so that tier is opt-in. If a word should never be stripped, click "never strip 「あー」" on that row.
- **Personal lexicon (`⌘9` / `⌘⇧Y`)**: see section 5 above. The page handles entry, filtering, recall practice and export; `⌘⇧Y` is the review-desk lookup that never moves your current line. It only hints, never auto-replaces, and is never sent to an AI request.
- **Proofing bookmark**: one global "I got this far" watermark per film. `⌘B` marks the current line (press again to advance), leaving a blue-pencil line under the row and a small tick on the ruler; `⇧⌘B` jumps back from anywhere, and the import page's recent list shows "last proofed to line 520 · 00:47:11.640". It lives on the same undo line, and still resolves to the right place after small deletions or splits. The badge itself only **jumps back**; the pencil next to it **moves the watermark to the line under the playhead** (parking in the gap between two lines means the line you just watched — it never runs ahead on its own), and × clears it. To step one line forward, hold Shift while clicking the pencil or press `⌥⌘B`.
- **Uncertain lines (re-listen later)**: mark one from the cue card, the table or waveform context menu, or press `⌥⌘U`. Flags have their own margin slot beside QA and bookmark marks. The header pill appears only when flags exist; use it to filter, and use ‹ › or `⌥⌘↑` / `⌥⌘↓` to cycle through flagged lines. **Leaving the filter through the same entry returns you to the line you were on** instead of snapping back to line 1. The mark **never edits the text** or poses as model confidence; it is a personal to-do on the shared `⌘Z` history and follows lines through edits, splits and merges.
- **Hand-adding a line**: drag a time range on the waveform first and pick "Add line" from the right-click menu — the new cue **is exactly the range you selected** (no more adding a 0.8 s stub and dragging it back into place). With no selection, the same menu item / `⌘↩` still inserts a 0.8 s blank cue at the playhead.
- **Single-line audio clip export**: works on **any line**, not just uncertain ones. Use the labeled Export button in the cue action row, the table row hover action, or the table/waveform context menu to save a **lossless PCM WAV** (source sample rate and channel count preserved; 0.5 s padding by default, clamped to media bounds). Same-name files are numbered, never overwritten, and nothing is uploaded. A one-shot toast offers "Show in Finder" after export.
- **Edit, then click the waveform and press space**: change a line in the source or translation box, skip `⌘↵`, and click the waveform directly — the draft is committed once and focus leaves the text box, so space plays / pauses instead of typing another space into the subtitle.
- **Merge straight from the waveform**: `⌘`-select several blocks on the subtitle lane and right-click — the menu offers "merge these N lines" (exactly the same rule as the table); dragging a block is physically blocked by its neighbours with a 0 ms join at the tightest, so the timeline can't be dragged out of order.
- **One 50-step undo line**: subtitle add/delete, timing drags, AI adoption, QA state and export settings share one history; click any step to jump there, or `⌘Z` to go back.
- **Voice reference and character voice cloning**: macOS system Japanese voices read lines aloud by default; or take a 3–10 second sample of a character from the video and clone it zero-shot with the local OmniVoice model (downloaded on demand, unloaded after 5 idle minutes).
- **Chapters decoupled from cue points**: insert a cue point at the playhead (`M`) or turn a selection into a chapter at any time. Chapters and zero-width cue points remain completely separate in both the panel and QA filters (cue points never split chapters), and chapters can be written into MP4 / MKV containers or exported individually with rebased timecodes.
- **Visual on-screen text scan (macOS Apple Vision)**: scan silent gaps or on-screen title cards natively via Apple Vision frame scanning, temporal clustering, and optional VLM refinement without opening visible windows.
- **Three independent appearance axes**: light/dark (follow system / Daylight Proof / Night Dubbing), palette (Clear Cobalt / Rose Pine / Everforest / Darkroom Amber, each tuned separately for light and dark) and cue font (sans / Mincho) each answer one question — wanting a different cue font no longer drags the whole colour scheme along. The title-bar button flips day/night in one click; `auto` lives in the floating Preferences window only.

</details>

<details>
<summary><b>AI processing, data privacy and local LLM overrides</b></summary>

![Polish and comparison: single-source or dual-source three-column comparison, applied in batches](assets/images/polish-view.jpg)

- **Strict timeline protection**: whether proposals come from a built-in API or a web model pasted back in, AI proposals carry no timestamps — the app fills text back by source fingerprint (`digest`) and cue index, so proposals expire automatically once the source subtitles change and can never land in the wrong place. To re-split lines and timing, use the dedicated "Re-segment polish" lane.
- **Three lanes, three jobs**: "Locked-axis polish" keeps cue count and timecodes 1:1 and changes text only; "Re-segment polish" may redraw cue boundaries and timing; "Bilingual translation" rides a parallel track with the source and timeline untouched. All three share the same template library, the same chunking engine and the same proposal validation, and all return you to the review desk after applying.
- **One chunking engine only**: `lib/aiChunkPlan.ts` is a pure function that answers "does this block get split, and how". Batches always cover the whole range exactly (no overlap, no skipped lines), cut points target the batch size at the widest silence, and a small tail is merged into the last batch. Changing the batch size re-cuts the batches without truncating the range, and the chunk rail always offers "N per batch" and "no split" as exits — there is no dead end.
- **Switch channels freely**: with no API key configured, the app defaults to "External manual", which batches prompt copying and aligns pasted results by timestamp on the way back (it does not require the web model to return the exact same number of lines). Hit "preview calibration" first to see which style examples this batch would carry.
- **Only fill the gaps, never touch accepted lines**: after a chapter is proofed, the inspector reports "N untranslated". "Fill N lines" copies only those (with whole-film indices and context) to the external model; on paste, **only those lines are written**, every other translation stays byte-identical, and the result lands straight on the track (one `⌘Z` reverts the batch).
- **Translation style memory**: contrastive triples built from AI first-pass text versus your edits become style samples that are recalled per batch and injected (pinned goldens first, with line and character budgets); "Distill style rules" turns them into a V2 prompt template saved to the prompt library. Samples, term preferences, groups and per-film pass rates all stay on your machine, written with 0600 permissions and rolling backups.
- **Local key security and local LLM (LM Studio)**: API keys are encrypted with a local master key using AES-256-GCM. Under Settings → Agent & AI → Local model, configure local LM Studio (`127.0.0.1`) with `2048 / 4096 / 8192` context tiers for sensitive zero-leak processing and single-line judgement.
- **External Agent integration (Skill + CLI)**: one-click setup under Settings → Agent & AI installs the bundled skill to `~/.agents/skills/kikusub-subtitle` and links `kikusub` to `~/.local/bin`, letting external agents drive import, dual-engine transcription, gap scanning, multimodal probing, iterative retries, polish/translation apply (with automatic checkpoints and `⌘Z` undo), sensitive zero-leak isolation, and export.

![Settings → Agent & AI: external agent, local model, and optional in-app direct API](assets/images/settings-ai.jpg)

</details>

<details>
<summary><b>Run from source, build and test (for developers)</b></summary>

**Project layout**

```text
core/       algorithm core (no UI dependency): VAD, recognition, segmentation, CTC alignment, proposal validation, lexicon and style memory, export
server/     FastAPI service layer (the Electron sidecar)
desktop/    Electron main process + Svelte 5 renderer (13 views)
tools/      tiered verification (tier.sh), evaluation harness, packaging scripts (including static ffmpeg fetch and verification), windowless screenshot regression, CLI
assets/     app icon source, social preview and public README screenshots
tests/      pytest regression tests
```

**Set up a development environment**

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cd desktop && npm install && cd ..
brew install ffmpeg                    # needed for development only

cd desktop && npm run build && npm start
```

> The service layer can also run on its own: `python -m server --port 0`. Engineering rules, frontend design guidelines, and windowless automated verification are in [`AGENTS.md`](AGENTS.md) and [`DESIGN.md`](DESIGN.md).

**Package a standalone .app and verify it**

```bash
bash tools/pack/fetch_ffmpeg.sh        # first build: fetch the bundled static ffmpeg / ffprobe (~130 MB)
bash tools/pack/rebuild.sh --no-open   # build sidecar and renderer, assemble and ad-hoc sign the .app
bash tools/pack/verify_bundled_ffmpeg.sh
```

**Run the tests**

```bash
source .venv/bin/activate
bash tools/check/tier.sh l0            # static guards (~6–7s)
bash tools/check/tier.sh l2            # full pre-merge gate (pytest + ruff + tsc + svelte-check + test:main)
node tools/shots/verify_reshape_flow.mjs
node tools/shots/verify_lexicon.mjs
```

**Regenerate the README screenshots** (windowless; inspect the PNGs afterwards)

```bash
KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox bash tools/shots/capture_matrix.sh \
  --seed tools/shots/readme-seed.json --delay 12000 --size 1440x880 \
  --states "review transcribe export"
```

</details>

---

## License

KikuSub itself is open source under the [MIT](LICENSE) license. AI model weights follow the licenses of their respective upstream repositories; only process audio/video material you have the right to use.

The distributed `.app` bundles static `ffmpeg` / `ffprobe` builds from the [Martin Riedl Build Server](https://ffmpeg.martin-riedl.de/) (FFmpeg 9.1, **GPLv3**). The full license text, source and sha256 verification information are included in `Contents/Resources/bin/`; upstream source is at [ffmpeg.org](https://ffmpeg.org/download.html).
