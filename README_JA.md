<div align="center">

<img src="assets/app-icon.png" width="92" alt="KikuSub">

<h1>KikuSub</h1>

<p>
  <strong>完全ローカル動作の macOS 字幕ワークステーション。外部 AI エージェントとのリアルタイム協調校正に対応。</strong>
</p>

<p>
  <a href="README.md">简体中文</a> ·
  <a href="README_EN.md">English</a> ·
  <strong>日本語</strong>
</p>

<p>
  <a href="https://github.com/Alansws/KikuSub/releases"><img src="https://img.shields.io/github/v/release/Alansws/KikuSub?style=flat-square&color=2f6feb&label=Release" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/macOS_12%2B-Apple_Silicon-111827?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+ Apple Silicon">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-4b5563?style=flat-square" alt="License: MIT"></a>
</p>

<p>
  <a href="#主な機能">主な機能</a> ·
  <a href="#ai-エージェントとのリアルタイム協調校正">Agent 連携</a> ·
  <a href="#インストール">インストール</a> ·
  <a href="#ローカルエンジンと動作要件">ローカルエンジン</a> ·
  <a href="FAQ_EN.md">FAQ</a>
</p>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/images/workbench-dark.jpg">
  <source media="(prefers-color-scheme: light)" srcset="assets/images/workbench.jpg">
  <img src="assets/images/workbench.jpg" alt="KikuSub 校正コンソール（ライト / ダーク外観に自動追従）" width="100%">
</picture>

<sub>Apple Silicon ローカル推論で完結。音声・動画は端末外に送信されず、従量課金なし。<code>ffmpeg</code> 同梱でそのまま起動できます。</sub>

</div>

<br>

## 主な機能

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="assets/images/dual-view.jpg" alt="デュアルエンジン照合と3系統音声聴き比べ" width="100%">
      <br><br>
      <strong>デュアルエンジン照合と聴き比べ</strong><br>
      2 つのローカル音声認識エンジンを連続実行し、句読点差を除いた語レベルの差分だけを抽出。任意の字幕行で<strong>元音声 / 現在稿の読み上げ / 別エンジンの読み上げ</strong>（ゼロショット声質クローン対応）を聴き比べでき、Apple Vision OCR による画面内テキスト抽出にも対応します。
    </td>
    <td width="50%" valign="top">
      <img src="assets/images/style.jpg" alt="訳調スタイルメモリと用語集" width="100%">
      <br><br>
      <strong>訳調スタイルメモリと用語集</strong><br>
      校正しながら「原文 / AI 下訳 / 理想訳」の対比サンプルを作品・シリーズ別に蓄積。ピン留めしたお手本と語彙ルールを以降の翻訳へ自動反映するため、毎回長いプロンプトを貼り直す必要がありません。人名・固有名詞の一括統一にも対応します。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="assets/images/lexicon.jpg" alt="パーソナル単語帳と SRS 復習" width="100%">
      <br><br>
      <strong>無字幕動画からの語学学習</strong><br>
      字幕のない動画や音声をローカルで文字起こしし、視聴しながら単語カードを作成。例文・読み・切り出し音声を自動保存し、別の動画で再登場すると字幕リストと映像上でハイライト表示します。内蔵 SRS 復習に加え、Anki やオフライン HTML 形式での書き出しに対応。
    </td>
    <td width="50%" valign="top">
      <img src="assets/images/export.jpg" alt="プレビューとハードウェア書き出し" width="100%">
      <br><br>
      <strong>高速タイムコード調整・書き出し・DLsite 準拠</strong><br>
      ホイールでの境界微調整、<code>R</code> キーでの再生ヘッド吸着、コマ送り、0.25×–4× 倍速確認に対応。SRT / VTT / ASS / TXT 出力や Apple ハードウェアエンコードによる焼き込み・ソフト字幕出力のほか、DLsite 11 項目チェック、既存台本の強制アライメント、ボーカル分離も内蔵しています。
    </td>
  </tr>
</table>

<br>

## AI エージェントとのリアルタイム協調校正

KikuSub には `kikusub` CLI と専用エージェントスキルが同梱されており、**macOS 上の Gemini・Claude Code・Codex・Antigravity** などから起動中のウィンドウを直接操作できます。

| 元音声を聴いて同音誤字を修正 | ツール非依存・完全オフライン対応 | リアルタイム同期と 200 ステップ Undo |
| :--- | :--- | :--- |
| 音声入力対応のマルチモーダル Agent（Gemini など）なら、要確認フラグの区間音声を切り出して直接聴き取り、文脈を踏まえて書き戻せます。 | テキスト専用 Agent でもデュアル差分整理・用語統一・翻訳を自動化可能。機密素材では**センシティブモード**によりローカル LM Studio のみで完結します。 | Agent のすべての編集は GUI と活動タイムラインへ即時反映され、統一 **200 ステップの `⌘Z` 履歴**とチェックポイントに記録されます。 |

<br>

https://github.com/user-attachments/assets/4ec02951-7d17-462b-a326-40430e0b9315

```bash
# 起動中の KikuSub ウィンドウに接続し、定型校正を Agent へ委任
kikusub open "/path/to/media.mp4" --pin --json
kikusub transcribe --engine qwen --dual whisper --json
kikusub uncertain list --status open --with-context 10 --json
kikusub qa timeline --align --json && kikusub qa final --json
```

> **環境設定 → ローカルと Agent** から CLI とスキルをワンクリックで導入できます。API キー不要の「Web AI へコピー → 貼り戻し」運用にも対応しています。

<br>

## インストール

**macOS 12 以降（Apple Silicon：M1 / M2 / M3 / M4）** が必要です。外部依存はありません。

**Homebrew（推奨）**

```bash
brew tap alansws/kikusub https://github.com/Alansws/KikuSub.git
brew install --cask kikusub
```

**インストーラーから導入**

[Releases](https://github.com/Alansws/KikuSub/releases/latest) から最新の `.dmg` をダウンロードし、`KikuSub.app` を「アプリケーション」へ移動します。初回起動時に Gatekeeper でブロックされた場合は、右クリック →「開く」、またはターミナルで一度だけ次を実行してください。

```bash
xattr -dr com.apple.quarantine /Applications/KikuSub.app
```

初回セットアップでモデル保存先（外付けドライブ対応）を選択し、必要な言語エンジンのみをオンデマンドで取得できます。よくある質問は [FAQ_EN.md](FAQ_EN.md)（または [FAQ.md](FAQ.md)）をご覧ください。

<br>

## ローカルエンジンと動作要件

音声認識と強制アライメントはすべてローカルで実行されます。モデルは必要時にダウンロードされ、レジュームおよび外付けストレージ保存に対応します。

| エンジン | 対応言語 | 特長 | 容量 | 推奨メモリ |
| :--- | :--- | :--- | :---: | :---: |
| **Anime Whisper** | 日本語 | 自然な話し言葉に強く、ハルシネーション抑制・デュアル照合対応 | 約 2.8 GB | ≥ 12 GB |
| **Qwen3-ASR + CTC** | 日本語 | 文字単位の強制アライメントによる高精度タイムコード、MPS 加速 | 約 3.8 GB | ≥ 8 GB |
| **FireRedASR2-AED** *(任意)* | 中国語・20+ 方言・中英混在 | 高精度な中国語認識、句読点・数値正規化・アライメント付き | 約 1.3 GB | ≥ 8 GB |
| **Parakeet-TDT v3** *(任意)* | 英語 + 欧州 25 言語 | 言語自動判定、大文字/小文字・句読点・語単位タイムスタンプ対応 | 約 670 MB | ≥ 4 GB |

> 推奨環境：単体エンジンはメモリ 8 GB 以上、デュアルエンジン併用は 12 GB 以上。ディスク空き容量は選択モデルに応じて 10–15 GB を目安にしてください。

<br>

## 詳細情報

<details>
<summary>その他の画面プレビュー（文字起こし設定・ローカルエンジン状態）</summary>

<br>

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="assets/images/transcribe.jpg" alt="ローカル文字起こしと台本アライメント" width="100%">
      <br>
      <sub><strong>ローカル文字起こし・台本アライメント</strong> · 単体/デュアル認識、ボーカル分離、既存台本の時間合わせ</sub>
    </td>
    <td width="50%" valign="top">
      <img src="assets/images/settings.jpg" alt="環境設定：ローカルハードウェアとエンジン一覧" width="100%">
      <br>
      <sub><strong>ハードウェアとエンジン一覧</strong> · Apple Silicon MPS 状態と各モデルの導入状況を一覧表示</sub>
    </td>
  </tr>
</table>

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
