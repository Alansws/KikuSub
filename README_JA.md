<div align="center">

<img src="assets/app-icon.png" width="88" alt="KikuSub">

<h1>KikuSub</h1>

<p>
  <strong>Apple Silicon Mac 向けのオフライン字幕精校スタジオ：2 系統のローカル音声認識で誤聴を自動抽出し、訳調を記憶、AI が元音声を聴いて同音誤字を修正します。</strong>
</p>

<p>
  <a href="README.md">简体中文</a> ·
  <a href="README_EN.md">English</a> ·
  <strong>日本語</strong>
</p>

<p>
  <a href="https://github.com/Alansws/KikuSub/releases/latest"><img src="https://img.shields.io/github/v/release/Alansws/KikuSub?style=flat-square&color=2f6feb&label=最新版をダウンロード" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/macOS_12%2B-Apple_Silicon-111827?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+ Apple Silicon">
  <img src="https://img.shields.io/badge/完全ローカル無料-APIキー不要-16a34a?style=flat-square" alt="Offline and Free">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-4b5563?style=flat-square" alt="License: MIT"></a>
</p>

<p>
  <a href="#実測ベンチマーク">実測データ</a> ·
  <a href="#主なワークフロー">主な機能</a> ·
  <a href="#ai-エージェントとの協調校正">Agent 連携</a> ·
  <a href="#インストール">インストール</a> ·
  <a href="#ローカルエンジンと動作要件">ローカルエンジン</a> ·
  <a href="FAQ_EN.md">FAQ</a>
</p>

<br>

<img src="assets/images/hero-demo-ja.gif" alt="KikuSub 15秒デモ：デュアルエンジン照合、3系統聴き比べ、AI音声聴き取り修正とUndo" width="100%">

<sub>Apple Silicon ローカル推論で完結。音声・動画は端末外に送信されず従量課金なし。<code>ffmpeg</code> 同梱、プログラミング知識や API キー不要でそのまま使えます。</sub>

</div>

<br>

### 主な用途

- **🎙️ 日本語字幕の精校・翻訳・同人音声（ASMR）制作者（メイン用途）**：2 系統のローカル認識を照合して語レベルの差分だけを抽出。訳調と固有名詞を統一し、DLsite 11 項目チェックや機密素材の完全オフライン処理にも対応。
- **🤖 AI ツール連携派のクリエイター（任意の上級機能）**：macOS 上の Gemini・Claude Code・Codex から起動中の画面を直接操作し、要確認区間の元音声を聴き取って自動修正。すべての操作は 200 ステップ `⌘Z` で復元可能。
- **📚 無字幕動画での語学学習者（プラス機能）**：ローカル動画やポッドキャストを文字起こしし、例文と切り出し音声付きで単語カード化・Anki 書き出しに対応。

<details>
<summary>校正コンソールの全体画面を見る（ライト / ダーク外観に自動追従）</summary>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/images/workbench-dark.jpg">
  <source media="(prefers-color-scheme: light)" srcset="assets/images/workbench.jpg">
  <img src="assets/images/workbench.jpg" alt="KikuSub 校正コンソール（ライト / ダーク外観に自動追従）" width="100%">
</picture>

</details>

<br>

## 実測ベンチマーク

**Apple M4 Pro** 上で長編アニメ映画（**45 分 52 秒**・1080p FLAC 日本語音声）を完全ローカルで実測した結果です（クラウド API 不使用）：

| 処理内容 | 実測時間 | 実時間比 | バックエンド最大 RSS | 結果サマリー |
| :--- | :---: | :---: | :---: | :--- |
| **単体エンジン**（Qwen3-ASR + 文字単位アライメント） | **2 分 58 秒** | 約 15.5× | 2.39 GB | 524 行のタイムコード付き字幕を生成 |
| **デュアルエンジン照合**（+ Anime Whisper 第 2 トラック） | **合計 6 分 45 秒** | 約 6.8× | 3.10 GB | 完全一致 185 行＋句読点差 **111 件**を自動除外し、要確認の **116 件**へ集中 |

**同一実測で検出された実際の誤聴・修正例（元音声を聴き取って確認済み）：**

| 時間 | 単体エンジンの誤聴 | デュアル照合 / 元音声確認後の正解 | ポイント |
| :---: | :--- | :--- | :--- |
| `11:24` | Qwen3：`お前、何事だと思ってんのよ` | `お前、何時だと思ってんのよ` | Anime Whisper が同音異義語を救出 |
| `30:36` | Qwen3：`最初に君に言った歌の回収歌` | `最初に君に言った歌の返し歌` | Anime Whisper が和歌の重要語を正しく認識 |
| `30:53` | Whisper：`許可書に載ってました` | `教科書に載ってました` | Qwen3 が Whisper 側の誤聴を逆救出 |
| `06:09` | Qwen3 `小鼻して` / Whisper `古庭慣れして` | `子離れしてほしいぜ` | 両モデルが別々に誤認して差分強調され、元音声の1秒確認で即修正 |

<br>

## 主なワークフロー

### 1. デュアルエンジン照合と 3 系統の聴き比べ

2 つのローカル音声認識エンジンを連続実行し、句読点差を除いた語レベルの差分だけを抽出します。任意の字幕行で **元音声 / 現在稿の読み上げ / 別エンジンの読み上げ**（ゼロショット声質クローン対応）を聴き比べでき、Apple Vision OCR による画面内テキスト抽出にも対応します。

![デュアルエンジン照合と3系統音声聴き比べ](assets/images/dual-view.jpg)

### 2. 訳調スタイルメモリと用語集

校正しながら「原文 / AI 下訳 / 理想訳」の対比サンプルを作品・シリーズ別に蓄積。ピン留めしたお手本と語彙ルールを以降の翻訳へ自動反映するため、毎回長いプロンプトを貼り直す必要がありません。人名・固有名詞の一括統一にも対応します。

![訳調スタイルメモリと用語集](assets/images/style.jpg)

### 3. 高速タイムコード調整・書き出し・DLsite 準拠

ホイールでの境界微調整、`R` キーでの再生ヘッド吸着、コマ送り、0.25×–4× 倍速確認に対応。SRT / VTT / ASS / TXT 出力や Apple ハードウェアエンコードによる焼き込み・ソフト字幕出力のほか、DLsite 11 項目チェック、既存台本の強制アライメント、ボーカル分離も内蔵しています。

![プレビューとハードウェア書き出し](assets/images/export.jpg)

<br>

## AI エージェントとの協調校正

> **コマンド操作や API キーは不要です**：上記の機能はすべてデスクトップ画面からマウス操作だけで完結します。API キー不要の「Web AI へコピー → 貼り戻し」運用にも対応しています。

普段から **macOS 上の Gemini・Claude Code・Codex・Antigravity** を使っている方は、**環境設定 → ローカルと Agent** からワンクリックで `kikusub` CLI とスキルを導入し、起動中のウィンドウへ直接接続できます。

| 元音声を聴いて同音誤字を修正 | ツール非依存・完全オフライン対応 | リアルタイム同期と 200 ステップ Undo |
| :--- | :--- | :--- |
| 音声入力対応のマルチモーダル Agent（Gemini など）なら、要確認フラグの区間音声を切り出して直接聴き取り、文脈を踏まえて書き戻せます。 | テキスト専用 Agent でもデュアル差分整理・用語統一・翻訳を自動化可能。機密素材では**センシティブモード**によりローカル LM Studio のみで完結します。 | Agent のすべての編集は GUI と活動タイムラインへ即時反映され、統一 **200 ステップの `⌘Z` 履歴**とチェックポイントに記録されます。 |

<br>

**フル収録デモ（クリックして再生）：** 要確認フラグ 2 件を指定 → Gemini が元音声を聴いて修正 → 画面へ即時反映と `⌘Z` 復元

https://github.com/user-attachments/assets/4ec02951-7d17-462b-a326-40430e0b9315

<details>
<summary>外部 Agent 向け CLI コマンド例（上級者・自動化向け）</summary>

```bash
# 起動中の KikuSub ウィンドウに接続し、定型校正を Agent へ委任
kikusub open "/path/to/media.mp4" --pin --json
kikusub transcribe --engine qwen --dual whisper --json
kikusub uncertain list --status open --with-context 10 --json
kikusub qa timeline --align --json && kikusub qa final --json
```

</details>

<br>

## プラス機能：無字幕動画からの語学学習

字幕のないローカル動画やポッドキャストを文字起こしし、視聴しながら単語カードを作成できます。例文・読み・切り出し音声を自動保存し、別の動画で再登場すると字幕リストと映像上でハイライト表示。内蔵 SRS 復習に加え、Anki やオフライン HTML 形式での書き出しに対応します。

![パーソナル単語帳と SRS 復習](assets/images/lexicon.jpg)

<br>

## インストール

**macOS 12 以降（Apple Silicon：M1 / M2 / M3 / M4）** が必要です。`ffmpeg` 同梱で外部依存はありません。

### 方法 1：インストーラーから導入（おすすめ）

1. [Releases](https://github.com/Alansws/KikuSub/releases/latest) から最新の `.dmg` をダウンロードし、`KikuSub.app` を「アプリケーション」へ移動します。
2. 初回起動時に Gatekeeper でブロックされた場合は、右クリック →「開く」、またはターミナルで一度だけ次を実行してください。
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```
3. 初回セットアップでモデル保存先（外付けドライブ対応）を選び、**必要な言語エンジンのみをオンデマンドでダウンロード**できます。

### 方法 2：Homebrew

```bash
brew tap alansws/kikusub https://github.com/Alansws/KikuSub.git
brew install --cask kikusub
```

よくある質問は [FAQ_EN.md](FAQ_EN.md)（または [FAQ.md](FAQ.md)）をご覧ください。

<br>

## ローカルエンジンと動作要件

音声認識と強制アライメントはすべてローカルで実行されます。モデルは必要時にダウンロードされ、レジュームおよび外付けストレージ保存に対応。日本語の単体利用なら約 2.8–3.8 GB から始められます。

| エンジン | 対応言語 | 特長 | 容量 | 推奨メモリ |
| :--- | :--- | :--- | :---: | :---: |
| **Anime Whisper** | 日本語 | 自然な話し言葉に強く、ハルシネーション抑制・アニメや音声作品に好適 | 約 2.8 GB | ≥ 12 GB |
| **Qwen3-ASR + CTC** | 日本語 | 文字単位の強制アライメントによる高精度タイムコード、MPS 加速 | 約 3.8 GB | ≥ 8 GB |
| **FireRedASR2-AED** *(任意)* | 中国語・20+ 方言・中英混在 | 高精度な中国語認識、句読点・数値正規化・アライメント付き | 約 1.3 GB | ≥ 8 GB |
| **TranscribePsy2-0.6B** *(任意)* | 英語 + 欧州 25 言語 | Parakeet-TDT v3 ベースの精度強化版、言語自動判定・大文字/小文字・句読点・語単位タイムスタンプ対応 | 約 670 MB | ≥ 4 GB |

> 推奨環境：単体エンジンはメモリ 8 GB 以上、デュアルエンジン併用は 12 GB 以上。ディスク空き容量は選択モデルに応じて単体約 4–5 GB、複数導入で 10–15 GB を目安にしてください。

<br>

## 詳細情報

<details>
<summary>その他の画面プレビュー（文字起こし設定・ローカルエンジン状態）</summary>

<br>

**ローカル文字起こし・台本アライメント** — 単体/デュアル認識、ボーカル分離、既存台本の時間合わせ

![ローカル文字起こしと台本アライメント](assets/images/transcribe.jpg)

**ハードウェアとエンジン一覧** — Apple Silicon MPS 状態と各モデルの導入状況を一覧表示

![環境設定：ローカルハードウェアとエンジン一覧](assets/images/settings.jpg)

</details>

<details>
<summary>主なショートカット（環境設定でカスタマイズ可能）</summary>

- **画面切替**：`⌘1`–`⌘8` メイン工程、`⌘9` パーソナル単語帳、`⌘0` スタイルメモリ、`⌘,` 環境設定、`⇧⌘P` コマンドパレット
- **再生とタイム調整**：`←` / `→` コマ送り、`⌘←` / `⌘→` 1 秒移動、`1` / `3` 再生速度（`2` 一時停止、`⇧2` 1× リセット）、`Q` / `E` IN/OUT 合わせ、`R` 再生ヘッド吸着、`W` 分割、`M` マーカー
- **ツール**：`⌘F` 検索・置換、`⌘⇧L` 句読点整理、`⌘⇧Y` 単語帳クイック検索、`⌘B` ブックマーク、`⌥⌘U` 要確認フラグ、`⌘Z` 元に戻す

</details>

<details>
<summary>ソースからの実行とビルド</summary>

```text
core/       Python コアエンジン（音声認識・アライメント・QA・書き出し・単語帳・スタイルメモリ）
server/     FastAPI ローカルサービス層（API・WebSocket・永続化・履歴スナップショット）
desktop/    Electron メインプロセス + Svelte 5 レンダラー + 同梱 Agent スキル
tools/      チェック群・ヘッドレス撮影・ビルドスクリプト・kikusub CLI
tests/      pytest 自動回帰テスト
```

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
brew install ffmpeg

cd desktop && npm install && npm run build && npm start

# パッケージ化と全量チェック
bash tools/pack/fetch_ffmpeg.sh
bash tools/pack/rebuild.sh
bash tools/check/tier.sh l2
```

開発ルールは [`AGENTS.md`](AGENTS.md)・[`DESIGN.md`](DESIGN.md)・[`CONTRIBUTING.md`](CONTRIBUTING.md) を参照してください。

</details>

---

## ライセンス

- ソースコードは [MIT License](LICENSE) のもとで公開されています。
- 各音声認識・アライメントモデルの重みは各上流ライセンスに従います。正当な利用権限を持つ素材のみを処理してください。
- 配布パッケージには [Martin Riedl Build Server](https://ffmpeg.martin-riedl.de/) 提供の静的 `ffmpeg` / `ffprobe`（GPLv3）を同梱しています。ライセンスおよびチェックサムは `Contents/Resources/bin/` に、ソースコードは [ffmpeg.org](https://ffmpeg.org/download.html) にあります。
