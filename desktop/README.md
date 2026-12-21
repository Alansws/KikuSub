# KikuSub 桌面外壳（Electron + Svelte）

Electron 主进程 + Svelte 5 渲染层，Python sidecar 提供内核。用户文档见仓库根目录的
[README.md](../README.md)，实现约束见 [AGENTS.md](../AGENTS.md)（前端视觉必先读 [DESIGN.md](../DESIGN.md)），本地分域契约在 `docs/contracts/`。

## 跑起来

```bash
cd desktop
npm install                       # 首次
npm run build                     # 构建渲染进程
npm run test:main                 # 主进程单测（清理 / 密钥 / 技能）
npm start                         # 启动（会显示窗口——这是人的入口）
```

> **开发模式默认不弹窗**（AGENTS.md §0.5）：`npm start` 与 `desktop/run.sh` 会显式设置
> `KIKUSUB_ALLOW_WINDOW=1`，所以窗口会出现；直接 `npx electron .` 会被主进程拒绝（退出码 2）。
> 智能体/自动化验证一律用 `--screenshot`（透明窗口取帧）或 `tools/shots/` 里的静默脚本。

`npm start` 已经清掉 `ELECTRON_RUN_AS_NODE` / `NODE_OPTIONS`（本机 shell 里可能有，
它们会让 Electron 退化成纯 Node）。手工拼命令时才需要自己清：

```bash
env -u ELECTRON_RUN_AS_NODE -u NODE_OPTIONS KIKUSUB_ALLOW_WINDOW=1 npx electron .
```

被沙箱拦住时再加 `--no-sandbox`（仅调试用，正常双击启动不需要）。

开发模式下 userData 固定到仓库的 `.dev-userdata/`（已 gitignore）：Electron 的单实例锁跟着
userData 走，所以即使命令行里带了不同的 `--user-data-dir`，也只会有一个 Electron / Dock 图标。
确实要并行调试多个实例时显式加 `KIKUSUB_ALLOW_MULTIPLE=1`；`--screenshot` 取证模式会自动跳过这条限制。

应用图标源是 `../assets/app-icon.png`（1024 透明底），`tools/pack/make_icon.swift` 生成
`build/icon.icns`；开发模式的 Dock 图标直接用 `build/icon.png`。

## 结构

```
desktop/
├── main/
│   ├── main.cjs       主进程：窗口 / 菜单 / sidecar 生命周期 / 单实例 / 首次启动 / 退出清理 / 截图模式
│   ├── files.cjs      临时产物扫描、删除与日志保留策略（纯 Node，可单测）
│   ├── aikey.cjs      AI Key 的本机加密（AES-256-GCM + 0600 主密钥）
│   ├── skill.cjs      随包 Agent 技能的安装器（纯 Node，可单测）
│   └── preload.cjs    contextIsolation 下唯一的桥（端口、token、对话框、AI Key、主题）
├── resources/skill/   随包的 kikusub-subtitle 技能（打包时复制进 .app）
├── test/              files / aikey / skill / 模板导入的 node:test
└── renderer/
    └── src/
        ├── App.svelte        外壳：握手、菜单、拖放、快捷键、首次向导与退出面板
        ├── app.css           设计令牌（与静态高保真稿同一套值）
        ├── lib/api.ts        服务层客户端（Bearer + X-Kikusub-Session）
        ├── lib/store.svelte.ts   状态与动作（runes）
        ├── lib/devSeed.ts    开发种子注入（仅 KIKUSUB_DEV_SEED）
        ├── components/       Sidebar / Toolbar / Inspector / SecondOpinionCard /
        │                     StatusBar / Icon / ParamPanel / QaPanel / FirstRun / QuitPrompt
        └── views/            Import / Transcribe / Review / Dual / Polish /
                              Reshape / Translate / Prompt / Export / Report / Settings
```

## 自截图（桌面上不出现任何东西）

```bash
env -u ELECTRON_RUN_AS_NODE -u NODE_OPTIONS \
  KIKUSUB_DEV_SEED=/tmp/seed.json KIKUSUB_SHOT_DELAY=7000 \
  npx electron . --no-sandbox --screenshot=/tmp/app.png
```

`KIKUSUB_DEV_SEED` 指向 `{ "mediaPath": "...", "cues": [{ "start": 0, "end": 2, "text": "…" }] }`，
渲染进程会把它灌进当前会话后直接进核对屏——联调与截图不必每次真跑转写。打包后这个入口恒为 `null`。
可选字段 `secondOpinion: { engine, index, text }` 会灌一份假的复核结果，用于不加载模型时截
「另一引擎复核」卡片（种子注入实现在 `lib/devSeed.ts`）。

还需要切视图时用 `KIKUSUB_DEV_EVAL`：里面的 JS 会在截图前于渲染进程执行一次，可以点
`.sb-item` 切侧栏、点侧栏「润色」进提案台，再 `await` 一会儿等数据到位。截图前会
打印一行 `[probe]`，给出当前视图、行数与视频尺寸，便于确认截到的是哪一屏。

> README 里的截图就是这样生成的：一段 32 秒的真实素材 + 真实 SRT 做种子，AI 提案用
> `core.ai_proposal.build_proposal()` 造好后放到导出目录，界面自己回收它。

## 各屏能做什么

- **导入**：拖入视频 / 音频 / 字幕；支持仿 Final Cut Pro 媒体入库策略（保留在原位 / APFS 写时复制拷贝到受管资源库 / 每次询问）、外部工程一键「拷贝原片到资源库」与右键真**重置 / 删除工程**（绝不触碰原片）；最近打开（带视频首帧或绑定封面）、导出文件夹、导入字幕；MKV / HEVC 在后台压 480p 轻量代理（含 8 GiB LRU 自动淘汰），不挡用户操作。
- **转写**：引擎、时间区间、输出格式、结果处理（整片：覆盖整片 / 追加；区间：替换选区 / 追加 / 覆盖整片，默认替换选区）；内置**「已有台本对齐」**卡片支持剧本清洗与两阶段强制对齐；右侧参数面板与预设。
- **核对**：视频 + 波形 + 字幕轨道 + 检查器；质检待核与前后端同口径的 **11 类时间轴体检**（默认统一 DLsite 音声规范，支持一键 0ms 贴齐）收进右侧页签；单击跳转、拖动框选、逐帧擦洗、字幕块整体/两端拖动与多句合并重拆、200 步统一历史与持久化里程碑、字幕预览样式预设与词库实时高亮、⌘F 查找替换、本机 TTS / OmniVoice 音色克隆朗读、另一引擎复核（与主引擎同步，支持混合罗马音线索优先与一键复制外带 AI 提示词）、疑难句三态协同（含备注浮层与单句无损 WAV 导出）、区间章节与独立时刻点解耦、5 档预设 / 1/2/3 无极倍速。
- **双引擎复核**：两列只读 diff（= / ~ / + / −）；B 版可由另一引擎整片转写产生或直接导入 SRT / VTT，按媒体身份自动恢复，整列覆盖进同一条 ⌘Z 历史。
- **润色 / 翻译台**：AI 润色页收拢「锁轴润色」与「重排断句」两种模式（支持双栏单源或三栏 A | B | AI 终稿双源对比）；双语翻译走独立平行轨，发包前可预览风格召回与字符预算。
- **交付与导出**：左侧互动监看舞台（1:1 叠字 + 竖屏安全区）+ 连续缩放波形裁切台 + 多章节合并/按章拆分；右侧「导出成片 | 导出字幕」两页签，成片侧收拢为「常规 / 样式 / 编码」三子页签（默认写入容器章节、HandBrake 式画质/码率双控、VideoToolbox 零拷贝、纯音频静态封面高清视频）；所有长任务统一接入 macOS Dock 双胶囊实时进度与 ETA。
- **个人词库（`⌘9`）与风格校准（`⌘0`）**：个人词库提供「词库 / 词族 / 复习」三视角、Opus 原声切片、FSRS-6 自适应复习、AnkiConnect 推送与单文件离线交互式 HTML / Anki TSV 导出（独立 50 步撤销，不进 AI 提示词）；风格校准库按分组彻底隔离三元组样本、支持跨组批量移动/复制与一键蒸馏 V2 模板。
- **设置（独立悬空可拖动偏好设置窗，`⌘,`）**：MacWhisper 双栏 4 组 × 8 页签 + 实时搜索——**通用 / 外观 / 转写引擎 / 朗读与音色 / 软件内 AI / 本机与 Agent / 路径与存储 / 环境与诊断**。

## 首次启动

打包后的 `.app` 里没有模型，`~/Library/Application Support/KikuSub/models` 也可能不存在。
首次启动时主进程先不拉起 sidecar，而是显示两步向导：

1. 「选择模型目录」：默认建议 `~/Library/Application Support/KikuSub/models`，也可以选外置盘 / 自定义目录；
2. 主进程校验目录可写并写入 `preferences.json`（`modelsDir` / `setupCompleted`），随后用
   `KIKUSUB_MODELS_DIR=<该目录>` 启动 sidecar；
3. 「配置本地模型」：列出 Anime Whisper / Qwen3-ASR / OmniVoice（可选），可勾选后
   「一键配置所选」，也可以「稍后再说」；OmniVoice 默认不勾选，TTS 默认仍是系统语音
   （可在设置里切换）；
4. 设置页「引擎与模型 → 运行首次配置…」复用同一组件，随时可以重新选择；
5. 设置页「环境与诊断 → 运行环境 → 模型目录 → 更改…」可以随时换目录，换完自动重启内核并重新握手。

从旧版本升级且默认目录里已有模型时跳过向导。`KIKUSUB_MODELS_DIR` 优先级最高；
`KIKUSUB_PREFERENCES_PATH` 可覆盖偏好文件位置（调试 / 截图用），
`KIKUSUB_FORCE_FIRST_RUN=1` 可强制重放向导。

## 退出前清理（⌘Q）

退出（⌘Q 或关闭窗口）前先检查后台活跃任务（`active-summary`）并触发 `<=300ms` 渲染层 flush，随后按 `preferences.json::quitCleanup` 结构化策略扫描 `outputs/` 顶层的时间区间碎字幕与 `outputs/web_proxies/*.mp4`，以**勾选即清理**的双区弹窗供确认（无待清理项且开启跳过时直接退出；无窗口可询问时宁可保留）。删除前先停 sidecar，避免和正在写的代理 / 字幕抢文件。规则在 `main/files.cjs` 与 `main/quitCleanup.cjs`，用 `node --test test/files.test.cjs` 回归；工程快照、受管媒体库与译文交付物（`*.zh-Hans.srt`、`*.bilingual.srt`）永不进入自动清理。

没有候选文件时 ⌘Q 应当**立即退出**：主进程先 `win.hide()` 并广播 `app:quitting`，渲染层
在 `app.quitting` 期间不再显示「正在启动转写内核…」遮罩，也不会把 `sidecar:down` 当成
内核崩溃去重置会话。`stopSidecarAndWait()` 的“已退出”判定同时看 `exitCode` 与
`signalCode`（被信号杀掉的子进程 `exitCode` 恒为 `null`），否则每次退出都会白等 5 秒。

## AI Key 存储

`main/aikey.cjs` 用 32 字节本机主密钥（`{dataDir}/.ai-key`，0600）做 AES-256-GCM；
`preferences.json` 里只存 `aik1:` 密文。**不用 `safeStorage`**：ad-hoc 签名每次发版
cdhash 都变，keychain 条目会全部失效。改这块时守住三条：0600 权限、旧 `v10` blob 要能
识别并报 `broken`、绝不把明文写进任何文件或日志。用例在 `test/aikey.test.cjs`。

## 日志

- `outputs/logs/kikusub.log`（sidecar，含每条 API 请求与渲染端事件）
- `outputs/logs/main.log`（Electron 主进程）
- 打包后在 `~/Library/Application Support/KikuSub/outputs/logs/`

日志按「14 天 / 整个日志目录 64 MB」删除轮转备份，正在写的日志永不删；sidecar 每 6 小时
清理一次，设置页「清理旧日志」走同一个 `prune_logs()`。

## 打包成 .app

```bash
bash tools/pack/rebuild.sh         # 日常：按需重打 sidecar → 构建渲染层 → 装配（不打开）
bash tools/pack/rebuild.sh --open  # 装配完顺便打开——人的动作
bash tools/pack/build_sidecar.sh   # 只重打 Python sidecar（PyInstaller，约 3–5 分钟）
bash tools/pack/build_app.sh       # 只装配 + 自签，产出 build/pack/KikuSub.app
```

`rebuild.sh` 会先让正在运行的旧实例走正常退出流程，否则单实例锁会让新构建打不开。
**它默认不打开应用**：智能体会跑这个脚本验收，默认 `open` 会让用户桌面上反复弹窗
（`--no-open` 仍接受，等价于默认）。

> 改了 `core/` 或 `server/` 的 Python 代码后**必须**先重跑 `build_sidecar.sh`，
> 否则 `.app` 里仍是旧接口，会出现「界面有按钮、点击报 Method Not Allowed / 404」。
> `build_app.sh` 会检查 sidecar 是否比源码旧，旧了就拒绝装配。

`build_app.sh` 是手工装配（复制框架 → 改名可执行文件 → 写 Info.plist → 放 main/renderer
→ 放 sidecar 与 skill → 自签）。不用 electron-builder 是因为它在本机会被宿主文件策略
打断在 packaging 阶段；`package.json` 里的 `build` 字段保留着，普通机器上仍可用。

### 运行期目录

| 用途 | 路径 |
| --- | --- |
| 数据 / 输出 / 代理 | `~/Library/Application Support/KikuSub/` |
| 模型 | 首次启动时选择；默认同上 `models/` |
| 启动偏好 | 同上 `preferences.json`（模型目录 / 主题 / 首次设置 / AI Key 密文） |
| 日志 | 同上 `outputs/logs/kikusub.log`，14 天 / 64 MB 保留策略 |

开发模式沿用仓库目录，与 sidecar 单独启动时共享 `outputs/`、`presets.json`。
