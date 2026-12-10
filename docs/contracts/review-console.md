# 核对工作台与内核设计原则

> 从 `AGENTS.md` 拆出（2026-11-13）。这是**核对台 / 内核边界 / 历史 / 主题 / 查找替换 / TTS / 选区**这一域的契约正文，改动前必读；总索引与红线见 [AGENTS.md](../../AGENTS.md)。

> 里面每条规则都带着「为什么」和日期——**不要删理由**，那正是它当初被写下来的原因。

---

### 3. 核对工作台与内核设计原则

> 旧 Gradio 界面（`app.py` / `static/`）已从仓库移除，源码归档在 Git 标签 `v0.9-gradio` 与本地独立目录 `~/Downloads/kikusub_gardio`。本章只保留当前桌面端 + 共用内核仍然有效的约束；桌面端核对台从 §3.4 开始。

- **断句改动必须有数字（2026-11）**：改 `qwen_ctc._break_costs` / `partition_cues` / VAD 参数前后，必须用 `python tools/eval/score_srt.py --reference ... --hypothesis ... --from ... --to ...` 跑同一区间，同时看 CER、`particle_start_cues`、`aux_start_cues`、最长条与 >4.3s 条数。禁止只凭个别样例“看起来更好”就改词边界；减少劈词与块均准确率之间存在已知取舍。
- **并发与取消（2026-11 加固）**：转写/局部转写必须通过 `jobs.JobRegistry` 单槽占用，**禁止**再引入模块级 `CANCEL_EVENT`。取消令牌必须归属于发起任务的会话；别的窗口点「打断」只能收到“本会话没有任务”的提示，绝不能误伤正在跑的任务。客户端断开只发取消信号，槽位由真正停止工作的 worker 在 `finally` 中释放，避免“界面已返回、模型还在跑”时被新任务覆盖。所有 `subprocess` 外部命令必须走 `procutil.run_command`（超时/取消/terminate），代理成片先写 `*.part.mp4` 再原子 rename。
- **`app.job` 不是「正在跑」的判据（2026-11-14 修复）**：任务结束后 `app.job` 会保留最后一份快照（状态栏、工具栏要读时长与百分比），所以 `!!app.job` 永远为真。要判断「有任务在跑」一律用 `lib/jobState.ts` 的 `jobBusy()`（`running` / `queued` / `cancelling`）；2026-11-14 就是因为它，「另一引擎复核」按钮在第一次转写之后永久变灰。
- **覆盖审计（2026-11 新增）**：主 VAD 的漏检（VAD 没切到、Whisper 根本没收到）不会产生 `missed` 记录，所以 `core/coverage.py` 必须保持一条**只读旁路**：按字幕切空白间隙 → 20ms/40ms RMS 包络 → 每个间隙取最长候选 → 局部峰值归一化后跑一次 Silero 只取概率 → `last_coverage_spans` 交给 `build_audit_items(coverage_spans=...)`。它**不回写**字幕、不改主 VAD 参数、不改 `load_wav_mono` 的电平；`find_coverage_spans()` 失败必须吞掉，不能影响转写。质检对用户只暴露两个组：`coverage` → `miss`（漏检，默认置顶），`missed/dropped/suspect/nonverbal` → `low`（低置信/待核，默认折叠）；`_audit_coverage()` 仍然只表达引擎能力，不要把 `coverage` 塞进去。默认参数（8s 空白 / 1.5s 候选 / 65 分位 / 局部 VAD 均值 0.20）是在 2026-11-10 的 14 分钟样本上调的；改阈值前先用同一段音频跑 `find_coverage_spans()` 看召回与条数。
- **补录区间必须夹在空白边界内（2026-11 修复）**：`QaPanel.fill()` / `ReviewView` 的 `padEnd:0.3` 会把覆盖项尾部的下一句开头也切进来；`transcribeRange()` 现在接受 `clampStart/clampEnd`，调用方必须传 `item.gap_start/gap_end`。`server/jobs.py` 的 `replace_range` 也不能再按「cue.start < 区间尾就删」处理：只删除重叠 ≥50% 或中点落入区间的 cue，边缘被切到 0.2s 的邻句必须保留。回归用例在 `tests/test_server_jobs_range.py`。

#### 3.4 桌面版核对台（`desktop/renderer/src/views/ReviewView.svelte`）

- **单击 vs 框选**：`pointerdown` 先进入 `pending`，移动超过 `CLICK_SLOP=4px` 才升级为
  `select`。禁止恢复「按下即建选区」：全局视图下 1px 就是好几秒，用户报障过“单击跳转被
  识别成框选”。
- **⌘ 多选与 ⇧ 连选**（2026-11-15 新增）：表格行与底部字幕轨道块共用同一套选择：
  - `⌘ 单击`：切换该块（`stepSelection` 以「当前句」为基准，再点一次取消）；
  - `⇧ 单击`：从**锚点行**到这一行整段连选（含两端），锚点是最近一次普通单击 / ⌘ 单击的
    那一行，连选后不移动（与 Finder 一致，连续 ⇧ 只调终点）。连选同时把时间选区设成
    「首块起点 → 末块终点」，让用户直接在波形上拖两侧手柄微调，再同步到转写页。
    `rangeAnchor` 不用 `play.selected`：后者会跟着播放头走，锚点会被播放悄悄改掉。
  - ⇧ 连选**不 seek**。视窗只在「选区比当前视窗宽」时缩到刚好装下（左右各留 6%），
    因为默认视窗是全片、4 分钟选区在全片视图里只有几像素宽，两端根本拖不住；选区已经
    装得下就完全不动缩放。**禁止**借着这条规则做「选中即放大」或叠加 69× 聚焦。
    拖动选区手柄时，若当前是多选状态，块高亮按新的时间选区重算（`keysInRange`），
    避免工具条上的块数与波形对不上。
  - 表格行 `mousedown` 在 ⇧ 时 `preventDefault`，否则跨行连选会顺带选中一片文字。
- **擦洗区**：顶部 `RULER_H=17px` 和波形主体内播放头两侧 `PLAYHEAD_GRAB=8px` 是专属 scrub（由 `selection.waveHitZone()` 判定：**底部字幕轨道优先于播放头热区**，避免播放头停在字幕端附近时拦截字幕端拖拽）；
  `createScrubber()`（`lib/scrub.ts`）负责暂停、16ms 节流写 `video.currentTime`、松手
  恢复原播放状态。视频进度条复用同一套（禁止再写独立的 click-to-seek），三者共同保证
  拖动时能逐帧预览。指针压到左右缘会继续滚动，见 §3.4.6「拖到边缘自动滚动」。
- **底部字幕轨道**：`LANE_H=17px`（块高 `LANE_H-6=11px`）。2026-11-21 曾调到 24px
  （块 18px）想放大抓取热区，用户当天报「太高、上下太宽」后回到 17；抓取不靠块高——
  命中判定用的是整条轨道（`h - RESIZE_H - LANE_H` 往上，含底部 6px 把手），
  `selection.cueBlockAtX()` 按 `(start, end)` 把同区间的双语/三语行聚合成一块。
  拖块体整体平移、拖两端单独改起止；提交走 `applyCueTimes()`（整表替换，服务端只压一次
  历史，⌘Z 一次能退回整块）。拖完松手默认自动按新范围弹出选区悬浮条（`SelectionBar`），
  由 `kikusub.selectAfterCueDrag`（设置 → 外观与朗读 → 核对台交互）控制开关。波形高度默认 80px（`localStorage['kikusub.waveHeight']`，
  下限 72；用户拖过的值优先）。
- **同步**：`cueIndex` 变化时（点波形、拖播放头、播放中）表格 `revealRow()` 且
  `play.selected` 跟到该块；用户点的行若已在当前块内则保留其选择，不能被“块内第一条”
  规则抢回去。
- **核对期保存（2026-12 K-1 改口径，旧行为已作废）**：
  - **真源是单文件无损快照** `{output_dir}/{stem}.{media_cache_key}.workspace.json`，
    原子写（tmp + replace）并保留上一版 `.bak`。单文件同时包含 `cues`（带稳定 `id`、
    **允许空文本**）、`translations`（按等长索引 + `base` 双重锚定）、`review_source`、
    `track_pref`、`playhead`、`chapters`、`bookmark`、`uncertain`、`schema_version`。
    实现：`core/workspace_snapshot.py`（编码/对齐/落盘）+ `server/workspace.py`（装配）。
  - **落盘主权在服务端**：`Session.bump("cues"|"translations"|"chapters")` 之后由
    `WorkspacePersister` 防抖（500ms）落盘。GUI / CLI / Agent / 后端本地批处理
    **任何写入方都走这条路**，所以不存在「CLI 写了译文但没落盘」。
    渲染层的 `scheduleDraftSave()` 降级为「让用户更快看到『已暂存』」的体验优化，
    漏调它不再丢数据。
  - `暂存进度` 调 `POST /api/cues/draft`（立刻落盘 + 附一份人类可读的
    `{stem}.autosave_draft.srt` 副产物），**不再**写 `.autosave_draft.i18n.json`。
  - **退出两阶段 Flush**：主进程 `before-quit` 先 `POST /api/session/flush`（硬超时
    1.5s）再 `stopSidecar()`；sidecar 的 lifespan shutdown 里还有一次
    `SessionStore.flush_all()` 兜底（取消任务前后各一次，取消后那次收「已完成字幕」）。
  - **旧格式只读迁移**：读到老的 `.autosave_draft.srt + .i18n.json` 时按 cue id /
    时间容差对齐恢复，并在响应里 `aligned` / `dropped` 如实报告，**绝不**再出现
    「条数差一条就静默丢掉整条译文轨」。
  - `导出` 调 `POST /api/cues/export` 写 `settings.json` 的 `export_dir`。两者语义
    不同：草稿是防丢备份，导出是交付文件；即使没有任务报告（重开应用后手动导入字幕）
    也必须能导出。
  **入口位置（2026-11-24 Phase 1 变更）**：暂存与导出不再共用一张卡片，也不再待在右侧
  检查器底部——`components/DraftDock.svelte` 常驻**底栏右侧**（只在核对屏且有字幕时
  出现，状态文案「尚未暂存 / 已暂存 时间 · N 条」+ 恢复 + 暂存）；导出走顶栏「导出」
  按钮与导出视图。理由：那块卡片同时装两件不同作用域的事，在 1360×838 下会吃掉检查器
  的可滚动高度（2026-11-21 报障过 TTS 面板被它截断）。
- **核对表来源与报告解耦（2026-11 修复）**：`Session.review_source`（`transcription` /
  `import` / `draft`）随字幕快照一起返回，并参与历史回滚；导入字幕或恢复草稿后，
  右侧检查器不得再展示上一次转写的质检速览 / 生效参数 / 输出，`GET /api/qa` 返回
  `detached: true` 的空态且 `POST /api/qa/action` 返回 409——旧 item 与当前字幕已经
  对不上，继续操作会删错句、补错区间。整片/追加转写会重写来源；单句/选区重转保留来源，
  因为它不重写质检队列。
- **跟随**：状态持久化在 `localStorage['kikusub.follow']`；**只有按钮能改它**，缩放/平移、
  点击字幕、表格、画面、质检定位一律不得改——这曾经被报成「缩放时间线/点一下字幕
  跟随就被取消」。暂停时跳转依靠 `revealPlayhead()` 平移视窗让播放头保持可见，
  不应依赖“先敲空格开始播放”。
- 字幕轨道配色走 `app.css` 的 `--cue-lane / --cue-wash / --cue-block / --cue-block-hover /
  --cue-block-active / --cue-edge`，四套色板 × 亮暗两套；禁止退回 `--separator` 那种 5% 灰。
- **主题是「令牌 + 注册表」，不是组件分支**（2026-11-26 第二轮起是**两个正交轴**，2026-11-30 收敛为四套双模色板）：
  - **明暗**：偏好 `auto` / `light` / `dark`，解析后只有 `light` / `dark` 两个值，落在
    `<html data-theme>` 上；持久化 `localStorage['kikusub.appearance']`（旧 key
    `kikusub.theme` / `kikusub.mode` 只在读取时迁移一次，读完即删）。
  - **皮肤色板**：`cobalt`（晴海钴蓝，默认，合并原三款蓝色）/ `rose-pine`（玫瑰松木）/
    `everforest`（暮森护眼）/ `cinema-amber`（暗房琥珀），落在 `<html data-palette>` 上；
    持久化 `localStorage['kikusub.palette']`（旧 `nord` / `catppuccin` 读取时自动回落至 `cobalt`）。
    新增语义职责拆分：`--accent` / `--accent-hover` 保白字高对比实心底色，`--accent-ui` 负责
    播放头竖线 / 选区 / 焦点环 / 进度条 / 侧栏与选中行柔雾基底，`--accent-text` 负责高可读文字，
    `--wave` / `--wave-played` 负责波形未播/已播， `--input-bg` 负责近白微调/深室可编辑输入槽。
  名字、解析、注册表在 `renderer/src/lib/themes.ts`，`auto` 跟随系统的逻辑在
  `lib/appearanceState.svelte.ts`。**加色板 = `app.css` 写两个
  `html[data-palette='<id>'][data-theme='light'|'dark']` 基色块 + `PALETTES` 注册表加一条**；
  组件里不要写 `data-theme` / `data-palette` 判断，派生令牌只许 `color-mix(var(…))`。
  - **标题栏外观按钮与 ⇧⌘A 是两态直切**（`flipAppearance()`：取解析后的明暗翻面），
    `auto` 只留在「设置 → 外观」。旧的 `auto → light → dark → auto` 循环已删除——
    跟随系统且系统浅色时要按两下才变暗，是用户明确要求在 2026-11-26 修掉的。
  - 字幕字体是与明暗正交的偏好：`html[data-cue-font='mincho']` 只换 `--font-cue`，
    不换任何颜色；译文轨仍走 `--font-sans`。
  - 主操作实心色是 `--btn-primary-bg`、开关/勾选/滑杆的「开」色是 `--control-on`，
    两者当前都等于 accent（**主题色统一**：按钮、滑杆、开关都跟着主题走，不要再给某套
    主题单独换成墨色——产品上已经否过一次）。
- **侧栏（红绿灯列）必须跟着应用主题走**：窗口是 `hiddenInset + vibrancy:'sidebar'`，
  原生毛玻璃的明暗由系统外观决定，不受 `<html data-theme>` 控制。渲染层切主题时要
  通过 preload 的 `setAppearance()` 通知主进程 `nativeTheme.themeSource`；主进程只认 scheme
  （`dark` → dark，其余 → light），同时把外观 id 写进 `preferences.json` 供冷启动首帧使用。
  侧栏 `--bg-sidebar` 必须足够不透明（亮色 74% `--paper`、暗色 90% `--paper`，由
  `color-mix(in srgb, var(--paper) …, transparent)` 派生），否则浅色系统下会透成灰白。
  `main.ts` 在挂载前先应用 localStorage 里的主题，避免冷启动闪一下浅色。
- **核心视图 Keep-Alive（2026-12 K-3 / P4）**：`App.svelte` 按 `visitedViews` 保活访问过的视图，
  切页只切 `.view-hidden`（`display:none`），不再用 `{#key app.view}` 销毁重建。核对台 `<video>`、
  波形、表格滚动与 AI 页面草稿留在原节点；离开核对台且仍在播放时必须暂停。AI 润色的
  `polish` / `reshape` 两个兼容路由由 `AiPolishPage` 同时挂载、按模式显示。
- **确认不用原生阻塞框（2026-12 P4）**：破坏性动作统一 `await confirmSheet(...)`，宿主
  `components/ConfirmSheetHost.svelte` 独立挂载，复用 `ModalSheet`；Esc / 取消 / 关闭返回
  `false`，确认返回 `true`，宿主未就绪时也必须返回 `false`（不得静默放行）。
- 修改后必须 `cd desktop && npm run build`，并至少实际验证：单击跳转、抖动单击不建选区、
  刻度/播放头/进度条拖动、字幕块整体与两端拖动、⌘Z 一次回退整块、播放头同步表格与检查器。

#### 3.4.1 导出目录与转写自动保存（2026-11 新增）

- 字幕交付文件的唯一目标是 `settings.json` 的 `export_dir`；空值才回退到
  `OUTPUT_DIR`（打包后 `~/Library/Application Support/KikuSub/outputs`）。
  新增写字幕的路径必须走 `core.settings.resolve_export_dir()`，不要在
  `core/pipeline.py` 或路由里硬编码 `OUTPUT_DIR`（会绕过设置页）。
- 转写页的整片与区间任务都经 `server/jobs.py` 调 `core.pipeline.run_transcription`，
  完成即落盘；`TranscribeRequest.export_dir` 是服务层把设置传下去的唯一通道。
  漏句清单 / 质检 JSON / 代理缓存仍属于运行数据，留在 `output_dir`。
- **原始转写产物统一带引擎文件名标签（2026-11-15）**：
  `{stem}{slice}.{file_tag}{ext}`，标签只在 `core/engines.py` 的 `file_tag` 登记
  （`AnimeWhisper` / `Qwen3-ASR` / `SenseVoice-Small` / `FireRedASR2-AED`），
  `core.pipeline.output_suffix()` 只读注册表。Whisper 不再特殊到「无后缀」——那正是
  它和交付稿撞名的根源。
- **核对后的交付文件命名（2026-11-15）**：
  `{stem}.{version}.reviewed{track_suffix}{ext}`，由 `core/export_naming.py` 唯一实现。
  `version` 优先取 `Session.review_source.engine`，导入稿从文件名推断引擎（新旧标签都认：
  `.AnimeWhisper` / `.whisper`、`.Qwen3-ASR` / `.qwen`），识别不出才用 `import` / `draft`。
  推断前必须先剥掉媒体 `{stem}`，并且只认点分标签，避免影片名自带 `whisper` 等关键字时误判。
  同名且内容相同 → 原地重写；同名但内容不同 → `next_available_path()` 另存 ` (2)`、` (3)`，
  **禁止静默覆盖另一份内容**，写入一律走 `write_text_atomic()`。禁止再回到
  `{stem}{suffix}{ext}` 这种没有版本身份的裸名。
- 桌面端的导入页、转写页与核对台都有「导入字幕…」，原生对话框的 `defaultPath` 就是导出目录；
  新增入口时继续走 `window.kikusub.pickSubtitle()`，不要让用户自己逐层找路径。
- **最近打开封面**走 `core/thumbnails.py` + `GET /api/media/thumb?path=…`：先取真正的首帧，
  用 Pillow 判断是否纯黑/接近黑场；是黑场才用 FFmpeg `thumbnail` 在前 60 秒里挑代表帧。
  结果按「路径 + mtime + 大小」缓存在 `{output_dir}/thumbnails/`，并限制 2 个并发 ffmpeg。
  不要为了封面解码整部片，也不要在前端用 canvas 抓首帧（MKV/HEVC 会黑屏）。

#### 3.4.2 历史、TTS、查找替换与手动补字幕（2026-11 新增）

- **50 步统一工作区历史（2026-11 重构，替换旧的「字幕 + 导出设置」双时间线）**：
  `Session.history` 是「起始状态 + 每一步操作后的完整 **WorkspaceState**」的时间线，
  `history_cursor` 指向当前状态。**不要再按域拆历史，也不要用双栈**：
  - 一份快照包含 `cues / translations / review_source / qa_payload / export_ui / ai_draft`。
    字幕、译文、质检状态、导出设置、AI diff 草稿都在同一条时间线上，⌘Z 永远退回最近一步。
  - 上限 **50 步操作**（`HISTORY_LIMIT`，另加一条起始状态）。超出后从最旧的操作开始丢。
  - 所有编辑都必须带操作说明：`replace_review(..., label=...)`、`update_cue(..., label=...)`、
    `set_translation(..., label=...)`、`session.record(label)`；缺 label 的历史条目不可接受。
  - `_record(label, coalesce=...)` 支持 1.2 秒窗口合并：同一根滑杆、同一行 AI 建议的连续
    调整只算一步。`POST /api/cues/history/jump` 只移动 cursor、不产生新历史。
  - `undo/redo/jump` 调 `_apply_state()` 一次性恢复全部域；若 `qa_payload` 变化，必须同时
    把 `.qa.json` 写回磁盘，否则面板状态会跟字幕对不上。
  - **导出设置与 AI diff 草稿是渲染层状态**：通过 `POST /api/history/checkpoint`
    （`{label, export_ui, ai_draft, coalesce, record}`）并进服务端快照。导出面板严禁直接写
    `exporter.size = ...`；一律走 `setExportMode / setExportTrack / setExportResolution /
    setExportQuality / setExportSrt / setExportOutDir / updateExportStyle /
    applyExportStylePreset / resetExportStyle`，否则不会进历史。切 AI 上下文用
    `record=false` 同步、不产生步骤。
  - 换片时 `reset_for_media()` 清空这些状态；`openMedia` 用 `syncClientState(false)` 把新片
    的默认导出设置写进基线，但不要记成一次编辑。
  - 工具栏历史面板只有**一组**条目（不再分「字幕编辑 / 导出设置」）；`undo_at/redo_at`
    仍随快照返回，但只用于显示，**禁止**再拿它做“谁更近”的分域判断。
  - **历史面板的 `open` 必须是 `bind:open`（2026-12-11 用户报障）**：面板从手写弹层迁到
    `PopoverControl` 时写成了单向 `open={cueHistory.open}` + 触发器用原语内部的 `toggle`，
    点击只翻转原语自己的局部 open，store 的 `cueHistory.open` 恒为 false，于是
    `toggleCueHistory() / loadCueHistory()` 从未被调用——面板一直显示「还没有可回溯的操作 ·
    全部操作 0/50」，而服务端时间线有 37 步（用户以为 Agent 的转录没进历史）。
    同时 `if (cueHistory.open) void loadCueHistory()` 这类刷新钩子全部失效。
    守卫：`desktop/test/popover-open-binding.test.cjs`（静态禁止单向 open）+
    `tools/shots/verify_undo_history.mjs`（点了必须发 `GET /api/cues/history`、列表必须渲染）。
    空态也不许把「请求失败」显示成「没有历史」：`cueHistory.error` 必须显式展示并可重试。
  - 历史只活在 sidecar 进程内存里（`SessionStore`），内核重启 / 退出即清零。这是设计，
    但排查「历史突然没了」时先分清是**进程重启**还是**面板没拉数据**：前者服务端也空，
    后者 `GET /api/cues/history` 有 items 而面板空。
  - 文本框内保留原生逐字撤销；提交（失焦 / ⌘↩）后由 `updateCue` 记一步。⌘Z 在滑杆 /
    复选框聚焦时也要生效（`App.svelte` 的 `onKey` 对滑杆放行）。
- **聚焦倍率固定 69×**：`ReviewView` 的 `FOCUS_ZOOM=69`，工具栏「聚焦」、选区「聚焦」、
  右栏「聚焦」、质检定位全部走 `duration/69`。**禁止**再使用「当前 viewSpan / 6」这类
  会随已有缩放叠加的公式（用户报过 145× 再点一次变 415×）。
- **转写选区完成后必须定位到新句**：服务端 `first_cue_in_range()` 返回 `target_index`
  （合并后第一条与区间重叠的字幕），前端 `onJobDone` 用 `jumpToCue()` 选中并强制滚动。
  `play.selectNonce` 用于绕开 `lastRevealed` 去重；只改 `play.selected` 会遇到
  「新句下标没变 → 表格不滚」的旧 bug。**转写选区不得改视窗缩放**：不要再在这里调
  `focusRange()`（它会把波形放大，用户明确要求保持当前聚焦状态）。
- **⌘F 查找与替换（覆盖原文 / 译文 / 双语）**：`findState` 在 store 里；`ReviewView`
  按当前显示模式决定搜索轨——原文只搜原文、译文只搜译文、双语两条都搜。命中必须带
  `track`（source / target），高亮与替换才能改对表。「全部替换」走
  `replaceAllInTracks()` → `POST /api/cues/replace-all`：客户端算好原文与译文两份完整
  数组，服务端只压**一步**历史，双语模式下 ⌘Z 一次就能退干净。单条替换仍分别走
  `replaceInCue()` / `replaceInTranslation()`。替换文本必须用函数替换
  （`() => replacement`），不能把 `$&` / `$1` 当正则替换模式。菜单 `查找与替换…` 与
  渲染层快捷键都要能打开；输入框聚焦时也要生效。
  **逐处决策（2026-11）**：单处替换成功后必须 `jumpToCue(next)`，让表格选中列、滚动与
  底部字幕轨道跟到下一处——只改文本会让“替换在往后走、高亮却不跟”。查找栏里的「跳过」
  只把当前命中记进本轮的 `findSkipped` 锚点（cue / track / start），不写字幕、不进历史；
  改查找词、切显示模式或关掉查找栏即清空。同一句里更靠前的命中被替换/删除时，必须调
  `shiftFindAnchors()` 平移后面跳过的起点，否则被跳过的逗号会“复活”。上一处 / 下一处 /
  替换 / 跳过都只走**未跳过**的命中；当前这一处用 accent 单独点亮，跳过的命中加删除线。
  「全部替换」也要尊重跳过：把 `skippedFindKeys` 传给 `replaceAllInTracks(..., skip)`，
  只替换未跳过的命中（按钮文案此时是「替换剩余」），同轨整批替换后用
  `reseatSkippedAfterReplaceAll()` 平移剩余锚点；双语下仍只压一步历史。
  快捷键 `review.findPrev` / `review.findNext` 的 `scope` 是 `'find'`，只在查找栏打开时
  参与匹配（默认 ⌘G / ⇧⌘G），避免用户改键后把方向键从正文编辑里抢走。
- **右键手动补字幕（2026-12-09 改为「有选区就按选区」）**：音轨 / 波形 `contextmenu` →
  「添加字幕」→ `insertCueAt(t, range)`。这是给气声 / 模型识别为空 / 只想手打「啊」的
  场景用的，不要试图自动跑识别。
  - **有时间选区时，起止就是选区两端**（`planCueInRange()`）；没有选区才回到
    「光标处居中插 0.8 秒、贴片尾自动前移」（`planCueAt()`）。两个落点判定都在
    `lib/cueInsertPlan.ts`（纯函数 + 单测 `desktop/test/cueInsertPlan.test.mjs`），
    动作层在 `lib/cueInsert.svelte.ts`，`store.svelte.ts` 只再导出。
  - **为什么改**：2026-12-09 用户报障「框选一段时间选区后右键添加波形，应该直接按
    刚才的选区添加字幕，不是固定添加一个 0.8s 的字幕条，搞得我还得手动去拉字幕条
    重新对齐」。旧实现完全不看选区。
  - **三个条件同时成立才用选区**（`cueRangeForAdd()`）：有选区、右键落点在选区内、
    选区**不等于某条已存在的字幕块**。第三条是因为「单击字幕块」也会留下同区间的
    选区，那时按选区插会立刻叠出一条完全重叠的空条。
  - 菜单项右侧如实写出落点（「按选区铺 N 秒」/「在光标处居中插入空字幕」），
    别让用户猜条是从哪来的。插入后 `play.editNonce` 让右侧检查器文本框拿到焦点，
    `label` 分别是 `按选区添加字幕 mm:ss.mmm` / `在 mm:ss.mmm 添加空字幕`（一步 ⌘Z）。
  - **插入不得改显示模式（2026-12-11 用户报障）**：旧实现在 `insertCueAt()` 里无条件
    `setTrackMode('source')`，于是双语模式下加一条空字幕就被踢回原文——而且
    `setTrackMode()` 会同时写 `localStorage['kikusub.track']` 与该片的
    `mediaTrackPrefs`，**这部片从此都以原文打开**。现在只在「只显示译文」时才切
    （有译文轨 → 双语，没有 → 原文），其余模式原地不动：双语下 `app.track === 'both'`，
    `editNonce` 本来就落在原文框，不需要为了焦点去改模式。
    守卫：`tools/shots/verify_bilingual_insert_and_adopt.mjs`（右键添加后段控与偏好都
    不变）。
  - **空占位条不会被区间写回删掉（2026-12-11 顺查）**：`merge_replace_range()` 收尾
    用的排序去重函数默认过滤空文本（模型侧的空结果不是字幕），于是用户插入的空条会
    随**任何一次**区间写回静默消失——急救采纳、转写选区、追加转写都走这条。现在
    旧表这一侧开 `keep_empty=True` 保留占位条，新句这一侧的空文本仍然丢弃；占位条
    若落在被替换的区间**内**，仍随区间一起换掉（「这段重来」本来就该覆盖它）。
    守卫：`tests/test_server_jobs_range.py`（区间外保留 / 区间内替换 / 新句空文本仍丢 /
    会话级写回含译文轨不错位 4 条）+ 回归脚本
    `tools/shots/verify_bilingual_insert_and_adopt.mjs`（空条一路活到采纳之后）。
  - **右键菜单与新建音色浮层必须用 `portal` 挂到 `body`**：`.view-enter.animated` 的
    切页动画 `fill-mode: both` 会让计算后的 transform 变成 identity matrix，从而成为
    `position: fixed` 的包含块；留在里面会把菜单整体推偏「侧栏 + 工具栏」的距离
    （用户报过「离鼠标太远」）。
- **复制 / 粘贴字幕（2026-11-17 新增）**：给气声 / 极轻的「吸って」「入って」这类
  局部转写常常空结果的句子用——只要有一处转对了，就把它原样搬到第二处、第三处。
  - **剪贴板内容**：原文 + 原时长 + 各语种译文（`{lang: {text, base}}`）。`base` 必须
    原样带走，原来过期的译文在新句上仍然显示过期，不能被粘贴伪装成已同步。
  - **粘贴规则**：`start = 播放头`，`end = start + 原时长`；只有片尾不够长才缩短
    （`planCuePaste()`，纯函数在 `lib/cueClip.ts`）。与邻句重叠**允许**，只 toast 提示
    条数与最大重叠秒数，绝不自动改邻句时间轴。插入下标按 `start` 排序，与
    `insertCueAt()` 同口径。
  - **只写当前会话已有的译文轨**：剪贴板跨片保留，粘贴时前端按
    `app.translations` 过滤、服务端 `Session.insert_cue(translations=...)` 再按
    `self.translations` 过滤一次；目标片没有的 lang 静默忽略，不报错、不新建残缺轨。
  - **一步历史**：一次 `POST /api/cues/{index}/insert`，label 为
    `粘贴字幕到 mm:ss.mmm`；原文与译文在同一份 `WorkspaceState` 快照里，⌘Z 一次退干净。
    粘贴后只把 `play.selected` 切到新句并 `selectNonce += 1` 强制滚动；**不 seek、
    不改缩放、不抢文本框焦点**（抢焦点会让下一次 ⌘⇧V 被输入框让位规则挡掉）。
  - **快捷键**：默认 `⌘⇧C / ⌘⇧V`（`review.copyCue` / `review.pasteCue`，可在 ⌘K 改）。
    不用 ⌘C / ⌘V：主进程编辑菜单的 `role:'copy'/'paste'` 会先接走这两个键；文本框内
    仍保持原生复制粘贴。主进程菜单里没有 `⌘⇧C / ⌘⇧V` 的 accelerator，
    `role:'toggleDevTools'` 的默认是 `⌥⌘I`，所以应用窗口里不会被 DevTools 抢走；
    只有 DevTools 窗口自身获得焦点时，`⌘⇧C` 才归它的 Inspect Element。
    两条动作都不设 `allowInTyping`，输入框聚焦时与现有核对台快捷键一样让位。
  - **先提交草稿**：检查器通过 `lib/cueDraftCommit.ts` 注册自己的 `commit()`；
    快捷键与检查器按钮都先 `await flushCueDraft()`，避免复制到还没提交的旧文本。
  - **不碰两个大文件**：状态在 `lib/cueClipboard.svelte.ts`，UI 在 `Inspector.svelte`，
    `store.svelte.ts` / `ReviewView.svelte` 不新增导出行；预算测试保持绿色。
  - 回归：`desktop/test/cueClip.test.mjs`（纯函数）、`tests/test_server_cue_paste.py`
    （一步历史 / 缺轨忽略 / base 保留）、`tools/shots/verify_cue_clipboard.mjs`
    （无窗口真实界面）。
- **切割 / 合并 / 多选删除（2026-11 新增）**：
  - 有字幕区域右键新增「切割字幕」：`POST /api/cues/{index}/split` 在光标时间把一句切成两段，
    **两段都保留完整原文**（用户明确要求：自动判断断点内容不可靠，先保留原句再分别删减）。
    切割点距两端至少 0.05 秒；译文轨在同一位置复制一条，双语不会错位。
  - 框选两条以上字幕后右键「合并这 N 句字幕」：`POST /api/cues/merge` 取首尾时间、文本按顺序
    直接相连（西文单词间补空格），译文轨同样拼接。只允许下标连续的多条。
  - 底部字幕轨道支持 ⌘ 单击多选（再点取消）与 ⇧ 连选，`POST /api/cues/delete` 批量删除只
    压一次历史；多选块在画布上用 accent 描边。删除必须同步删掉译文轨同下标条目。
  - **删除目标：当前句优先，只有「真·多选（≥2 块）」才覆盖它**（2026-12-10 修 bug，用户报障）。
    旧实现是「轨道多选优先」，而 `laneSelection` 几乎永远只有**一条**——单击行、点字幕块、
    `selectCue()` 都会写成 `[这一块]`，于是它就是「上一次点过的那句」的残留。播放头往前走到
    下一句时，那个「自动跟随当前行」的 effect 只改 `play.selected`、不改它；此时按删除，删掉
    的却是早已滚出视线的上一句（而那句还正好是刚在检查器里编辑过的）。
    现在 `deleteTargets()` 的判据是：`indicesForLaneKeys().length >= 2` 用多选集合，否则用
    `play.selected`，只有当前句下标越界时才回退到单选残留。多选块被播放头带出选区（⌘ 选了三块、
    播放头继续往前走）仍然整批删除——那批是用户显式选出来的，不能因为播放头跑开就缩成一句。
    回归：`desktop/test/selection.test.mjs` 的四条 `deleteTargets` 用例 +
    `tools/shots/verify_delete_follows_playhead.mjs`（真实界面复现整条路径：单击 → 编辑 → 点空白
    → 空格播放 → 播放头走进下一句 → 删除；同时验真·多选仍整批删）。
  - **选区工具条只有一根**（`SelectionBar`，2026-11-15 统一）：块多选与时间选区可以同时
    存在（⇧ 连选就是两者同时成立），所以不能再按「有块多选就藏掉时间选区」二选一——
    那会把 ⇧ 连选后的「转写选区 / 同步到转写页」一起藏掉。工具条先报块数、再报时间范围，
    删除与转写按钮按各自条件出现；关闭按钮一次清掉两种选择。
  - 「填入转写」已更名为**「同步到转写页」**：它做的是把当前起止时间（含波形上微调后的
    结果）写进转写页的两个输入框并切页，不是提交任务；「转写选区」才是在核对台原地局部
    转写。两个名字不许再混用。
  - **`app.slice` 是一次性消息，必须消费**（2026-11-15 修复）：转写页用
    `lib/transcribeSlice.takeSlice()` 读走并置空。`App.svelte` 的 `{#key app.view}` 会
    重建整个视图，写在组件里的 nonce 守卫会跟着归零；只靠它，整片转完自动跳核对台、
    再回转写页时旧区间会复活，输入框显示区间而实际提交的是整片。**禁止**把守卫改回
    组件内变量。消费之后的值由 `lib/transcribeTask.svelte.ts` 记住（2026-11-25，见下），
    所以「回转写页区间就没了」不再是行为；一次性消息防的是旧区间复活，不是禁止记住。
  - **「全片」= 清空时间区间与 `app.slice`**，不再把 `0–片尾` 填进两个输入框：整片任务
    不该带 `_00m00s-…s` 的区间后缀，输入框也不该出现「有时间但按整片跑」的歧义。
  - **底栏任务条**展示的范围只读 `app.jobMeta`（提交时锁定的 scope/label），不跟随输入框；
    Qwen 的逐字对齐说明也只出现在完成态，非 CTC 引擎不得显示 `0/0` 汇总。
  - **转写页「结果处理」的三档语义（2026-11-15 重做）**：档位由 `lib/applyMode.ts` 唯一
    决定，**没有「自动」这一档**（旧版前端按"有没有填区间"自己猜成追加或覆盖，用户既看
    不到也猜不到）。整片只有 `覆盖整片 / 追加`；区间多一档 `替换选区`（默认），对应
    `apply=replace_range`——只删区间内旧字幕、写入本次结果、区间外一条不动，和「转写选区」
    同一条服务端路径（`server/jobs.py: merge_replace_range`）。同步区间到转写页时默认选中
    它。区间任务里选「覆盖整片」等于清空整表，必须有**警示色 + 二次确认**；「替换选区」
    强制 `keep_absolute_timeline=true`（相对时间轴会让新区间字幕从 0 秒起编号，旧句被删、
    新句插到片头）。转写页发起的区间任务（`jobMeta.origin='transcribe'`）完成后跳核对台并
    选中 `target_index`；核对台的原地修正（`origin='review'`）停在原处不跳页。
  - **转写页重做为「任务编排」页（2026-11-25）**：原来分在四张卡里的决定收成三个轴——
    `产出`（主稿 / 第二版 / 两版一起）× `范围`（整片 / 区间）× `引擎`。`产出=第二版`
    取代旧的「去向：放进双引擎复核」，并且**区间任务也能写第二版**：单引擎请求以
    `apply=replace_range + alt_review` 提交，服务端用 `set_alt_review(replace_range=…)`
    只替换该区间内的 B（`alt_review_range`），核对台一条不动；整片则整列替换 B。主稿为空
    或 `apply=append` 的 alt 请求直接 422，不许静默降级成写核对台。档位表、破坏性确认、
    绝对时间轴锁定仍由 `lib/applyMode.ts` 唯一实现；产出 / 范围 / 提示的决策在
    `lib/transcribePlan.ts`（14 条单测 `desktop/test/transcribePlan.test.mjs`）。
  - **范围跨切页保留**：`lib/transcribeTask.svelte.ts` 记住「用户明确填入过的那一段」与
    来源（章节名 / 核对台选区 / 手动），换片或点「整片」时清空；`app.slice` 仍读走即清空。
    误转整片的防线是三处显式提示（范围 chip、底栏复述、按钮文案），不再靠「回页面就
    偷偷清空」。换引擎 / 换片时若用户没亲手选过产出，默认值按「已有一稿 → 第二版」推导，
    避免手一滑把主稿覆盖。
  - **底栏任务条与右栏「现在的稿」**：主按钮常驻滚动区底部（内容短时收在卡片下、内容长时
    吸底），跑任务时状态行替换成阶段 + 百分比，完成 / 失败后按钮仍在（可直接再跑一次）。
    右栏常驻主稿 / 第二版 / 最近一次与「已有字幕」入口；「用 X 生成第二版」只切换产出与
    引擎，不直接提交任务。
  - **转写页取消「灰底套白框」与页头入口（2026-11-26 真机报障）**：用户看图后指出
    `03 用哪个引擎` 下方两个分区都是「厚灰底盒子 + 里面白卡」的套娃——
    `其他已启用引擎`（灰底盒 + 白胶囊）与主 / 副引擎（灰底盒 + 白下拉框）。
    按 DESIGN.md 的 **No White Frame**：页面里的**分区**只能是「标题 + 1px 发丝线」或
    一个 well，不再是填充块。落地为：
    - `components/transcribe/EngineChoiceList.svelte` 的 `.others` 去掉 `--fill` 底与圆角，
      改成上发丝线 + 等宽小标题；`.other-chip` 从「白键浮在灰底上」改成单层质感键
      （`--raise` + 1px `--btn-line` + `--raise-bevel`），并与主力引擎行共用一颗单选圈；
    - `views/TranscribeView.svelte` 的 `.duo` 同样去掉灰底盒，改成「两版一起 · 谁写哪里」
      小标题 + 发丝线；副引擎下拉改成**下沉暗槽**（`--well` + `--well-line` + 自带箭头），
      与 `02 处理哪一段` 的时间输入同一语法；
    - 页头的「任务报告 / 快捷键」改成**有轮廓的次级键**（`--raise` 填 + 1px `--btn-line`），
      并各配一枚图标（`report` / `keyboard`）。这条在 `components/PageHeader.svelte` 统一给，
      导入 / 导出 / 提示词库的页头入口一并受益。**不再用 5% 灰底**：那在浅色纸白台面上
      正是被禁止的「灰底白框」。
    - 守卫：`tools/shots/verify_transcribe_clean.mjs`（真实界面断言两个分区背景透明、
      发丝线存在、下拉/胶囊是单层控件、页头按钮有边框且对比度 ≥4.5）。
  - **按钮文案不带尾部省略号（2026-11-26 全站口径）**：`…` 在本产品里已经有两个语义——
    「正在做」（`覆盖中…`）与「内容被截断」（`…另有 3 条`）。再拿它暗示「点开对话框」会让
    三种含义混成一种。所以**动作标签**（按钮 / 菜单项 / 输入框占位）一律不带尾省略号：
    `导入原文…` → `导入原文`、`管理引擎…` → `管理引擎`、`用 B 覆盖核对台…` →
    `用 B 替换当前范围`（见 ai-proposal §3.7.3.1）；`查找原文…` 这类占位符同步清理。
    守卫是 `tests/test_ui_label_hygiene.py`（扫全部 `.svelte`，白名单只留「正在进行」与
    「截断」两类），不再只靠某一页的定向脚本。
  - 服务端的插入 / 删除 / 切割 / 合并都要经 `Session` 的结构性方法调整 `translations`，
    **禁止**只改 `review_cues` 让译文轨自己错位。`HistoryState` 现在连译文轨一起快照，
    ⌘Z 才能把字幕与译文成对恢复。
- **可自定义快捷键（2026-11 修订）**：`desktop/renderer/src/lib/shortcuts.svelte.ts` 是唯一映射，
  ⌘K 打开面板录制新组合（该快捷键本身也可改）。默认值：Enter 删除**当前句**
  （真·块多选 ≥2 时整批删；单击残留不再抢目标，见 §切割/合并/多选删除）、
  Space 播放 / 暂停、↑↓ 上下句、⌘F 查找、⌘↩ 添加空字幕、**⌘G / ⇧⌘G 查找下一处 / 上一处**
  （`scope: 'find'`，只在查找栏打开时生效，见 §3.4.2）；专业剪辑键（2026-11-17）：
  **← / → 逐帧、⌘← / ⌘→ 逐秒、Q / E 入点 / 出点、W 切割、⇧Space 试听、N 磁吸、
  ⇧Z 全片 / 还原、1 / 3 连续调倍速（±0.1，⇧ 为 ±0.5；`⇧2` 归 1×，区间 0.25×–4×）**，
  详见 §3.4.6；视图键按工作流固定为
  **⌘1 导入 / ⌘2 转写 / ⌘3 核对台 / ⌘4 双引擎复核 / ⌘5 润色 / ⌘6 断句重排 / ⌘7 翻译 / ⌘8 导出**。
  润色与翻译是独立页面，不再共用页签；提示词库与任务详报不占键；设置页走系统惯例 ⌘,
  （侧栏「设置」右侧显示提示），它和 ⌘Z/⇧⌘Z、⌘O、⌘E、⌘Q 等一起列在面板「固定快捷键」组，
  录制时会被判为冲突并拒绝。
  **菜单里不再给播放 / 上下句 / 视图 / 查找绑固定 accelerator**：否则用户改键后旧键仍然生效。
  视图切换仍在菜单里可点，但按键走渲染层。视图菜单与侧栏顺序一致（含双引擎复核 / 润色 / 翻译）；
  核对入口统一叫「核对台」。
  输入框内只有 allowInTyping 的动作（视图切换 / 查找 / 打开面板）生效。
- **本机 TTS（2026-11 升级：系统 say → 本地零样本克隆）**：
  - 引擎分两层，都在 `core/tts/`：`mac_say.py`（零显存兜底，`say -v ?` 的日语列表）与
    `clone_engine.py`（OmniVoice，Apache-2.0，0.6B，官方建议 3–10 秒参考音频）。
    **不要**把 VoiceStudio 的 AGPL 代码搬进来；只借鉴「参考音频克隆 + 音色管理」的产品逻辑。
  - `voice_id` 是唯一命名空间：`system:Kyoko` / `clone:<8位id>`；空串由服务端选默认
    （服务端默认仍是系统语音；**用户可在设置「TTS 对照」里把默认偏好切到克隆音色**，
    存 `kikusub.ttsDefaultKind` / `kikusub.ttsDefaultVoiceId`，没有可用克隆音色时回退系统语音）。
    只有非 macOS 拿不到 `say` 时才回退到已有克隆音色。旧接口 `POST /api/tts`
    （`voice` + `rate`）保留兼容，内部换算成 `voice_id` + `speed`。
  - 音色落在 `{output_dir}/voices/<id>/`：`ref.wav`（24k/单声道/PCM16，已去首尾静音、
    参考响度归一到 −20 LUFS / −2 dBTP、≤10s）、
    `meta.json`（名称/参考文本/时长/来源）、`prompt.pt`（OmniVoice 声线 embedding 缓存，
    损坏或模型升级后自动重建）。**目录名用 id，不用音色名**：用户会重命名、用中文/空格。
  - 接口：`GET /api/tts/voices`（system + custom + engine/download 状态）、
    `POST /api/tts/synthesize`、`POST /api/tts /voices/extract-from-media`（用 ffmpeg 从
    当前视频精准切片 → 建音色）、`/api/tts/voices/upload`、`PATCH|DELETE /api/tts/voices/{id}`、
    `PUT .../ref-text`、`POST /api/tts/model/download`、`GET /api/tts/model/verify`
    （只读校验权重，0 字节文件也算缺失；设置页「校验 / 补齐」先走它，完整时不再弹下载确认）。
  - 缓存键 =「引擎 + voice_id + 参考音频指纹(mtime/size) + ref_text + 文本 + 速度 +
    响度版本（`lufs-v1:-18`）」，命中直接返回文件名；`{output_dir}/tts_cache`
    只留最近 240 个。音频流仍是 `/media/tts/{file}?token=`（`<audio>` 发不了
    Authorization 头）。
  - **响度统一**（2026-11 用户报障：克隆朗读比系统语音/视频小声一截）。OmniVoice
    的输出幅度会跟着参考音频走（参考 −27～−40 LUFS 时输出也落在这个区间），
    和 `say`（≈ −25 LUFS）没有共同基准。因此两处收口：建音色时参考音频经两遍
    ffmpeg `loudnorm` 归一到 −20 LUFS；每次合成都先在临时文件上归一到
    −18 LUFS / −1.5 dBTP，再原子替换进缓存。归一化只是增强项：没有 ffmpeg、
    极短或全静音片段都只记日志并保留原文件，不能让朗读 500。
  - 资源：克隆模型**首次真正合成才加载**；空闲 `KIKUSUB_TTS_IDLE_SECONDS`（默认 300s）
    自动卸载；`JobManager` 的 `on_heavy_job` 在 transcribe / proxy / export 开跑前调
    `TTSManager.release()`。`KIKUSUB_TTS_DEVICE=cpu|mps` 可强制设备，
    `KIKUSUB_TTS_MODEL_DIR` 可改权重目录（默认 `models/omnivoice`）。
  - 下载走 `core/tts/model_store.py` 的独立后台线程（不占 `JobManager` 单槽），
    进度由 `/api/tts/voices` 的 `engine.download` 带出；模型约 3.3GB，**不随包分发**。
  - 前端：`store.tts` 的 `voiceId`/`speed` 落 `localStorage['kikusub.ttsVoiceId']` /
    `['kikusub.ttsSpeed']`（旧 `ttsVoice`/`ttsRate` 自动迁移）。
    **界面（2026-11-21 Step 3 重排）**：`components/inspector/TtsControls.svelte` 常驻在
    「当前条目」的操作行里——**一枚「朗读 / 停止 / 生成中」按钮 + 音色下拉 + 「⚙」**，
    与「试听原声」同一行（原来那张底部「TTS 对照」大卡片在 1360×838 下会被底部
    保存栏截断，用户得滚动才看得见；那个保存栏 2026-11-24 已移出检查器）。语速、**上传 / 截取 / 音色库（带数量）/ 管理**
    与「下载克隆模型」CTA 收进「⚙」按需展开的面板（`.tts-panel`），默认收起、不占
    常驻高度；音色库用图标动作（试听 / 设为默认 / 管理）而不是一行文字链接，模型下载
    进度与批量建音色进度也在面板里。参考音频约束（3–10 秒、单人干声）放在上传/截取
    入口的 title 与各自面板提示里，不再常驻一条灰字。字幕表与波形右键「以此句音频
    新建音色…」仍走 `extractTtsVoiceFromCue()`。
    换句/换片仍必须 `stopTts()`；不做云端 TTS，不读 AI Key。
  - **降级是硬要求**：没装 `omnivoice`、没下模型、MPS 失败（回退 CPU）都必须只让克隆
    引擎不可用，系统语音与界面不能卡死；合成失败返回可读的 502/503，前端弹 toast。


#### 3.4.3 质检面板：停靠页签 + 可选浮窗（2026-11 重构）

- **默认不再浮在画面上**：`Inspector.svelte` 顶部有「当前条目 / 质检待核」两个页签，
  `QaPanel` 以 `mode="docked"` 填满 348px 的右栏；不再遮挡预览、底部字幕或右侧按钮。
  这是用户明确要求的「不管怎么放都挡一块」的解决方案。
- **浮窗是显式选项**：页签内点「弹出为浮窗」后 `QaPanel mode="floating"` 才用
  `position: fixed` + `left/top/width/height`；可拖标题栏、拖右下角改大小、双击标题栏或
  点「归位」恢复默认位置和大小，点「停靠」回到检查器页签。位置/尺寸存
  `localStorage['kikusub.qaPanel.v2']`。
- **拖动必须用 window 级 pointermove/pointerup**：旧实现把 move/up 挂在标题栏上，
  面板一旦移出指针下方就收不到后续事件（用户报过「拖 100px 只动 10px、位置不落盘」），
  而且 `bottom = startBottom + dy` 的垂直方向是反的。新实现只记录起点，在 window 上算
  位移并 clamp 到可视区；禁止改回标题栏级 capture。
- `qa.floating` 持久化；`setView` 离开核对屏时关闭停靠面板（浮窗例外）。
  `StatusBar` 的「质检」按钮对两种模式都走 `toggleQaPanel()`；从其他页面打开会先切回核对屏。
- 质检动作（mark / skip / delete_cue / restore）现在也进统一历史；`focus` 不记。
  `_apply_state` 恢复 `qa_payload` 时必须写回媒体同名 `.qa.json`。
- **纯发声待核（P0，2026-11-20）**：整条只有喘息/笑声/拟声、已被字幕剔除的段，
  以前只计数 `nonverbal_skips` 就静默消失；现在由 `core.audit` 生成 `nonverbal`
  kind（group `low`，最多 20 条），`QaPanel` 提供「保留 / 确认删除」。保留走
  `qa.apply_action` 的 `mark kept`，由 `_audit_ensure_item_cues` 把原文按原时间
  幂等插回，一步 ⌘Z 可退；确认删除只标状态，不动字幕。开关是
  `whisper.nonverbal_qa`（默认 true）/ `qwen.nonverbal_qa`（默认 false：
  Qwen 对呼吸声敏感，长片容易一次多出二十条，需要时在参数面板打开）。
  **它只影响队列可见性，不改变字幕文本或 CER**。
- **句首静音拉回（P0，2026-11-20）**：`whisper.enable_start_repair`（默认 true）
  在 Anime Whisper 逐段循环里，保留 end，只按「10ms RMS + 全片底噪」把段首静音
  向右收。四道闸门：`head_removed`（已被笑声边界挪过）、`is_nonverbal_only`、
  「…」开头且只有单/双假名（长叹词保护；三字以上仍按音频证据拉回）、
  单/双假名（阈值 0.8s / 最多 40% / 保底 0.8s）。
  CTC 对齐路径不做（对齐层自己给逐字时间）。统计写入
  `segment_stats["start_repair"]`，报告有「句首静音拉回」一行；关闭后时间轴与
  旧版逐字节一致，供 A/B。


#### 3.4.4 批量清理标点（2026-11-15 新增，2026-11-25 接入译文轨，2026-12-07 内核化与 CLI 闭环）

转写模型爱在句尾补 `、` `。` `…`，有时补在句中；一行字幕末尾的顿号只会让画面显脏。
译文（中文）也会带多余句读：行尾 `。`、连写的 `，，`。这是**整轨一次性的文本整理**，
不是 AI 提案，做完必须能一步撤回。

> 2026-11-17 用户报障：句中 `、` 被换成空格（换全角空格时看着跟没清一样）、行尾 `…`
> 默认不动，这两类「点了没效果」。改口径为**句中直接删掉、行尾省略号默认清**，并把
> 半角 `｡` `､` 纳入识别。旧的两个选项没删，降级成面板里的可选口径。
>
> 2026-11-25 用户要求：双语逐句核对时，**译文的标点也要能整理**。原先「永不碰译文轨」
> 的禁令仍然成立——它拦住的是「把日语规则套到中文上」；解法不是放开那道口子，而是给
> 译文另起一套 `flavor: 'target'` 规则（下面第 2 组）。

- **两套规则，不许互相套用**。`flavor: 'ja'`（原文）与 `flavor: 'target'`（译文）是
  两个独立分支，前后端共用同一份黄金测试集（`tests/fixtures/punctuation_golden.json`）：
  - **原文（日语）**：行首 / 行尾删掉 `、，。．｡､,.` 与残留空白；**行尾省略号默认也算
    行尾脏字符**（含 `「吸って…」` 收尾括号前、`吸って…。` 待清句号前，以及**行尾 `！？!?`
    前冗余省略号**如 `燃えちゃうぅぅ…!` → `燃えちゃうぅぅ!`、`本当に……？` → `本当に？`，
    保留日语原感叹/问号风格）；**行首省略号也清**（`…そうだ` → `そうだ`）——只认真正在行首的，
    `「…そう」` 的省略号在引号内侧，不动；**句尾破折号 `—` / `―` / `–`（含 `——`）也清**
    （`そうか——` → `そうか`），行首的双人对话标识 `- ` 是半角连字符 + 空格，不受影响；
    **句中标记默认直接删掉、不补空格**（`吐いて、もう一回` → `吐いてもう一回`），标记
    两侧紧贴的空白一起吃；紧邻英文 / 数字时补 1 个半角空格（`Thank you、またね` →
    `Thank you またね`、`100、200` → `100 200`）；句中的 `…`（`あの…そう`）是语气，
    默认保留；数字与英文上下文里的 `.` `,` 不动（`3.14` / `1,000` / `No.1` / `v2.0` /
    `A.I.`）；收尾括号 `」』）】》` 前的标点直接删、不补空格；空白只合并、不换宽度；
    旧口径（句中换半角 / 全角空格）仍可选。
  - **译文（中文 / 英文，2026-12-07 第四轮增强）**：
    - **句中停顿逗号三档可选，默认 `half`（单半角空格，对齐官方 SRT 风格）**：
      `pause = 'half' | 'wide' | 'keep'`——`'half'` 换单半角空格（默认）、`'wide'` 换双全角空格
      `\u3000\u3000`（延续 2026-11-27 宽间隔偏好）、`'keep'` 保留逗号。**保护数字与英文格式**：
      千分位 `1,000` / `1，000`、小数 `3.14`、`Hello, world` 与 `lang=en` 的整行都不换；
      连续的 `，，` 先折叠成一个、再换成一处停顿；转换后行首尾不留多余空白。
    - **行尾 `！？!?` 前省略号清理 + 中文半角问叹号规范化**：中文行把半角 `?`/`!` 规范化为
      全角 `？`/`！`（排除 URL 查询串），并清理紧贴行尾 `！？!?` 与收尾括号前的冗余省略号
      （`太爽了…!` → `太爽了！`、`真的吗……？` → `真的吗？`）。
    - **句中省略号规范化**：`ellipsis = 'trailing' | 'all' | 'keep'`（默认 `'trailing'`）——
      `'trailing'` 清行首/行尾省略号并将中文句中孤立单 `…` 规范为标准 `……`（消除 `…`/`……` 混用）；
      `'all'` 连句中省略号一起清；`'keep'` 全部保留。
    - 只清**行首 / 行尾**的 `、，。；：,.;:` 与**行尾破折号**（`——` / `—`，行首 `- ` 对话标识与
      成对引号 / 括号不受影响）；折叠连续重复标点（`，，`→`，`、`。。`→`。`、`、、`→`、`）；
      连续 2 个以上空格压成 1 个（已落下的双全角空格除外，保证幂等）；英文缩写点 `U.S.` / `A.I.`
      在 `lang=en` 时保护；多行逐行处理；清完无任何字母/数字/假名/汉字时回退原文（绝不产出空行或空引号）。
    - **渲染链路必须原样保留宽空格（当选 `wide` 时）**：核对表 `.c-text` 与视频叠字 `.caption span`
      都是 `white-space: nowrap`，U+3000 不属于 CSS 可折叠空白；SRT / VTT / TXT 由 `cues_to_*`
      原样写盘；硬字幕 `_wrap_line()` 只在断点处 `rstrip()`。回归：`tests/test_subtitle_spacing.py`。
- **前后端双实现共用黄金集 + 后端/CLI 唯一内核**：
  - Python 纯内核 `core/punctuation_clean.py`（零 FastAPI/UI 依赖），供 `POST /api/cues/clean-punct`
    与 CLI `kikusub clean-punct` 调用（支持章节/时间/条号作用域锁、双轨单步原子提交、译文 `base`
    自动对齐保持 `stale == 0`、敏感模式零正文回显）；
  - 前端纯函数 `desktop/renderer/src/lib/punctuation.ts`（零 import，`node --test` 直接加载），
    与 Python 内核共同校验 `tests/fixtures/punctuation_golden.json`；面板预览标红由 `markedSpans()` 算。
- **清理哪一轨是显式选择**：面板顶部「原文 / 译文 / 两轨」。没有译文轨时后两项禁用，
  `effectiveTracks()` 也把请求夹回 `source`（面板说 A、提交按 B 的情况不允许）。
  默认：用户没自己选过时，正在看双语 / 译文就默认「两轨」，只看原文则维持历史行为。
- **偏好存 `localStorage['kikusub.punctClean.v3']`**（`{mid, ellipsis, tracks,
  targetEllipsis, targetCollapse, targetPause}`；v3 缺 `targetPause` = 默认开，不升版本）。
  读一次 v2 迁移 `mid` / `ellipsis`（口径没变）；
  v1 的键不读也不删：它的 `space: 'half'` 会抵消 2026-11-17 那次修复。
- **一次整轨提交 = 一步历史**：走 `POST /api/cues/replace-all`（与「全部替换」同一条路），
  两轨一起清时把 `cues` + `lang` + `texts` 放在**同一个请求**里，服务端只压一步，
  `label = 清理标点（原文 N 条 / 译文 M 条）`；前端 `applyCueSnapshot` + `loadTranslations`
  + `scheduleDraftSave` + `loadCueHistory`，字幕表、译文、历史面板、草稿暂存同一轮刷新，
  ⌘Z 一次退两轨。条数不变，已有译文轨不会被丢弃。
- **只动句读的原文改动不算「原文已改」**：`Session.replace_review` 在压历史之前用
  `core.i18n.rebase_punctuation_base()` 把 `base` 静默对齐，快照回传
  `rebased: {语种: [下标]}`，前端只就地改本地 base（不 bump `translationsRevision`，
  免得回灌正在编辑的输入框）。2026-11-25 实测：79 条「原文已改」里 0 条真有语义改动。
- **批量替换只重设真正改过的译文 base**：`core.i18n.merge_translation_texts(...,
  sync_unchanged_base=False)` 是唯一实现。服务端整轨替换文本时，没被这次清理碰到的
  条目保留原来的 `base`——否则一次「清标点」会把整条轨的「原文已改」标记全部抹掉，
  用户再也看不到那些真需要同步的句子（2026-11-25 修正）。
- **入口三个，面板一个**：核对台顶栏「清理标点」（`Toolbar.svelte`，锚点与「⋯ 更多」
  同款）、`⌘⇧L`（`review.cleanPunct`，可在 ⌘K 面板改键）、编辑菜单「清理标点…」
  （菜单不绑 accelerator，键归渲染层）。**⌘K 不能占**——它是键盘快捷键面板。
- **不改 `ReviewView.svelte` 与 `store.svelte.ts`**：这两个文件有行数预算（红线 11），
  所以按钮挂在 Toolbar，状态在 `lib/punctuationPanel.svelte.ts`，UI 在
  `components/PunctCleanPanel.svelte`。要把它挪进字幕表头，得先付出预算。
- **形态是下拉浮层，不是模态确认框**：本应用里只有快捷键面板与退出确认是模态的。
  浮层给「清理哪一轨」+ 两组口径（原文：句中「删掉 / 半角空格 / 全角空格」、省略号
  「行尾删 / 全部删 / 保留」；译文：行尾省略号「删 / 留」、重复标点「折叠 / 不动」）、
  两行统计（`原文 N 条原文会改 / 共 M 条`、`译文 N 条译文会改 / 共 M 条`）与两组
  before→after 预览；`Enter` 应用、`Esc` 关闭、点外部关闭；焦点在浮层里时 `Enter`
  交给按钮自己处理，不能穿透到「回车 = 删除当前字幕」。
- **回归**：`desktop/test/punctuation.test.mjs`、`tests/test_subtitle_spacing.py`、
  `tools/shots/verify_punct_clean.mjs`（真实界面：原文口径 / 译文口径 / 轨道选择 /
  两轨一步提交 / 一次撤销）、`verify_review_2026_11_27.mjs`（宽空格在表格与叠字里
  真的有两字宽）。

#### 3.4.5 另一引擎复核：可选引擎 + 逐字差异 + TTS 三方对照（2026-11-16）

> 触发：用户指出「另一引擎」原来是自动取当前引擎的反面，引擎一多就不成立；并且
> 上下两版只并排显示文字，差一两个助词时只能肉眼比对；也没法分别听两版 TTS。

- **引擎由用户选，能力只看注册表**：`core/engines.EngineSpec.reviewable` 是唯一能力位
  （当前 `whisper` / `qwen` 为 True，`sherpa` 两个中文引擎没有 `transcribe_window`）。
  `POST /api/jobs` 的 `kind=compare` 用 `spec.reviewable` 拒绝不支持的引擎，**禁止**在
  路由里再写 `{"whisper","qwen"}` 白名单（红线 #12）。新引擎只要补上
  `transcribe_window()` 并打开 `reviewable`，复核下拉与接口自动跟进。
- **候选怎么筛（前端 `lib/secondOpinion.svelte.ts`）**：`reviewable` + 不是当前稿的引擎 +
  覆盖当前稿的**主语种**（注册表 `languages[0]`，经 `sharesLanguage()` 转为「候选是否支持
  这个语种」）。只看主语种是刻意的：SenseVoice 同时会日语，但中文稿不该把日语引擎推荐成
  「同语种」——两个引擎都听不清对方在说什么。设置里停用或权重未下载的仍列出来但置灰，
  说明差什么。**当前稿的引擎优先读
  `app.reviewSource.engine`**，导入稿识别不出才退回转写页当前选择——否则用户把转写页
  切到 B 引擎后，核对台这张 A 稿的「另一引擎」会被错误地选成 A 自己。
- **选择要记住**：`localStorage['kikusub.secondOpinionEngine']`（纯界面偏好，与 TTS 音色
  同层）；用户没选过、或选的引擎失效时，退回两日语引擎互斥的默认（`otherEngineKey`）。
  结果卡片上的引擎名取 `secondOpinion.engine`（这次结果真实用的那个），不是下拉当前值；
  下拉换过引擎后「再听一遍」变成「换引擎重听」。
- **差异高亮**：`lib/textDiff.ts` 的 `charDiff()` 与 `core/dual_review.char_ops` 同口径
  （`eq` / `del` / `ins`，replace 拆成 del + ins），在两版文本里分别用红底删除线 / 绿底
  标出，并在备选卡头显示「N 处不同」/「两版一致」。单句复核接口只回文本，这里在前端算
  （两句几十个字，LCS 足够）；不要为一句 diff 再加一次服务端往返。
- **TTS 三方对照**：当前卡与备选卡各有一个「朗读」chip。当前稿复用 `speakCue()`——
  它和下方 TTS 面板读的是同一句、同一音色，两个入口的「正在播」必须同步；备选稿是
  字幕表之外的一段文字，走 `speakTextTagged(text, tag)`（同一套合成与缓存），
  `tts.tag` 标记它、`tts.index=-2` 表示不属于字幕表，避免被当成当前句。
  上方「试听」已更名为**「试听原声」**：原片声音 / 当前稿 TTS / 另一引擎稿 TTS 三份证据
  同一屏可比。更换选中句仍由 `Inspector` 的 `$effect` 调 `stopTts()`。
- **界面**：卡片抽到 `components/SecondOpinionCard.svelte`（`Inspector` 只负责挂载）。
  2026-11-21 起 A / B 与 AI 第三版合成一张「三版对照」卡里的三行（原先是三张竖着堆
  的卡），见 §3.4.11；只在没有可用引擎时给一条 `--warn` 提示并把 CTA 换成
  「去设置启用复核引擎」（跳设置页），避免一个永远灰着的按钮。
- **仍不自动采用**：`adoptAlternative()` 只调 `updateCue()`（服务端一步历史，⌘Z 可退）。
- **点行 / 点块即选中该句时间（2026-11-20）**：表格行与底部字幕块**纯单击（未拖拽）**
  都会把时间选区设为该句精确 `[start, end]`；工具条随即出现，可直接「转写选区 /
  同步到转写页」。`⌘` 多选、`⇧` 连选、双击试听、框选、方向键步进不变。`Esc`
  只清时间选区，不丢当前行 / 多选集合；任务运行中仍优先取消任务。
- **单句 AI 判定（2026-11-20）**：两版不一致时，`ArbitrationCard.svelte` 作为
  「三版对照」卡的第三行出现在 B 下面（2026-11-21 合流，见 §3.4.11），见
  [ai-proposal §3.7.7](ai-proposal.md#377-单句-ai-判定第三版2026-11-20)。
  它只发两版文本与前后各 3 句上下文；**不自动采用**，采用走 `updateCue()`。
  与 B 相同也保留「采用（同 B 版）」；A/B/时间/媒体变化后旧结果自动失效。
- **自动判定开关（P2-4，2026-11-20）**：设置 → AI 与技能里的
  「两版不一致时自动 AI 判定」默认关闭。开启后 B 引擎复核完成且与 A 不一致时自动
  触发一次（同一媒体 + 同一句 + 同一 B 文本只跑一次）；切换句子、编辑 A/B、卡片卸载
  或点取消都会用 `AbortController` 中断在途请求。不做提示词库第六类，也不做
  QaPanel 入口。

#### 3.4.6 核对台专业剪辑操作（2026-11-17）

> 目标是把核对台从「点一下、拖一下」补成能靠键盘逐帧精修的剪辑台。所有键都进
> `shortcuts.svelte.ts` 同一张表，可在 ⌘K 重绑；文本框 / 输入框 / 下拉 / range 滑杆 /
> contenteditable 内一律让位。

- **逐帧 / 逐秒**：`←` / `→` 后退 / 前进 1 帧，`⌘←` / `⌘→` 后退 / 前进 1 秒。
  - 帧率来自 `MediaInfo.video_fps`（`server/media.py` 的 ffprobe `avg_frame_rate` 优先、
    `r_frame_rate` 兜底）；纯音频 / 未知帧率回落 `FALLBACK_FPS=30`（33.3ms）。
  - 逐帧用帧号 `Math.round(play.time / step) ± 1`，避免连续按键累计浮点漂移；
    步进前 `video.pause()`，结果 clamp 到 `[0, duration]`，再走统一 `seekTo()`。
  - **高速连按必须以同步写回的 `play.time` 为基准**：`seekTo()` 是同步的，而
    `video.currentTime` 在异步解码完成前还是旧值；读后者会让连按原地踏步。
    `lib/transport.svelte.ts` 的注释与 `verify_review_transport.mjs` 的 10 连按断言守着这条。
  - `←/→` 与 `⌘←/⌘→` 在核对台显式 `preventDefault()`；主进程没有 history accelerator，
    但仍加导航守卫，避免任何组合把页面带离应用。输入控件内的方向键保持原生行为。
  - `allowOnControls` 只放行按钮 / 链接：用户点过播放按钮后方向键仍然生效；
    textarea / input（含 range）/ select / contenteditable 永远让位。
- **入点 / 出点**：`Q` / `E` 把当前字幕的入点 / 出点对齐播放头。
  - 纯校验在 `lib/cueEdit.ts`：入点必须 `< end - 0.05`，出点必须 `> start + 0.05`；
    失败只 toast，不改字幕。
  - 提交走 `updateCue()` → 服务端一步历史（自动标签「修改第 N 条时间」），⌘Z 可撤回。
  - 只作用于 `play.selected`；多选状态不改其它块。
- **切割**：`W` 在播放头切割当前字幕，复用 `splitCueAt()`；右键与键盘共用
  `canSplitAt()` 的 0.05 秒边距，禁止两套口径。播放头不在当前字幕内 / 太靠近两端只 toast。
- **试听**：`⇧Space` 调 `previewRange(cue.start, cue.end)`，复用现有 `stopAt`，播到句末
  自动停；不 seek 到别处、不改缩放、不改跟随。
- **磁吸（`N`，默认开）**：拖底部字幕块时吸附播放头与邻句边缘，`--accent` 虚线参考线。
  - 纯函数在 `lib/cueSnap.ts`；候选在 `beginCueDrag` 时冻结（含当时播放头），拖动中
    播放头继续走不会抖；抓取半径 7px 换算成秒后封顶 120ms；带滞回。
  - clamp 后边缘不再等于候选就丢弃参考线（不画骗人的线）。只作用于
    `cue-move / cue-l / cue-r`，**不碰**单击跳转、4px 框选、播放头擦洗、进度条。
  - 偏好存 `localStorage['kikusub.snap']`；开关不进历史。
- **全片适应（`⇧Z`）**：`lib/timelineView.ts` 的 `toggleFitView()` 记住当前视窗切到全片，
  再按恢复；不改跟随，不改 `FOCUS_ZOOM=69` 的聚焦公式。
- **倍速（`1` / `3` 连续调，`⇧1` / `⇧3` 粗调，`2` / `⇧2`）**：区间 `0.25×–4×`，**无极**。
  - `1` / `3` 各 `−0.1` / `+0.1` 并播放（到 0.25 / 4 停住，不循环）；`⇧1` / `⇧3`
    各 `−0.5` / `+0.5`；`2` 暂停并保留倍速，`⇧2` 归 1×。
  - 纯逻辑在 `lib/playbackRate.ts`：`MIN_RATE` / `MAX_RATE` / `KEY_STEP` / `COARSE_STEP` /
    `PRESETS` + `clampRate` / `stepRate` / `speedLabel` / `rateToSlider` / `sliderToRate`。
    **两位小数归整**：`stepRate(1.1, -0.1)` 正好是 1，浮点尾巴不会写进 `playbackRate`。
  - 走带条时间码右侧**常驻**一枚倍速胶囊（`components/review/ReviewRateControl.svelte`，
    类名 `.tp-rate` 保留给回归脚本）。**1× 时也在**——2026-12-11 之前只在非 1× 时渲染，
    1× 时界面上没有任何倍速入口，这是用户「不知道能调」的直接原因。
  - 点胶囊开浮层（`PopoverControl`，216px；守卫 `popover-portal-guard`）：读数 +
    **对数刻度**滑杆 + 九档预设（`0.5 / 0.75 / 1 / 1.25 / 1.5 / 2 / 2.5 / 3 / 4`）+
    键位提示。对数映射下 `1×` 恰在正中（50%）、`2×` 在 75%、`0.5×` 在 25%——
    线性映射会让 0.25–1 占掉 80% 行程，而真正要细调的是 1–3×。
  - 滑杆**不吸附格点**（1.13× 这种值就该能停住），且拖动不 toast（`oninput` 每帧都触发，
    会刷屏）；只有键盘步进与预设胶囊才 toast `倍速 2.75×`。
  - 上限 `MAX_RATE=4`：Chromium 支持到 16×，但变速不变调之后 4× 以上的可听性没意义，
    常量一行可调。**若某平台在高速率下丢音频，先把 `MAX_RATE` 降到实测有声的上限
    并把结论写在这里**，不要留一个静音的档位。
  - 显式 `video.preservesPitch = true`，日语台词变速不变调；换片静默复位 1×。
    胶囊与滑杆都不是历史编辑。
  - `setRate()` **不 `requireMedia()`**：没有媒体时也允许先摆好倍速（`attachVideo()`
    会把当前值带上）；键盘步进仍会提示「先导入媒体」。
  - **回归**：`desktop/test/playbackRate.test.mjs`（9 条：夹取端点 / ±0.1 与 ±0.5 步进 /
    浮点归整 / 对数刻度三锚点 / 预设往返 ≤0.01 / 1.13× 不被吸附）、
    `tools/shots/verify_review_transport.mjs`（`3`→1.1×、滑杆 75%→2×、预设 4×、
    ⇧3 端点停住、⇧1 粗调、⇧2 归 1× 且胶囊常驻、浮层不越窗）。
  - **不做真倒放**：HTML5 `playbackRate` 不支持负值，定时 seek 模拟反向会与 rAF 推进 /
    音频解码打架；产品上只承诺倍速，不承诺反向穿梭。
- **拖到边缘自动滚动（2026-11-25）**：拖动播放头（顶部刻度条 / 播放头两侧 8px）越过
  左右缘后，视窗与播放头**同步**推进——播放头在屏幕上钉住不动，媒体时间继续走，
  不用「松手 → 双指平移 → 重新抓播放头」。往左完全对称。
  - 热区 `EDGE_PAN_ZONE=56px`；越界距离按 2 倍热区归一化后取 1.5 次幂，封顶
    `EDGE_PAN_SCREENS=0.6` **屏/秒**（跟着缩放走）；刚压过边缘另有 `EDGE_PAN_BASE`
    = 12% 的「爬行」速度（窗口最大化时指针推不出多远，靠它仍能继续滚）；
    压住 `1200ms` 二次加速到 **2.2×**。
  - **必须收到过 `pointermove` 才武装**（`scrubPan.arm/move/reset`）：单击刻度条时指针
    本来就在近缘热区里，按一下不能把画面自己带走；松手、外部 `seek()`/`seekNonce`
    都会复位，片头 / 片尾被 `clampTimelineView` 夹住后不再推进。
  - 越界时指针先夹回可视区再算时间（`timeAt` 不能被越界坐标一步跳到视窗外）；
    `revealPlayhead` 仍然只在松手（`onFinish`）时调用一次。不碰 `CLICK_SLOP=4`、
    进度条 click-to-seek、`duration/69` 与跟随偏好。
  - **零运行时相对导入**：擦洗状态机 + 推进器 + 速度数学都在 `lib/scrub.ts`，视窗 clamp
    由调用方注入 `clampStart`（不复制 `clampTimelineView`）。原因是 `node --test` 直接
    加载 `.ts` 时 ESM 不给无扩展名相对路径补 `.ts`，`lib/` 里被单测覆盖的模块都遵守
    同一条（`timelineView` / `cueSnap` / `findMatches` …）。
  - `ReviewView` 预算 2619 → 2586 → 2583（§3.4.12 的大文件纪律；章节端点拖动需接
    `onview`，先内联掉两处 `xPlayhead()` 腾行）。
  - **回归**：`desktop/test/scrub.test.mjs`（19 条：速度曲线 / 起步速度 / 对称 / 加速 /
    单击不滚 / 片头片尾 / 松手即停 / 擦洗器）、`tools/shots/verify_scrub_pan.mjs`（9 条无窗口真实
    界面）；`verify_review_transport` / `verify_cue_selection` / `verify_review_viewport`
    同轮保持全绿。
- **历史与红线**：入点 / 出点 / 切割走服务端统一历史；步进、试听、磁吸、全片、倍速
  都不进历史。吸附只叠加在 `cueDragTimes()` 之后，不碰 `CLICK_SLOP=4`、进度条
  click-to-seek 与 `duration/69`。`store.svelte.ts` 未增行；`ReviewView` 预算从
  3877 → 3808 → 3802 → 2586（`tests/test_big_file_budget.py`）。
- **回归**：`desktop/test/frameStep.test.mjs`、`cueEdit.test.mjs`、`cueSnap.test.mjs`、
  `timelineView.test.mjs`、`playbackRate.test.mjs`、`scrub.test.mjs`（擦洗 + 边缘滚动）；
  Python `tests/test_media_probe.py`；真实界面 `tools/shots/verify_review_transport.mjs`
  （24fps 片源，无窗口；42 条断言里 17 条是倍速：胶囊常驻 / 浮层读数 / 九档预设 /
  滑杆对数刻度 / 端点夹取 / ⇧2 归 1）与 `verify_scrub_pan.mjs`。

#### 3.4.7 核对台工作现场持久化（2026-11-20）

用户报障：「核对到第 137 条，去转写页再回来，视窗回到全片、播放头回到 0」；
以及切页回来波形先白一帧、同一段包络反复请求。两件事都在
`desktop/renderer/src/lib/reviewViewport.ts`（纯函数 + 模块级缓存），组件只接线。

- **波形包络缓存（仅内存）**：键 = `媒体 id | from | span | bins`，LRU 48 项。
  命中时**同步**写回 `peaks / peaksFrom / peaksSpan`，不走 70ms 防抖、不再请求
  `/peaks`——切页回来第一帧就有波形。只存内存：包络是派生数据，没有跨重启价值；
  视窗宽度/高度变了 `bins` 变，旧分辨率不会被复用（否则画成锯齿）。
- **每部影片的现场快照**：`{cueIndex, cueTime, playhead, viewStart, span, selection}`，
  按**媒体文件路径**（不是 media id：重启后 id 会变）写
  `localStorage['kikusub.reviewViewports']`，最近 **50 部**（LRU，`updatedAt` 淘汰）。
  同一位置重复写会被跳过（核对台每 1.5s 落盘一次，播放头静止时不该每 1.5s 全量写盘）。
- **时序**：恢复只在 `<video>` 的 **loadedmetadata** 之后发生（早于它写
  `currentTime` 会被浏览器丢掉）；缩放 / 选区按 `duration` 夹紧（`planViewportRestore`），
  越界或损坏的快照安全降级为「不恢复」。每次换片只恢复一次（`restoreDoneFor`）。
- **换片先落盘**：媒体变化 effect 在复位 `viewStart / viewSpan / play.time` **之前**
  先把上一条落盘；定时器回调与清理函数都校验 `app.media.path === 捕获值`，避免
  换片后旧闭包用归零后的状态覆盖上一部片的现场。
- **显式跳转优先**：`focusRange()`（双引擎复核 / 质检面板 / 报告页 / 翻译页点时间码）
  先 `markExplicitJump(path)`；核对台恢复前 `takeExplicitJump(path)` 命中就**整次跳过**
  历史恢复。标记带路径，只影响那一次、那一部片——不能用一个全局布尔，否则用户从
  别的页面跳转后再换片会被上一次的标记影响。
- **选中行恢复**：`resolveCueIndex()` 先看下标是否还指同一时间（±0.5s），字幕表被
  重新转写 / 导入替换后按 `cueTime` 找最近的一条；找不到就不动。
- **旧数据兼容**：没有新格式快照时退回 `localStorage['kikusub.lastPosition']`
  （旧版只记一个全局播放头），升级不丢现场；`openMedia` 不再单独 seek 一次，
  避免两处恢复互相覆盖。
- **预算**：逻辑全在 lib（新增 `lib/waveformCanvas.ts`：把 `draw()` 的画法整段搬出；
  `lib/findMatches.ts`：查找命中计算）；`ReviewView.svelte` 3802 → 3787，
  `store.svelte.ts` 3287 → 3278（旧 playhead 持久化搬进 lib）。
- **回归**：`desktop/test/reviewViewport.test.mjs`（LRU / clamp / 显式跳转优先级 /
  旧键迁移 / 缓存键）；真实界面 `tools/shots/verify_review_viewport.mjs`
  （切页回来不重新请求 /peaks、缩放 / 播放头 / 选区恢复、快照按路径落盘）。

#### 3.4.8 短选区「轻声兜底」（2026-11-20，只作用于核对台人工短选区）

整片转写里 VAD 没切出语音时返回空结果**是对的**（静音/雨声会被幻觉成字幕），
但人工框选 2 秒有人在说话的气声句，默认阈值（Whisper 0.25 / Qwen 0.30）切不出来
就会报「未检测到有效语音」——用户听到的和界面报的相反。

- 触发条件只有一处：`server/routes_jobs.py` 把 `short_clip_fallback` 置为
  `payload.apply == "replace_range"`，即「转写选区 / 重转此句 / 质检补录」。
  **整片转写与追加（`replace` / `append`）永远是 False**，VAD 挡幻觉的防线不动。
- 降级链（`core/short_clip.py`，纯函数 + 可注入重试）：
  1. 先按当前参数跑（含用户自己调过的阈值）；
  2. 空且选区 ≤ **20s**：阈值降到 **0.05** 静默重试一次；
  3. 仍空且选区 ≤ **12s**：跳过 VAD，整段（保留 dynaudnorm）经
     `engine.transcribe_window()` 送模一次，产出一条覆盖选区的字幕；
  4. 再空才让 `pipeline` 报「未检测到有效语音」。
- 字段名按引擎族的真实 schema 取（whisper `threshold`，qwen/sherpa `vad_threshold`），
  不另造映射；用户已经把阈值调到 0.05 以下时跳过第 2 步。取消在任何一步之间生效，
  整段解码期间的取消被吞成「没有结果」，不报成失败。
- **未改动**：`core/params.py` 的默认值、`tools/eval/` 与 `baseline.json`、整片
  转写、质检门控。Sherpa 新增的 `transcribe_window()` 只服务窗口复核与这条兜底。
- **回归**：`tests/test_short_clip.py`（阈值/步骤/取消/解码取消）、
  `tests/test_pipeline.py` 的 4 个 short_clip 用例（含「整片绝不做整段送模」）。

#### 3.4.9 章节 / 时刻点标记（2026-11-20）

- **数据**：`{id, start, end?, title}`；`end === null` = **时刻点**，
  `end` 有值 = **场景区间**（`00:00 → 23:30 场景1`）。上限 500 条、标题 120 字。
  唯一实现在 `core/chapters.py`（`ChapterMark / normalize_marks / layout_chapters /
  ffmetadata_text`），前端不算顺序/衔接。
- **衔接与防重叠**（`layout_chapters`）：按 `start` 稳定排序 → 夹进 `[0, duration]`
  → 区间不超过下一个标记起点 → 时刻点结束于下一个起点或片尾 → 长度 <1ms 丢弃。
  首个标记晚于 0 时**补一个「开场」章节**：MP4 的章节是一条文本轨，ffmpeg 会把首章
  强行拉回 0；不补的话「12s 的时刻点」在 MP4 里会跳到片头。MKV 本来能保住起点，
  但两份容器同一份章节表更可预期。
- **持久化**：`{output_dir}/chapters/{stem}.{path+size+mtime}.chapters.json`
  （原子写）。路径 + 大小 + mtime 分段：重新压制的同名片不会套上旧章节。
  `server/routes_session.py` 的 `bind_media` 换片时 `session.sync_chapters()` 恢复。
- **历史**：标记进 **`Session.history` 那条统一时间线**（`HistoryState.chapters`），
  没有第二套撤销栈。整表提交 `POST /api/chapters`（`{marks, label}`）→
  `session.set_chapters()` 先 `ensure_baseline()` 再落一步 `_record(label)`，
  所以新建/改名/改时间/删除都是「一次操作 = 一步 ⌘Z」；`_apply_state` 撤销时
  同时把边车写回磁盘（重启后不会看到撤销前的内容）。
- **界面**：`components/ChapterTrack.svelte` 覆盖在刻度条下沿（`top: RULER_H`，
  6px 色条 + 旗标；覆盖层 `pointer-events:none`，只有旗标可点——不能吃掉刻度擦洗）。
  `components/ChaptersPanel.svelte` 是检查器第三个页签「章节」，2026-11-25 重做布局：
  - **上半是「新建」**：一行可选标题（回车 = 有选区则建区间，否则插时刻点）+ 两枚动作
    「时刻点 / 选区章节」；
  - **下半每条标记一行**：名称 + 时间（点击跳转），行内图标是「对这一段做什么」——
    处理范围 / 加入转写选区 / 补起点·补终点 / 编辑 / 删除，解释都收进 `title`；
  - **底部那段常驻说明文字已删除**（用户报「功能逻辑不清晰、说明文字太多」）。行内操作
    默认 `opacity: .55` 而不是全藏：全藏等于让用户以为这一行不能操作。
  - 导入 / 历史 / 换片统一经 `lib/chapters.svelte.ts`。
- **导出**：见 [export-and-prompt.md](export-and-prompt.md) §3.8.2。导出页开关走
  `setExportChapters()`（进统一历史），有标记时默认开并显示数量。
- **章节草稿：把时刻点补成区间（2026-11-25 用户需求）**：先在场景结束（14:06）插时刻点，
  再回头找开始的精确位置——整段 14 分钟在放大态一屏装不下，框选根本够不着。所以两个
  端点**分别落位**：
  - 时刻点行有「补起点 / 补终点」两枚按钮：把该点放进草稿的一端（章末 / 章首），另一
    端待定；
  - 草稿期间可以随意缩放、平移、逐帧、播放；时间轴从待定端到锚点画**虚线预览色带**，
    面板显示「若取当前播放头 → 时长」，两处读同一个 `span()`；
  - `I` / `O`（`review.chapterStart` / `review.chapterEnd`，⌘K 可改）把播放头落成起点 /
    终点。**锚点那一端不许被误按覆盖**：另一端还没补时按错只提示，两端都落位后才能互相
    微调，否则「14:06 是章末」这条辛苦找到的信息会静默丢掉；
  - 「保存章节」按源标记 id **原地**升级成区间：一步历史，⌘Z 回到时刻点；`Esc` 撤草稿、
    不写历史。草稿只在渲染层（不进服务端、不进历史），换片 / 源标记消失时自动作废；
  - 草稿期间整块「新建」区（标题 + 时刻点 / 选区章节）隐藏，避免两个添加入口同时活着；
  - 纯逻辑在 `lib/chapterDraft.ts`（零运行时导入，`node --test` 直接加载）：最短 0.2 秒、
    端点越界拦截、毫秒取整（波形点击算出的 9.99998 不会显示成「00:09.1000」）。
  - 回归：`desktop/test/chapterDraft.test.mjs`（10 条）、
    `tools/shots/verify_chapter_draft.mjs`（14 条真实界面）；`verify_chapters.mjs` 的
    编辑按钮改为按 `aria-label` 定位——时刻点行多了两枚按钮，按位置取 `.iconbtn` 会点错。
- **自动命名（2026-11-25）**：时刻点补成区间、或选区设为章节且没给标题时，按片中位置
  自动命名。模板是 `settings.json` 的 `chapter_name_template`（默认 `章节{num}`，
  设置页「外观与朗读 → 章节命名」可改）：`{num}` → 中文数字，`{n}` → 阿拉伯数字。
  纯函数 `lib/chapterNaming.ts`；后端 `core/settings.py` 的 `normalize_chapter_template`
  与前端 `normalizeTemplate` 是同一套收敛（空 → 默认、没有占位符 → 补 ` {num}`、
  超长截前缀但保留占位符）。
  - **只改自动标题**（空 / `时刻点 HH:MM` / `场景 HH:MM–HH:MM`）：用户自己起的名字
    （「开场」「人物登场」）绝不被覆盖。
  - 序号只数**区间章节**（时刻点不算），按 `start` 升序。位置算出来的号若已被占用
    （后补一个更早的章节），**顺延到下一个空号**——既不静默重排既有名字，也不留重名。
  - 回归：`desktop/test/chapterNaming.test.mjs`（7 条）、
    `tests/test_server_settings.py::test_chapter_name_template_defaults_and_normalizes`、
    `tools/shots/verify_chapter_panel.mjs`（真实界面：章节二 → 章节三 → 场景四）。
- **加入转写选区（2026-11-25）**：区间章节行内多一枚「⧉」（`aria-label="加入转写选区"`），
  把这一章的起止写进转写页两个时间框并切页（`useChapterAsTranscribe()`）。它与核对台
  选区工具条的「同步到转写页」共用 `app.slice` 一次性消息（`lib/transcribeSlice.ts`
  读走即清空），所以「只转这一章」不必回波形上重新框选。时刻点没有这个入口。
- **端点拖动 + 边缘自动平移（2026-11-25，方案 B）**：区间章节的两端可以在时间轴的
  6px 色条上直接拖，不必回面板改时间。
  - **拖旗标 = 改起点**，拖过 `CLICK_SLOP=4px` 才算拖，**单击仍然是跳转**（同一枚按钮上
    两种手势，阈值是唯一判据，与 §3.4 的框选阈值同口径）；右端另有一枚抓手改终点。
  - 抓手命中区 12×12、视觉仍是 2px 深色竖线（色条只有 6px 高，不许为了好抓把它撑高）。
    时刻点没有抓手——它没有区间可改，只有单击跳转。
  - 拖动中只改渲染层的 `drag` 快照（时间轴色带随时跟手，还带一个 `mm:ss.mmm` 气泡），
    松手才 `updateMark()` 提交：**一步历史**，⌘Z 一次撤回；没改动就不写。
  - **拖动不 seek**：拖到左右缘时视窗继续平移（复用 §3.4.6 的 `createScrubPan`，
    `isDragging` 由「正在拖章节端点」提供），`advance(delta)` 推进的是**端点时间**
    而不是播放头——播放头停在原处，画面不跟着跳。
  - 端点范围与服务端 `core/chapters.py` 同口径：起点 ≥ 0 且 ≤ 终点 − 0.2；终点 ≥
    起点 + 0.2 且 ≤ 下一条标记起点 / 片尾。纯函数在 `lib/chapterEdge.ts`。
  - **顶部 17px 刻度条仍是专属擦洗区**：旗标与抓手都在它下方的 6px 色条里，覆盖层整体
    `pointer-events: none`，只有这两类子元素例外。
  - 回归：`desktop/test/chapterEdge.test.mjs`（7 条）、
    `tools/shots/verify_chapter_edge.mjs`（10 条真实界面：拖终点 / 拖起点 / 单击仍跳转 /
    ⌘Z / 压住右缘自动推进 / 抓手钉在右缘）。
- **「仅处理此片段」**：区间章节（`end` 有值）的操作区多一个按钮，把这个章节设为
  **处理 / 导出范围**（`setExportClip()`，进统一历史）。润色、翻译、导出三页共用这
  一份；时刻点不提供该入口（它是点，不是可处理的片段）。契约见
  [ai-proposal.md](ai-proposal.md) §3.7.8。
- **回归**：`tests/test_chapters.py`（衔接/夹紧/重复 id/转义/持久化/一步历史/撤销
  写盘）、`tests/test_export_chapters.py`（三种模式 + `ffprobe -show_chapters`）、
  `tools/shots/verify_chapters.mjs`（真实界面：添加/编辑/⌘Z/旗标跳转/仅封装导出）。

#### 3.4.10 检查器结构拆分与「第一次打开」的默认态（2026-11-21，界面重构 Step 3）

> 触发：两份用户报障——**长片打开时停在片头黑场、波形是 1.0× 全片挤压**（整部片压进
> 两三百像素里什么也看不清）；**右侧栏底部「TTS 对照」大卡片被底部保存栏截断**，
> 得滚动才看得见，看起来像功能没了。顺带把 2200 行的 `Inspector.svelte` 拆开。

- **检查器结构（只拆不改行为）**：

  | 文件 | 职责 |
  | --- | --- |
  | `components/Inspector.svelte` | 页签 + 三个页签的内容挂载（约 200 行） |
  | `components/inspector/CuePane.svelte` | 「当前条目」：显示模式行、稿纸卡、操作行、字幕剪贴板 |
  | `components/inspector/TtsControls.svelte` | 朗读控件：图标按钮 + 音色下拉 + 「⚙」面板（见 §3.4.2） |
  | `components/inspector/ReviewAssistant.svelte` | 纠偏助手的挂载点（复核 / AI 判定见 §3.4.5） |
  | `components/inspector/InspectorMeta.svelte` | 只读信息：来源 / 质检速览 / 生效参数 / 输出（**生效参数与「输出」已于 §3.4.21 删除**，这里只留来源、质检速览与任务报告入口） |
  | `components/DraftDock.svelte` | 底栏的暂存 / 恢复（2026-11-24 从检查器底部搬出） |

  拆分只搬家：状态与副作用仍只有在原处那一份（草稿草写与 `registerCueDraftCommit`、
  换句 `stopTts()`、`refreshDraftInfo`/`loadTranslations`/`loadTtsVoices` 的刷新时机、
  「导入 / 恢复草稿后不引用上一次转写的报告」的口径都没变）。

- **「当前条目」两行操作**：第 1 行「听」= `试听原声` + 朗读（图标）/ 音色下拉 / 「⚙」；
  第 2 行「改」= `聚焦` / 复制 / 删除 / `更新此行`（主操作）。两行合起来约 64px，
  比原来的「单行 + 底部 TTS 大卡片（134px）」省约 100px，这是「不用滚动就能操作完」
  的来源。
- **不溢出的判据是可测的**：`tools/shots/verify_review_defaults.mjs` 在 1360×838 里断言
  从显示模式到 AI 判定的整块 `bottom ≤ .ins-scroll.clientHeight`，检查器里**不再存在**
  `.save-dock`，且底栏 `.draft-dock` 有暂存入口与状态文案。只读的「生效参数 / 输出」在
  AI 已配置或双语稿下仍可能需要滚动——那是信息，不是操作。
  （2026-11-25 Step 4.2 起这两段已从检查器删除，底栏与「任务报告」各说一次，见 §3.4.21；
  同一轮把这条脚本的「底栏暂存入口」断言改成「底栏只读草稿状态」。）
- **第一次打开这部片（没有本机现场快照）**：`lib/reviewStart.ts` 的
  `planInitialReviewView()` 给默认现场——**选中第 1 条字幕、播放头 seek 到它的起点、
  视野 `duration/50`（`INITIAL_VIEW_ZOOM=50`，和「聚焦」69× 同量级）**。
  - **短片不缩**：`duration ≤ SHORT_FILM_SECONDS(60s)` 保持全片视图（样片 / 片段本来
    一眼看得完，放大反而是看不到全貌）；长片才用 50×。
  - 视野下限 `MIN_INITIAL_SPAN=2s`（10 分钟片 12s、2 小时片 144s；太短的窗口没法拖）。
  - 第 1 条字幕放在窗口偏左（左边留 1/4 上下文），`viewStart` 夹进 `[0, duration-span]`。
  - 只在这部片**还没有快照**时生效；有快照仍然优先恢复现场（§3.4.7），显式跳转
    （`focusRange()`）仍然整次压过默认态。**没有字幕就先不定位**：等字幕到了再跑一次
    （`restoreDoneFor` 此时还不记），否则会停在片头。
  - **`persistViewport()` 在 `restoreDoneFor !== path` 时不写盘**：那一刻视窗还是
    「全片 1.0×」的复位值，写下去会变成快照，下一次打开反而把它当成用户位置恢复，
    默认态永远出不来。
- **有译文轨就默认双语**：`claimTranslationDefault()` 是进程内一次性名额——本次启动
  第一次真正满足「`app.track === 'source'` 且已挂译文轨」时 `setTrackMode('both')`
  （不是「第一次进核对台」：那时译文轨可能还没加载完，抢跑会看不到译文就白烧掉名额）。
  不落盘：用户明确选回「原文」之后，换片 / 切页回来都不许再翻成双语（`app.track`
  仍由 `setTrackMode` 写 `localStorage['kikusub.track']`）。
- **预算**：`ReviewView.svelte` 3787 → 3780（查找高亮切分搬进 `lib/findMatches.ts`，
  腾出的行数用于接线默认态与 `LANE_H`），`store.svelte.ts` 3258 → 3255；
  新增逻辑在 `lib/reviewStart.ts`（纯函数 + 一次性名额）。
- **回归**：`desktop/test/reviewStart.test.mjs`（长片 / 短片 / 无字幕 / 无时长 /
  一次性名额）、`tools/shots/verify_review_defaults.mjs`（真实界面：50× + 第 1 条 +
  真的 seek、默认双语且只生效一次、操作区不溢出重爬、朗读面板按需展开）；
  既有 `verify_review_viewport.mjs` / `verify_cue_clipboard.mjs` /
  `verify_review_transport.mjs` / `verify_arbitration*.mjs` 同轮全绿。

#### 3.4.15 设置改成居中偏好浮层（2026-11-24 方案 A）— **已作废，见 §3.4.18**

> ⚠️ 本节描述的是「820×580 居中偏好浮层」那一版，**已被用户否决并整体回退**。
> 设置后来（2026-11-30）又变成**独立悬空可拖动浮窗**，现行实现在 §3.4.18。
> 保留原文只为记录当时为什么这么改，**不要照它改代码**。

§3.4.14 那一版把设置做成了「应用侧栏 + 应用顶栏 + 设置类别栏」的三栏同屏，
读起来是网页而不是偏好窗。当日按方案 A 重做，**§3.4.14 的结构描述作废**，
只剩「类别列表 / 分组卡片」这两个结论还在下面复用。

- **设置不是一页**：`lib/settingsOverlay.svelte.ts` 持有开合状态；⌘,、左栏「设置」、
  各处「去设置」按钮都开它。关掉回到**原来那一屏**（核对台上下文不丢）。
  `setView('settings')` 这个旧入口必须继续有效——它会转成开浮层，
  因为菜单和 5 处调用点都靠它。设置因此从 `View` 联合类型里去掉了。
- **浮层几何**：820×580（`min(…, 100%)` 保证不超视口），圆角 10，
  遮罩 `rgba(13,20,36,.28)` + 2px 模糊；**三条出口都要通**：Esc、点遮罩、关闭按钮。
  Esc 必须在质检面板 / 查找栏**之前**拦（它是模态的）。
- **内部只有一套分栏**：196px 通高浅灰类别栏 + 1px 竖线 + 内容区；
  顶部 38px 标题栏取代原来 ~100px 的大字页眉。
- **材质**：内容区是浅灰画布 `--sheet-canvas`，`.set-group` 是浮在上面的独立白卡
  （10px 圆角、1px 细外框、卡间留白、卡内 1px 行分割线）。四套主题各一组
  `--sheet-*` token，**不许在组件里写死颜色**。
- **说明文字不进卡片行列表**：隐私 / 风险提示放到对应卡片**正下方**，
  11px 弱化灰字。插在行与行之间会读成「又一条灰色警告横幅」。
- **表单对齐**：AI 输入框固定 250px 右对齐；API Key 的「已配置」徽标放左侧说明里，
  右侧只留输入框，保存 / 清除落到下一行。
  ⚠️ 竖排容器里 `flex: 0 0 250px` 会作用在**高度**轴上（实测把输入框拉成 250px 高），
  所以这类行要显式写 `height`。
- **浮层里的断点必须问容器，不能问视口**：`.set-content` 是 `container-type: inline-size`
  + `container-name: sheet`，设置子树的 `@media` 全改成 `@container sheet`。
  否则 1440 的窗口永远命中桌面档，而内容栏只有 ~620px —— 引擎页会被压成
  「A…」+ 标签竖排。断点按浮层实际宽度重标定（560 / 440）。
- **兼容**：保留 `set-tab-*` / `set-pane-*` DOM ID，并保留 `.settings` 作为可滚动
  容器的别名——`capture_settings_pages.sh`、`capture_settings_matrix.sh`、
  `capture_matrix.sh` 与两个回归脚本都靠它们定位，这些都**不用改**。

#### 3.4.16 设置四个子页「显示异常」的真正根因与折叠图标（2026-11-24，用户报障）

> 触发：用户报「每个设置子页显示都异常」，附图为引擎页：音色克隆卡的步骤链压住了
> 「打开模型目录」按钮。截图之外的更大面积问题要靠量：四条 `@container` 断点都在，
> 断点也确实是问容器的，所以**不是响应式写法的问题**。

- **根因是 flex 不收缩 + 不折行**，不是断点错：
  - `.set-row-ctl { flex: 0 0 auto }`（控件列永不收缩）配合 `.set-row-main { flex: 1 1 auto }`，
    在 ~613px 的内容栏里，一条「路径 + 徽标 + 三个按钮」（380–477px）会把左边说明
    压到 **46–160px**，正文变成 **9–11 行** 的一根竖条（`安装位置` / `命令位置`）；
    `外观 / 环境` 页的 11 行路径行同样只剩 114–218px 的说明列。
  - `VoiceClonePanel` 是三列 `1fr | 1.5fr | auto`：`auto` 列（状态 + 两个按钮）吃掉 211px，
    步骤列被压到 163px 而内容要 328px → 溢出压住按钮。
- **修法（都在布局源头，不在组件里各写一份）**：
  - `.set-row { flex-wrap: wrap; row-gap: 6px }` + `.set-row-main { flex: 1 1 240px }`：
    240px 是「说明还能读成句子」的下限，放不下时**控件整列换到下一行**，不再压字。
  - `.set-row-ctl { flex: 1 1 auto; flex-wrap: wrap; min-width: 0; margin-left: auto }`：
    折行后铺满整行（路径左对齐到行首、按钮右对齐到行尾），按钮串比行还宽时自己再折。
  - `.set-row-ctl.grow { flex: 0 0 auto → 1 1 auto }`、`.set-path { flex: 1 1 auto }`：
    路径是这一列里唯一可以「拿不到整宽就省略」的东西（它本来就有 ellipsis + title），
    动作按钮保持原尺寸留在卡内。原来 `0 0 auto` 在窗口很窄时会让整行溢出 22–81px。
  - `VoiceClonePanel` 改两行网格（`id act` / `flow flow`）：三步链单独占一整行，
    525px 内宽放得下 328px；`@container sheet (max-width: 520px)` 时再竖排三段。
- **验收口径**：不是「编译通过」，而是在真实浮层里扫每一屏，断言
  ① 没有任何元素右边界越过内容区、② 没有文字块互相压住、③ `scrollWidth > clientWidth`
  的可见文字元素为 0（path 的 ellipsis 是有意的，不算）。四页 × `1440×900` /
  `1120×800` / `1000×700` 全绿（**不再含 200% 缩放**，见 §3.4.19）；修复前 `ai` 页
  `命令位置` 的说明列 87px、`安装位置` 46px，`env` 页 8 条路径行全部溢出。
- **折叠开关的图标不是尖角箭头**（同一轮用户追加要求）：`chevron-left/right` 在顶栏
  会被读成「上一页 / 下一页」（浏览器后退的形状），而它实际是「显隐侧栏」。改用
  `Icon` 的 `sidebar-toggle`（圆角外框 + 左列实底，MacWhisper 同款），两态同一颗图标，
  状态靠 `aria-expanded` + title 表达。`verify_phase2_shell.mjs` 的几何断言不用改
  （它量的是位置与尺寸，不是 path）。

#### 3.4.17 浅色舞台去黑边 · 检查器编辑框恢复输入框质感（2026-11-24，实机体验）

> 两处都是「Phase 2 定型后实机用起来才发现」的视觉细节，改的是观感，不动任何交互口径：
> 单击/框选、进度条 click-to-seek、拖高、`duration/69` 缩放全部原样。

- **浅色主题不再有两条黑边**：`--stage-bg` 在浅色下从 `#111214` 改成 **`#eef1f5`**
  （比 `--canvas` 深一档、比 `--paper` 深两档的柔和画布）；深色 `#08090b` 与
  明朝墨 `#101112` **保持深色不变**。原因是 640×360 的 16:9 画面放在 856px 的通栏
  暗底上，左右各露出 108px、底部 46px 的纯黑——浅色界面里那两块读成「画面没铺满」。
  现在同一块区域是画布留白，画面浮在上面。
- **1px 分割线跟着换色**：`--stage-line` 浅色下从 `0.34 白` 改成 `0.52 墨`
  （对 `#eef1f5` 是 **3.15:1**）。白线是为深色舞台算的，放到浅灰上等于消失；
  暗色仍是 `0.34 白`（3.02:1）。
- **画面本体独立成 `.frame`**：`.player` 只负责「这一屏分给监看区多高」，
  `.frame` 才是那个 16:9 的画面块，周围**没有暗色外边距**，只有
  `inset 0 0 0 1px var(--stage-frame)` + `var(--shadow-video)`（极轻投影）。
  细边用 inset shadow 而不是 border，是为了不吃掉 1px 内容高度——
  用 border 会让 16:9 的换算差一个像素，截图回归会把它读成「拉伸了」。
- **16:9 的两态都要准**（这是本次最容易写错的地方）：
  - 默认态：`width: min(100%, calc(var(--stage-cap) * 16 / 9)); max-width: 640px`。
    只写 `width:100%` + `max-height` 时高度被夹住而宽度不跟着缩，实测
    **856×407 = 2.10**（画面被裁）。
  - 拖高态：`width: min(100%, calc(var(--stage-h) * 16 / 9))`，640px 上限要让开
    （否则拖到 486 高仍只有 640 宽，留一圈没用的画布）。
    写 `height:100%; width:auto` 同样会破比例，实测 **856×486 = 1.76**。
  - 实测两态分别是 **640×360（1.778）** 与 **856×482（1.778）**。
- **检查器「当前条目」的台词框恢复输入框质感**（不恢复套娃卡片）：
  `.cue-card` 外层仍然只有一条 1px 上分割线。
  **2026-11-26 第三次修正**：`.cue-text` 本体是**下沉暗槽**
  `background: var(--well)` + `1px solid var(--well-line)` + `--rad-control` 圆角
  （浅色 `--well-line` 是 transparent，落在纸上仍是一块无边框淡灰；
  暗色是 `rgba(255,255,255,0.07)`，把暗槽的形状勾出来），
  悬停 `--well-hover`，聚焦走 **`.cue-card:focus-within`** → `--well-focus`
  + 强调色边框 + `0 0 0 3px var(--accent-soft)` 光晕。
  聚焦不再升成 `--raise`：暗色的 `--raise` 就是按钮/浮层那一档（#313135），
  输入框升到那里会和按钮撞层。
  白框不再常驻（检查器里的「白框套白框」正是 Step 7 要消灭的形态）。
  时间码 `.cue-tc` 留在框外上方，框内只放可编辑台词。
  为什么不用 `:focus-visible`：点进输入框也要亮（那是「这一句现在可改」的提示），
  而且无窗口截图里窗口没有键盘焦点（`document.hasFocus() === false`），
  `:focus` 在取证时永远不触发——`:focus-within` 两者都满足。
- **`verify_phase2_shell.mjs` 的口径同步**：比例现在量 `.frame`（量 `.player`
  会把舞台画布留白读成比例失真）；新增三条断言——浅色舞台亮度 ≥0.7（不再是黑）、
  画面居中且留白对称、画面本体有 inset 细边且对画布 ≥1.2:1；暗色新增
  「舞台仍是深色（亮度 <0.1）」与「画面本体仍有细边」。
  **同轮修掉一个既有漏洞**：那两轮「暗色」断言其实从未切到暗色主题（只换了
  `user-data-dir`），等于一直在量亮色；现在 `run(..., theme)` 会把主题注入渲染进程，
  并断言 `activeTheme === 'dark'`。

#### 3.4.18 设置：整页 ⇄ 悬空浮窗的两次往返（2026-11-24 → 2026-11-30）— **现行是悬空浮窗**

> 这一节记的是一段**来回改过两次**的历史，别只读前半段就动手。
>
> 1. **2026-11-24**：用户说「设置变成弹出来的形式，界面太小、总体效果还是太差」，
>    要求把设置退回**整页形态**（`app.view === 'settings'`），其余改动不动。
> 2. **2026-11-30**：又升级为**独立悬空、可拖动 / 可缩放的偏好设置窗**
>    （`components/settings/FloatingPreferencesWindow.svelte`，默认 720×620，
>    单 BrowserWindow 内的浮层，不带全屏遮罩）。

- **现行实现**（改设置页之前先认这个）：
  - 状态在 `lib/settings/nav.svelte.ts` 的 `settingsNav`（`open` + `tab`），
    由 `openSettings()` / `closeSettings()` / `toggleSettings()` 驱动；
    `App.svelte` 顶层挂 `<FloatingPreferencesWindow />`，`settingsNav.open` 为真时 `portal` 到 body。
  - 侧栏「设置」调 `toggleSettings()`（`isActive('settings')` 读 `settingsNav.open`），
    菜单 `settings` 项与 ⌘, 调 `openSettings()`；`Esc` 在 `settingsNav.open` 时关闭浮窗。
  - 浮窗位置 / 尺寸持久化在 `localStorage['kikusub.prefsWindow.v1']`，
    夹取与最小尺寸是 `lib/floatBox.ts` 的纯函数（`clampFloatBox` / `parseFloatBox`）。
  - **没有** `lib/settingsOverlay.svelte.ts`（2026-11-24 删掉后没再复活）；
    别再按 §3.4.15 那一版的 820×580 居中遮罩层去改。
- **两次往返都保住的结论**（与「整页还是浮窗」无关，不许一并回退）：
  - §3.4.14 的**类别列表 + 分组卡片**：左侧 176px 竖向类别列表、`.set-group` / `.set-row`
    的 Inset 分组、彩色小图标；
  - §3.4.16 的**flex 折行修法**：`.set-row { flex-wrap: wrap; row-gap: 6px }`、
    `.set-row-main { flex: 1 1 240px }`、`.set-row-ctl { flex: 1 1 auto; flex-wrap: wrap;
    min-width: 0; margin-left: auto }`、`.set-path { flex: 1 1 auto }`、VoiceClonePanel
    两行网格。它防的是「说明列被压成 9–11 行竖条」，浮窗里更容易犯。
  - `set-tab-*` / `set-pane-*` DOM ID 与 `.settings` 作为滚动容器的角色，
    `capture_settings_*.sh`、`verify_settings_*.mjs` 都不用改选择器。
  - 浮窗内视口宽度不等于应用视口：媒体查询要问**浮窗自身**（`@container` 或容器宽度），
    不要再按应用视口写 1120 / 900 的断点。
- **回归**：`verify_settings_layout.mjs` 的滚动容器是 `.settings`（内容列自己不滚），
  `verify_settings_ai_fold.mjs` 守 AI 页签折叠态。

#### 3.4.19 200% 页面缩放不在支持范围（2026-11-24 用户决定，永久生效）

- 应用**没有**缩放菜单，200% 只能靠系统辅助功能/外部注入到达，不是用户路径；
  1360×838 在 200% 下只剩 680×419，核对台必塌——**必然结果，不是 bug**。
- **不为它写代码**：不加 200% 专用断点、第二套导航、汉堡菜单或任何降级布局。
- **不为它写验收**：脚本里不许再出现 `zoom200` / `KIKUSUB_ZOOM=2` 用例。
  它们会稳定报假红（2026-11-24 `verify_settings_layout` 的 6 条失败就是 200% 专属）。
  验收视口只认 1440×900 / 1360×838 / 1120×800 / 1000×700。
- 守卫 `tests/test_no_zoom200_policy.py`；细则见 desktop-lifecycle §3.7.1、AGENTS.md 红线 14。

#### 3.4.14 设置页：类别列表 + 分组列表（2026-11-24）

对齐 macOS 设置窗格的形状，**只改界面层**：路由、页签记忆、四个页面内容与所有控件
行为都不动。

- `components/settings/SettingsNav.svelte`（取代 `SettingsTabs`）：顶部横向分段控件
  → 左侧竖向类别列表。30px 行高、6px 圆角、选中用柔和填充；每类一枚 22px 彩色圆角
  小图标，**颜色只用来「分得开」，不承载状态语义**（不要按选中/告警去换色）。
- 键盘方向跟着形状走：横向分段控件用 ←/→，竖向列表用 ↑/↓；`aria-orientation`
  必须同步改成 `vertical`，否则读屏会按横向念。
- `SettingsView` 改成 `176px | 1fr` 两列（≤1120px 收 148px，≤900px 堆叠）。
  设置项本身是 `.set-group` + `.set-row` 的 Inset 分组（1px 行内分割线、左标题右控件），
  这次只是让它拿到整条内容宽度，不再被顶部一排胶囊压窄。
- **保留全部既有 id**（`set-tab-*` / `set-pane-*`）：三个截图脚本与两个回归脚本
  （`verify_settings_ai_fold` / `verify_cli_settings`）都靠它们定位，改名等于把验证一起改坏。

#### 3.4.13 监看舞台 · 检查器去卡片（2026-11-24，Phase 2）

> 各自独立提交，都按「先抽纯逻辑、再改界面」做（红线 11）。
>
> **状态列已于当日撤销**（用户裁定）：那张表里最值钱的是字幕文本的横向宽度，
> 而「这一条要不要处理」在右侧「质检待核」里本来就有更完整的信息（原因、时长、
> 补录入口）。`lib/reviewRowStatus.ts` 与其单测一并删除，不在表里留半套实现。
> 表格拆分成果（`ReviewTable.svelte` / `lib/reviewTable.ts`）保留。

- **暗底监看舞台**（`lib/stagePrefs.ts`，11 条单测）：
  通栏 `--stage-bg`（亮 `#111214` / 深 `#08090B` / 明墨 `#101112`），去掉圆角、黑框与投影。
  画面**严格 16:9 + `object-fit: contain`**：拖高时宽度按高度反推，禁止横向拉伸、
  禁止 `overflow` 裁上下画面。默认高度同时受窗口比例约束（`--stage-cap`），否则画面会
  把表格顶出首屏（第一版就是这样）。
  舞台下方**不再有自己的状态条**（同日撤销）：静态度量（分辨率 / 编码 / fps）并入
  窗口最底部的全局状态栏，代理状态与切换入口放在顶栏文件信息旁——舞台与走带之间
  只留可拖高度分隔条，纵向不再多出一条横贯全宽的深色带。
  视频区与时间轴之间是 6px 命中区的高度分隔条（1px 视觉线，双击还原），
  高度记忆在 `localStorage['kikusub.stageHeight']`，上限 = 窗口高 ×0.55。
- **单行走带 34px**：播放 / 等宽时间码 / 进度 / 时长 与 缩放 / 全景 / 聚焦 / 跟随
  合并为一条，中间用 1px 竖分隔线。原来拆两行白吃掉 35px 垂直高度。
- **监看画面可以关闭（2026-11-25 用户报障）**：画面右上角的 × 把监看区收成一条
  32px 的「监看画面已关闭 / 打开画面」，**视频节点不卸载**——声音、字幕、时间轴、
  跟随与代理都还在，按播放仍能听声音；换片时自动恢复成打开态。不要改成
  `{#if !closed}` 卸载 `<video>`：那会连音频和播放头一起断掉。
- **时间刻度末端不叠字（2026-11-25 用户报障）**：`paintRuler()` 的标签默认在刻度
  右侧 +3；右侧放不下时向左夹到 `width - 2 - labelWidth`（旧实现移到刻度左边，
  会和前一个标签叠成「165180:00」）。夹回后仍与上一个标签间距不足
  `RULER_LABEL_GAP=6` 时只画刻度、跳过该标签，绝不叠字。
- **检查器去套娃卡片**：当前句、三版对照外层、A / B 两版、字幕剪贴板原来各自
  一层「白底 + 1px 灰框 + 蓝左线 / 圆角」，叠起来读成网页表单。现在一律改成
  1px 横向分割线分段（走 `--line`，不是 5% 灰），层级靠字号与留白。
  **原文 / 译文仍可直接编辑**（还是 textarea，commit 口径未动）。
  双引擎对照文本必须**自动换行不截断**（`.so-text` 是 `pre-wrap` + `break-word`），
  只有引擎名保留省略号——那是值，不是内容。
- **回归**：`tools/shots/verify_phase2_shell.mjs`（18 条，见下）+ 既有的
  `verify_review_transport` / `verify_cue_selection` / `verify_review_defaults` /
  `verify_cue_clipboard` / `verify_review_viewport`。预算：`ReviewView` 2619、
  `ReviewTable` / `ReviewStage` / `ReviewTransport` / `ReviewWaveTrack` 各自独立成文件。

- **对比度不许靠肉眼**：`--stage-line` 第一版是 0.14 白（对舞台只有 **1.48:1**，
  几乎看不见，正是「分隔线退回 5% 灰」的同一个错误），实测后提到 0.34 → **3.11:1**。
  现在 `verify_phase2_shell.mjs` 按令牌实算 1px 线对舞台 ≥3:1、状态条文字对条底
  ≥4.5:1，亮 / 暗两套主题各跑一遍；暗色下还要求舞台比状态条更暗，否则读不出
  「这是监看区」。
- **52px 收起态与系统红绿灯**：红绿灯是原生绘制、DOM 读不到。收起的左栏只有 52px，
  而红绿灯占 x≈19–71，所以**折叠开关必须移出左栏**（挂顶栏最左），否则会被压在
  红绿灯上点不到。渲染层能负责的是：品牌图标顶边 ≥44（红绿灯区 y<46）、
  图标到第一个导航项 ≥12px 呼吸。`verify_phase2_shell.mjs` 三条一起断言。
- **收起态开关与红绿灯的横向 / 纵向关系**（2026-11-24 修，用户截图报障）：
  第一版只把开关「移出左栏」，但顶栏从侧栏右缘 52px 起、只留 `--sp-4`=16px 内边距，
  开关落在 **x=68**，而红绿灯右缘在 **71** —— 正好压在绿色那颗上，零间距。
  - **横向**：顶栏收起态内边距改成 `calc(var(--tl-safe-x) - var(--sb-collapsed-w))`
    = 87 − 52 = **35px**（紧凑模式收起后仍是 52，基准不变），
    开关左缘落在 87，与红绿灯右缘净空 **16px**。
    `--tl-safe-x: 87px` = `19（起点）+ 52（三颗 12px 灯 + 2×8 间距）+ 16（呼吸）`，
    注释里写明**必须与 `desktop/main/main.cjs` 的 `trafficLightPosition.x` 同步**；
    脚本按同一份常量反算断言，改了一边没改另一边会红。
  - **纵向**：顶栏 40px 居中后开关中线在 y=20，红绿灯中线在 y=24
    （`trafficLightPosition.y` 18 + 灯高 12/2），差 4px 读起来像「悬在灯上面」。
    顶栏开关加 `top: 4px` 光学校正，中线对齐到 **≤1px**。
  - **紧凑模式同一套处理**：≤900px（窗口被拉窄）展开态图标轨是 56px、收起态是 52px，
    两者都窄于红绿灯右缘 71px。所以紧凑模式也把开关挂到顶栏
    （`!sidebarPrefs.collapsed && !app.compact` 才留在左栏），顶栏 `padding-left`：
    收起态 `calc(var(--tl-safe-x) - var(--sb-collapsed-w))`（=35），
    展开态 `calc(var(--tl-safe-x) - var(--sb-rail-w))`（=31）。
    顶部 40px 的顶带连续处理在 `@media (max-width: 900px)` 里复述一遍。
  - **顶部 40px 一整块底色**：竖分割线原本从 y=0 画起，收起态正好从黄灯与绿灯之间
    穿过去，视觉上把红黄绿劈成两半。现在收起态顶部 40px 改由 `.sidebar.collapsed::before`
    铺满 `--paper`（顶栏是 `--bg-toolbar` 0.86 叠在同色 `--paper` 上，合成结果就是
    `--paper` 本身，三套主题都成立）并加同一条发丝线，右边框留
    `border-right-color: transparent`（保住 1px 布局宽度，内容不横移），真正的竖线由
    `::after` **从 y=40 起**画，与顶栏底边在 (52,40) 接成直角。
  - **回归**：`verify_phase2_shell.mjs` 从 18 条增至 **40 条**，新增的覆盖
    「横向净空 ≥16」「中线差 ≤1」「`--tl-safe-x` 与主进程常量一致」「顶部无边框」
    「顶带 40px 且等于 `--paper`」「竖线从 y=40 起」，另加紧凑模式（真实 880px 窄窗，
    **不是 200% 缩放**，见 §3.4.19）的 5 条：收起 52 / 展开 56、开关在顶栏且让出安全区、
    顶带与竖线同口径。
    亮 / 暗两套主题 + 紧凑模式各跑一遍。

#### 3.4.12 核对台组件拆分与外壳（2026-11-24，界面原生化 Phase 0/1）

> 触发：核对台单文件 3780 行、检查器/走带/监看/时间轴混在一起，任何动排版都得先读完
> 整份文件（红线 11 的「只许变短」正是在说这件事）。Phase 0 只搬家、不改行为；
> Phase 1 才动外壳。**红线 5/6/7/8 一步没动**：单击 vs 框选、进度条 click-to-seek、
> `duration/69` 步进、50 步统一历史、导出走 `setExport*` 全部原样。

- **核对台拆分（Phase 0，纯搬运，视觉零变化）**：

  | 文件 | 职责 |
  | --- | --- |
  | `views/ReviewView.svelte` | 状态机与命中判定：擦洗器、拖块、选区 clamp、虚拟列表、查找、右键菜单（3780 → 3158 行） |
  | `components/review/ReviewTransport.svelte` | 播放走带行 + 缩放工具行（只读 props + 回调） |
  | `components/review/ReviewStage.svelte` | 视频监看：画面 + 字幕叠加 + 代理闸门（`{@attach}` 传 `bindVideo`） |
  | `components/review/ReviewWaveTrack.svelte` | 波形 / 字幕轨道画布（纯展示 + 事件转发） |

  拆分口径：**状态只有一份，仍在 `ReviewView`**；子组件不持有交互状态。验收方式是
  无窗口截图的逐像素比对（`review` 页 0.0000% 差异），不是「编译通过」。

- **外壳（Phase 1）**：
  - **侧栏可折叠**：`app.sidebarCollapsed`（持久化 `localStorage['kikusub.sidebarCollapsed']`），
    236px ↔ 52px（`app.css` 的 `--sb-collapsed-w`）。收起只留图标条，title 与无障碍名
    保留。**开关不能放在收起后的左栏里**：那 52px 中系统红绿灯占 x≈19–71，按钮会被压在
    红绿灯上点不到——所以收起态改挂顶栏最左（`components/SidebarToggle.svelte`，
    `floating` 为真时钉在展开态的留白区）。入口三处同一个 `toggleSidebar()`：
    侧栏按钮 / 顶栏按钮 / ⌃⌘S（渲染层兜底 + 「显示」菜单，主进程 `menu:sidebar`）。
  - **顶栏单行 40px**（原 52px）：文件名 / 条数 / 引擎在左，全局动作在右。顶部与侧栏之间
    不再有横向分割线；左栏通顶，红绿灯落在它的留白区里。
  - **暂存移到底栏**（见 §3.4「核对期保存」）：检查器只剩与当前条目 / 队列 / 章节有关
    的内容，卡片式的「保存」区不再出现。

- **回归**：`verify_review_transport`（逐帧 / 倍速连续区间 / 磁吸 / 缩放记忆）、
  `verify_cue_selection`（单击 vs 4px 框选 / ⇧ 连选 / ⌘ 多选）、`verify_review_viewport`
  （切页回来恢复现场）、`verify_cue_clipboard`、`verify_review_defaults`（检查器无
  `.save-dock`、底栏 `.draft-dock` 就位）必须全绿；`tests/test_big_file_budget.py`
  的 `views/ReviewView.svelte` 预算同步下调到 3158。

#### 3.4.11 「三版对照」一张卡与判定结果入视野（2026-11-21，界面重构 Step 3 后续）

> 触发：用户报障——**点完「AI 重新判定」要自己往下滑才看得到判定结果**；同一轮里已经
> 把间距、字号压到极致，再挤没有意义。根因不是"不够紧"，是**一屏里竖着堆了三块几乎
> 相同的文本**：编辑卡（当前稿）、A 卡、B 卡、AI 结果卡，各自还带自己的标题行。

- **改造前的预算**（1360×838，原文模式，`.ins-scroll` 可视 645）：编辑区到判定按钮
  已到 683，**AI 结果卡顶边 676（有「重新判定」按钮时约 690）**，卡底 814 —— 点在
  折叠线以下 217px 处，点完按钮页面不动，看起来像"没反应"。
- **现在的结构**：`SecondOpinionCard` 的外框就是**一张卡**，卡里三行（当前稿 /
  另一引擎 / AI 判定），行头统一为「角色 + 引擎名 + 徽章 + 朗读 + 复制」；
  `ArbitrationCard` 只负责第三行 + 线索 + 判定按钮，类名保留了
  `arb-card / arb-text / arb-badge / arb-actions / arb-run / arb-hint`，既有截图回归
  不用改选择器。整块结论用 2px 强调左线标出，不再套第二圈边框。
- **顺序改成「结果优先」**：AI 块里是 **结果 → 提示 → 线索 → 判定按钮**（原来是
  线索 → 按钮 → 结果，结果永远落在折叠线以下）。判定回来时结果就出现在刚才那个
  按钮的上方，视线不用跳。
- **线索框默认一行 32px**（`rows=1`，聚焦时 `min-height:52px`），「只发文本 · 不进历史」
  与「重置对话」在 `:focus-within` 时才显示。模型名收进 `AI 判定` 的 `title`——348px
  宽的行头塞不下它，硬塞只会被压成「q…」。
- **没有译文轨时不再单占一行**：`导入译文…` 收进整轨区右端（原 `.track-meta.empty`
  那条 24px 的空态行去掉），译文 / 双语两个灰按钮本身就是解释。
  （2026-11-25 Step 4.2.1 起该入口与新状态条一起重排，见 §3.4.22。）
- **兜底**：判定从 running 回到有结果时，结果卡 `scrollIntoView({ block: 'nearest' })`
  一次（不做平滑动画；本来就在视野里就不动）。换句不会触发，避免把面板莫名滚走。
- **改造后**（同样是 1360×838 / 原文 / A+B+AI 结果都在）：三版对照卡 280–631，
  AI 行 459–572、`采用 AI 版` 就在行尾、线索行 597–627，**判定按钮底边 ≤ 645 进视野**
  （种子页没有 AI Key 时这里是一条提示，真机上换成 28px 的「重新判定」，卡底约 640）；
  双语（编辑卡 +112）仍需滚动 ~110px，由上面那条 `scrollIntoView` 兜底。
  只读的「生效参数 / 输出」照旧在滚动区里，不进这条预算（**2026-11-25 Step 4.2 已删除**，
  见 §3.4.21；三版对照因此整体上移）。
- **回归**：`verify_arbitration.mjs`（结果行 / 徽章 / 采用 + 新增几何断言：三行顺序
  与「AI 结果行底边 ≤ `.ins-scroll.clientHeight`」）、
  `verify_arbitration_dialog.mjs`（三行各自的复制、唯一展开入口、追问与清空重判）、
  `verify_review_defaults.mjs`（操作区 `bottom ≤ clientHeight`、检查器内无 `.save-dock`、
  底栏 `.draft-dock` 就位）。

#### 3.4.20 译文轨三态与单句补译（2026-11-25）

> 用户一次报了三件事：① 清理标点后译文区「70 条待更新」，但内容其实没问题；
> ② 双语模式下用「转写选区」补一句，219 条译文被整轨删掉（靠 ⌘Z 救回）；
> ③ 新句只有原文没有译文，逐句精听卡在这里。

- **三态，不许混成一个 stale**：`待译`（`texts[i]` 为空）/ `原文已改`（有译文但
  `base[i] != text[i]`）/ 同步。服务端 `core.i18n.stale_indices(cues, base, texts)`
  跳过空译文，`pending_indices()` 单独数待译；`/api/translations` 回包带 `pending`。
  检查器轨道信息显示 `N 条待译`（accent）与 `M 条原文已改`（warn），都为零才「全部同步」；
  表里空译文显示灰色「待译」，过期译文才是 warn 色。
- **只动句读 = 不过期**：见 §3.4.4。`rebase_punctuation_base()` 的字符集只含清理标点
  会动的那几个 + 空白；加字 / 删字 / 改假名一定仍算改过。恢复草稿时也跑一次，
  老工程打开即归零。
- **局部转写保留译文轨**：`转写选区 / 转重此句` 的 `apply=replace_range` 走
  `Session.replace_review(keep_translations=True)` → `core.i18n.remap_track()`：
  整条相同（起止 + 文本）原样搬；时间重叠的搬译文、**保留旧 base**（显示「原文已改」，
  人能对照）；其余新句留空（待译）；配不上的旧条目丢弃。整片 / 追加转写仍然整轨丢弃
  （时间轴全换了，搬过去只会张冠李戴）。前端在 job 完成时补一次 `loadTranslations()`，
  否则双语行会整体错位一条。
  区间**外**的条目（含用户手插、还没打字的空占位条）在 `kept` 一侧原样保留，
  不参与「整条相同 / 时间重叠」的搬运——它们根本没被这次操作碰到。
- **急救「采纳」必须重拉译文轨（2026-12-11 用户报障）**：`adoptCandidate()` 走
  `apply-range` 时服务端 `replace_review(keep_translations=True)` 会 `remap_track()`
  重排译文，回包 `_snapshot()` 却**不含译文**；旧实现只 `refreshCues()`，于是区间内
  条数一变，双语列就整体错位一条（不报错，只是译文串行）。现在采纳后补一次
  `loadTranslations()`——与「转写选区」同一条教训（见上一条）。采纳本身**不改显示
  模式**：用户看到的「采纳后跳到原文」是插入那一刻的 `setTrackMode('source')`。
  守卫：`tools/shots/verify_bilingual_insert_and_adopt.mjs`（区间外每条译文逐字比对 +
  ⌘Z 一步退回）。
- **单句补译**：检查器译文标签行的「AI 补译 / 重译」→ `POST /api/ai/translate-cue`，
  用**单句判定模型**（本机 LM Studio）只翻这一条，材料是前后各 4 条原文 + 邻居已有译文。
  **结果直接落轨**（2026-12-11 用户要求「不要出现『未保存，采纳』的提示，直接落框……
  效果不好我直接撤销就好了」）：`requestCueTranslation()` 只请求，
  `commitCueTranslation()` 一步走 `updateTranslation()` —— 服务端一步历史、`⌘Z` 可退
  （原来是「待译」的，退回后仍是待译）；不再有「AI 草稿 · 未保存 / 采纳 / 收起」那一行，
  草稿态期间还会把「未保存」条压掉的连带问题一起消失。toast 写明「已补译这一句
  （⌘Z 可撤销）」；失败仍只写 `.edit-hint` 里的原因，不动译文轨。
  - 点之前**原文框有未保存改动 → 先提交原文再请求**：AI 的依据是原文，不落等于翻旧句。
  - 目标框有未保存输入时**直接覆盖**（与「重译」语义一致；⌘Z 退回上一版已保存译文）。
  - 拿到结果后仍复核 `play.selected`：请求期间换片 / 改句就丢弃结果，不落轨也不提示。
  - `cueTranslate.text` / `.model` 保留作返回值与诊断，UI 不再渲染草稿条。
  接口契约在 `ai-proposal.md` §3.7.2。
- **回归**：`tools/shots/verify_bilingual_insert_and_adopt.mjs`（27 条真界面断言：
  「双语」偏写入档、右键添加空字幕不改模式、焦点落在原文框、采纳后段控与偏好不变、
  区间外四条译文逐字不变、⌘Z 一步退回 7 条）、`tools/shots/verify_translation_flow.mjs`
  （27 条真界面断言：两种计数、待译行、标点不过期、真改字过期、补译**直接落框并落轨**、
  无 `.ai-draft`、toast 写明「已补译」、`⌘Z` 一步回到「待译」、请求材料含邻居译文；
  假模型跑在独立进程里，不需要 LM Studio；2026-12-11 同步修好两处过时选择器——
  整轨读数早搬进 `TrackBar` 的「⋯」标题、提交按钮早在 `.dirty-bar .commit`）、
  `desktop/test/translation-status.test.mjs`、
  `desktop/test/translation-base.test.mjs`、`tests/test_i18n.py`、
  `tests/test_server_translations.py`、`tests/test_server_jobs_range.py`、
  `tests/test_ai_translate_cue.py`、`tests/test_server_ai.py`。
- **预算**：stale / pending 纯逻辑搬进 `lib/translationStatus.ts`、rebase 就地更新搬进
  `lib/translationBase.ts`；`store.svelte.ts` 只多两行接线，预算 3255 → 3252。

#### 3.4.21 核对台视觉精修：44px 页边接通 + 检查器去重（2026-11-25，界面重构 Step 4.2）

> 触发：Step 4.1 把 `ReviewView.svelte` 从 2583 行拆到 1769 行之后，核对台第一次可以
> 只改外观而不碰状态机。用户这一轮的要求是「把核对台做成真正的 Cue Script 录音台本」：
> 接通字幕表的 44px 页边、按主次重整右侧检查器、统一波形控制条的钴蓝与白色胶囊、
> 并把外框留白压到最小。**红线 5/6/7/8 一步没动**：单击跳转 vs 4px 框选、
> 进度条 click-to-seek、`duration/69` 步进、50 步统一历史、导出走 `setExport*` 全部原样
> （上述脚本同轮全绿）。

- **页边（44px）真正接进字幕表**：表头与每一行共用 `--cue-margin-w` 一列，右缘一条
  1px `--rule` 竖线；记号与序号都在这一列里，当前句在页边落 2px 朱线、序号转朱。
  - **记号只有三种，且全部来自真实状态**（`lib/reviewMargin.ts`，8 条 `node --test`）：
    `warn` = 这句落在质检队列里且未处理（朱点）；`ok` = 对应的质检项已处理
    （done / skipped，打勾）；`ai` = 这一行已有译文（蓝铅笔）。
  - **优先级 `warn > ok > ai`**：一条字幕只留一个记号，先说「需要人动手」。
  - **蓝铅笔只在「原文」模式下点**：双语 / 译文模式里译文已经摊在表里，再点一遍
    等于给每一行都盖一个章（12 条稿就是 12 个铅笔 = 噪音）。它在原文模式里才是信息：
    不看译文也知道哪些句子已经译过。
  - 质检项按**时间与字幕相交**匹配（`coverage` / `missed` / `nonverbal` 这类
    「那里本来就没有字幕」的项匹配不到任何行，页边自然不画）；队列总数仍由
    「质检待核」页签的计数表达。标记的悬停说明也只写在一处（`cueMarkTitle`）。
  - 当前行 = `play.selected` 或播放头所在的那一块（与表格高亮同口径），
    多选时只有当前行落朱线。
- **表格变成一张台本纸**：`.table-area` 用 `.cue-sheet` 原语（纸白 + 1px `--rule` +
  7px 圆角），左右只留 16px 页边，宽度让给字幕；表头 28px / 11px 标签字，
  时间码 11px mono + `tabular-nums`（Data 档），行分割线用 `--line`，
  列宽 `44 | 84 | 84 | 46 | 1fr | 44`（≤1400 收 78/78/46/40，≤1220 收 72/72/44/34）。
  表头里复用 `.c-text` 的那一格必须回到 11px 标签色（否则继承台本字与正文墨）。
- **检查器按主次重整（`distill`）**：删掉底部「生效参数（设备 / 引擎 / 版本 / 参数）」
  与「输出（文件 / 条数 / 字数）」两段——设备与引擎在底栏、条数与字数在底栏、
  文件名在标题栏，同一组读数出现三次正是这次要去的噪音。留下的三件事：
  **质检速览**（只在有漏检 / 低置信时出现一行）、**当前字幕的来源**（只在导入 /
  恢复草稿时出现）、**任务报告入口**（参数与版本的完整一份在报告里）。
- **页签换成台本的底下划线**：42px、选中 = 深墨 + 2px 蓝铅笔底线（不再涂一层
  `accent-soft`）；计数是等宽数字，不是蓝色徽标。理由：同一屏里 `.seg`
  （原文/译文/双语、产出的分段）已经占用了「白色凸起胶囊」，页签再用第三种选中语法
  会把「哪个控件是分段」搞混。
- **分段控件回到全局语法**：删掉 `CuePane` 里那条 `accent-soft` 覆盖，改用
  `app.css` 的灰槽 + 纯白凸起胶囊 + 深墨文字（DESIGN.md §Segmented control）。
- **复核 / AI 两块的 CTA 改成二级按钮**：`.so-run` / `.arb-run` 原来是通栏的
  蓝底横幅（一屏三条蓝横幅就分不出主操作）。现在纸面 + 发丝线、左对齐；
  一屏唯一的实心蓝仍然是「更新此行」。
- **走带 / 时间轴 / 表格共用 16px 页边**：`.timeline` 内边距 6→2、走带 `padding`
  26→16、表格 `margin` 6→4，外框留白只留一次。走带里的每个控件声明
  `flex: 0 0 auto` + `nowrap`（1080×680 下「全景 / 聚焦 / 跟随中」曾被压成竖排三行）；
  ≤1220px 先把缩放滑杆让出去（± 与倍率读数仍在，滚轮 / 捏合仍可缩放）。
- **播放头浮标不再盖刻度标签**：`paintRuler` 新增可选 `avoid` 区间，
  浮标底下的刻度标签直接不画（原来 4.72s 处会读成「00:04.72005」），
  与「太挤就不画字」同一条纪律。刻度标签字号 12→11px（Data 档）。
- **浮层**：右键菜单 = 原生菜单形状（4px 内边距、28px 行、悬停整行强调色 + 白字、
  右侧说明同色半透明）；「以此句音频新建音色」= 360px 小表（10px 圆角、15/600 标题、
  28px 输入框、取消在左主操作在右）；选区工具条 = 纸白浮条 + popover 阴影
  （不再是铺满一行的蓝底）。
- **顺手修掉一个真 bug**：Step 4.1 把查找栏抽进 `ReviewTable` 时，
  `bind:value={findState.query}` 被写成了单向 `value=`，于是 ⌘F 能打开、能打字，
  但**命中永远是 0**（输入框里的字没有写回状态）。现在输入框走
  `setQuery` / `setReplacement` 两个 setter（`lib/reviewFind.svelte.ts`），
  真实界面已验证：输入「雨」→ 2/2、Enter 跳到第 4 条并高亮。
- **预算**：`ReviewView.svelte` 1769 行（持平，新增逻辑全在 `lib/reviewMargin.ts`）；
  `store.svelte.ts` 3217 未动。
- **回归**：`desktop/test/reviewMargin.test.mjs`（8 条）；`verify_review_transport` /
  `verify_cue_selection` / `verify_review_viewport` / `verify_cue_clipboard` /
  `verify_review_defaults` / `verify_review_overlays`（menu + dialog）/
  `verify_arbitration` / `verify_phase2_shell`（46 条）/ `verify_reshape_flow` 同轮全绿。
  `verify_review_defaults` 里「底栏有暂存入口」那条从 Step 3 起就是红的
  （底栏已改成只读、暂存进了「文件」菜单），本轮把断言改成
  「底栏有只读草稿状态 + 底栏没有按钮」。

#### 3.4.22 译文轨状态条：两行散件并成一行（2026-11-25，界面重构 Step 4.2.1）

> 触发：Step 4.2 验收时用户在核对台右栏指出一处局部凌乱——「原文 | 译文 | 双语」
> 与时间码之间那块**整轨区**：左边一行 `12 条 全部同步`，下一行右端又散着
> `导入译文 / 撤销译文 / 删除译文` 三个裸文本链接，其中「删除译文」还是朱红；
> 两个对齐方向、三个常驻链接和一条危险色，压在单句编辑器正上方，且与下方的
> `#1` 编辑区没有层次。这属于 `impeccable distill` 的「同一块地方说两遍、把低频动作
> 放在常驻位置」，不是功能问题。

- **一条 24px 状态条代替两行**（`components/inspector/TrackBar.svelte`）：
  - **有译文轨**：左 `12 条 · 全部同步`（`12 条` 走 `--ink-2`，状态词各自带色：
    `全部同步` = `--success`、`N 条待译` = `--accent-text`、`M 条原文已改` = `--warn`）；
    **不折行**，两态同时出现时按 `原文已改 → 待译` 顺序拼接，超出省略并靠 `title` 补全。
    右端只在真有缺口时出现一个 `补译` 次级按钮，其余低频动作收进 `⋯`。
  - **没有译文轨**：左 `暂无译文`，右只有一个安静的 `导入译文…` 次级按钮（原来那个
    挤在显示模式行右端的裸链接撤掉，回到「一行一个入口」）。
  - **危险动作只在菜单里**：`导入译文… / 撤销译文 / —发丝线— / 删除译文`；
    朱红不再常驻在单句编辑区上方（DESIGN.md §Inspector「Danger: delete sits alone」）。
- **菜单形状与键盘**：4px 内边距 / 28px 行 / 悬停整行强调色 + 白字（与核对台右键菜单、
  提案菜单同一套）；`aria-haspopup="menu"`、`aria-expanded`，打开即聚焦第一项，
  ↑↓ 走项，`Esc` 关闭并把焦点还给 `⋯`——**`Esc` 在这一层 `stopPropagation`**，
  不会顺手把核对台的选区清掉（红线 6：`Esc` 只清选区，不丢行）。
- **一条发丝线分隔「整轨」与「这一句」**：状态条只留 8px 上边距贴着显示模式行，
  下方 12px 处就是 `.cue-card` 的 1px 上边线；从这一行起才是 `#1` 的时间码与稿纸卡。
  没有新增边框：分隔用的仍是 `.cue-card` 原来那条线，只是上方从 33px 高的两行压到 24px。
- **省下的高度**：显示模式行 28 + 状态条 24 + 发丝线，比改造前（28 + 24 + 17）
  少约 25px；1360×838 下 `.ins-scroll` 的 `scrollHeight == clientHeight`（728），
  「更新此行」与三版对照仍在首屏。
- **预算**：`CuePane.svelte` 748 → 629 行（整轨读数的派生状态与菜单一起搬走），
  新组件 `TrackBar.svelte` 303 行；`ReviewView.svelte` 1769 / `store.svelte.ts` 3217
  一行未动。
- **回归**：`verify_review_defaults`（新增 2 条：状态条单行、`删除译文` 不在常驻区，
  共 20 条）、`verify_translation_flow`（读数选择器改 `.track-bar .tb-status`，
  24 条全绿）、`verify_gap_fill`（页签标签从 Step 3B 起就叫「双语翻译」，
  脚本里的旧名 `翻译` 一并修好，11 条全绿）。

#### 3.4.23 底栏读数项不再复用侧栏的 `.sb-item`（2026-11-25，界面重构 Step 4.3）

> 触发：`verify_settings_layout.mjs` 按「侧栏最后一项」找设置入口，忽然停在
> 「设置页没有打开」。根因不在设置页：底栏 `StatusBar` 的每个读数 `<span>` 也叫
> `.sb-item`，于是 `document.querySelectorAll('.sb-item')` 末尾拿到的是底栏的
> 「Anime Whisper」引擎读数，点它当然没反应。

- 底栏读数项改名 `.st-item`（分辨率 / 帧率那项是 `.st-item.st-spec`），
  `.sb-item` 从此专属于侧栏导航。选择器的歧义消失，任何「按类名数导航项」的脚本
  都不会再被底栏读数污染。
- 同类检查仍然有效：`verify_phase2_shell`（侧栏 232/52、四段分组、激活态）、
  `verify_settings_layout`（三种窗口下四页不越界 / 不重叠 / 不截断）。

#### 3.4.24 色板重写与表面语法（2026-11-26，界面重构 Step 7 / 三修）

> **2026-11-26 第三次修正覆盖此节暗色与蓝色部分**，见 §3.4.25。本节保留 Step 7 的
> 分层思路（四档 + 白底三类对象），但**具体色值与凹陷方向已被三修替换**。

- **暗色是「剪辑台的碳灰阶梯」，不是把浅色反过来**：
  `--stage-bg #0C0C0E`（画面房间）→ `--canvas #161618`（工作区）→
  `--paper #1D1D1F`（侧栏 / 标题栏 / 底栏 / 检查器）→ `--surface #242427`
  （面板 / 台本表）→ `--raise #313135`（按钮 / 浮层，悬停 `#3A3A3F`）。
  相邻阶差 ~8–13 色阶。**全部是中性色**（R=G，B 只多一点），不再有一丝青灰。
- **凹陷填充 `--well`：两个房间都往「里」走**（三修的核心）：
  浅色 `#F2F2F7`（比纸白暗一档），暗色 `#121214`（比 `--canvas` 再暗一档），
  暗色配一条 `rgba(255,255,255,0.07)` 极细边。**绝不再往白里提亮**——
  提亮会把输入框 / 滑块底槽 / 标签槽读成「浮在表面」，那正是用户报的「泛白青灰雾感」。
- **`--bg-inspector` 是独立的一档**：浅色 `#F7F8F9`、暗色 `#1F2226`。三块并排
  （侧栏 / 工作区 / 检查器）时每两块之间都有可读明度差，靠明度分区而不是靠描边。
- **白底只允许出现在台本纸 / 浮层 / 输入框**：页内分区一律「标题 + 发丝线」或 well。
  选项块（导出形式 / 字幕样式 / 码率 / 引擎行 / 外观卡）一层填充、无边框，
  选中加 `--accent-line` 细须 + `--accent-soft`；输入框无边框、聚焦才升白 + 蓝须。
- **核对台是三块不同明度的面**：舞台（`--stage-bg`）→ 走带 + 时间轴坞（`--paper`）→
  台本表（`--surface`）。`.review` 负责坞底、`.stage` 负责房间，表格仍是 `.cue-sheet` 原语
  （台本表落 `--surface` 而不是 `--raise`：`--raise` 是按钮/浮层那一档）。
- **单栏页面居中**：`--measure-page: 1040px`（导入页例外 `--measure-card: 760px`），
  导入 / 导出 / 提示词库 / 设置 / 任务详报统一 `justify-content: center`；
  转写页正文 1120 居中且页头同左缘；AI 三页是满屏网格（表格通栏，页标题行 24px 页边）。
- **守卫**：`tests/test_big_file_budget.py`（ReviewView 1764 / store 3217）、
  `desktop/test/theme-preview.test.mjs`（缩略图与 app.css 逐项对账）、
  `tools/shots/verify_phase2_shell.mjs`（明暗两套对比度 + 舞台几何）。
  紧凑模式的 `.player / .table-area / .transport` 规则已从父组件搬回各自的组件
  （Svelte 的 scoped 样式跨不过组件边界，写在父组件里等于没写）。

#### 3.4.25 三修：纯中性炭黑 + 下沉暗槽 + 皇家钴蓝（2026-11-26）

用户在 `KikuSub-Next.app` 上第三次实测后指出三条：暗色「泛白青灰雾感」、
蓝色「老式网页蓝」、导入页「白底堆四条灰砖」。这一节把前两条的结论冻住；
第三条的页面规则见 §3.4.26。

- **暗色 = 纯中性炭黑阶梯 + 下沉暗槽**：上一版的 `#1A1C1F → #24272B → #2C3136`
  整体偏青灰，凹槽又「提亮 6.5% 白」，于是里外都是亮的、看不出层次。现在
  `--stage #0C0C0E / --canvas #161618 / --paper #1D1D1F / --surface #242427 /
  --raise #313135`（悬停 `#3A3A3F`，一道 `#0E0E10` 暗缝 + 一道
  `inset 0 1px 0 rgba(255,255,255,0.06)` 顶边高光），`--well #121214` + 7% 白细边。
- **蓝色换成 Studio 皇家钴蓝**：暗色主填充 `#3467EB`（白字 4.90:1）、文字态
  `#6B96FF`（铬件 5.96:1）、选中微底 `rgba(52,103,235,0.16)`；浅色主填充 `#295CE6`
  （白字 5.57:1）、文字态 `#2453D4`（纸白 6.44:1 / 铬件 5.91:1）、微底
  `rgba(41,92,230,0.08)`。**悬停取了 `#3B6DEE` 而不是需求里的 `#4274F2`**：
  后者配白字只有 4.19:1，压 4 个色阶肉眼不可分辨却把白字拉回 4.56:1。
- **浅色中性底去冷青**：`--canvas #FFFFFF`、`--paper #F5F5F7`（三修前 `#F0F2F4`，
  偏蓝的工业灰）、`--bg-inspector #FBFBFD`（前 `#F7F8F9`）、`--well #F2F2F7`；
  所有 `rgba(21,25,28,…)` / `rgba(15,23,30,…)` / `rgba(236,232,223,…)` 一次性换成
  中性 `rgba(0,0,0,…)` / `rgba(255,255,255,…)`——青灰味主要来自这些带蓝的灰。
- **双层令牌**：新增 `--surface`（面板 / 台本表）、`--well-line`（凹槽细边）、
  `--well-focus`（聚焦升一档，不再升到按钮那档）、`--raise-hover` / `--raise-bevel` /
  `--raise-seam`（暗色的顶边高光与暗缝）。浅色块必须同时声明它们
  （`--raise-hover: #FFFFFF`、`--raise-bevel: none`），否则回落到暗色值。
- **守卫**（都是断言，不是靠肉眼）：`verify_phase2_shell.mjs` 新增五条
  亮度**方向**断言——亮色 well 比台面/铬件暗、亮色抬升层不比台面暗、
  暗色 well 沉在画布与铬件以下、暗色 `--raise` 与 `--surface` 都比 `--canvas` 亮、
  暗色主按钮悬停底配白字 ≥4.5:1。这样「把凹槽提亮」这类回归下次会直接红。
  `desktop/test/theme-preview.test.mjs` 的 `card` 对账从 `--raise` 改读 `--surface`
  （缩略图里那张小卡是台本纸，不是浮层按钮）。

#### 3.4.27 遮罩与浮层的层语义收口（2026-11-26 封板）

第一阶段封板前把「谁压谁」这件事收敛成**六个令牌**，组件里不再出现自写 rgba：

- **两个中性遮罩**：`--scrim`（弹整窗模态：快捷键表、通用确认浮层、退出面板、检查器遮罩；
  浅 `rgba(0,0,0,0.22)` / 暗 `rgba(0,0,0,0.46)`）与 `--scrim-soft`（弹出 360px 小表：
  朗读音色；浅 `0.14` / 暗 `0.34`）。暗色的遮罩必须更重——底色已近纯黑，
  `0.22` 几乎压不动，`0.46` 才把画布压到 `--stage` 那一档，`--raise` 的卡片才跳出来。
  遮罩**不承担颜色语义**，不许带蓝味（旧的 `rgba(13,20,36,…)` 已全部删掉）。
- **浮层卡片统一 `--raise`**：`ReviewVoiceDialog` / `PunctCleanPanel` / `EngineSwitch` /
  `DualView` 菜单 / `ai-workbench` 菜单原来读 `--surface` 或 `--bg-content`，都低一档，
  暗色下和身后的面板分不开。
- **`--bg-content` 已从组件里清零**：它是「按钮/浮层」的别名，被当成"通用的内容底色"
  用在输入框、表头、键帽上。现在按角色归位——输入框/文本域 `--well` + `--well-line`
  （聚焦 `--well-focus`）、键帽 `--well`、sticky 表头 `--canvas`、分段拇指 `--seg-thumb`、
  区块 `--surface`。令牌本身留在 `app.css` 作为浮层别名，但组件不再直接引用。

#### 3.4.26 导入页：一块台本纸 + 两条发丝线分区（2026-11-26）

> **2026-11-26 第二阶段 Batch 1 撤销了本节的三条**：「继续卡优先」「换片提示」「顺序
> 继续卡 → 最近打开 → 导出文件夹」。现行口径见 §3.4.28。本节仍然有效的结论只有两条：
> **页内分区不再用同色灰砖容器**（标题 + 发丝线 + 落在台面上的行）、
> **不再有五个大药丸的 dropstrip**。下面保留当时的记录，不再作为实现依据。

用户第三次报障的第三条：**有片时导入页中间那条「换一个片子：拖进来，或按 ⌘O」全宽灰条
+ 5 个大药丸**，与继续卡右侧的「换片…」功能完全重复，还把整页压成「白底上硬堆四条灰砖」。

- **删掉整条 dropstrip 与五个 `.mkv/.mp4/.mov/.srt/.vtt` 药丸**（标记与样式一起删，
  不留死样式）。换片仍有三条路径：卡内「换片…」按钮、整窗口拖放、`⌘O`。
- **只保留一句 12px 纯文本提示**（`.drop-hint`，`--ink-3`，位于继续卡下方 8px）：
  「可随时拖入 .mkv / .mp4 / .mov / .srt / .vtt 替换片源，或按 ⌘O 选择。」
  它**不是控件**，没有底色、没有描边、没有药丸。
- **视觉焦点只剩两处**：继续当前工程卡是本页**唯一一块台本纸**
  （`--surface` + 1px `--rule`，因为它承载「上次干到哪」+ 唯一主按钮）；
  「最近打开」与「导出文件夹」退成**标题 + 发丝线 + 落在台面上的行**，
  不再是同色的灰色横条容器。缩略图仍占一个 `--well`（那里真的该有底色：它是张封面）。
- **顺序**：继续卡 → 换片提示 → 最近打开 → 导出文件夹 → 播放能力脚注。
  「最近打开」上提，是因为它才是回来之后的第二问（「换哪一部」）；
  导出文件夹是辅助信息，落到下面。播放能力说明（MKV/HEVC 代理）下沉到页脚。
- **无片时不变**：仍是一整块虚线的拖入区，五个扩展名在它的副标题里。

#### 3.4.28 导入页第二阶段：大拖放区回到主视觉（2026-11-26，Batch 1）

用户拿老版 `KikuSub.app` 与本版 `KikuSub-Next.app` 的导入页并排对比后拍板：**导入页的核心心智
只有「拖入新片源或字幕」**。第一阶段为「已有工程」加的「继续核对 `⌘3` / 换片…」卡把主视觉挤掉了，
撤销；要接着干上一部，点「最近打开」里的那一条，或直接 `⌘3` 去核对台。

- **删除 `.resume` 整张卡与 `.drop-hint` 那行替换提示**（标记与样式一起删，不留死样式，
  `setView` 依赖一并移除）。导入页不再根据「有没有打开的工程」分叉。
- **大虚线拖放区是唯一主视觉**：`--accent-line` 1.5px 虚线 + `--rad-panel` + 48px 上下内边距；
  里面是 `.dz-ico`（40px、`--accent-soft` 底、`--accent-text` 图标）、15px 标题
  「拖入视频或字幕」、五个扩展名 chip。**有片时形态不变**——它是老版留下的标志性主视觉，
  也是本页唯一的主操作（点击打开 `⌘O` 同一路径）。
- **顺序**：① 拖放区 → ② MKV/HEVC 代理说明（紧跟其后 12px，`--ink-3`，11px）→
  ③ 导出文件夹（标题 + 发丝线 + 台面行；`--well` 只给 28px 图标）→
  ④ 最近打开（标题 + 发丝线，右侧列表 / 网格切换；缩略图占 `--well`）。
  导出文件夹回到最近打开之前：它是「上次的稿在哪」的直接答案。
- **视觉语言仍是第一阶段那套令牌**：不退回老版发青的旧蓝，不新增 rgba。
  扩展名 chip 走 Data 档（`--font-mono` 12px + `--fill` 底 + `--rad-control`）。
- **按钮不带尾部 `…`**：`导入原文…` → `导入原文`。本页也再没有第二个弹窗 / 继续入口，
  所以整页不留任何省略号（用户口径：即使是打开对话框的次级入口也不加）。
- **无回归**：`verify_*.mjs` 与 `desktop/test/` 里没有断言这张卡（2026-11-26 全仓核查）。
  像素基线 `docs/images/shots/baseline/import-1360x838.png` 需在用户确认截图后重拍，
  重拍前 `capture_matrix --compare` 的 import 一张必然为红，属预期差。

#### 3.4.29 时间轴体检、校对断点、波形右键合并与拖动防碰撞（2026-11-27）

> 触发：专业字幕组交片前还要查「观众能不能看清、播放器会不会闪」；长片校对要分几次，
> 「记住上次播放头」会把进度带回到最后乱点的地方；波形上 ⌘ 多选后右键没有「合并」；
> 拖动字幕条会跨过邻句，把时间轴拖乱。

##### 时间轴物理可读性 QA（同一块「质检待核」面板）

- **两个来源，一块面板**：`QaPanel` 顶部新增「听写质检 / 时间轴体检」两个页签
  （`localStorage['kikusub.qaSource']` 记住）。听写质检仍读服务端队列；时间轴体检
  **从当前字幕表实时派生**（`lib/timelineQa.ts`，纯函数），问题修好就自动消失，
  不落盘、不进历史、不新增独立主页面。
- **三类判定与阈值**（2026-11-27 直接按 MontageSubs 官方标准定死，**不再做片源调参**；
  超过「推荐上限」才报，避免每句都报）：

  | 语种 | 计数 | 阅读速度（warn / error） | 最短 | 最长 |
  | --- | --- | --- | --- | --- |
  | 中文 | 汉字 1、拉丁词 2.5、数字 0.5、非 ASCII 标点与空白 0 | 12 / 15 字/秒 | 0.7s | 7s |
  | 日文 | 同上 | 4 / 5（`cps` 官方值，error 按 ×1.25） | 0.5s | 7s |
  | 英文 | 码点字符数（`metric: plain`） | 20 / 25 | 0.7s | 7s |

  - **计数口径**照抄 `MontageSubs/subtitle-translator`
    `app/src/lib/subtitle/common/lineMetrics.ts` 的 `scanWeights` / `evaluateReadingSpeed`：
    拉丁词 2.5、数字 0.5、非 ASCII **字母数字**才计 1（`、` `…` `「` 计 0）、
    撇号 U+0027 / U+2019 仅在词内时黏住词、按**码点**遍历、`{\...}` 覆盖标签与
    `<i>/<b>/<u>` 先剥、分母下限 1ms、判定**严格大于**（`cps > profile.cps`）。
  - **阈值依据**：中文 12–15 来自 `MontageSubs/subtitle-infra` README
    「人眼扫描字幕的速度是有限的（通常约 12–15 字符/秒）」；日文 4 / 英文 20 来自
    `subtitle-translator` 的 `readingProfiles.ts`（`ja: { cps: 4 }`、`en: { cps: 20 }`）。
    error 档统一 `round(cps * 1.25)`，与中文区间两端（12→15）同比例。
  - **刻意不采用**：ST 的 `GAP_THRESHOLD_MS = 200` / `MAX_OVERLAP_MS = 1000`
    （`sentence/timing.ts`）是**句子归并**阈值而非判废线，拿来当 QA 线会把正常呼吸全报成问题；
    ST 也没有最短 / 最长时长规范（只有 mkv 解析的 `MIN_CUE_MS = 1`），故时长沿用 Netflix 口径。
  - 间隙按 **2 帧**换算（24fps → 83ms、25 → 80、30 → 67）；**0ms 无缝衔接合法**，
    只有 `0 < gap < 2 帧` 才报；任何正重叠都是 error。
- **双语同一块**：同 `(start, end)` 的多行聚成一块，时长类只报一次；阅读速度**逐行
  按各自语言算、取最紧的那一行**（只算日文会让中文译文超速永远看不见）。
- **定位**：点条目 `jumpToCue()`（选行 + seek，不改缩放）；碰撞 / 间隙取后一条。
- **一键对齐**：间隙把前一条 out 点延到后一条 in 点（后一条完全不动）；碰撞优先收
  前一条 out 点，收完不足 200ms 则改为推后一条 in 点；两边都收不动时返回 null、
  只提示手动拖。提交走 `applyCueTimes(changes, '对齐时间轴：…')` → 整表一次
  `POST /api/cues`，**一步 ⌘Z**；拖动预览与落盘用同一个 `planTimelineFix()` 结果。
- **阈值透明**：空态里直接写出当前档位（中文 ≤12 / 日文 ≤4 / 英文 ≤20 与各自 error 线、
  最短 / 最长 / 间隙毫秒）；改阈值先改 `LANG_PROFILES` 与 `timelineQa.test.mjs`
  （`LANG_TARGETS` 已删除：它曾是 9/4/17，与报警线对不上，等于两套标准）。
- **回归**：`desktop/test/timelineQa.test.mjs`（19 条）、
  `tools/shots/verify_review_2026_11_27.mjs`（真实界面：计数 / 筛选 / 定位 / 贴齐 / ⌘Z）。

##### 校对断点 / 进度书签（全片唯一的水位线）

- **语义**：像校对员停笔时把一支蓝铅笔横压在台本某一行下面。全片只有**一条**水位线，
  和章节 / 时刻点（多点索引）不是一回事，所以不并进章节列表。
- **数据**：`{time, cue_index, cue_start, cue_end, text, at}`。`time` 是 seek 的准绳，
  后四项是当时那一句的身份快照；服务端 `core/review_bookmark.py` 按
  「媒体路径 + 大小 + mtime」指纹落盘到 `{output_dir}/bookmarks/…bookmark.json`（原子写、
  写不进去不挡编辑）。同名片源换版本 / 同名不同目录不会串台。
- **就近落回**（`lib/reviewBookmark.ts`）：① 下标还在且起止差 ≤0.6s（或原文相同）→ 用下标；
  ② 否则时间码落在哪一句 → 用那一句；③ 都不行 → 起点最近的一句兜底。所以中间删一句、
  切一刀，断点也不会「莫名丢失」。
- **⌘B 标记 / 更新（2026-12-08 修语义）**：**光标在哪，断点就在哪**。
  - 播放头落在某句里 → 标到那一句；
  - 播放头落在两句之间的**空隙** → 标到「起点在它之前、离它最近」的那一句（刚看完那句），
    **不再无脑 +1**；
  - 断点已经在那里 → 什么都不改，只提示「已在此」；
  - 没有字幕 → 标播放头。`⇧⌘B`（`review.gotoBookmark`）一键跳回。
  - **推进**是独立动作：`⌥⌘B`（`review.advanceBookmark`）或 **Shift 点铅笔**，严格「断点 +1」，
    **与光标无关**（推进若也看光标，推进一次后断点已前移、光标没动，再点就会跳回去）。
  - 旧实现在空隙里点一下就 +1、连续点还会在两句之间来回横跳，根因是只判断「断点是否在当前
    选中句上」；纯计算与 10 条回归在 `lib/reviewBookmarkPlan.ts`。
- **统一历史**：断点进 `Session.history`（`HistoryState.bookmark`）。标记 / 推进 / 清除
  各是一步，`⌘Z` 能退回上一处；`_apply_state` 同时把边车写回磁盘，撤销后重启看到的
  是撤销后的状态。
- **界面（零占用）**：未设置时表格表头只有一枚 24px 铅笔按钮；设置后是
  「第 N 句 · 00:01.200」徽章（点 = 跳回，× = 清除），对应行下沿一道 2px `--accent`
  蓝铅笔线（不是第二个选中态，不加底色），波形刻度条下沿一枚 2×6px 小记号
  （`pointer-events:none`，不吃刻度擦洗）。清除按钮的 label 写「清除校对断点」。
- **导入页续接**：`localStorage['kikusub.reviewBookmarks']`（最近 50 部，LRU）只是
  **只读摘要**，由核对台把服务端权威值同步进去；「最近打开」每一行的元信息后面显示
  「上次校对到第 520 句 · 00:47:11.640」。不为了这一行去请求服务端，也不复活
  §3.4.28 删掉的「继续当前工程」卡。
- **回归**：`desktop/test/reviewBookmark.test.mjs`（7 条）、`tests/test_review_bookmark.py`
  （纯函数 + 一步历史 + 撤销写盘 + 重启恢复 + 换片清空）、`verify_review_2026_11_27.mjs`。

##### 指针焦点让位：编辑后点波形，空格立刻播（2026-12-08）

> 触发：在「当前条目」改完一句原文，直接用鼠标点波形想接着用空格播/暂停——
> 空格却把字打进了字幕框。

- **根因不是空格动作失效**：`review.togglePlay` 本来就没有 `allowInTyping`，快捷键解析
  按设计让位给文本输入；而鼠标点在 `<canvas>` 上不会让 `<textarea>` 失焦，浏览器仍认为
  用户在打字。所以修法是**指针动作负责移走焦点**，不是让空格无视文本框（那会让打字时
  误触播放）。
- **触发点只有三处画布**：波形主体（含底部字幕轨道）、顶部刻度/播放头擦洗区、
  视频进度条。三处在 `pointerdown` 的最前面调同一行
  `takeCanvasFocus(e, document.activeElement, flushCueDraftForCanvas)`——判定是纯函数
  `lib/reviewFocus.ts`（`isTextEntryElement` / `shouldFlushOnCanvasPointer`），接线在
  `ReviewView.svelte` 的 `canvasFocus()`。
- **先提交、后失焦，但不 await**：`flushCueDraft()` 发起 PATCH 后立刻 `blur()` 并返回，
  原来的 seek / 选句同步执行——等待网络回来的那几帧会把 pointerup/click 吞掉，用户看到
  的是「点波形没反应」。`blur()` 还会同步触发 textarea 自己的 `onblur={commit}`，两条
  路径按「文本是否变化」短路；`CuePane.commitSource` 用 `id:text` 锁住同一份草稿，
  回包前不重复提交，保证**一次编辑 = 一步历史**。
- **不许扩大范围**：不使用全局 `window.blur()`，不监听全站 `pointerdown`。点在浮层里的
  输入框（选区悬浮条、查找框）上时 `takeCanvasFocus` 直接返回 false——那属于编辑动作
  本身，抢焦点会让刚点的输入框立刻失焦；检查器内部「换到另一个输入框」仍走原生 blur
  提交语义。
- **不改变既有契约**：4px 单击/框选阈值、拖动选择、字幕轨道命中优先级、`pending` →
  `select` 升级都在原处，指针动作的顺序只是「先让位，再判定」。
- **回归**：`desktop/test/reviewFocus.test.mjs`（4 条纯判定）、
  `tools/shots/verify_review_cue_flags.mjs` 的 A 段（真实界面：焦点在文本框 → 点波形
  → 播放头跳转 + 文本已提交且没多出空格 + 空格能播/暂停）。

##### 校对断点徽章：跳回 / 更新 / 清除三个独立动作（2026-12-08 改）

> 触发：用户报「已经有断点了，再点铅笔又回到旧点」——那正是旧徽章同时承担跳回与
> 更新造成的。

- **分工固定**（`lib/reviewBookmarkActions.ts` 算动作与文案，组件只渲染）：
  - **徽章本体**「第 N 句 · 时间码」= **跳回**（`gotoBookmark()`，⇧⌘B）；
  - **铅笔**（紧跟徽章）= **设置 / 更新 / 推进**（`markBookmark()`，⌘B）；
  - **×** = 清除（`clearBookmark()`）。
- **铅笔文案随真实动作变**：无断点 → 「标记校对断点」；断点在别的句子上 →
  「更新校对断点到当前句（覆盖旧水位线）」；断点就在当前句 → 「推进校对断点到下一句」。
  徽章的 `aria-label` **永远是「跳回校对断点：…」**，绝不自称更新。
- **句号按当前表就近解析**：徽章调用 `bookmarkLabel(bookmark, undefined, app.cues)`，
  显示的句号与「跳回会落在哪一句」是同一份 `resolveBookmarkIndex()` 结果。中间删过
  一句之后，快照里的 `cue_index` 只是当时的身份，界面不能照抄它。
- **语义与历史不变**：仍然是全片唯一一条水位线；标记 / 推进 / 清除各一步 ⌘Z，
  撤销后边车同步写回磁盘；点铅笔前仍先 `flushCueDraft()`，水位线不会绑到旧文本上。
- **回归**：`desktop/test/reviewBookmarkActions.test.mjs`（7 条）、
  `verify_review_cue_flags.mjs` 的 B 段（真实界面：标记 → 换句 → 点徽章跳回 →
  铅笔更新 → × 清除）。

##### 疑难句标记与音频片段导出（2026-12-08）

> 触发：专业字幕组交片前会有一批「这句先用近似文本占位、之后要回听」的句子。
> 现有质检待核 / 双引擎差异 / 校对断点都不是这种**人工回顾待办**。

- **语义固定**：`uncertain` 是用户自己按下的「待回听 / 低把握」。它**不改字幕文本**、
  不宣称识别置信度、不自动重转，也不与质检队列混用。页边记号与质检的三枚记号
  （朱点待核 / 打勾已核 / 蓝铅笔有译文）并存，是「我自己的待办」那一层。
- **数据与身份**：`SubtitleCue.id` 是稳定身份（`core/review_flags.py` 按
  「起止毫秒 + 归一化文本」算确定性 id；同内容重复条目加盐）。旧数据没有 id 时由
  `assign_missing_ids` 补号，所以同一份 SRT 读两次得到同一组 id。标记存
  `{id, start, end, text, at}`，`id` 是主身份、后三项只在「整表被外部替换、id 全换」
  时做一次唯一匹配的兜底。
- **继承规则**：

  | 编辑 | 标记怎么走 |
  | --- | --- |
  | 改文字 / 改时间（id 不变） | 保留，锚点文本与时间刷新 |
  | 切成两句 | **两句都继承**（疑点静默丢失比多标一句更糟） |
  | 合并多句（任一有标记） | 合并后的句子保留标记（只留一条） |
  | 删除标记句 | 标记随之消失 |
  | 整表替换（导入 / 整片重转） | 只在 id 或「唯一锚点」能匹配时保留，否则清除 |
  | 撤销 / 重做 / 历史跳转 | 随历史快照一起回滚 |

- **历史只有一条线**：`HistoryState.uncertain` 与 cues 在**同一份** `WorkspaceState`
  里，标记 / 取消各是一步 ⌘Z。禁止给标记单独建撤销栈，也禁止只写 `localStorage`
  （那样跨重开与撤销都不可靠）。
- **落盘**：`{output_dir}/bookmarks/{stem}.{路径+大小+mtime 指纹}.uncertain.json`，
  原子写；与断点同一套指纹，同名换版本 / 同名不同目录都不串台。写不进去不挡编辑。
- **API**：`GET/POST/PUT /api/cues/uncertain`（`index` 或 `cue_id` 二选一；
  `on` 省略 = 切换；PUT 按 id 整组替换）。快照（`_snapshot`）总是带 `uncertain`。
- **界面（2026-12-08 全部改为零高度，用户否掉了常驻横条）**：
  - **禁止**再出现「表格上方常驻一条 26px 疑难筛选条」或「检查器里常驻一行全片疑难计数 /
    导出片段」——疑难是低频个人待办，长期吃纵向空间等于少一整行字幕（1360×838 实测）。
  - 表头左起是 `components/review/UncertainCueBar.svelte`，右边紧跟校对断点徽章
    （`ReviewBookmarkChip.svelte`），两者在同一个 `.hdr-tools` flex 簇里**并排**：
    - 0 条标记 → 疑难胶囊**什么都不渲染**（不是灰态、不是占位）；
    - 有标记、未筛选 → 一枚「⚑ N」胶囊，点它进入筛选；
    - 筛选态 → 同一位置换成「k/N ‹ › ✕」，`‹/›` 走 `stepFlag()`、`✕` 清空全部标记。
  - **2026-12-08 修 bug（表头叠字）**：断点徽章原本写的是
    `position:absolute; right:52px`，完全脱离 `.hdr-tools` 的 flex 流——父级只量到疑难
    胶囊的宽度、徽章又钉在同一个右缘上，两者直接**叠在一起**（用户截图里旗标、铅笔
    「2/2」糊成一团）。规矩：**表头簇的定位只归 `.hdr-tools` 管，子组件一律在流内**
    （`position:relative; flex:0 0 auto`），谁也不要自己 `right:` 到父级坐标上。
  - 表格页边（`--cue-margin-w`，46px）现在是**三格固定排布**：质检记号（12px）→ 句号
    → 疑难小旗（10px 格，**永远占位**）。2026-12-08 修的两个 bug：
    ① 小旗原本绝对定位在页边左缘，正好压住质检记号（朱点 / 打勾 / 铅笔），两种记号
    同时存在时糊成一团；② 小旗原本只在有标记时插进 flex 流，会把那一行的句号挤左
    14px，整张表的句号列歪成锯齿。现在小旗是固定 10px 的一格，没标记时只是没有图形。
  - 疑难标记的**入口收敛为三处等价**（2026-12-08 用户要求「不能只有右侧那面旗」）：
    检查器时间码行的旗标（`aria-pressed` 同步）、**表格行右键**、**波形字幕条右键**
    （两者共用 `ReviewContextMenu`），外加表格行悬停时的行内小旗。
  - 另外还有表格行悬停时的 `.row-flag-btn`（已标记时常亮朱色）与
    `⌥⌘U` 快捷键。
- **筛选是视图投影**（`lib/reviewFlagTable.ts`）：筛掉的是**渲染行**，不是字幕表。
  行号仍取 `app.cues` 的真实下标（表格用 `view.rowIndices[k]`，不再自己按
  `rowStart + k` 推算——否则筛选后行号整体错位）。关闭筛选即回全量列表，标记不受影响，
  筛选开关也不进历史（`lib/reviewFlags.svelte.ts` 的 `flagFilter`）。
- **筛选进出必须重新定位（2026-12-09 修用户报障）**：报障原话是「点黄色铅笔退出疑难句
  状态，就回不到原本那个字幕条了，默认从第一条字幕开始」，以及「退出后哪怕在时间波形上
  点刚刚那个字幕条，底部字幕也不跳转，必须先点旁边那条再点回来」。
  - **根因两层**，都在「行号投影换血」：
    1. 筛选开 / 关把表格的**行号映射整个换掉**，退出后 `scrollTop` 还停在筛选列表的
       位置，没有任何人重新定位——看到的就是顶部第 1 条；
    2. 视图的 `lastRevealed` 去重锚点还记着旧投影下的那一句，之后播放头落到同一句时
       `first === lastRevealed` 直接 return，滚动被静默吞掉，于是「必须先点旁边一条
       再点回来」。
  - **修法**：`refocusAfterFlagFilter()`（`lib/reviewFlags.svelte.ts`）在筛选切换后把
    当前句重新选中并 `play.selectNonce += 1`；进筛选时钉住「原来那一句」
    （`enableFlagFilter()` 写 `pinnedCue`），**退出筛选才消费**——否则退出时拿到的是
    筛选态里那个最近标记句，回不到原句。视图的 `$effect` 同时作废 `lastRevealed`。
  - **滚动行号必须换算**：`revealRow(i)` 里的 `i` 是真实下标，筛选态要经
    `scrollRowFor(rows, i, rows.filtered)` 换成投影里的行位置再乘行高。判据读
    `rows.filtered` 而**不是** `flagFilter.only`：一条标记都没有时投影会退回全量，
    用错会把列表滚到空处。目标句没被标记时落到行号最近的那条标记句。
  - **筛选态不改选中行**：播放头落在一条没被标记的字幕上时，`cueIndex` 的 effect 只把
    列表滚到最近的标记句，**不**把 `play.selected` 拖到看不见的行上——那会把
    「退出筛选回不到原句」换成另一个版本。
  - 回归：`desktop/test/reviewFlagScroll.test.mjs`（6 条）、
    `tools/shots/verify_cue_add_and_flag_return.mjs` 的 B 段（真实界面：深度位置 →
    进筛选 → 退出 → 回到原句且真实滚到位 → 波形点击同一条仍能跟随）。
- **快捷键**：`⌥⌘U` 标记/取消当前句、`⌥⌘↑` / `⌥⌘↓` 上/下一条疑难句（环形跳转）。
- **音频片段导出**（`core/audio_clip.py` + `server/routes_audio_clip.py`）——
  **对任意字幕可用，与是否疑难标记无关**（它只是最常用在疑难句上）：
  - **2026-12-08 入口重做**：原来只有检查器操作行里一枚**没有文案的喇叭图标**，和右边
    TTS 的喇叭同形，用户报「找不到导出按钮」。现在是三处等价入口：
    ① 检查器操作行里写着 **`导出`** 的按钮（`data-export-clip`，导出中显示「导出中」+ 转圈）；
    ② 表格行悬停时的 `.row-clip-btn`（导出图标）；
    ③ 表格行 / 波形字幕条右键菜单的「导出这句音频片段」（`data-ctx-clip`）。
    三者都调 `lib/audioClip.svelte.ts` 的 `exportCueAudioClip()`，行为完全一致；
    导出中三处一起禁用（`clipBusy.index >= 0`）。**仍然不是**一条常驻结果卡片；
  - 导出成功用**一次性 toast** 回报「第 N 句 · 文件名 · 时长」，toast 上带「在访达中显示」
    （`lib/toast.ts` 的动作态，6 秒后自动消失）；**禁止**在检查器里留下常驻的「已导出 …wav」块；
  - 范围 = 该句 `start–end`，前后各留 **0.5s**（可调 0–5s），加完留白**再夹一次**到
    `[0, media.duration]`；`0 ≤ start < end ≤ duration` 先校验，短于 0.05s / 超过 30 分钟
    / 无音轨都返回可读中文错误；
  - 输出**无损 PCM WAV**，保留源采样率与声道（`-vn -map 0:a:0 -acodec pcm_s16le`），
    不做格式面板；
  - 保存位置来自**原生保存对话框**（`window.kikusub.pickSavePath`，主进程
    `pickSavePath()`），默认上次用过的目录，其次音乐文件夹——**绝不默认写进不可见
    缓存目录**；CLI 不传位置时落 `{output_dir}/clips/`；
  - 同名文件自动编号（`name (2).wav`），绝不覆盖；写 `*.part.wav` 再原子 rename，
    任何失败路径都删掉半成品；
  - ffmpeg / ffprobe 一律走 `core.paths.ffmpeg_bin()` / `ffprobe_bin()` 与
    `core.procutil.run_command()`（红线 3）；
  - 导出不进历史（导出不是编辑），也**不自动上传任何地方**；元数据批量打包首版不做。
- **回归**：`tests/test_review_flags.py`（25 条）、`tests/test_audio_clip.py`（17 条，
  含真实 ffmpeg 抽取的采样率/声道/时长与半成品清理）、`desktop/test/reviewFlags.test.mjs`
  （11 条）、`desktop/test/reviewFlagTable.test.mjs`、`verify_review_cue_flags.mjs` 的
  C 段（真实界面：标记 → 计数 → 小旗 → 只看疑难 → 行号仍是真实下标 → 上下一条环形
  → 取消）。

##### 劣质音频急救（2026-12-09）

> 触发：近处/远处两个说话人本来就录在**左右不同声道**里（实测 L/R 相关性低到 0.17），
> 而现状把立体声压成单声道再送模，空间线索在进缓存前就销毁了；加上全局峰值归一化
> 被最响的一口大喘气锁死，中间的远处台词永远提不上来。

- **只做声道 + DSP，不引入任何模型**：DeepFilterNet / MossFormer2 / SAM-Audio / Sidon
  全部搁置。现有证据表明瓶颈是声道与电平，不是分离能力。
- **生成与写入彻底分离**（最重要的一条）：
  - 阶段 A｜生成候选：`POST /api/jobs` 带 `apply="dry_run" + audio_rescue=true`。
    后台跑 4 条轨的 ASR，结果只进 `job.result.rescue`——**会话零改动**
    （`review_cues` / `history` / 字幕表都不动）；
  - 阶段 B｜采纳写入：用户听完点「采纳」，走 `POST /api/cues/apply-range`，
    **一步历史**（`⌘Z` 可退），复用 `server/jobs.merge_replace_range()`（纯函数、
    已处理邻句避让）。
  - **不采纳 = 一个字都不写**。
- **触发方式是用户手动开关，不做任何自动判定**：勾上 = 100% 走急救链。开关在选区
  工具条，与「分离」并排，**默认关**。不做「只在空或全拟声时触发」——那会让幻觉句
  （S321 原声 CER 78%，有字但全错）永远得不到急救，且等于收回用户的判断权。
- **候选轨配方固定 4 条**（顺序固定，**不排序、不推荐**）：

  | 代号 | 取音 | 处理 |
  | --- | --- | --- |
  | `L` | 左声道 | 只做峰值归一化到 0.85 |
  | `R` | 右声道 | 只做峰值归一化 |
  | `M_lvl` | `(L+R)/2` | 0.5s 块局部电平归一化（增益上限 6×，统一限幅 ≤0.9） |
  | `M` | `(L+R)/2` | 只做峰值归一化 |

  `L`/`R` 不加任何 DSP（S354 实测「纯左声道」与「左 + 局部归一化」CER 同为 13.3%，
  用户偏好前者：能不加处理就不加）。单声道源只出 `M` / `M_lvl`——不存在「选边」。
  6 条版本（再补 `L+lvl` / `R+lvl`）留作调参，不进默认路径。
- **急救不追加到 `short_clip.run_fallbacks()` 链尾**：那里「第一个非空就 return」，
  有字就永远走不到急救，恰好漏掉最该救的幻觉句。它是 `core/pipeline.py` 里的一条
  **独立分支**，与旧兜底**平级互斥**（`audio_rescue=True` 时只走急救）。
  条件不能写成 `short_clip_fallback and (...)` 这种与运算——那个标志在某些请求配置下
  是 False，与运算会让勾了开关也进不来。
- **急救路径不使用 `load_wav_mono` 的全局峰值归一化**：它被
  `load_audio_for_transcription()` 调用、是整片转写主路径的一部分，**一行都不改**；
  急救从原始媒体自己取音、自己归一化，根本不经过它。`decode_wav_16k` / `dynaudnorm`
  / VAD / 断句 / 整片路径同样不动。`audio_rescue=False` 时整条代码与今天**逐字节一致**
  （已验证：同区间 HEAD 与改动后字幕、`segment_stats` 完全一致）。
- **候选音频**：`GET /media/rescue/{token}?token=<bearer>`（与 `/media/{id}` 同一套
  `?token=` 鉴权，复用 `_media_response()` 的 Range）。
  `{token}` 是「源指纹 + 区间 + 配方 + 配方版本」的 sha1 前 16 位，**不是文件路径**
  （路由只认 `^[0-9a-f]{16}$`，`../` 连正则都过不去）。落盘
  `OUTPUT_DIR/rescue/<token>.wav`，`*.part.wav` → `os.replace` 原子写。
  生命周期：换片只清**属于上一部片**的候选（`core/rescue/store.py` 的 `index.json`
  记录归属，不扫整目录，免得删掉另一个窗口正在用的候选）；另有 24h / 1GB 兜底清理。
- **导出候选音频（2026-12-10，用户要求）**：每条候选右侧多一颗导出键（22px，与试听键
  同尺寸同位置规则），「当前稿」对照行也有一颗。走 `POST /api/rescue/export`：
  **复制**已经生成好的候选 WAV 到原生保存对话框选定的位置，**不重编码**——重抽会再过一次
  ffmpeg 解码 + 重采样，导出听到的就不再是试听时那一条，而急救的全部意义就是逐条 A/B 听，
  差一点点量化噪声都会干扰判断。
  - 与「采纳」**完全解耦**：导出不改任何字幕，可以在采纳前后随时点，也可以一次导好几条。
  - 请求只带**令牌**（`/media/rescue/<token>.wav` 里那段），服务端不接受路径：令牌 → 文件的
    映射仍由 `store.path_for_token()` 单点负责。渲染层先用 `tokenFromUrl()` 把令牌取出来，
    取不到就当场提示，不发注定 404 的请求。
  - 保存约定与 `/api/audio-clip` 完全一致：同目录同名自动编号、**绝不覆盖**、不写隐藏缓存
    （没给位置时兜底到 `OUTPUT_DIR/clips/`）；`*.part.wav` → `os.replace` 原子写。
  - 默认文件名用 `core/audio_clip.rescue_filename()`：`{片名} - 候选L 00m03.480s-00m05.120s.wav`。
    与 `clip_filename()` 分开是有意的——急救候选**不一定**对应现有稿里的某一句（急救恰恰是
    「现有稿听不清」的时候），硬塞一个句号反而是假信息，所以用短标签（`候选A` / `原始`）替代。
- **多句选区**：按整段候选选择，**不逐句对齐**。候选条每条显示该轨全部文本
  （多条时按换行列出，最多前 3 条 + `…共 N 条`）；采纳时把该轨的**全套字幕**
  一次性写进区间。不做「这轨的第 1 句配另轨的第 2 句」——那是另一个功能。
- **界面**（`components/review/AudioRescueBar.svelte`）：浮动条，挂在
  `ReviewTransport`，**零膨胀 `ReviewView.svelte`**（红线 11）。每行
  `A/B/C/D + 该轨文本 + ▶`，最下面一行是「当前稿」对照（原样 16k 单声道 + dynaudnorm
  的可试听音频 + 现有稿文字）。四轨文本相同时标题旁标「四条内容相同」——这本身就是
  有用信息（「这句到此为止」）。
- **快捷键必须由全局分派**：`↑↓` 切换、`Space` 试听、`⏎` 采纳、`Esc` 取消。
  这套键由 `App.svelte` 的 `onKey` 在**最前面**调 `handleRescueKey()`，组件内不再接
  `keydown`——候选条是浮层，焦点通常还在页面上，`Space` 会被全局「播放 / 暂停」先吃掉
  （2026-12-09 无窗口回归实测：组件内的 keydown 根本收不到）。
- **回归**：`tests/test_rescue_variants.py`（30 条，纯函数 + 真实 ffmpeg 取音）、
  `tests/test_rescue_run.py`（18 条，`run_rescue` 全流程 + 取消 + 单声道）、
  `tests/test_rescue_route.py`（9 条，鉴权 / 穿越 / Range / 只读）、
  `tests/test_rescue_api.py`（12 条，跨层：候选不写会话、采纳一步历史、多句选区）、
  `desktop/test/audioRescue.test.mjs`（20 条）、
  `tools/shots/verify_audio_rescue.mjs`（真实界面 26 条断言 + 截图，全程无窗口；
  含「每条候选与当前稿都有导出键、可用、文案说清不写字幕」三条）。

##### 波形 ⌘ 多选右键「合并」

- 右键菜单的合并目标只有一处判定（`ReviewView.mergeTargets()`）：
  **明确的多选（`laneSelection ≥ 2`）优先于时间选区**，两者都不足 2 条时才没有合并项。
  以前先看时间选区，波形上 ⌘ 选了三块再右键只显示「切割」——用户得回底部表格重选一遍。
- 右键**不清空**任何选择：`play.selected` 可以移到点中的那条，`laneSelection` /
  `selection` 保持原样，菜单里的合并条数就是当前多选；「切割」仍按点中的那条 + 播放头判定。
- 合并动作仍走 `mergeCuesAt()`（服务端只接受下标连续的多条，一步历史），与表格右键完全
  同一条路径。

##### 波形拖动相邻防碰撞

- `lib/selection.ts` 新增 `neighborBounds()`（被拖块的紧邻前后边界；双语同块先排除）
  与 `clampCueDrag()`；`beginCueDrag` 时冻结边界，`updateCueDrag` 在**磁吸之后**再夹一次。
- 语义：拖左缘不早于前一条 out 点、拖右缘不晚于后一条 in 点、整体平移整块夹在两条边界
  之间；**最紧贴到 0ms 无缝**，不能越界覆盖邻句。空档比块还窄（本来就重叠）时不阻挡，
  否则用户拖不开一段已经坏掉的时间轴。
- 磁吸若把块吸到边界外，夹紧后丢弃参考线（不画骗人的线）；最短 0.05s 的时长保护仍在
  边界判断里优先。
- **实时画面 == 松手落盘**：拖动中改的 `cue.start/end` 就是 `clampCueDrag` 的返回值，
  松手 `applyCueTimes()` 提交的也是同一组 `curStart/curEnd`；回归脚本在 pointerup 前后
  各读一次表格时间码并断言相等。
- 不碰 `CLICK_SLOP=4`、播放头 8px 抓取、进度条 click-to-seek、`duration/69` 与撤销记录。
- **回归**：`desktop/test/selection.test.mjs`（本轮新增 7 条：`neighborBounds` 1 +
  `clampCueDrag` 4 + `planCueDrag` 2）、`verify_review_2026_11_27.mjs`
  （右缘 / 左缘 / 整体平移 + 拖动中与落盘一致 + ⌘Z）。

#### 3.4.30 右侧检查器重构、质检流水线升级与纯拟声过滤（2026-12-07）

> 触发：第六次长片双语验收实测中暴露出质检子页签乱跳、时间轴漏扫平行译文轨且缺少原地切分/忽略闭环、
> 单条口语硬换行串行破坏双语烧录、纯口腔拟声词表割裂以及右侧检查器顶部/操作行/底部噪音偏高五大类问题。

- **顶层三页签保活与精准徽章（`Inspector.svelte`）**：
  - `当前条目` / `质检待核` / `章节` 首次访问后按 CSS `display:none` 保活（浮窗态除外），切页不再销毁子树或丢失子页签/筛选/滚动位置；
  - 顶层 `质检待核` 徽章汇总必核项（听写补漏 + 人耳交接）与有效时间轴项（排除已忽略项），并按严重级别区分色阶（仅存在建议级时间轴项时不误亮红/琥珀告警）；
  - 彻底移除底部冗余 `InspectorMeta.svelte`（任务报告走侧栏与顶栏入口）。
- **32px 单行轨控条（`CuePane.svelte` + `TrackBar.svelte`）**：
  - 0 或 1 条译文轨时隐藏语种 `<select>`，界面统一用 `lib/cueTimeNudge.ts` 的 `trackLangLabel()` 展示人类可读中文名（`zh-Hans` → `简体中文`、`zh-Hant` → `繁體中文`、`en` → `英文`），仅 ≥2 条译文轨时才渲染切换器；
  - 整轨全部同步时安静不占位，仅在存在待译/原文已改时显轻胶囊；完整轨读数与导入/补译/撤销/删除收进 `⋯` 菜单。
- **当前句卡片与高频操作栏（`CuePane.svelte` + `lib/cueTimeNudge.ts`）**：
  - 时间码行是**读数，不是按钮**（2026-12-08 改）：1 小时内用 `MM:SS.mmm`，悬停看完整 `HH:MM:SS.mmm` 与时长。**禁止**再做成可点击 / 可展开的控件，也**禁止**让它被 `text-overflow: ellipsis` 截成「⋯」——被截断的时间码等于没有读数，窄栏时允许折行（`overflow-wrap: anywhere`）。
  - 起止时间**只在波形上改**：拖底部字幕块两端（`cueBlockAtX` 命中 → `beginCueDrag` 的 `start` / `end` 边）或改时间选区手柄，提交走 `applyCueTimes()` 一步 ⌘Z。原来的「微调」按钮与展开后的 8 个灰色方块（`±0.1s` / 播放头 / 贴前句 / 贴后句）与配套纯函数 `nudgeCueStart` / `nudgeCueEnd` / `snapCueStartToPrev` / `snapCueEndToNext` 已整块删除：两个入口做同一件事，而按钮版既占宽度又不如直接拖准，还会把时间码挤成省略号。
  - 原文与译文角标实时展示字数与 CPS（与 `timelineQa.ts` 同口径），检测到 `\n` 自动浮现「合为单行」一键清理；
  - 取消常驻灰掉的大号「更新此行」按钮，常态零占位，仅 `dirty` 时浮现「保存 ⌘↵ / 还原」条（失焦与 `⌘↵` 自动提交不变）；
  - 操作行收敛为单行：`试听` / `聚焦` / `导出` / `复制` / `删除` + 右侧轻量 TTS 组合键 `[🔊|▾]`。
    **2026-12-08 变更**：`切分` 从这一行撤掉（它与右键菜单那条「切割字幕」重复，且
    占掉了最该给「导出片段」的位置）；「导出片段」原来是一枚**没有文案的喇叭图标**，
    和右边 TTS 的喇叭长得一样，用户报「找不到导出按钮」——现在是有文字的
    `导出` 按钮（`btn-secondary`），导出中显示「导出中」+ 转圈。
    切分的唯一实现仍是 `chooseSplitTime()` + `splitCueAt()`，入口改为右键菜单。
- **TTS 瘦身与纠偏助手默认展开**：
  - `TtsControls.svelte` 从 1,195 行瘦身至 325 行（瘦身 72.8%），核对台仅留朗读触发器与音色/语速轻弹出层；重型音色库 CRUD、上传参考音、截取建音色与 3.3GB 模型下载抽进 `components/tts/TtsVoiceManager.svelte`，复用在「设置 → 外观与朗读」与核对台独立小窗 `TtsManagerModal.svelte`（`portal` 挂 `body`）；
  - `ReviewAssistant.svelte` **默认展开**（2026-12-08 用户要求；上一版是「干净句收成
    36px」的收折态，结果是新用户永远看不到这个功能能做什么）。标题条 = 星标 +
    「纠偏助手」+ **状态摘要**（`可用 Qwen3 重听` / `已有 B 版` / `B 版 + AI 判定` /
    `复核中` / `AI 判定中` / `复核失败`）+ 收折开关；展开区直接接 `SecondOpinionCard`
    （`embedded`），外壳不再套第二层卡片（1360 宽下那层边框要吃掉约 30px 可读宽度）。
    收折态保留「重听 / AI判定」两个快捷动作——高频动作不该强制展开才能点。
    收折状态**按句重置**：切到别的句子回到默认（展开），切回来仍是你收起的样子。
- **质检待核统一流水线（`lib/qaView.svelte.ts` / `lib/timelineQa.ts` / `lib/timelineQaDismiss.svelte.ts` / `QaPanel.svelte` / `TimelineQaList.svelte`）**：
  - 停靠态砍掉 44px 重复 `.qa-head` 标题栏（保留右侧刷新与弹出浮窗微图标），子页签顺序定为「人耳交接 | 时间轴 | 听写补漏」，`handoff.openTrigger` 改为消费式游标（`consumeHandoffOpenTrigger()`），切页永不乱跳；
  - 听写补漏删去前端硬编码的 `draft` 脱离判断（信任后端 `qa.payload.detached`），补齐统一章节胶囊筛选，且 `low` 组为 0 时隐藏冗余二级分组栏；
  - 时间轴体检补齐平行译文轨 CPS 检测、新增 `newline` 句内硬换行规则（默认跳过 `>7s` 静态卡）、日语闪轴放宽至 `0.35s / 0.2s`、明确「单条超时（>7s）」，支持按媒体指纹持久化「忽略 / 恢复」与卡片原地 `切分 / 快编 / 合为单行 / 一键清理换行`；
  - 标点批量清理与重排/翻译入轨默认支持「合并/折叠句内换行」（`flatten_newlines` / `flattenNewlines`），跳过 `>7s` 提示卡且双轨一步 ⌘Z 零 stale。
- **纯口腔/舔舐拟声单一真源（`core/nonverbal.py`）**：
  - 收拢原 `core/transcribe.py` 与 `core/retry_quality.py` 割裂词表，区分 Tier A（主转写安全静默剔除独立条及句首尾标点附着，保护句中口语、疑问句与单字感叹，联动 `nonverbal_qa`）与 Tier B（`retry_quality` / `ensemble` 补漏严格筛查）。
- **回归**：`tests/test_nonverbal_filter.py`（85 条）、`desktop/test/timelineQa.test.mjs`（25 条）、`desktop/test/cueTimeNudge.test.mjs`（5 条）、`tools/shots/verify_phase1_newlines.mjs`、`verify_phase3_qa.mjs`、`verify_phase4_inspector.mjs`。

#### 3.4.31 句首语气词清理：可审查剥离 + 一条历史（2026-12-09）

> 触发：用户精校日语成人影片时，转写句首老是带「あっ」「あー」「んっ」。需求不是
> ASR 层静默过滤（那会丢原始证据），而是**先看命中、再决定删**。

- **三层防线各管一段，互不引用**：L1 转写期是 `core/nonverbal.py` 的 Tier A（默认开，
  本次一行没改）；L2 校对期是本节的 `core/filler_clean.py`（只在人 / Agent 显式触发）；
  L3 润色期是 `core/prompts.py` 的四条内置模板补的一条口径。**L2 绝不复用 Tier A 的
  判定**——`is_sfx_part("そうそう")` / `("だめだめ")` / `("ぎんぎん")` 实测全部返回
  `True`（那是给「整条补漏质检」设计的），拿来当句首词表会把用户要保留的实词删掉。
  回归：`tests/test_filler_clean.py::test_does_not_reuse_nonverbal_tier_a`。
- **规则只有一份，前端一行都不写**：`POST /api/cues/clean-fillers` 的 `dry_run` 预览与
  `indices` 提交都走 `core.filler_clean.plan_clean()`，所以「面板上看到的 11 条」与
  「真跑出来的 11 条」在结构上不可能漂开。前端 `lib/fillerClean.svelte.ts` 只做四件事：
  发请求、勾选、记住偏好、`seq` 丢弃旧回包（连点分段控件只发最后一个）。
- **提交必须原样回传 `cue.id`**：`id` 由（起止时间 + 文本）算出，改文本必然换号，
  而疑难句标记 / 第二版对齐 / 校对断点都按 id 与时间锚点跟随。服务端构造
  `SubtitleCue(start=…, end=…, text=新文本, id=旧id)` 在 `server/routes_filler.py`
  里完成（§5 BUG-1 的落地），一次 `replace_review(record=True)` = 一步统一历史。
  **禁止**让 `plan_clean()` 自己管 id——它只产出文本。
- **时间码一条不动**：V1 是产品取舍，不是技术限制。`あっ…` 可能是 0.15s 也可能是拖长的
  1.2s，按字数比例推起点一定会切字，而「字幕晚出半秒」比「早出 0.3 秒」难受得多。
  真要补走 `_refine_bounds_by_pauses()` 的语义（Silero 概率曲线 + 1.2s 硬上限），
  **不是** ForcedAligner、更不是按字数比例。V2 触发线写死在方案 §3.5（>3% 条数）。
- **分词表后果自负的那一半交给用户**：`fillers.extra`（一律归安全档，没有 `tier` 字段）
  与 `fillers.muted`（优先级最高，先于一切判定）。面板行尾「以后别删「あー」」写的
  就是 `muted`，加完**立刻用 `dry_run` 重算整表**而不是本地过滤——否则用户连着加第二个
  词时，命中集合会和后端不一致（`ん、ふぅ…はぁ…ん、だす` 加掉一个词之后整条会消失）。
  多词命中的按钮显示「以后别删（N 个词）」，点开在该行下方展开每个词一枚 `+ 别删「ん」`。
- **形态是模态 `ModalSheet`（宽 720），不是下拉浮层**：这个操作的核心是逐条看命中，
  浮层塞不下十一条前后对照。**必须挂在 `App.svelte` 根上**——挂在 `Toolbar.svelte`
  里会被它的 `backdrop-filter` 另造一个 `position: fixed` 包含块，浮窗被夹进 48px
  标题栏（实测顶部直接裁掉）。
- **命中列表铺在 `--well` 凹槽里**：Light 与 Dark 下 `well < surface` 都成立，所以
  「已勾选 = `--surface` 浮起」在两种主题里是同一个方向；直接铺在 ModalSheet 的
  `--raise` 上会反（Dark 的 `surface` 比 `raise` 暗）。未勾选只把正文压到 `--ink-3`，
  **不整行降透明度**——否则「以后别删」按钮和条号会一起糊掉。
- **入口两个，都不在核对台顶栏主排**（那里已有 4 组，DESIGN §3.4 预算 3~4）：顶栏
  `⋯` 菜单第一组「清理句首语气词」与 `⌘⇧J`（`review.cleanFillers`，与 `⌘⇧L` 相邻）。
  动作标签**不带尾部省略号**（守卫 `tests/test_ui_label_hygiene.py`）。
- **sensitive 模式零正文回显**：`hits` 只留 `{index, removed_count}`，`samples` 整块
  不出现，快照也整块省略（`cues_omitted: true`）。`GET/POST /api/fillers` 同理只回
  条数；`kikusub fillers add` 的明文参数被直接拒绝（照抄 `glossary add` 的守卫）。
- **不改 `store.svelte.ts` 与 `ReviewView.svelte`**（红线 11，预算仍 3118 / 1771）。
- **回归**：`tests/test_filler_clean.py`（22 条用例 + golden 16 条）、
  `tests/test_server_filler.py`（21 条，含 sensitive 双路径零泄露、`indices` 子集、
  §7.2 的 11 / 16 命中数、标记与断点存活、⌘Z 全退）、`tests/test_kikusub_cli.py`
  （含一条真 TestClient 桥的端到端）、`tools/shots/verify_filler_clean.mjs`
  （22 条静默断言 + `KIKUSUB_FILLER_THEME=dark` / `KIKUSUB_FILLER_FINAL=multiword` 两版取证）。

#### 3.4.32 个人词库：跨片知识、按需注入、三个入口（2026-12-09）

> 触发：用户精校日语成人影片时，「下次听到类似的声音，我确实能回去找」——需要一份
> **跨片**积累的听写纠错与语块库。它与本片专名词表是两个东西。

- **两个词表不许合并**：`core/glossary.py` 是「本片专名必须严格统一」（按媒体指纹隔离、
  上限 200、是**法条**）；`core/lexicon.py` 是「我的语言知识」（跨片、长期、可搜、含例句、
  是**提示**）。提示词里两个块也分开命名（「【专名词表（必须严格统一）」vs
  「【个人词库（本片命中，仅供参考）」），混在一起模型会把提示当法条执行。
- **`search` 与 `match` 是两个口径，不许合成一套实现**：`search` 给人翻找（`term` /
  `reading` / `romaji` / `wrong_forms` / `meaning` / `preferred_zh` / `examples[].jp`
  多字段子串、长尾）；`match` 只认 `term` 与 `wrong_forms`（宁缺勿滥——注入错一条就是
  污染），并有三条硬规则：折叠假名并去空白后 **< 2 的词条不参与**、**纯 ASCII 错写要
  左右非字母边界**（`kingking` 不许命中 `askingking` 中段）、**Top 30 截断排序写死**
  （wrong_forms > term → 命中长度降序 → 频次降序 → hits 降序 → term 字典序）。
- **`hits` 只在内存累加**：模块级 `_HIT_DELTAS`，随**下一次真实写盘**合并进卡片
  （`_write_payload` 里 `pop` + `clear`）。每命中一次就写盘会让打字卡顿——一次
  `$derived` 重算可能几十次命中。**禁止**改成「重读文件再覆盖」：那会把内存里累加的
  计数冲掉。
- **`lexicon.json` 一个文件两个区段**（`cards` + `fillers`），落盘 0600（`chmod_private`，
  与 `server/runtime_file.py` 同口径）、不进仓库。所有「读 → 改 → 写」整段持
  `threading.RLock`——两个区段耦合在同一文件里，只锁写会让 A 线程读到的旧 `fillers`
  覆盖 B 线程刚写进去的 `cards`。
- **读出口只有磁盘**：`GET /api/lexicon/export` 的响应只有「写到哪、几条、多少字节」，
  **正文一个字段都不回**（对齐 `glossary list --out` 的隔离口径）；`kikusub lexicon
  export` 同样必须给 `--out`。sensitive 模式下 `search` / `match` / `export` 只回条数与
  id 摘要，`add` 的明文参数被拒、只许 `--file`。
- **`match` 的 sensitive 追加一条**：除了 `format_prompt_block(sensitive=True)` 只输出
  「错写 → 正确写法」，`/api/lexicon/match` 的响应还要去掉 `preferred_zh` 并记
  `lexicon_inject blocked_fields=semantic`。理由：错写对照是纯听写信息，语义信息才是
  「内容」；后者发到云端等于把台词内容漏出去。
- **注入默认关，且只有两档**：`lexicon_inject: "off" | "polish"`（默认 `off`）。`polish`
  只在**锁轴润色 / 重排润色**注入，**翻译恒不注入**（D-3：翻译最怕串题材）。要做 `all`
  必须同时改 `core/ai_translate.py` 并补单测——独立改动，不要顺手加。
- **只注入本批次命中的那几条**：`_lexicon_block()` 先 `match_cards()`（上限 30 条），
  没命中返回空串。手动提示词按**当前处理范围**切片再匹配，自动任务用本次要处理的
  `texts`——「文件里有一万条」与「这批字幕命中三条」是两件事。
- **词库块附在 JSON 载荷之后，不塞进 JSON 键**：`core/ai_polish.py` 的
  `LEXICON_HEADER` 是拼块与切块共用的唯一判据。放进 `glossary` 键会让模型把提示当法条；
  新开一个 JSON 键又会被当成「要按这里改写」的 schema 字段。
- **罗马音补假名只有后端一份**：`core/romaji_kana.to_kana()` 在 `Card` 归一化时补齐，
  CLI 与前端都**不维护第二份映射表**（`gingin → ぎんぎん`、`guchuguchu → ぐちゅぐちゅ`）。
- **三个入口，都在不收行数预算的文件里**：收录是 `ModalSheet` 640（`LexiconCaptureSheet`，
  JP 例句锁定、ZH 可改、「保存并继续收录」保留例句清空其余字段）；速查是
  `PopoverControl` 挂 body（`LexiconLookupPopover`，`⌘⇧Y` = `review.lexicon`，
  **不切页不动当前句**）；管理是设置页第 5 页签（`LexiconTab`：注入开关 / 导入 / 列表 /
  导出）。右键「收入个人词库」**不带尾部省略号**（`test_ui_label_hygiene.py`）。
- **选区快照要提前记**：收录面板预填「词条」用 `lib/lexicon.svelte.ts` 里 5 分钟有效的
  `{text, at}`，由 `CuePane` 的 `onmouseup` / `onkeyup` 写入。**不能**在打开面板时才读
  `document.activeElement.selectionStart`——那一刻焦点已经跑到按钮 / 菜单项上，读到的
  永远是空。
- **浮层锚点必须非零尺寸、但自己不能 `position: fixed`**：`PopoverControl` 用
  `.ui-pop-wrap` 的 `getBoundingClientRect()` 定位，rect 是 0×0 时会被判定成「触发器已
  卸载」并立刻关掉面板。真正的位置由 `App.svelte` 根上一个 fixed 的 1×1 包裹层给
  （实测踩过：锚点自己 fixed 时包裹层仍然是 0×0）。
- **设置页第 5 页签的宽度是靠量出来的，不是估的**：DOM 实测 720 / 680 / 640 / 600px
  四档下 5 个页签都没有溢出（`scrollWidth == clientWidth`、高度恒 26px 不折行）。
  这是「前两项标签缩成『引擎』『外观』」的结果；`hint` 保留完整说法，站内 6 处
  「设置 → 引擎与模型」的指路语**不改**（那是「去哪找」，说长一点更好懂）。
  `FloatingPreferencesWindow` 的 `minW` 540 → 600，`.set-nav` 加 `overflow-x: auto`
  作为更窄场景的兜底（只加这一层，不动 `SegmentedControl` 的通用行为）。
- **不改 `store.svelte.ts` 与 `ReviewView.svelte`**（红线 11，预算仍 3118 / 1771）：
  新状态全在 `lib/lexicon.svelte.ts`，选区记录只给 `CuePane` 加了两个事件绑定。
- **回归**：`tests/test_lexicon.py`（38 条：schema / 0600 / hits 内存累加 / search 四条
  路径 / match 三规则 / 提示词块）, `tests/test_server_lexicon.py`（32 条，含导出零正文
  回显与 0600、sensitive 两条路径）, `tests/test_ai_polish.py`（词库块在 JSON 之外、
  与 glossary 分开、每块都带）、`tests/test_server_ai.py`（默认 off、范围过滤、翻译不
  注入、sensitive 字段过滤、自动任务三种开关状态）、`tests/test_kikusub_cli.py`
  （12 条，含真 TestClient 桥）, `tools/shots/verify_lexicon.mjs`（36 条静默断言）,
  `tools/shots/capture_lexicon_ui.mjs`（Light / Dark 各四张取证图）。

#### 3.4.33 个人词库交互与编辑闭环（2026-12-09 晚）

> 触发：用户装了新版 .app 实际用了一遍，暴露四个可用性问题：设置页第 5 页签被一块
> 大文本框占着、词条只能删不能改、速查浮层查到也改不了、录入时假名与罗马音要手打
> 两遍。这一节只写**这次定下来的口径**，与 §3.4.32 的隔离/注入原则一并生效。

- **设置页只留「列表」**：大块 JSON/Tab 粘贴框搬进 `LexiconImportSheet`（挂在
  `App.svelte` 根上，理由同 §3.4.31 的 `FillerCleanSheet`——`Toolbar` 的
  `backdrop-filter` 会给 `position: fixed` 的后代另造包含块）。页头主操作栏是
  `+ 新建词条`（Primary）/ `批量导入` / `导出`，共 3 组。
- **导出格式收进一枚按钮的菜单**：第一版把 `导出 CSV` 放在筛选分段右边，截图审阅时
  它被读成了**第四个分段**（形状与 `SegmentedControl` 太像）。同形状不同语义挨在一起
  就是误读的来源——收成 `导出 ▾ → JSON / CSV`。
- **搜索框直接用完整搜索**：走 `POST /api/lexicon/search`（假名折叠 / 罗马音 / 错写 /
  释义），前端不再自己 `includes`，页面也不再挂「不折叠假名，精确搜索走 ⌘⇧Y」的
  免责声明。把用户赶去另一个界面不是解决办法。回包按 `seq` 丢弃旧的。
- **筛选分段 `全部 | 错听 | 语块 | 待补全`**：`待补全` = 释义或读音为空。这是「看片时
  先速记、事后统一补齐」的真实节奏，所以它必须是一个可筛选的**状态**，不是一句提示。
- **卡片折叠态一行说清，单击原地展开**：折叠态 = 词条 + `假名 · 罗马音` + 分类标 +
  `← 错写` + 释义；展开后给完整例句（可多条）/ 出处 / 备注 + `编辑` `删除`。Hover 行尾
  浮现两枚快捷按钮，右键弹 `编辑词条 / 复制词条 / 删除词条`（不带尾部省略号）。
  **删除沿用「再点一次确认」**，不弹原生 confirm（原生弹窗在 macOS 上会抢焦点）。
- **同一个弹窗三种模式**（`LexiconCaptureSheet`）：`cue` 收录 / `new` 空白新建 /
  `edit` 按 `id` 回填编辑。编辑时 `id` **必须回传**——服务端按 `id` 优先合并，不带就
  退化成「按 term 匹配」，用户改了词条文字再保存会**新建一张**、原卡留在原地。
  编辑模式下清空例句 = 明确要删（前端显式送 `examples: []`，不送字段等于「没提这件事」）。
- **点划取词**：`cue` 模式把当前句铺在顶部 `--well` 凹槽里（`well < surface` 在 Light /
  Dark 都成立，所以它是下沉的槽而不是浮起的卡），可直接在上面拖选，松手后
  「选区填入词条」变可用；旁边「整句填入」收固定句式。
  **长句不预填「词条」**（`WHOLE_CUE_TERM_LIMIT = 8` 个假名以内才预填）：整句塞进去之后
  用户想取中间那个词还得先手动清空，「划选取词」就没有下手的地方了。
- **按类型突出该填的字段**：选 `错听` 时 `错写` 拿强调环，选 `语块` 时 `释义` 拿强调环；
  除词条外全部选填，`⌘↵` 极速保存。占位符里不再出现「后端 romaji_kana」「只在常规模式下
  进提示词」「速查与匹配都认」这类实现向说法。
- **读音双向补全，纯本地零延迟**：`core/romaji_kana.to_romaji()` 补上对称的一半（赫本式、
  促音 / 长音 / 拗音 / 外来音 / `ん` 的撇号），前端 `lib/lexiconKana.ts` 保留同构实现
  ——每敲一个键发一次 HTTP 是把本地输入变成网络输入。**两份表不许漂开**：
  `tests/test_romaji_frontend_parity.py` 用同一批样例跑 Python 与 node 逐字比对。
  只补**空着且用户没手动改过**的字段（`readingTouched` / `romajiTouched`）——改过的值被
  自动逻辑抢回去比不补更恼人。
- **落盘归一化仍只有后端一份**：`Card` 归一化补两个方向（`romaji→reading`、
  纯假名 `term→reading/romaji`），CLI / Agent / 批量导入 / 编辑保存都走这条路。
- **`POST /api/lexicon/autofill` 专治带汉字的短语**：`{term, example_jp?, kind}` →
  `{reading, romaji, meaning}`。三条：**只回建议、绝不落盘**（`saved: false`）；
  **sensitive 只许本机回环**，闸门在 `core/lexicon_autofill.resolve_target()` 里、
  **发请求之前**就拒（错误码 `remote_blocked`）——不做「悄悄换成全局本地地址」的兜底；
  失败一律结构化 `{code, message}`（`not_configured` / `ai_disabled` / `remote_blocked` /
  `model_error` / `bad_response`），界面按码给一句人话。模型给的罗马音只留字母
  （`guchu-guchu` → `guchuguchu`），假名能本地算就用本地的（确定性 > 模型）。
- **批量导入默认「并入」**：`mode=merge`（默认）按 `id`/`term` upsert，
  `replace` 才是整表替换。**这条是事故驱动的**：原来只有一个「导入」按钮且口径是整表
  替换，用户贴一行新词点一下，整份词库就只剩那一行（实测：导入 1 条后列表剩 0 条）。
  导入是不可撤销的跨片操作，恢复备份的语义必须显式选。
- **速查浮层的行尾「编辑」常驻但压到 0.5 透明度**：与设置页列表（Hover 才浮现）
  刻意不同——浮层是「顺手改一句」的场景，Hover 才出现的按钮在小浮层里基本等于没有。
  浮层**不关**：编辑完还能接着查下一条。
- **不改 `store.svelte.ts` 与 `ReviewView.svelte`**（红线 11，预算仍 3118 / 1771）：
  新状态全在 `lib/lexicon.svelte.ts`，`App.svelte` 只多了 `LexiconImportSheet` 一行。
- **回归**：`tests/test_lexicon.py`（42 条，含 `import_payload` 两档与「并入保住原有卡」）、
  `tests/test_server_lexicon.py`（46 条，含 autofill 五条错误码、sensitive 零请求、
  按 `id` 编辑保例句 / 删例句）、`tests/test_lexicon_autofill.py`（19 条）、
  `tests/test_romaji_kana.py`（37 条）、`tests/test_romaji_frontend_parity.py`（2 条前后端
  逐字比对）、`desktop/test/lexiconKana.test.mjs`（9 条）、
  `tools/shots/verify_lexicon.mjs`（58 条静默断言，Light / Dark 各跑一遍）、
  `tools/shots/capture_lexicon_ui.mjs`（双主题各五张取证图）。
