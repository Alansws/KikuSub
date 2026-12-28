<div align="center">

<img src="assets/app-icon.png" width="88" alt="KikuSub">

<h1>KikuSub</h1>

<p>
  <strong>Apple Silicon Mac 向けのオープンソース日本語字幕ワークベンチ：日本語音声に最適化したデュアルエンジン文字起こしと、ネイティブ AI Agent 連携で、字幕なし映像からプロ品質のバイリンガル字幕を作成します。</strong>
</p>

<p>
  <a href="https://kikusub.alansws.dpdns.org"><strong>公式サイト</strong></a> ·
  <a href="README.md">简体中文</a> ·
  <a href="README_EN.md">English</a> ·
  <strong>日本語</strong>
</p>

<p>
  <a href="https://github.com/Alansws/KikuSub/releases/latest"><img src="https://img.shields.io/github/v/release/Alansws/KikuSub?style=flat-square&color=2f6feb&label=Release" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/macOS_12%2B-Apple_Silicon-111827?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+ Apple Silicon">
  <img src="https://img.shields.io/badge/Offline_%26_Free-No_API_Key-16a34a?style=flat-square" alt="Offline and Free">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-4b5563?style=flat-square" alt="License: MIT"></a>
</p>

<p>
  <a href="#なぜ単一の-whisper-では不十分なのか">デュアルエンジン</a> ·
  <a href="#実測ベンチマーク">実測データ</a> ·
  <a href="#ネイティブ-ai-agent-連携">AI Agent 連携</a> ·
  <a href="#好きな映像を見ながら日本語を学ぶ">映像で語学学習</a> ·
  <a href="#長尺字幕制作のための実用設計">ワークフローと出力</a> ·
  <a href="#インストール">ダウンロード</a>
</p>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/images/workbench-dark.jpg">
  <source media="(prefers-color-scheme: light)" srcset="assets/images/workbench.jpg">
  <img src="assets/images/workbench.jpg" alt="KikuSub 校正ワークベンチ（ライト・ダークモード自動対応）" width="100%">
</picture>

<sub>Apple Silicon 上で完全にローカル完結。映像・音声が外部に送信されることはなく、従量課金もゼロ。<code>ffmpeg</code> 内蔵で、パラメータ調整なしですぐ使えます。</sub>

</div>

<br>

## なぜ単一の Whisper では不十分なのか

世の中の字幕ツールの多くは、汎用 Whisper モデルをそのままラップしているだけです。実際の日本語映像にそのままかけると、文の区切りが不自然だったり、セリフ抜けや同音異義語の誤変換が頻発したりして、そのまま鑑賞できる品質には届きません。しかもパラメータ調整は一般ユーザーにとってハードルが高すぎます。

KikuSub は最初から**日本語音声特有の難所**に合わせて文字起こしパイプラインを設計し、最適な設定をプリセット済みで提供しています：

- **日本語向けに磨き上げた区切り戦略**：何度も実測・調整を重ねた **WhisperSeg VAD** プリセットを内蔵。しきい値やマージンを手動でいじらず、動画をドラッグするだけで自然なタイムコードが生成されます。
- **デュアルエンジン補完構成（Qwen3-ASR + Anime Whisper）**：単一エンジンでの高速処理にも対応しますが、推奨は 2 つのローカルエンジンを併用する構成です。多数の作品で比較検証した結果、**Qwen3-ASR（マルチモーダル LLM 基盤＋CTC 文字単位アライメント）** と **Anime Whisper（日本語口語・アニメ音声に特化してファインチューニングされた音響モデル）** は構造が異なるため誤認識する箇所がきれいに補完し合い、片方が間違えた同音異義語や固有名詞をもう片方が拾ってくれます。

![文字起こし設定：単一エンジン／デュアルエンジンをワンクリックで実行](assets/images/transcribe.jpg)

2 つのエンジンが完走すると、単語レベルで食い違いがある行だけを自動抽出するため、数百行の字幕を頭から目視で探す必要がありません。

![デュアルエンジン突き合わせ：単語レベルの差分だけを自動抽出](assets/images/dual-view.jpg)

<br>

## 実測ベンチマーク

**Apple M4 Pro** 上で長編アニメ映画 **『言の葉の庭』（45 分 52 秒・1080p FLAC 日本語音声）** を完全ローカル（クラウド API ゼロ）で実測した記録です：

| 処理内容 | 所要時間 | 処理速度 | バックエンド最大メモリ | 結果 |
| :--- | :---: | :---: | :---: | :--- |
| **単一エンジン**（Qwen3-ASR + 文字アライメント） | **2 分 58 秒** | 約 15.5× リアルタイム | 2.39 GB | 524 行を生成 |
| **デュアルエンジン突き合わせ**（Anime Whisper 併用） | **合計 6 分 45 秒** | 約 6.8× リアルタイム | 3.10 GB | 一致 185 行と句読点差 **111 箇所**を自動スキップし、要確認の **116 箇所**に絞り込み |

**この実測で検出・救済できた実際の同音異義語誤認識（原音で確認済み）：**

| タイムコード | 単一エンジンの誤認識 | デュアルエンジン／原音確認後の修正 | 備考 |
| :---: | :--- | :--- | :--- |
| `11:24` | Qwen3：`お前、何事だと思ってんのよ` | `お前、何時だと思ってんのよ` | Anime Whisper が同音語を救済（「何事」→「何時」） |
| `30:36` | Qwen3：`最初に君に言った歌の回収歌` | `最初に君に言った歌の返し歌` | Anime Whisper が核心語を救済（「回収歌」→「返し歌」） |
| `30:53` | Whisper：`許可書に載ってました` | `教科書に載ってました` | Qwen3 が逆に同音語を救済（「許可書」→「教科書」） |
| `06:09` | Qwen3 `小鼻して` / Whisper `古庭慣れして` | `子離れしてほしいぜ` | 両エンジンが異なる誤字に割れ即座に赤表示、原音を 1 秒聴いて修正 |

<br>

## ネイティブ AI Agent 連携

「2 バージョンの字幕が出るなら、自分で 1 行ずつ目視比較しないといけないの？」——多くの方が最初にこう思います。

**その必要はありません。** KikuSub と従来の字幕ソフトの決定的な違いは、**AI Agent 連携**を前提に独自開発した `kikusub` CLI と同梱の **Skill 仕様書** にあります。

映像をアプリに入れたら、あとは AI Agent に話しかけるだけ。Skill 仕様書を読んだ Agent が以下の流れを自動で進めます：

1. デュアルエンジン文字起こしを実行し、補完関係にある 2 本の日本語字幕を取得；
2. 区間ごとに差分を比較し、セリフ抜けの補完や改行位置を整理；
3. 同音異義語や判断に迷う箇所は該当の原音クリップを切り出し、Agent 自身が音声を聴いて正確に校正；
4. 校正と並行して統一感のあるバイリンガル字幕へ翻訳し、デスクトップ画面へリアルタイム反映。

### AI モデル・クライアントごとの精度について

期待値のズレを防ぐため、利用するクライアントごとの違いを率直に記載します：

- **プロ字幕に並ぶ精度を目指す場合**：**音声入力にネイティブ対応したマルチモーダルモデル／クライアント**（**Gemini**、**Antigravity**、音声ワークフロー対応の **Codex** など）から `kikusub` CLI を操作してください。モデルが原音を直接聴けることで、両エンジンとも迷う同音異義語や小さな声、口語の崩れを正確に聞き分けられます。
- **テキスト専用クライアント（Claude Code、DeepSeek など）を使う場合**：音声を直接聴けないため、文脈だけでは絞り切れない一部の同音語では音声確認ほどの細やかさには届きません。それでもデュアルエンジン比較・文脈推論・用語ルールにより、一般的な単一 Whisper ツールを大きく上回る品質になり、普段の視聴用途には十分快適です。

<details>
<summary>CLI と Skill の連携方法</summary>

KikuSub の **設定 → ローカルと Agent** から `kikusub` CLI と同梱 Skill をワンクリックで有効化し、Agent に自然な言葉で指示するだけです。例：

> 「KikuSub の Skill 仕様に従って、今開いている動画をデュアルエンジンで文字起こしし、差分を校正してバイリンガル字幕にして。」

```bash
# Agent が裏側で自動実行する標準フロー（手動入力は不要）
kikusub open "/path/to/video.mp4" --json
kikusub transcribe --engine qwen --dual whisper --json
kikusub export-windows --out /tmp/clips --from-time 00:00 --window 50 --json
kikusub qa timeline --align --json && kikusub qa final --json
```

</details>

<br>

## 好きな映像を見ながら日本語を学ぶ

日本語がまったく分からなくても、字幕のない好きな映像を KikuSub に入れて AI Agent に任せれば、プロ品質（粗い既存字幕より正確なことも多い）のバイリンガル字幕付きですぐに鑑賞できます。

- **ダブルクリックでそのままフルスクリーン再生**：再生エンジンを内蔵しているため、外部プレイヤーへ切り替えずに画面ダブルクリックだけで視聴できます。
- **見ながら自然に語彙を蓄積**：気になった訳を少し直すだけで自分の好みの訳風に馴染み、覚えたい表現はそのまま**マイ単語帳カード**（元のセリフ・読み・原音クリップ付き）へ保存。単調な暗記ではなく、好きな作品の中で自然に語学力を伸ばせます。

![マイ単語帳：セリフと原音クリップ付きで語彙をストック](assets/images/lexicon.jpg)

<br>

## 長尺字幕制作のための実用設計

**Aegisub**、**Subtitle Edit**、**Arctime** といった定番ソフトは手動タイミング調整や装飾に優れていますが、数十分〜数時間に及ぶ長尺作品の校正で日々起きるストレスには手が届きにくい部分があります。KikuSub はそこを実務目線で補っています：

- **校正チェックポイント**：長尺の途中で中断してもチェックポイントを打っておけば、次回起動時にタイムラインを探さずすぐ前回の位置へ戻れます。
- **カスタムチャプター＆リアルタイム進捗**：ストーリーや場面ごとに自由に章分けでき、各チャプターの字幕総数と翻訳済み件数をリアルタイム集計。AI Agent にチャプター単位で進めてもらう際にも便利です。
- **読み込みから書き出しまで一貫完結**：SRT / VTT / ASS / TXT の書き出しに加え、Apple ハードウェアエンコード対応の焼き込み（ハードサブ）／ソフトサブ動画書き出しまで 1 本で完結します。

![書き出しと動画エンコード：字幕ファイルも字幕付き動画もワンストップ出力](assets/images/export.jpg)

<br>

## インストール

**macOS 12 以降（Apple Silicon：M1 / M2 / M3 / M4）** が必要です。`ffmpeg` を内蔵しているため追加依存はありません。

### 方法 1：インストーラーを直接ダウンロード（推奨）

1. [最新 Releases](https://github.com/Alansws/KikuSub/releases/latest) から `.dmg` をダウンロードし、`KikuSub.app` を「アプリケーション」へドラッグします。
2. 現在はアドホック署名（Apple 未公証）のため、初回起動時にブロックされた場合は右クリック →「開く」、またはターミナルで一度だけ次を実行してください：
   ```bash
   xattr -dr com.apple.quarantine /Applications/KikuSub.app
   ```
3. 初回ウィザードでモデル保存先（外付けドライブ対応）を選び、**使う言語エンジンだけを選んでダウンロード**できます。

### 方法 2：Homebrew でインストール

```bash
brew tap alansws/kikusub https://github.com/Alansws/KikuSub.git
brew install --cask kikusub
```

よくある質問は [FAQ.md](FAQ.md) をご覧ください。

<br>

## ローカルエンジンと推奨スペック

すべての認識・アライメントはローカルで実行され、モデルは必要なものだけレジューム対応でダウンロード（外付けドライブ保存可）できます。日本語の単一エンジン運用なら 1 モデル（約 2.8–3.8 GB）から始められます。

| エンジン | 対応言語 | 特徴 | 容量 | 推奨メモリ |
| :--- | :--- | :--- | :---: | :---: |
| **Anime Whisper** | 日本語 | 日本語の口語・アニメ音声に特化して微調整、自然な繋ぎ | 約 2.8 GB | 12 GB 以上 |
| **Qwen3-ASR + CTC** | 日本語 | マルチモーダル LLM＋文字単位強制アライメント、漢字と時刻が高精度 | 約 3.8 GB | 8 GB 以上 |
| **FireRedASR2-AED** *(任意)* | 中国語・方言・中英混在 | 高精度な中国語認識、句読点・数字正規化とアライメント対応 | 約 1.3 GB | 8 GB 以上 |
| **TranscribePsy2-0.6B** *(任意)* | 英語および欧州 25 言語 | 言語自動判定、大文字小文字・句読点・単語タイムスタンプ対応 | 約 670 MB | 4 GB 以上 |

> 推奨環境：単一エンジンはメモリ 8 GB〜、デュアルエンジン併用は 12 GB 以上を推奨。日本語 2 エンジン分の空き容量は約 7 GB が目安です。

<br>

<details>
<summary>ソースからの実行とビルド</summary>

```text
core/       Python コア（文字起こし・アライメント・QA・書き出し・単語帳・スタイル集）
server/     ローカル FastAPI サーバー（API・WebSocket・永続化・履歴スナップショット）
desktop/    Electron メインプロセス＋Svelte 5 レンダラー＋同梱 Agent Skill
tools/      チェック用スクリプト・ヘッドレス撮影・パッケージング・kikusub CLI
tests/      pytest 自動回帰テスト
```

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
brew install ffmpeg

cd desktop && npm install && npm run build && npm start

# パッケージング＆フルチェック
bash tools/pack/fetch_ffmpeg.sh
bash tools/pack/rebuild.sh
bash tools/check/tier.sh l2
```

開発ガイドラインは [`AGENTS.md`](AGENTS.md)・[`DESIGN.md`](DESIGN.md)・[`CONTRIBUTING.md`](CONTRIBUTING.md) を参照してください。

</details>

---

## ライセンス

- ソースコードは [MIT License](LICENSE) の下で公開されています。
- 各音声認識・アライメントモデルの重みはそれぞれの配布元ライセンスに従います。正当な利用権を持つ映像・音声のみを処理してください。
- パッケージには [Martin Riedl Build Server](https://ffmpeg.martin-riedl.de/) 提供の静的ビルド `ffmpeg` / `ffprobe`（GPLv3）を同梱しています。ライセンスとチェックサムは `Contents/Resources/bin/` に、ソースは [ffmpeg.org](https://ffmpeg.org/download.html) にあります。
