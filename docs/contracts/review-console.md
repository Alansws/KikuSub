# 核对工作台与内核设计原则

> 从 `AGENTS.md` 拆出（2026-11-13），2026-12-11（阶段 e）按域重组。这是**核对台 / 内核边界 /
> 历史 / 主题 / 查找替换 / TTS / 选区**这一域的契约正文，改动前必读；总索引与红线见
> [AGENTS.md](../../AGENTS.md)。

**怎么读这份文件**

1. **§0 不可退让的交互事实**是全文最贵的一张表——每条都对应一次用户报障或一次用户决定，
   改之前先认它。守卫列写着「谁来拦你」。
2. 下面按**交互域**组织（§1–§7），小节编号（`§3.4.x`）是**稳定 ID**，代码与回归脚本按它引用，
   重组时**不许改号**——要找某个功能直接 `grep '3.4.2'`。
3. 每条规则只出现一次。同一件事在别处只留指针，不重述。
4. **已作废的决定**收在 §8 的表里（一行一条，只留「为什么否决」），不要再按它们改代码。
5. 具体数值（4px、17px、69×、阈值表）**不在本文抄写**——真源是
   `lib/reviewConstants.ts`、`lib/timelineQa.ts` 等，由 `desktop/test/reviewConstants.test.mjs`
   与 `tests/test_docs_health.py` 对账。本文只写**为什么**是那个量级。

---

## 0. 不可退让的交互事实

| # | 事实 | 为什么 | 守卫 |
| --- | --- | --- | --- |
| 1 | 单击 = 跳转，按下后移动超过容差（`CLICK_SLOP`）才算框选 | 全局视图下 1px 等于好几秒，用户报障过「单击跳转被识别成框选」 | `reviewConstants.test.mjs` + `verify_cue_selection.mjs` |
| 2 | 时间轴缩放步进固定 `duration / FOCUS_ZOOM`，不随当前缩放叠加 | 用户报过 145× 再点一次变 415× | `reviewConstants.test.mjs` + `timelineView.test.mjs` |
| 3 | 历史只有一条线：`Session.history` 是 ≤50 步 `WorkspaceState` 时间线，所有编辑带 `label` | 双栈会让人没法用；分域历史会被当成「编辑丢了」 | `test_server_history.py` + `HISTORY_LIMIT` 对账 |
| 4 | 主题只走令牌：`app.css` 两块 `html[data-palette][data-theme]` + 注册表一条，组件不写主题分支 | 一旦组件分支，加色板就变成改 N 个文件 | `style-drift.test.cjs` + `design-tokens.test.mjs` |
| 5 | 导出设置必须进历史：一律走 `setExport*` / `*ExportStyle*`，禁止直接写 `exporter.*` | 直接写不进历史，⌘Z 退不掉 | `layering.test.mjs`（T6） |
| 6 | 外部命令一律走 `procutil.run_command`，ffmpeg/ffprobe 走 `core.paths`，不写裸命令名 | 裸命令没有超时 / 取消 / 退出清理 | `test_no_bare_binaries.py`（B1/B2） |
| 7 | 译文永远存平行轨，不写进 `review_cues.text` | 写进去之后双语导出会被压成一行（D-3） | `test_i18n.py` |
| 8 | 任何验证都不许开窗 | 用户红线，见 `AGENTS.md` §0.5 | `test_no_window_policy.py` |
| 9 | 不管 200% 页面缩放 | 应用没有缩放菜单，200% 不是用户路径 | `test_no_zoom200_policy.py` |
| 10 | 字幕轨道块高固定（`LANE_H` 一档），不靠「加高」改善抓取 | 2026-11-21 试过加高，用户当天报「太高、上下太宽」 | `reviewConstants.test.mjs` + `verify_review_transport.mjs` |
| 11 | 试听（行内 ▶ / 双击 / `⇧Space`）**重复触发必须重播**；`play.playing` 只是镜像，真源是 `<video>.paused`，暂停入口不许用 toggle 冒充 | 2026-12-12 两条报障：试听永久卡在出点、切到别的页暂停的片子自己开播——根因都是「状态镜像与 DOM 真相脱钩」 | `verify_review_audition.mjs` + `review-playback-loop.test.mjs` |
| 12 | **Audio-First 播放红线**：回前台 / 切窗 / 纯音频 / 封面 / 关画面 / 失焦态**禁写 `currentTime` 或调 `load()`**；播放期主进程关 `backgroundThrottling`，暂停恢复；`{@attach bindVideo}` 必须整体 `untrack()` | 2026-12-13 取证：回前台 `+0.001` 冲刷音频管线致 ⌘Tab 复读；看门狗回跳毒化 `lastTime` 与纯音频误杀致 13 次重载；`bindVideo` 未 `untrack` 致冷启动 `effect_update_depth_exceeded` | `videoHealth` + `review-playback-loop` + `waveformTheme` + `verify_video_stall.mjs` |

---

## 1. 选区、播放与时间轴

#### 3.4 桌面版核对台（`desktop/renderer/src/views/ReviewView.svelte`）

**选择与命中**

- **⌘ 多选 / ⇧ 连选**：表格行与底部字幕块共用同一套选择。
  - `⌘ 单击` 切换该块（`stepSelection` 以「当前句」为基准，再点取消）。
  - `⇧ 单击` 从**锚点行**连选到这一行（含两端），锚点是最近一次普通 / ⌘ 单击那一行；
    连选后锚点不移动，连续 ⇧ 只调终点（与 Finder 一致）。`rangeAnchor` 不用 `play.selected`
    ——后者跟着播放头走，锚点会被播放悄悄改掉。连选同时把时间选区设成「首块起点 → 末块终点」。
  - ⇧ 连选**不 seek**。视窗只在「选区比当前视窗宽」时缩到刚好装下（左右各留 6%）——默认视窗
    是全片，4 分钟选区在里面只有几像素宽，两端拖不住。**禁止**借此做「选中即放大」或叠加聚焦。
    多选态下拖选区手柄时块高亮按新时间选区重算（`keysInRange`），工具条块数才与波形对得上。
  - 表格行 `mousedown` 在 ⇧ 时必须 `preventDefault`，否则跨行连选会顺带选中一片文字。
- **擦洗区**：顶部刻度条与播放头两侧是专属 scrub（`selection.waveHitZone()` 判定，
  **底部字幕轨道优先于播放头热区**，否则播放头停在字幕端附近时会拦截拖拽）。`createScrubber()`
  （`lib/scrub.ts`）负责暂停、16ms 节流写 `video.currentTime`、松手恢复原播放状态。视频进度条
  复用同一套（**禁止再写独立的 click-to-seek**）。指针压到左右缘继续滚动，见 §3.4.6「边缘自动滚动」。
- **底部字幕轨道**：块高 = `LANE_H` 减去把手高度。**不许为了好抓把轨道调高**——抓取靠整条轨道
  命中（`h - RESIZE_H - LANE_H` 往上，含底部把手），不靠块高（见 §0 第 10 条）。
  `selection.cueBlockAtX()`（在 `lib/selection.ts`）按 `(start, end)` 把同区间的双语 / 三语行聚合成一块；拖块体整体平移、
  拖两端单独改起止，提交走 `applyCueTimes()`（整表替换，服务端压一次历史，⌘Z 一次退回整块）。
  松手默认按新范围弹 `SelectionBar`，开关是 `kikusub.selectAfterCueDrag`（设置 → 外观与朗读 →
  核对台交互）。波形高度 `localStorage['kikusub.waveHeight']`（默认 80、下限 72，用户拖过优先）。

**同步与跟随**

- `cueIndex` 变化时（点波形、拖播放头、播放中）表格 `revealRow()` 且 `play.selected` 跟到该块；
  用户点的行若已在当前块内则保留其选择，不能被「块内第一条」规则抢回去。
- **跟随是用户偏好**：持久化 `localStorage['kikusub.follow']`，**只有按钮能改**。缩放 / 平移、
  点字幕、表格、画面、质检定位一律不得改——这曾被报成「缩放时间线 / 点一下字幕跟随就没了」。
  暂停时跳转靠 `revealPlayhead()` 平移视窗保持可见，不应依赖「先敲空格开始播放」。

**核对期保存（K-1 改口径，旧行为已作废）**

- **真源是单文件无损快照** `{output_dir}/{stem}.{media_cache_key}.workspace.json`，原子写
  （tmp + replace）并保留上一版 `.bak`。同时含 `cues`（稳定 `id`、**允许空文本**）、
  `translations`（等长索引 + `base` 双重锚定）、`review_source`、`track_pref`、`playhead`、
  `chapters`、`bookmark`、`uncertain`、`schema_version`。
  实现：`core/workspace_snapshot.py`（编码 / 对齐 / 落盘）+ `server/workspace.py`（装配）。
- **落盘主权在服务端**：`Session.bump("cues"|"translations"|"chapters")` 之后由
  `WorkspacePersister` 防抖 500ms 落盘。GUI / CLI / Agent / 后端批处理**任何写入方都走这条路**，
  所以不存在「CLI 写了译文但没落盘」。渲染层的 `scheduleDraftSave()` 只是「更快看到已暂存」
  的体验优化，漏调不再丢数据。
- `暂存进度` 调 `POST /api/cues/draft`（立刻落盘 + 附人类可读的 `{stem}.autosave_draft.srt`
  副产物），**不再**写 `.autosave_draft.i18n.json`。
- **退出两阶段 Flush**：主进程 `before-quit` 先 `POST /api/session/flush`（硬超时 1.5s）再
  `stopSidecar()`；sidecar lifespan 里还有一次 `SessionStore.flush_all()` 兜底（取消任务前后
  各一次，取消后那次收「已完成字幕」）。
- **旧格式只读迁移**：读到老的 `.autosave_draft.srt + .i18n.json` 时按 cue id / 时间容差对齐，
  响应里 `aligned` / `dropped` 如实报告——**绝不**再出现「条数差一条就静默丢掉整条译文轨」。
- `导出` 调 `POST /api/cues/export` 写 `settings.json` 的 `export_dir`（`core/export_naming.py` 负责文件名）。草稿是防丢备份，导出是
  交付文件：即使没有任务报告（重开应用后手动导入字幕）也必须能导出。
- **入口位置**：暂存与导出不共用卡片，也不在检查器底部——`components/DraftDock.svelte` 常驻
  **底栏右侧**（只在核对屏且有字幕时出现，文案「尚未暂存 / 已暂存 时间 · N 条」+ 恢复 + 暂存）；
  导出走顶栏「导出」按钮与导出视图。理由：那块卡片装了两件不同作用域的事，1360×838 下会吃掉
  检查器可滚动高度（曾报障 TTS 面板被它截断）。

**核对表来源与报告解耦**

`Session.review_source`（`transcription` / `import` / `draft`）随字幕快照返回并参与历史回滚。
导入字幕或恢复草稿后，检查器不得再展示上一次转写的质检速览 / 生效参数 / 输出：
`GET /api/qa` 返回 `detached: true` 的空态，`POST /api/qa/action` 返回 409——旧 item 与当前字幕
已经对不上，继续操作会删错句、补错区间。整片 / 追加转写会重写来源；单句 / 选区重转保留来源
（它不重写质检队列）。

**主题：令牌 + 注册表，不是组件分支**

两个正交轴（2026-11-26 起），2026-11-30 收敛为四套双模色板。

- **明暗**：偏好 `auto` / `light` / `dark`，解析后只有两个值落在 `<html data-theme>`；
  持久化 `localStorage['kikusub.appearance']`（旧 key `kikusub.theme` / `kikusub.mode` 只读时迁移一次）。
- **色板**：`cobalt`（晴海钴蓝，默认，合并原三款蓝）/ `rose-pine` / `everforest` / `cinema-amber`，
  落在 `<html data-palette>`；持久化 `localStorage['kikusub.palette']`（旧 `nord` / `catppuccin`
  读时回落 `cobalt`）。
- **语义职责拆分**：`--accent` / `--accent-hover` 是保白字高对比的实心底；`--accent-ui` 管播放头
  竖线 / 选区 / 焦点环 / 进度条 / 侧栏与选中行的柔雾基底；`--accent-text` 管高可读文字；
  `--wave` / `--wave-played` 管波形；`--input-bg` 管可编辑输入槽。
  名字与注册表在 `renderer/src/lib/themes.ts`，`auto` 的跟随逻辑在 `lib/appearanceState.svelte.ts`。
- **加色板 = 两个基色块 + 注册表一条**：`app.css` 写
  `html[data-palette='<id>'][data-theme='light'|'dark']`，`PALETTES` 加一条。组件里**不要写**
  `data-theme` / `data-palette` 判断，派生令牌只许 `color-mix(var(…))`。
- **标题栏外观按钮与 ⇧⌘A 是两态直切**（`flipAppearance()` 取解析后的明暗翻面）。`auto` 只留在
  「设置 → 外观」：旧的 `auto → light → dark → auto` 循环已删除——跟随系统且系统为浅色时要按
  两下才变暗，是用户明确要求修掉的。
- 字幕字体与明暗正交：`html[data-cue-font='mincho']` 只换 `--font-cue`，不换任何颜色；
  译文轨仍走 `--font-sans`。
- 主操作实心色 `--btn-primary-bg`、开关 / 勾选 / 滑杆的「开」色 `--control-on` 当前都等于 accent
  （**主题色统一**，不要再给某套主题单独换墨色——产品否过一次）。
- 字幕轨道配色走 `--cue-lane / --cue-wash / --cue-block / --cue-block-hover / --cue-block-active /
  --cue-edge`，四套色板 × 亮暗两套；**禁止退回 5% 灰**。

**侧栏（红绿灯列）必须跟着应用主题走**

窗口是 `hiddenInset + vibrancy:'sidebar'`，原生毛玻璃明暗由系统外观决定，不受 `<html data-theme>`
控制。切主题时要经 preload 的 `setAppearance()` 通知主进程 `nativeTheme.themeSource`；主进程只认
scheme（`dark` → dark，其余 → light），同时把外观 id 写进 `preferences.json` 供冷启动首帧使用。
`--bg-sidebar` 必须足够不透明（亮 74% `--paper` / 暗 90% `--paper`，由
`color-mix(in srgb, var(--paper) …, transparent)` 派生），否则浅色系统下透成灰白。`main.ts` 在挂载前
先应用 localStorage 里的主题，避免冷启动闪一下浅色。

**Keep-Alive 与确认框**

- **核心视图 Keep-Alive**：`App.svelte` 按 `visitedViews` 保活访问过的视图，切页只切 `.view-hidden`
  （`display:none`），不再用 `{#key app.view}` 销毁重建。核对台 `<video>`、波形、表格滚动与 AI 页
  草稿留在原节点；**离开核对台且仍在播放时必须暂停**。AI 润色的 `polish` / `reshape` 两个兼容路由
  由 `AiPolishPage` 同时挂载、按模式显示。
- **不用原生阻塞框**：破坏性动作统一 `await confirmSheet(...)`，宿主
  `components/ConfirmSheetHost.svelte` 独立挂载并复用 `ModalSheet`。Esc / 取消 / 关闭返回 `false`，
  确认返回 `true`；**宿主未就绪时也必须返回 `false`**（不得静默放行）。

**验收**：`cd desktop && npm run build` 后至少真验证——单击跳转、抖动单击不建选区、刻度 / 播放头 /
进度条拖动、字幕块整体与两端拖动、⌘Z 一次回退整块、播放头同步表格与检查器。

#### 3.4.1 导出目录与转写自动保存

- 导出目录解析唯一实现在 `core.settings.resolve_export_dir()`：请求带的 `export_dir` →
  `settings.json` 的 `export_dir` → `~/Library/Application Support/KikuSub/outputs`。
- 输出文件名由 `core.pipeline.output_suffix()` / `core.export_naming.py` 决定，**不在**渲染层拼名：
  `{stem}{slice}.{file_tag}{ext}`（转写，`file_tag` 来自 `core/engines.py`，未知引擎回落引擎 key）、
  `{stem}.{version}.reviewed{track_suffix}{ext}`（核对期保存）、`{stem}{suffix}{ext}`（导出）。
  同名不覆盖，走 `next_available_path()`。
- `TranscribeRequest.export_dir` 与 `Session.review_source.engine` 一起回落盘产物旁边，报告与
  导出的目录永远一致。
- 缩略图：`core/thumbnails.py` 经 `GET /api/media/thumb?path=…` 出图（`thumbnail` 缓存键含 `version`），落
  `{output_dir}/thumbnails/`，按 mtime + size 失效；`write_text_atomic()` 写盘。
- 导入字幕仍走 `window.kikusub.pickSubtitle()`（只认 srt / vtt，`defaultPath` 取上次目录），
  **不要**复用 `pickProposal()`。

#### 3.4.6 核对台专业剪辑操作

> 目标是把核对台从「点一下、拖一下」补成能靠键盘逐帧精修的剪辑台。所有键都进
> `shortcuts.svelte.ts` 同一张表，可在 ⌘K 重绑；文本框 / 输入框 / 下拉 / range 滑杆 /
> contenteditable 内一律让位。

- **逐帧 / 逐秒**：`←` / `→` 一帧，`⌘←` / `⌘→` 一秒。
  - 帧率来自 `MediaInfo.video_fps`（`server/media.py` 的 ffprobe `avg_frame_rate` 优先、
    `r_frame_rate` 兜底）；纯音频 / 未知帧率回落 `FALLBACK_FPS`。
  - 逐帧用帧号取整再 ±1，避免连续按键累计浮点漂移；步进前 `video.pause()`，结果 clamp 到
    `[0, duration]`，再走统一 `seekTo()`。
  - **高速连按必须以同步写回的 `play.time` 为基准**：`seekTo()` 是同步的，而 `video.currentTime`
    在异步解码完成前还是旧值；读后者会让连按原地踏步。`lib/transport.svelte.ts` 的注释与
    `verify_review_transport.mjs` 的 10 连按断言守着这条。
  - `←/→` 与 `⌘←/⌘→` 在核对台显式 `preventDefault()`；主进程没有 history accelerator，但仍加
    导航守卫，避免任何组合把页面带离应用。输入控件内的方向键保持原生行为。
  - `allowOnControls` 只放行按钮 / 链接：点过播放按钮后方向键仍生效；
    textarea / input（含 range）/ select / contenteditable 永远让位。
- **入点 / 出点**：`Q` / `E` 把当前字幕的入点 / 出点对齐播放头。
  - 纯校验在 `lib/cueEdit.ts`：入点必须 `< end - 0.05`，出点必须 `> start + 0.05`；失败只 toast。
  - 提交走 `updateCue()` → 服务端一步历史，⌘Z 可撤回。
  - **只作用于 `play.selected`**；多选状态不改其它块。
- **切割**：`W` 在播放头切割当前字幕，复用 `splitCueAt()`；右键与键盘共用 `canSplitAt()` 的
  0.05 秒边距，**禁止两套口径**。播放头不在当前字幕内 / 太靠近两端只 toast。
- **试听**：`⇧Space` / 行内 ▶ / 双击都调 `previewRange(cue.start, cue.end)`，复用现有 `stopAt`，
  播到句末自动停；**重复触发必须重播**（起播等 `onLanded`，见 §0 第 11 条）；不 seek 到别处、
  不改缩放、不改跟随。
- **磁吸（`N`，默认开）**：拖底部字幕块时吸附播放头与邻句边缘，`--accent` 虚线参考线。
  - 纯函数在 `lib/cueSnap.ts`（`clampCueDrag()` / `planCueDrag()` / `updateCueDrag()` / `mergeCuesAt()` /
    `neighborBounds()`）；候选在 `beginCueDrag` 时冻结（含当时播放头），拖动中播放头继续走不会抖；
    抓取半径换算成秒后封顶 120ms；带滞回。
  - clamp 后边缘不再等于候选就丢弃参考线（**不画骗人的线**）。只作用于 `cue-move / cue-l / cue-r`，
    **不碰**单击跳转、框选、播放头擦洗、进度条。
  - 偏好存 `localStorage['kikusub.snap']`；开关不进历史。
- **全片适应（`⇧Z`）**：`lib/timelineView.ts` 的 `toggleFitView()` 记住当前视窗切到全片再恢复；
  不改跟随，不改聚焦公式。
- **倍速（`1` / `3` 连续调，`⇧1` / `⇧3` 粗调，`2` / `⇧2`）**：区间 0.25×–4×，**无极**。
  - `1` / `3` 各 −0.1 / +0.1 并播放（到端点停住，**不循环**）；`⇧1` / `⇧3` 各 −0.5 / +0.5；
    `2` 暂停并保留倍速，`⇧2` 归 1×。
  - 纯逻辑在 `lib/playbackRate.ts`（`MIN_RATE` / `MAX_RATE` / `KEY_STEP` / `COARSE_STEP` /
    `PRESETS` + `clampRate` / `stepRate` / `speedLabel` / `rateToSlider` / `sliderToRate`）。
    **两位小数归整**：`stepRate(1.1, -0.1)` 正好是 1，浮点尾巴不会写进 `playbackRate`。
  - 走带条时间码右侧**常驻**一枚倍速胶囊（`components/review/ReviewRateControl.svelte`，
    类名 `.tp-rate` 保留给回归脚本）。**1× 时也在**——2026-12-11 之前只在非 1× 时渲染，结果界面上
    没有任何倍速入口，这是用户「不知道能调」的直接原因。
  - 点胶囊开浮层（`PopoverControl`，守卫 `popover-portal-guard`）：读数 + **对数刻度**滑杆 +
    九档预设 + 键位提示。对数映射下 `1×` 恰在正中——线性映射会让 0.25–1 占掉八成行程，而真正要
    细调的是 1–3×。
  - 滑杆**不吸附格点**（1.13× 这种值就该能停住），且拖动不 toast（`oninput` 每帧都触发会刷屏）；
    只有键盘步进与预设胶囊才 toast。
  - **上限 4×**：Chromium 支持到 16×，但变速不变调之后 4× 以上的可听性没意义。
    **若某平台在高速率下丢音频，先把 `MAX_RATE` 降到实测有声的上限并把结论写在这里**，
    不要留一个静音的档位。
  - 显式 `video.preservesPitch = true`，日语台词变速不变调；换片静默复位 1×。
    胶囊与滑杆都**不是历史编辑**。
  - `setRate()` **不 `requireMedia()`**：没有媒体时也允许先摆好倍速（`attachVideo()` 会带上当前值）；
    键盘步进仍提示「先导入媒体」。
  - **不做真倒放**：HTML5 `playbackRate` 不支持负值，定时 seek 模拟反向会与 rAF 推进 / 音频解码
    打架；产品上只承诺倍速。
  - **回归**：`desktop/test/playbackRate.test.mjs`（夹取端点 / 步进 / 浮点归整 / 对数三锚点 /
    预设往返 / 1.13× 不被吸附）、`tools/shots/verify_review_transport.mjs`。
- **拖到边缘自动滚动**：拖动播放头（顶部刻度条 / 播放头两侧）越过左右缘后，视窗与播放头**同步**
  推进——播放头在屏幕上钉住不动，媒体时间继续走，不用「松手 → 双指平移 → 重新抓播放头」。
  往左完全对称。
  - 越界距离归一化后取幂，封顶「屏/秒」（`EDGE_PAN_SCREENS`，跟着缩放走）；刚压过边缘另有
    `EDGE_PAN_BASE`「爬行」速度（窗口最大化时指针推不出多远，靠它仍能继续滚）；压住一段时间后
    二次加速。数值见 `lib/scrub.ts`。
  - **必须收到过 `pointermove` 才武装**（`scrubPan.arm/move/reset`）：单击刻度条时指针本来就在
    近缘热区里，按一下不能把画面自己带走；松手、外部 `seek()`/`seekNonce` 都会复位，
    片头 / 片尾被 `clampTimelineView` 夹住后不再推进。
  - 越界时指针先夹回可视区再算时间（`timeAt` 不能被越界坐标一步跳到视窗外）；`revealPlayhead`
    仍然只在松手（`onFinish`）时调用一次。**不碰单击容差、进度条 click-to-seek、聚焦公式与跟随偏好。**
  - **零运行时相对导入**：擦洗状态机 + 推进器 + 速度数学都在 `lib/scrub.ts`，视窗 clamp 由调用方
    注入 `clampStart`（不复制 `clampTimelineView`）。原因是 `node --test` 直接加载 `.ts` 时 ESM 不给
    无扩展名相对路径补 `.ts`，`lib/` 里被单测覆盖的模块都遵守同一条。
  - **回归**：`desktop/test/scrub.test.mjs`（速度曲线 / 起步速度 / 对称 / 加速 / 单击不滚 /
    片头片尾 / 松手即停 / 擦洗器）、`tools/shots/verify_scrub_pan.mjs`。
- **历史与红线**：入点 / 出点 / 切割走服务端统一历史；步进、试听、磁吸、全片、倍速**都不进历史**。
  吸附只叠加在 `cueDragTimes()` 之后，不碰既有交互口径。
- **回归**：`desktop/test/frameStep.test.mjs`、`cueEdit.test.mjs`、`cueSnap.test.mjs`、
  `timelineView.test.mjs`、`playbackRate.test.mjs`、`scrub.test.mjs`；Python
  `tests/test_media_probe.py`；真实界面 `verify_review_transport.mjs` 与 `verify_scrub_pan.mjs`。

#### 3.4.7 核对台工作现场持久化

用户报障：「核对到第 137 条，去转写页再回来，视窗回到全片、播放头回到 0」；以及切页回来波形先白
一帧、同一段包络反复请求。两件事都在 `desktop/renderer/src/lib/reviewViewport.ts`（纯函数 +
模块级缓存），组件只接线。

- **波形包络缓存（仅内存）**：键 = `媒体 id | from | span | bins`，LRU。命中时**同步**写回
  `peaks / peaksFrom / peaksSpan`，不走防抖、不再请求 `/peaks`——切页回来第一帧就有波形。
  只存内存：包络是派生数据，没有跨重启价值；视窗宽高变了 `bins` 变，旧分辨率不会被复用
  （否则画成锯齿）。
- **每部影片的现场快照**：`{cueIndex, cueTime, playhead, viewStart, span, selection}`，按**媒体文件
  路径**（不是 media id：重启后 id 会变）写 `localStorage['kikusub.reviewViewports']`，最近 50 部
  （LRU，`updatedAt` 淘汰）。同一位置重复写会被跳过（核对台每 1.5s 落盘一次，播放头静止时不该
  每次都全量写盘）。
- **时序**：恢复只在 `<video>` 的 **loadedmetadata** 之后发生（早于它写 `currentTime` 会被浏览器
  丢掉）；缩放 / 选区按 `duration` 夹紧（`planViewportRestore`），越界或损坏的快照安全降级为
  「不恢复」。每次换片只恢复一次（`restoreDoneFor`）。
- **换片先落盘**：媒体变化 effect 在复位 `viewStart / viewSpan / play.time` **之前**先把上一条落盘；
  定时器回调与清理函数都校验 `app.media.path === 捕获值`，避免换片后旧闭包用归零后的状态覆盖
  上一部片的现场。
- **显式跳转优先**：`focusRange()`（双引擎复核 / 质检面板 / 报告页 / 翻译页点时间码）先
  `markExplicitJump(path)`；核对台恢复前 `takeExplicitJump(path)` 命中就**整次跳过**历史恢复。
  标记带路径，只影响那一次、那一部片——**不能用一个全局布尔**，否则用户从别的页面跳转后再换片
  会被上一次的标记影响。
- **选中行恢复**：`resolveCueIndex()` 先看下标是否还指同一时间（±0.5s），字幕表被重新转写 / 导入
  替换后按 `cueTime` 找最近的一条；找不到就不动。
- **旧数据兼容**：没有新格式快照时退回 `localStorage['kikusub.lastPosition']`（旧版只记一个全局
  播放头），升级不丢现场；`openMedia` 不再单独 seek 一次，避免两处恢复互相覆盖。
- 逻辑全在 lib（`lib/waveformCanvas.ts` 承担画法、`lib/findMatches.ts` 承担查找命中计算），
  `views/ReviewView.svelte` 只接线（红线 11）。
- **回归**：`desktop/test/reviewViewport.test.mjs`（LRU / clamp / 显式跳转优先级 / 旧键迁移 /
  缓存键）、`tools/shots/verify_review_viewport.mjs`。

#### 3.4.8 短选区「轻声兜底」（只作用于核对台人工短选区）

整片转写里 VAD 没切出语音时返回空结果**是对的**（静音 / 雨声会被幻觉成字幕），但人工框选 2 秒
有人在说话的气声句，默认阈值（Whisper 0.25 / Qwen 0.30）切不出来就会报「未检测到有效语音」
——用户听到的和界面报的相反。

- **触发条件只有一处**：`server/routes_jobs.py` 把 `short_clip_fallback` 置为
  `payload.apply == "replace_range"`，即「转写选区 / 重转此句 / 质检补录」。
  **整片转写与追加（`replace` / `append`）永远是 False**，VAD 挡幻觉的防线不动。
- **降级链**（`core/short_clip.py`，纯函数 + 可注入重试）：
  1. 先按当前参数跑（含用户自己调过的阈值）；
  2. 空且选区 ≤ 20s：阈值降到 0.05 静默重试一次；
  3. 仍空且选区 ≤ 12s：跳过 VAD，整段（保留 dynaudnorm）经 `engine.transcribe_window()` 送模
     一次，产出一条覆盖选区的字幕；
  4. 再空才让 `pipeline` 报「未检测到有效语音」。
- 字段名按引擎族的真实 schema 取（whisper `threshold`，qwen / sherpa `vad_threshold`），
  **不另造映射**；用户已经把阈值调到 0.05 以下时跳过第 2 步。取消在任何一步之间生效，整段解码
  期间的取消被吞成「没有结果」，不报成失败。
- **未改动**：`core/params.py` 的默认值、`tools/eval/` 与 `baseline.json`、整片转写、质检门控。
  Sherpa 新增的 `transcribe_window()` 只服务窗口复核与这条兜底。
- **回归**：`tests/test_short_clip.py`、`tests/test_pipeline.py` 的 short_clip 用例（含
  「整片绝不做整段送模」）。

#### 3.4.9 章节 / 时刻点标记

- **数据**：`{id, start, end?, title}`；`end === null` = **时刻点**，`end` 有值 = **场景区间**。
  上限 500 条、标题 120 字。唯一实现在 `core/chapters.py`（`ChapterMark / normalize_marks /
  layout_chapters / ffmetadata_text`），**前端不算顺序 / 衔接**。
- **衔接与防重叠**（`layout_chapters`）：按 `start` 稳定排序 → 夹进 `[0, duration]` → 区间不超过
  下一个标记起点 → 时刻点结束于下一个起点或片尾 → 长度 <1ms 丢弃。首个标记晚于 0 时**补一个
  「开场」章节**：MP4 的章节是一条文本轨，ffmpeg 会把首章强行拉回 0；不补的话「12s 的时刻点」
  在 MP4 里会跳到片头。MKV 本来能保住起点，但两份容器同一份章节表更可预期。
- **持久化**：`{output_dir}/chapters/{stem}.{path+size+mtime}.chapters.json`（原子写）。
  路径 + 大小 + mtime 分段：重新压制的同名片不会套上旧章节。`server/routes_session.py` 的
  `bind_media` 换片时 `session.sync_chapters()` 恢复。
- **历史**：标记进 `Session.history` 那条统一时间线（`HistoryState.chapters`），**没有第二套撤销栈**。
  整表提交 `POST /api/chapters`（`{marks, label}`）→ `session.set_chapters()` 先
  `ensure_baseline()` 再落一步 `_record(label)`，所以新建 / 改名 / 改时间 / 删除都是「一次操作 =
  一步 ⌘Z」；`_apply_state` 撤销时同时把边车写回磁盘（重启后不会看到撤销前的内容）。
- **界面**：`components/ChapterTrack.svelte` 覆盖在刻度条下沿（`top: RULER_H`，6px 色条 + 旗标；
  覆盖层 `pointer-events:none`，只有旗标可点——**不能吃掉刻度擦洗**）。`ChaptersPanel.svelte`（`components/ChaptersPanel.svelte`）是检查器第三个页签
  「章节」，数据经 `lib/chapters.svelte.ts`：
  - 上半是「新建」：一行可选标题（回车 = 有选区则建区间，否则插时刻点）+ 两枚动作；
  - 下半每条标记一行：名称 + 时间（点击跳转），行内图标是「对这一段做什么」——处理范围 /
    加入转写选区 / 补起点·补终点 / 编辑 / 删除，解释都收进 `title`；
  - **底部常驻说明文字已删除**（用户报「说明文字太多」）。行内操作默认
    `opacity: .55` 而不是全藏：全藏等于让用户以为这一行不能操作。
  - 导入 / 历史 / 换片统一经 `lib/chapters.svelte.ts`。
- **导出**：见 [export-and-prompt.md](export-and-prompt.md) §3.8.2。导出页开关走
  `setExportChapters()`（进统一历史），有标记时默认开并显示数量。
- **章节草稿：把时刻点补成区间**：整段十几分钟在放大态一屏装不下、框选根本够不着，
  所以两个端点**分别落位**：
  - 时刻点行有「补起点 / 补终点」两枚按钮：把该点放进草稿的一端，另一端待定；
  - 草稿期间可以随意缩放、平移、逐帧、播放；时间轴从待定端到锚点画**虚线预览色带**，面板显示
    「若取当前播放头 → 时长」，两处读同一个 `span()`；
  - `I` / `O`（`review.chapterStart` / `review.chapterEnd`）把播放头落成起点 / 终点。
    **锚点那一端不许被误按覆盖**：另一端还没补时按错只提示，两端都落位后才能互相微调——否则
    「这里是章末」这条辛苦找到的信息会静默丢掉；
  - 「保存章节」按源标记 id **原地**升级成区间：一步历史，⌘Z 回到时刻点；`Esc` 撤草稿、不写历史。
    草稿只在渲染层（不进服务端、不进历史），换片 / 源标记消失时自动作废；
  - 草稿期间整块「新建」区隐藏，避免两个添加入口同时活着；
  - 纯逻辑在 `lib/chapterDraft.ts`（零运行时导入，`node --test` 直接加载）：最短 0.2 秒、端点越界
    拦截、毫秒取整（波形点击算出的 9.99998 不会显示成「00:09.1000」）。
  - 回归：`desktop/test/chapterDraft.test.mjs`、`tools/shots/verify_chapter_draft.mjs`；
    `verify_chapters.mjs` 的编辑按钮按 `aria-label` 定位（时刻点行多了两枚按钮，按位置取会错）。
- **自动命名**：时刻点补成区间、或选区设为章节且没给标题时，按片中位置自动命名。模板是
  `settings.json` 的 `chapter_name_template`（默认 `章节{num}`，设置页「外观与朗读 → 章节命名」）：
  `{num}` → 中文数字，`{n}` → 阿拉伯数字。纯函数 `lib/chapterNaming.ts`；后端 `core/settings.py` 的 `normalize_chapter_template`
  与前端 `normalizeTemplate` 是同一套收敛（空 → 默认、
  没有占位符 → 补 ` {num}`、超长截前缀但保留占位符）。
  - **只改自动标题**（空 / `时刻点 HH:MM` / `场景 HH:MM–HH:MM`）：用户自己起的名字绝不被覆盖。
  - 序号只数**区间章节**（时刻点不算），按 `start` 升序。算出来的号若已被占用（后补一个更早的
    章节），**顺延到下一个空号**——既不静默重排既有名字，也不留重名。
  - 回归：`desktop/test/chapterNaming.test.mjs`、`tests/test_server_settings.py::
    test_chapter_name_template_defaults_and_normalizes`、`verify_chapter_panel.mjs`。
- **加入转写选区**：区间章节行内多一枚「⧉」（`aria-label="加入转写选区"`），把这一章的起止写进
  转写页两个时间框并切页（`useChapterAsTranscribe()`）。它与选区工具条的「同步到转写页」共用
  `app.slice` 一次性消息（`lib/transcribeSlice.ts` 读走即清空），所以「只转这一章」不必回波形上
  重新框选。**时刻点没有这个入口。**
- **端点拖动 + 边缘自动平移**：区间章节的两端可以在时间轴的 6px 色条上直接拖。
  - **拖旗标 = 改起点**，拖过单击容差才算拖，**单击仍然是跳转**（同一枚按钮上两种手势，阈值是
    唯一判据）；右端另有一枚抓手改终点。
  - 抓手命中区 12×12、视觉仍是 2px 深色竖线（色条只有 6px 高，**不许为了好抓把它撑高**）。
    时刻点没有抓手——它没有区间可改，只有单击跳转。
  - 拖动中只改渲染层的 `drag` 快照（色带随时跟手，还带 `mm:ss.mmm` 气泡），松手才
    `updateMark()` 提交：**一步历史**，⌘Z 一次撤回；没改动就不写。
  - **拖动不 seek**：拖到左右缘时视窗继续平移（复用 §3.4.6 的 `createScrubPan`，`isDragging` 由
    「正在拖章节端点」提供），`advance(delta)`
    推进的是**端点时间**而不是播放头——播放头停在原处，画面不跟着跳。
  - 端点范围与服务端 `core/chapters.py` 同口径：起点 ≥ 0 且 ≤ 终点 − 0.2；终点 ≥ 起点 + 0.2 且
    ≤ 下一条标记起点 / 片尾。纯函数在 `lib/chapterEdge.ts`。
  - **顶部刻度条仍是专属擦洗区**：旗标与抓手都在它下方的 6px 色条里，覆盖层整体
    `pointer-events: none`，只有这两类子元素例外。
  - 回归：`desktop/test/chapterEdge.test.mjs`、`tools/shots/verify_chapter_edge.mjs`。
- **「仅处理此片段」**：区间章节的操作区多一个按钮，把这个章节设为**处理 / 导出范围**
  （`setExportClip()`，进统一历史）。润色、翻译、导出三页共用这一份；时刻点不提供该入口
  （它是点，不是可处理的片段）。契约见 [ai-proposal.md](ai-proposal.md) §3.7.8。
- **覆盖率是派生量**：每章那排徽标（句数 / 已译 / 过期 / 人耳 / 质检）由后端按
  **当前字幕表**现算（`routes_chapters.py::_coverage_for_window`，无缓存），字幕变了得由前端
  主动重算：`cues / translations / qa` 推进而 `chapters` 没动时，`workspaceSync` 调
  `refreshChapterCoverage()`（`lib/chapters.svelte.ts`）——**只按 id 合并 `coverage`
  （`lib/chapterCoverage.ts`），绝不整表替换 `marks`**，否则用户正拖的端点 / 正改的标题会被
  服务端版本弹回去。编辑态与字幕刷新一起推迟，由「外部已更新 · 刷新」拉齐。
  回归：`desktop/test/chapterCoverage.test.mjs`、`verify_workspace_sync.mjs` 第 5 项
  （2026-12-12 修：Agent 分章转录完成后仍显示「0 句」）。
- **回归**：`tests/test_chapters.py`（衔接 / 夹紧 / 重复 id / 转义 / 持久化 / 一步历史 / 撤销写盘）、
  `tests/test_export_chapters.py`（三种模式 + `ffprobe -show_chapters`）、
  `tools/shots/verify_chapters.mjs`。

#### 3.4.29 时间轴体检、校对断点、疑难句与音频急救

##### 时间轴物理可读性 QA（同一块「质检待核」面板）

- **两个来源，一块面板**：`QaPanel` 顶部「听写质检 / 时间轴体检」两个页签
  （`localStorage['kikusub.qaSource']` 记住）。听写质检读服务端队列；时间轴体检**从当前字幕表
  实时派生**（`lib/timelineQa.ts`，纯函数），问题修好就自动消失，不落盘、不进历史、不新增主页面。
- **三类判定**：阅读速度（CPS）、最短 / 最长时长（闪轴 / 超时）、时间轴碰撞与间隙。
  **阈值表不在本文抄写**——真源是 `lib/timelineQa.ts` 的 `LANG_PROFILES`，空态里直接写出当前档位
  （中文 / 日文 / 英文各自的 warn / error 与最短 / 最长 / 间隙毫秒），用户看到的永远是代码里的值。
  - 计数口径照抄 `MontageSubs/subtitle-translator` 的
  `app/src/lib/subtitle/common/lineMetrics.ts`（`scanWeights` / `evaluateReadingSpeed`）：
    拉丁词 2.5、数字 0.5、非 ASCII **字母数字**才计 1、撇号仅在词内时黏住词、按**码点**遍历、
    `{\...}` 覆盖标签与 `<i>/<b>/<u>` 先剥、分母下限 1ms、判定**严格大于**。
  - `LANG_TARGETS` **已删除**：它曾与报警线对不上，等于两套标准。
  - 阈值来源：中日英各自的官方 `cps` 在 `subtitle-translator` 的 `readingProfiles.ts`，
    error 档统一按 ×1.25 换算。
  - **刻意不采用** ST 的 `GAP_THRESHOLD_MS = 200` / `MAX_OVERLAP_MS = 1000`
    （`sentence/timing.ts`）：那是**句子归并**阈值而非判废线，
    拿来当 QA 线会把正常呼吸全报成问题。间隙按**两帧**换算；**0ms 无缝衔接合法**，只有
    `0 < gap < 2 帧` 才报；任何正重叠都是 error。
- **双语同一块**：同 `(start, end)` 的多行聚成一块，时长类只报一次；阅读速度**逐行按各自语言算、
  取最紧的那一行**（只算日文会让中文译文超速永远看不见）。
- **定位**：点条目 `jumpToCue()`（选行 + seek，不改缩放）；碰撞 / 间隙取后一条。
- **一键对齐**：间隙把前一条 out 点延到后一条 in 点（后一条完全不动）；碰撞优先收前一条 out 点，
  收完不足 200ms 则改为推后一条 in 点；两边都收不动时返回 null、只提示手动拖。提交走
  `applyCueTimes(changes, '对齐时间轴：…')` → 整表一次 `POST /api/cues`，**一步 ⌘Z**；
  拖动预览与落盘用同一个 `planTimelineFix()` 结果。
- **回归**：`desktop/test/timelineQa.test.mjs`（阈值与判定）、`desktop/test/timelineQaDismiss`、
  `tools/shots/verify_review_2026_11_27.mjs`。

##### 校对断点 / 进度书签（全片唯一的水位线）

- **语义**：像校对员停笔时把一支蓝铅笔横压在台本某一行下面。全片只有**一条**水位线，和章节 /
  时刻点（多点索引）不是一回事，所以**不并进章节列表**。
- **数据**：`{time, cue_index, cue_start, cue_end, text, at}`。`time` 是 seek 的准绳，后四项是当时
  那一句的身份快照；服务端 `core/review_bookmark.py` 按「媒体路径 + 大小 + mtime」指纹落盘到
  `{output_dir}/bookmarks/…bookmark.json`（原子写、写不进去不挡编辑）。同名片源换版本 /
  同名不同目录不会串台。
- **就近落回**（`lib/reviewBookmark.ts`）：① 下标还在且起止差 ≤0.6s（或原文相同）→ 用下标；
  ② 否则时间码落在哪一句 → 用那一句；③ 都不行 → 起点最近的一句兜底。所以中间删一句、切一刀，
  断点也不会「莫名丢失」。
- **⌘B 标记 / 更新**：**光标在哪，断点就在哪**。
  - 播放头落在某句里 → 标到那一句；
  - 播放头落在两句之间的**空隙** → 标到「起点在它之前、离它最近」的那一句（刚看完那句），
    **不再无脑 +1**；
  - 断点已经在那里 → 什么都不改，只提示「已在此」；没有字幕 → 标播放头。
    `⇧⌘B`（`review.gotoBookmark`）一键跳回。
  - **推进是独立动作**：`⌥⌘B`（`review.advanceBookmark`）或 Shift 点铅笔，严格「断点 +1」，
    **与光标无关**（推进若也看光标，推进一次后断点已前移、光标没动，再点就会跳回去）。
  - 旧实现在空隙里点一下就 +1、连续点还会横跳，根因是只判断「断点是否在当前选中句上」；
    纯计算与回归在 `lib/reviewBookmarkPlan.ts`。
- **统一历史**：断点进 `Session.history`（`HistoryState.bookmark`）。标记 / 推进 / 清除各是一步，
  ⌘Z 能退回上一处；`_apply_state` 同时把边车写回磁盘，撤销后重启看到的是撤销后的状态。
- **界面（零占用）**：未设置时表格表头只有一枚铅笔按钮；设置后是「第 N 句 · 时间码」徽章
  （点 = 跳回，× = 清除），对应行下沿一道 2px `--accent` 蓝铅笔线（**不是第二个选中态**，
  不加底色），波形刻度条下沿一枚小记号（`pointer-events:none`，不吃刻度擦洗）。
  清除按钮的 label 写「清除校对断点」。
- **导入页续接**：`localStorage['kikusub.reviewBookmarks']`（最近 50 部，LRU）只是**只读摘要**，
  由核对台把服务端权威值同步进去；「最近打开」每一行元信息后面显示「上次校对到第 N 句 · 时间码」。
  不为了这一行去请求服务端，也不复活已删掉的「继续当前工程」卡。
- **回归**：`desktop/test/reviewBookmark.test.mjs`、`tests/test_review_bookmark.py`、
  `verify_review_2026_11_27.mjs`。

##### 指针焦点让位：编辑后点波形，空格立刻播

> 触发：在「当前条目」改完一句原文，直接用鼠标点波形想接着用空格播 / 暂停——空格却把字打进了字幕框。

- **根因不是空格动作失效**：`review.togglePlay` 本来就没有 `allowInTyping`，快捷键解析按设计
  让位给文本输入；而鼠标点在 `<canvas>` 上不会让 `<textarea>` 失焦，浏览器仍认为用户在打字。
  所以修法是**指针动作负责移走焦点**，不是让空格无视文本框（那会让打字时误触播放）。
- **触发点只有三处画布**：波形主体（含底部字幕轨道）、顶部刻度 / 播放头擦洗区、视频进度条。
  三处在 `pointerdown` 的最前面调同一行
  `takeCanvasFocus(e, document.activeElement, flushCueDraftForCanvas)`——判定是纯函数
  `lib/reviewFocus.ts`（`isTextEntryElement` / `shouldFlushOnCanvasPointer`），接线在
  `ReviewView.svelte` 的 `canvasFocus()`。
- **先提交、后失焦，但不 await**：`flushCueDraft()` 发起 PATCH 后立刻 `blur()` 并返回，原来的
  seek / 选句同步执行——等待网络回来的那几帧会把 pointerup/click 吞掉，用户看到的是「点波形没反应」。
  `blur()` 还会同步触发 textarea 自己的 `onblur={commit}`，两条路径按「文本是否变化」短路；
  `CuePane.commitSource` 用 `id:text` 锁住同一份草稿，回包前不重复提交，保证**一次编辑 = 一步历史**。
- **不许扩大范围**：不使用全局 `window.blur()`，不监听全站 `pointerdown`。点在浮层里的输入框
  （选区悬浮条、查找框）上时 `takeCanvasFocus` 直接返回 false——那属于编辑动作本身，抢焦点会让
  刚点的输入框立刻失焦；检查器内部「换到另一个输入框」仍走原生 blur 提交语义。
- **不改变既有契约**：单击容差、拖动选择、字幕轨道命中优先级、`pending` → `select` 升级都在原处，
  指针动作的顺序只是「先让位，再判定」。
- **回归**：`desktop/test/reviewFocus.test.mjs`、`tools/shots/verify_review_cue_flags.mjs` 的 A 段。

##### 校对断点徽章：跳回 / 更新 / 清除三个独立动作

> 触发：用户报「已经有断点了，再点铅笔又回到旧点」——那正是旧徽章同时承担跳回与更新造成的。

- **分工固定**（`lib/reviewBookmarkActions.ts` 算动作与文案，组件只渲染）：徽章本体「第 N 句 ·
  时间码」= **跳回**（`gotoBookmark()`，⇧⌘B）；铅笔 = **设置 / 更新 / 推进**（`markBookmark()`，⌘B）；
  × = 清除（`clearBookmark()`）。
- **铅笔文案随真实动作变**：无断点 → 「标记校对断点」；断点在别的句子上 → 「更新校对断点到当前句
  （覆盖旧水位线）」；断点就在当前句 → 「推进校对断点到下一句」。徽章的 `aria-label` **永远是
  「跳回校对断点：…」**，绝不自称更新。
- **句号按当前表就近解析**：徽章调用 `bookmarkLabel(bookmark, undefined, app.cues)`，显示的句号与
  「跳回会落在哪一句」是同一份 `resolveBookmarkIndex()` 结果。中间删过一句之后，快照里的
  `cue_index` 只是当时的身份，界面不能照抄它。
- **语义与历史不变**：仍是全片唯一一条水位线；标记 / 推进 / 清除各一步 ⌘Z，撤销后边车同步写回
  磁盘；点铅笔前仍先 `flushCueDraft()`，水位线不会绑到旧文本上。
- **回归**：`desktop/test/reviewBookmarkActions.test.mjs`、`verify_review_cue_flags.mjs` 的 B 段。

##### 疑难句标记与音频片段导出

> 触发：专业字幕组交片前会有一批「这句先用近似文本占位、之后要回听」的句子。质检待核 / 双引擎
> 差异 / 校对断点都不是这种**人工回顾待办**。

- **语义固定**：`uncertain` 是用户自己按下的「待回听 / 低把握」。它**不改字幕文本**、不宣称识别
  置信度、不自动重转，也不与质检队列混用。页边记号与质检的三枚记号并存，是「我自己的待办」那一层。
- **数据与身份**：`SubtitleCue.id` 是稳定身份（`core/review_flags.py` 按「起止毫秒 + 归一化文本」
  算确定性 id；同内容重复条目加盐）。旧数据没有 id 时由 `assign_missing_ids` 补号，所以同一份 SRT
  读两次得到同一组 id。标记存 `{id, start, end, text, at}`，`id` 是主身份、后三项只在「整表被外部
  替换、id 全换」时做一次唯一匹配的兜底。
- **继承规则**：

  | 编辑 | 标记怎么走 |
  | --- | --- |
  | 改文字 / 改时间（id 不变） | 保留，锚点文本与时间刷新 |
  | 切成两句 | **两句都继承**（疑点静默丢失比多标一句更糟） |
  | 合并多句（任一有标记） | 合并后的句子保留标记（只留一条） |
  | 删除标记句 | 标记随之消失 |
  | 整表替换（导入 / 整片重转） | 只在 id 或「唯一锚点」能匹配时保留，否则清除 |
  | 撤销 / 重做 / 历史跳转 | 随历史快照一起回滚 |

- **历史只有一条线**：`HistoryState.uncertain` 与 cues 在**同一份** `WorkspaceState` 里，标记 /
  取消各是一步 ⌘Z。**禁止**给标记单独建撤销栈，也**禁止**只写 `localStorage`（跨重开与撤销都不可靠）。
- **落盘**：`{output_dir}/bookmarks/{stem}.{路径+大小+mtime 指纹}.uncertain.json`，原子写；与断点
  同一套指纹，同名换版本 / 同名不同目录都不串台。写不进去不挡编辑。
- **API**：`GET/POST/PUT /api/cues/uncertain`（`index` 或 `cue_id` 二选一；`on` 省略 = 切换；
  PUT 按 id 整组替换）。快照（`_snapshot`）总是带 `uncertain`。
- **界面全部零高度**（用户否掉了常驻横条）：
  - **禁止**再出现「表格上方常驻一条疑难筛选条」或「检查器里常驻一行全片疑难计数 / 导出片段」
    ——疑难是低频个人待办，长期吃纵向空间等于少一整行字幕（1360×838 实测）。
  - 表头左起是 `components/review/UncertainCueBar.svelte`，右边紧跟校对断点徽章
    （`ReviewBookmarkChip.svelte`），两者在同一个 `.hdr-tools` flex 簇里**并排**：
    0 条标记 → 疑难胶囊**什么都不渲染**（不是灰态、不是占位）；有标记未筛选 → 一枚「⚑ N」胶囊，
    点它进入筛选；筛选态 → 同位置换成「k/N ‹ › ✕」，`‹/›` 走 `stepFlag()`、`✕` 清空全部标记。
  - **表头叠字 bug**：断点徽章曾写成 `position:absolute; right:52px`，完全脱离 `.hdr-tools` 的 flex
    流——父级只量到疑难胶囊的宽度、徽章又钉在同一个右缘上，两者直接**叠在一起**。
    规矩：**表头簇的定位只归 `.hdr-tools` 管，子组件一律在流内**（`position:relative;
    flex:0 0 auto`），谁也不要自己 `right:` 到父级坐标上。
  - 表格页边（`--cue-margin-w`）是**三格固定排布**：质检记号 → 句号 → 疑难小旗（**永远占位**）。
    修过的两个 bug：① 小旗原本绝对定位在页边左缘，正好压住质检记号；② 小旗原本只在有标记时插进
    flex 流，会把该行句号挤左、整张表的句号列歪成锯齿。现在小旗是固定一格，没标记时只是没有图形。
  - 疑难标记的**入口收敛为三处等价**：检查器时间码行的旗标（`aria-pressed` 同步）、**表格行右键**、
    **波形字幕条右键**（两者共用 `ReviewContextMenu`），外加表格行悬停时的 `.row-flag-btn`
    （已标记时常亮朱色）与 `⌥⌘U` 快捷键。
- **筛选是视图投影**（`lib/reviewFlagTable.ts`）：筛掉的是**渲染行**，不是字幕表。行号仍取
  `app.cues` 的真实下标（表格用 `view.rowIndices[k]`，**不再自己按 `rowStart + k` 推算**——否则
  筛选后行号整体错位）。关闭筛选即回全量列表，标记不受影响，筛选开关也不进历史
  （`lib/reviewFlags.svelte.ts` 的 `flagFilter`）。
- **筛选进出必须重新定位**（用户报障：「点黄色铅笔退出疑难句状态，就回不到原本那个字幕条了」+
  「退出后哪怕在波形上点刚刚那个字幕条，底部字幕也不跳转」）。根因两层，都在「行号投影换血」：
  1. 筛选开 / 关把表格的**行号映射整个换掉**，退出后 `scrollTop` 还停在筛选列表的位置，没有
     任何人重新定位——看到的就是顶部第 1 条；
  2. 视图的 `lastRevealed` 去重锚点还记着旧投影下的那一句，之后播放头落到同一句时
     `first === lastRevealed` 直接 return，滚动被静默吞掉。
  修法：`refocusAfterFlagFilter()` 在筛选切换后把当前句重新选中并 `play.selectNonce += 1`；
  进筛选时钉住「原来那一句」（`enableFlagFilter()` 写 `pinnedCue`），**退出筛选才消费**——否则
  退出时拿到的是筛选态里那个最近标记句，回不到原句。视图的 `$effect` 同时作废 `lastRevealed`。
  **滚动行号必须换算**：`revealRow(i)` 里的 `i` 是真实下标，筛选态要经
  `scrollRowFor(rows, i, rows.filtered)` 换成投影里的行位置再乘行高。判据读 `rows.filtered`
  而**不是** `flagFilter.only`：一条标记都没有时投影会退回全量，用错会把列表滚到空处。
  **筛选态不改选中行**：播放头落在没被标记的字幕上时，`cueIndex` 的 effect 只把列表滚到最近的
  标记句，**不**把 `play.selected` 拖到看不见的行上。
  回归：`desktop/test/reviewFlagScroll.test.mjs`、`verify_cue_add_and_flag_return.mjs` 的 B 段。
- **快捷键**：`⌥⌘U` 标记 / 取消当前句、`⌥⌘↑` / `⌥⌘↓` 上 / 下一条疑难句（环形跳转）。
- **音频片段导出**（`core/audio_clip.py` + `server/routes_audio_clip.py`）——**对任意字幕可用，
  与是否疑难标记无关**（它只是最常用在疑难句上）：
  - **三处等价入口**：检查器操作行里写着 **`导出`** 的按钮（`data-export-clip`，导出中显示
    「导出中」+ 转圈）；表格行悬停的 `.row-clip-btn`；表格行 / 波形字幕条右键的「导出这句音频片段」
    （`data-ctx-clip`）。三者都调 `lib/audioClip.svelte.ts` 的 `exportCueAudioClip()`，行为完全一致；
    导出中三处一起禁用（`clipBusy.index >= 0`）。**仍然不是**一条常驻结果卡片。
    （旧入口是检查器里一枚**没有文案的喇叭图标**，和右边 TTS 的喇叭同形，用户报「找不到导出按钮」。）
  - 导出成功用**一次性 toast** 回报「第 N 句 · 文件名 · 时长」，toast 带「在访达中显示」
    （`lib/toast.ts` 的动作态，6 秒后自动消失）；**禁止**在检查器里留下常驻的「已导出 …wav」块。
  - 范围 = 该句 `start–end`，前后各留 **0.5s**（可调 0–5s），加完留白**再夹一次**到
    `[0, media.duration]`；`0 ≤ start < end ≤ duration` 先校验，短于 0.05s / 超过 30 分钟 /
    无音轨都返回可读中文错误。
  - 输出**无损 PCM WAV**，保留源采样率与声道（`-vn -map 0:a:0 -acodec pcm_s16le`），不做格式面板。
  - 保存位置来自**原生保存对话框**（`window.kikusub.pickSavePath` / 主进程 `pickSavePath()`），默认上次用过的目录，其次
    音乐文件夹——**绝不默认写进不可见缓存目录**；CLI 不传位置时落 `{output_dir}/clips/`。
  - 同名文件自动编号（`name (2).wav`），**绝不覆盖**；写 `*.part.wav` 再原子 rename，任何失败路径
    都删掉半成品。
  - ffmpeg / ffprobe 一律走 `core.paths.ffmpeg_bin()` / `ffprobe_bin()` 与
    `core.procutil.run_command()`。
  - 导出**不进历史**（导出不是编辑），也**不自动上传任何地方**；元数据批量打包首版不做。
- **回归**：`tests/test_review_flags.py`、`tests/test_audio_clip.py`（含真实 ffmpeg 抽取的采样率 /
  声道 / 时长与半成品清理）、`desktop/test/reviewFlags.test.mjs`、`desktop/test/reviewFlagTable.test.mjs`、
  `verify_review_cue_flags.mjs` 的 C 段。

##### 劣质音频急救

> 触发：近处 / 远处两个说话人本来就录在**左右不同声道**里（实测 L/R 相关性低到 0.17），而现状把
> 立体声压成单声道再送模，空间线索在进缓存前就销毁了；加上全局峰值归一化被最响的一口大喘气锁死，
> 中间的远处台词永远提不上来。

- **只做声道 + DSP，不引入任何模型**：DeepFilterNet / MossFormer2 / SAM-Audio / Sidon 全部搁置。
  现有证据表明瓶颈是声道与电平，不是分离能力。
- **生成与写入彻底分离**（最重要的一条）：
  - 阶段 A｜生成候选：`POST /api/jobs` 带 `apply="dry_run" + audio_rescue=true`。后台跑 4 条轨的
    ASR，结果只进 `job.result.rescue`——**会话零改动**（`review_cues` / `history` / 字幕表都不动）；
  - 阶段 B｜采纳写入：用户听完点「采纳」，走 `POST /api/cues/apply-range`，**一步历史**（⌘Z 可退），
    复用 `server/jobs.merge_replace_range()`（纯函数、已处理邻句避让）。
  - **不采纳 = 一个字都不写。**
- **触发方式是用户手动开关，不做任何自动判定**：勾上 = 100% 走急救链。开关在选区工具条，与「分离」
  并排，**默认关**。不做「只在空或全拟声时触发」——那会让幻觉句（有字但全错）永远得不到急救，
  且等于收回用户的判断权。
- **候选轨配方固定 4 条**（顺序固定，**不排序、不推荐**）：

  | 代号 | 取音 | 处理 |
  | --- | --- | --- |
  | `L` | 左声道 | 只做峰值归一化 |
  | `R` | 右声道 | 只做峰值归一化 |
  | `M_lvl` | `(L+R)/2` | 0.5s 块局部电平归一化（增益上限 6×，统一限幅 ≤0.9） |
  | `M` | `(L+R)/2` | 只做峰值归一化 |

  `L`/`R` 不加任何 DSP（实测「纯左声道」与「左 + 局部归一化」CER 同为 13.3%，用户偏好前者：
  能不加处理就不加）。单声道源只出 `M` / `M_lvl`——不存在「选边」。6 条版本留作调参，不进默认路径。
- **急救不追加到 `short_clip.run_fallbacks()` 链尾**（`run_rescue()` 是独立入口）：那里「第一个非空就 return」，有字就永远走不到急救，恰好漏掉最该救的幻觉句。它是 `core/pipeline.py` 里的一条**独立分支**，与旧兜底**平级互斥**
  （`audio_rescue=True` 时只走急救）。条件**不能**写成 `short_clip_fallback and (...)` 这种与运算
  ——那个标志在某些请求配置下是 False，与运算会让勾了开关也进不来。
- **急救路径不使用 `load_wav_mono` 的全局峰值归一化**：它被 `load_audio_for_transcription()` 调用、
  是整片转写主路径的一部分，**一行都不改**；急救从原始媒体自己取音、自己归一化，根本不经过它。
  `decode_wav_16k` / `dynaudnorm` / VAD / 断句 / 整片路径同样不动。`audio_rescue=False` 时整条代码
  与改动前**逐字节一致**（已验证：同区间字幕与 `segment_stats` 完全一致）。
- **候选音频**：`GET /media/rescue/<token>.wav?token=<bearer>`（令牌即文件名，由 `run_rescue()` 生成；与 `/media/{id}` 同一套 `?token=` 鉴权，
  复用 `_media_response()` 的 Range）。`{token}` 是「源指纹 + 区间 + 配方 + 配方版本」的 sha1 前 16 位，
  **不是文件路径**（路由只认 `^[0-9a-f]{16}$`，`../` 连正则都过不去）。落盘
  `OUTPUT_DIR/rescue/<token>.wav`，`*.part.wav` → `os.replace` 原子写。生命周期：换片只清**属于上一部
  片**的候选（`core/rescue/store.py` 的 `index.json` 记录归属，不扫整目录，免得删掉另一个窗口正在用
  的候选）；另有 24h / 1GB 兜底清理。
- **导出候选音频**：每条候选右侧多一颗导出键（与试听键同尺寸同位置规则），「当前稿」对照行也有
  一颗。走 `POST /api/rescue/export`：**复制**已经生成好的候选 WAV 到原生保存对话框选定的位置，
  **不重编码**——重抽会再过一次 ffmpeg 解码 + 重采样，导出听到的就不再是试听时那一条，而急救的
  全部意义就是逐条 A/B 听，差一点点量化噪声都会干扰判断。
  - 与「采纳」**完全解耦**：导出不改任何字幕，可以在采纳前后随时点，也可以一次导好几条。
  - 请求只带**令牌**，服务端不接受路径：令牌 → 文件的映射仍由 `store.path_for_token()` 单点负责。
    渲染层先用 `tokenFromUrl()` 把令牌取出来，取不到就当场提示，不发注定 404 的请求。
  - 保存约定与 `/api/audio-clip` 完全一致：同目录同名自动编号、**绝不覆盖**、不写隐藏缓存；原子写。
  - 默认文件名用 `core/audio_clip.rescue_filename()`，与 `clip_filename()` 分开是有意的——急救候选
    **不一定**对应现有稿里的某一句，硬塞一个句号反而是假信息，所以用短标签（`候选A` / `原始`）。
- **多句选区**：按整段候选选择，**不逐句对齐**。候选条每条显示该轨全部文本（多条时按换行列出，
  最多前 3 条 + `…共 N 条`）；采纳时把该轨的**全套字幕**一次性写进区间。不做「这轨的第 1 句配另轨
  的第 2 句」——那是另一个功能。
- **界面**（`components/review/AudioRescueBar.svelte`）：浮动条，挂在 `ReviewTransport`，
  **零膨胀 `ReviewView.svelte`**（红线 11）。每行 `A/B/C/D + 该轨文本 + ▶`，最下面一行是「当前稿」
  对照（原样 16k 单声道 + dynaudnorm 的可试听音频 + 现有稿文字）。四轨文本相同时标题旁标「四条内容
  相同」——这本身就是有用信息（「这句到此为止」）。
- **快捷键必须由全局分派**：`↑↓` 切换、`Space` 试听、`⏎` 采纳、`Esc` 取消。这套键由 `App.svelte`
  的 `onKey` 在**最前面**调 `handleRescueKey()`，组件内不再接 `keydown`——候选条是浮层，焦点通常还在
  页面上，`Space` 会被全局「播放 / 暂停」先吃掉（无窗口回归实测：组件内的 keydown 根本收不到）。
- **回归**：`tests/test_rescue_variants.py`、`tests/test_rescue_run.py`、`tests/test_rescue_route.py`
  （鉴权 / 穿越 / Range / 只读）、`tests/test_rescue_api.py`（跨层：候选不写会话、采纳一步历史、
  多句选区）、`desktop/test/audioRescue.test.mjs`、`tools/shots/verify_audio_rescue.mjs`。

#### 3.4.19 200% 页面缩放不在支持范围（用户决定，永久生效）

- 应用**没有**缩放菜单，200% 只能靠系统辅助功能 / 外部注入到达，不是用户路径；1360×838 在 200% 下
  只剩一半像素，核对台必塌——**必然结果，不是 bug**。
- **不为它写代码**：不加 200% 专用断点、第二套导航、汉堡菜单或任何降级布局。
- **不为它写验收**：脚本里不许再出现 `zoom200` / `KIKUSUB_ZOOM=2` 用例（它们会稳定报假红）。
  验收视口只认 1440×900 / 1360×838 / 1120×800 / 1000×700。
- 守卫 `tests/test_no_zoom200_policy.py`；细则见 desktop-lifecycle §3.7.1、`AGENTS.md` 红线 14。

---

## 2. 编辑、撤销与文本整理

#### 3.4.2 历史、TTS、查找替换与手动补字幕

**50 步统一工作区历史**（替换旧的「字幕 + 导出设置」双时间线）

- `Session.history` 是「起始状态 + 每一步操作后的完整 **WorkspaceState**」的时间线，
  `history_cursor` 指向当前状态。**禁止按域拆历史，禁止双栈。** 转写也必须通过 `jobs.JobRegistry` 单槽占用、取消令牌归属发起会话，
**禁止**再引入模块级 `CANCEL_EVENT`（守卫 `tests/test_import_graph.py` P6）。
  一份快照含 `cues / translations / review_source / qa_payload / export_ui / ai_draft`——
  字幕、译文、质检状态、导出设置、AI diff 草稿在同一条时间线上，⌘Z 永远退回最近一步。
- 上限 `HISTORY_LIMIT` 步操作（另加一条起始状态），超出从最旧开始丢。
- **所有编辑必须带操作说明**：`replace_review(..., label=...)`、`update_cue(..., label=...)`、
  `set_translation(..., label=...)`、`session.record(label)`。缺 label 的历史条目不可接受。
- `_record(label, coalesce=...)` 支持 1.2 秒窗口合并：同一根滑杆、同一行 AI 建议的连续调整只算一步。
  `POST /api/cues/history/jump` 只移动 cursor、不产生新历史。
- `undo/redo/jump` 调 `_apply_state()` 一次性恢复全部域；`qa_payload` 变化时必须同时把 `.qa.json`
  写回磁盘，否则面板状态与字幕对不上。
- **导出设置与 AI diff 草稿是渲染层状态**：经 `POST /api/history/checkpoint`
  （`{label, export_ui, ai_draft, coalesce, record}`）并入服务端快照。导出面板**严禁**直接写
  `exporter.size = ...`，一律走 `setExportMode / setExportTrack / setExportResolution /
  setExportQuality / setExportSrt / setExportOutDir / updateExportStyle / applyExportStylePreset /
  resetExportStyle`，否则不进历史。切 AI 上下文用 `record=false` 同步、不产生步骤。
- 换片时 `reset_for_media()` 清空这些状态；`openMedia` 用 `syncClientState(false)`（`setTrackMode` 写偏好） 把新片默认导出
  设置写进基线，但**不要记成一次编辑**。
- 历史面板只有**一组**条目（不再分「字幕编辑 / 导出设置」）；`undo_at/redo_at` 仍随快照返回，但只
  用于显示，**禁止**拿它做「谁更近」的分域判断。
- **历史面板的 `open` 必须 `bind:open`**（用户报障）：迁到 `PopoverControl` 时写成单向
  `open={cueHistory.open}` + 原语内部 `toggle`，点击只翻原语自己的局部 open，store 的
  `cueHistory.open` 恒 false，于是 `toggleCueHistory() / loadCueHistory()` 从未被调用——面板一直显示
  「还没有可回溯的操作 · 全部操作 0/50」，而服务端有 37 步（用户以为 Agent 的转录没进历史），
  `if (cueHistory.open) void loadCueHistory()` 这类刷新钩子也全部失效。
  守卫：`desktop/test/popover-open-binding.test.cjs`（静态禁止单向 open）+
  `tools/shots/verify_undo_history.mjs`（点了必须发 `GET /api/cues/history`、列表必须渲染）。
  **空态不许把「请求失败」显示成「没有历史」**：`cueHistory.error` 必须显式展示并可重试。
- `onJobDone` 是任务回调的统一入口（转写 / 选区 / 复核都经它定位与刷新）。
- 历史只活在 sidecar 进程内存（`SessionStore`），内核重启 / 退出即清零——这是设计。排查「历史突然
  没了」先分清是**进程重启**（服务端也空）还是**面板没拉数据**（服务端有 items 而面板空）。
- 文本框内保留原生逐字撤销；提交（失焦 / ⌘↩）后由 `updateCue` 记一步。⌘Z 在滑杆 / 复选框聚焦时
  也要生效（`App.svelte` 的 `onKey` 对滑杆放行）。

**聚焦与转写选区定位**

- **聚焦倍率**：`FOCUS_ZOOM` 单一来源在 `lib/reviewConstants.ts`；工具栏「聚焦」、选区「聚焦」、
  右栏「聚焦」、质检定位全部走 `duration / FOCUS_ZOOM`。**禁止**使用「当前 `viewSpan / 6`」这类会随
  已有缩放叠加的公式（用户报过 145× 再点一次变 415×）。
- **转写选区完成后必须定位到新句**：用 `first_cue_in_range()` 返回的 `target_index` 调 `jumpToCue()`
  并 `play.selectNonce++` 绕开 `lastRevealed` 去重（只改 `play.selected` 会遇到「新句下标没变 →
  表格不滚」），且**不得改视窗缩放**（不要调 `focusRange()`，它会把波形放大，用户明确要求保持当前
  聚焦状态）。

**⌘F 查找与替换（原文 / 译文 / 双语）**

- `findState` 在 store 里（命中计算在 `lib/findMatches.ts`）；`ReviewView` 按当前显示模式决定搜索轨——原文只搜原文、译文只搜译文、
  双语两条都搜。命中必须带 `track`（source / target），高亮与替换才能改对表。
  输入框走 `setQuery` / `setReplacement` 两个 setter（`lib/reviewFind.svelte.ts`）——
  曾因写成单向 `value=` 导致「⌘F 能打开、能打字，但命中永远是 0」。
- 「全部替换」走 `replaceAllInTracks()` → `POST /api/cues/replace-all`：客户端算好原文与译文两份
  完整数组，服务端只压**一步**历史，双语下 ⌘Z 一次退干净。单条替换仍分别走 `replaceInCue()` /
  `replaceInTranslation()`。
- 替换文本必须用函数替换（`() => replacement`），**不能**把 `$&` / `$1` 当正则替换模式。
- 菜单 `查找与替换…` 与渲染层快捷键都要能打开；**输入框聚焦时也要生效**。
- **逐处决策**：单处替换成功后必须 `jumpToCue(next)`，让表格选中列、滚动与底部字幕轨道跟到下一处
  ——只改文本会让「替换在往后走、高亮却不跟」。查找栏的「跳过」只把当前命中记进本轮 `findSkipped`
  锚点（cue / track / start），不写字幕、不进历史；改查找词、切显示模式或关掉查找栏即清空。
  同一句里更靠前的命中被替换 / 删除时必须调 `shiftFindAnchors()` 平移后面跳过的起点，否则被跳过的
  逗号会「复活」。上一处 / 下一处 / 替换 / 跳过都只走**未跳过**的命中；当前这一处用 accent 单独点亮，
  跳过的命中加删除线。
- 「全部替换」也要尊重跳过：把 `skippedFindKeys` 传给 `replaceAllInTracks(..., skip)`，只替换未跳过
  的命中（按钮文案此时是「替换剩余」），同轨整批替换后用 `reseatSkippedAfterReplaceAll()` 平移剩余
  锚点；双语下仍只压一步历史。
- `review.findPrev` / `review.findNext` 的 `scope` 是 `'find'`，只在查找栏打开时参与匹配
  （默认 ⌘G / ⇧⌘G），避免用户改键后把方向键从正文编辑里抢走。

**右键手动补字幕（有选区就按选区）**

音轨 / 波形 `contextmenu` → 「添加字幕」→ `insertCueAt(t, range)`。这是给气声 / 模型识别为空 /
只想手打「啊」的场景用的，**不要试图自动跑识别**。

- **有时间选区时起止就是选区两端**（`planCueInRange()`）；没有选区才回到「光标处居中插 0.8 秒、
  贴片尾自动前移」（`planCueAt()`）。落点判定都在 `lib/cueInsertPlan.ts`（纯函数 + 单测
  `desktop/test/cueInsertPlan.test.mjs`），动作层在 `lib/cueInsert.svelte.ts`，`store.svelte.ts`
  只再导出。
- **三个条件同时成立才用选区**（`cueRangeForAdd()`）：有选区、右键落点在选区内、选区**不等于某条
  已存在的字幕块**。第三条是因为「单击字幕块」也会留下同区间选区，那时按选区插会立刻叠出一条完全
  重叠的空条。
- 菜单项右侧如实写出落点（「按选区铺 N 秒」/「在光标处居中插入空字幕」），别让用户猜条从哪来。
  插入后 `play.editNonce` 让右侧检查器文本框拿到焦点，`label` 分别是
  `按选区添加字幕 mm:ss.mmm` / `在 mm:ss.mmm 添加空字幕`（一步 ⌘Z）。
- **插入不得改显示模式**（用户报障）：旧实现在 `insertCueAt()` 里无条件 `setTrackMode('source')`，
  双语模式下加一条空字幕就被踢回原文——而 `setTrackMode()` 会同时写 `localStorage['kikusub.track']`
  与该片的 `mediaTrackPrefs`，**这部片从此都以原文打开**。现在只在「只显示译文」时才切
  （有译文轨 → 双语，没有 → 原文），其余模式原地不动：双语下 `app.track === 'both'`，`editNonce`
  本来就落在原文框。守卫：`tools/shots/verify_bilingual_insert_and_adopt.mjs`。
- **空占位条不会被区间写回删掉**：`merge_replace_range()` 收尾的排序去重函数默认过滤空文本
  （模型侧空结果不是字幕），于是用户插入的空条会随**任何一次**区间写回静默消失——急救采纳、
  转写选区、追加转写都走这条。现在旧表这一侧开 `keep_empty=True` 保留占位条，新句这一侧的空文本
  仍丢弃；占位条落在被替换区间**内**时仍随区间换掉（「这段重来」本就该覆盖它）。
  守卫：`tests/test_server_jobs_range.py` + `verify_bilingual_insert_and_adopt.mjs`。
- **右键菜单与新建音色浮层必须用 `portal` 挂到 `body`**：`.view-enter.animated` 的切页动画
  `fill-mode: both` 会让计算后的 transform 变成 identity matrix，从而成为 `position: fixed` 的包含块；
  留在里面会把菜单整体推偏「侧栏 + 工具栏」的距离（用户报过「离鼠标太远」）。

**复制 / 粘贴字幕**

给气声 / 极轻的「吸って」「入って」这类局部转写常空结果的句子用——只要一处转对了，就原样搬到
第二处、第三处。

- **剪贴板内容**：原文 + 原时长 + 各语种译文（`{lang: {text, base}}`）。`base` 必须原样带走，
  过期的译文在新句上仍显示过期，不能被粘贴伪装成已同步。
- **粘贴规则**：`start = 播放头`，`end = start + 原时长`；只有片尾不够长才缩短（`planCuePaste()`，
  纯函数在 `lib/cueClip.ts`）。与邻句重叠**允许**，只 toast 提示条数与最大重叠秒数，**绝不自动改
  邻句时间轴**。插入下标按 `start` 排序，与 `insertCueAt()` 同口径。
- **只写当前会话已有的译文轨**：剪贴板跨片保留，粘贴时前端按 `app.translations` 过滤、服务端
  `Session.insert_cue(translations=...)` 再按 `self.translations` 过滤一次；目标片没有的 lang
  静默忽略，不报错、不新建残缺轨。
- **一步历史**：一次 `POST /api/cues/{index}/insert`，label `粘贴字幕到 mm:ss.mmm`；原文与译文在
  同一份 `WorkspaceState` 里，⌘Z 一次退干净。粘贴后只把 `play.selected` 切到新句并
  `selectNonce += 1` 强制滚动；**不 seek、不改缩放、不抢文本框焦点**（抢焦点会让下一次 ⌘⇧V 被
  输入框让位规则挡掉）。
- **快捷键** `⌘⇧C / ⌘⇧V`（`review.copyCue` / `review.pasteCue`，⌘K 可改）。**不用 ⌘C / ⌘V**：
  主进程编辑菜单的 `role:'copy'/'paste'` 会先接走；文本框内仍保持原生复制粘贴。菜单里没有
  `⌘⇧C / ⌘⇧V` 的 accelerator，`role:'toggleDevTools'` 默认是 `⌥⌘I`，所以应用窗口里不会被 DevTools
  抢走（只有 DevTools 窗口自身聚焦时 `⌘⇧C` 才归它的 Inspect Element）。两条动作都不设
  `allowInTyping`，输入框聚焦时让位。
- **先提交草稿**：检查器经 `lib/cueDraftCommit.ts` 注册自己的 `commit()`；快捷键与检查器按钮都先
  `await flushCueDraft()`，避免复制到还没提交的旧文本。
- 状态在 `lib/cueClipboard.svelte.ts`，UI 在 `Inspector.svelte`——**不碰两个大文件**。
- 回归：`desktop/test/cueClip.test.mjs`、`tests/test_server_cue_paste.py`、`verify_cue_clipboard.mjs`。

**切割 / 合并 / 多选删除**

- 有字幕区域右键「切割字幕」：`POST /api/cues/{index}/split` 在光标时间切成两段，**两段都保留完整
  原文**（用户明确要求：自动判断断点内容不可靠，先保留原句再分别删减）。切割点距两端至少 0.05 秒；
  译文轨同位置复制一条，双语不会错位。
- 框选两条以上后右键「合并这 N 句字幕」：`POST /api/cues/merge` 取首尾时间、文本按顺序直接相连
  （西文单词间补空格），译文轨同样拼接。**只允许下标连续的多条。**
- 底部字幕轨道支持 ⌘ 单击多选（再点取消）与 ⇧ 连选；`POST /api/cues/delete` 批量删除只压一次历史，
  多选块在画布上用 accent 描边。删除必须同步删掉译文轨同下标条目。
- **删除目标：当前句优先，只有「真·多选（≥2 块）」才覆盖它**（用户报障）。旧实现是「轨道多选优先」，
  而 `laneSelection` 几乎永远只有**一条**——单击行、点字幕块、`selectCue()` 都会写成 `[这一块]`，
  于是它就是「上一次点过的那句」的残留；播放头往前走到下一句时，「自动跟随当前行」的 effect 只改
  `play.selected`、不改它，此时按删除删掉的是早已滚出视线的上一句（还正好是刚在检查器里编辑过的）。
  现在 `deleteTargets()` 的判据是：`indicesForLaneKeys().length >= 2` 用多选集合，否则用
  `play.selected`，只有当前句下标越界时才回退到单选残留。多选块被播放头带出选区（⌘ 选了三块、
  播放头继续往前走）**仍然整批删除**——那批是用户显式选出来的。
  回归：`desktop/test/selection.test.mjs` 的 `deleteTargets` 用例 +
  `tools/shots/verify_delete_follows_playhead.mjs`。
- **删除后按 `↓` 必须落到「顶上来的下一句」**（2026-12-14 用户报障）。旧实现删完把
  `play.selected` 设成下一句 C 却没 seek，`↓` 走 `selected + 1` 又跳到 D，C 被固定跳过。
  现在删完 `play.selected = -1`（不把未预览的下一句当「当前句」，连按删除键不会误删它）
  并记下锚点；`↓`/`↑` 落点由 `stepIndexAfterDelete()` 决定（`min(anchor, count-1)` /
  `max(0, anchor-1)`），锚点在「显式选中」或 `cuesRevision` 变化后失效
  （`lib/reviewDelete.ts::takeDeleteAnchor`）。检查器的垃圾桶按钮不再自己删，走同一路径。
  回归：`desktop/test/selection.test.mjs`。
- **选区工具条只有一根**（`SelectionBar`）：块多选与时间选区可以同时存在（⇧ 连选就是两者同时成立），
  不能再按「有块多选就藏掉时间选区」二选一——那会把 ⇧ 连选后的「转写选区 / 同步到转写页」一起藏掉。
  工具条先报块数、再报时间范围，删除与转写按钮按各自条件出现；关闭按钮一次清掉两种选择。
- **「填入转写」已更名「同步到转写页」**：它把当前起止时间（含波形微调结果）写进转写页两个输入框
  并切页，**不是提交任务**；「转写选区」才是在核对台原地局部转写。两个名字不许再混用。

**转写页：范围、档位与产出**

- **`app.slice` 是一次性消息，必须消费**：转写页用 `lib/transcribeSlice.takeSlice()` 读走并置空。
  `App.svelte` 的 `{#key app.view}` 会重建整个视图，写在组件里的 nonce 守卫跟着归零；只靠它，整片
  转完自动跳核对台、再回转写页时旧区间会复活——输入框显示区间而实际提交的是整片。**禁止**把守卫
  改回组件内变量。消费后的值由 `lib/transcribeTask.svelte.ts` 记住，所以「回转写页区间就没了」不再
  是行为；一次性消息防的是旧区间复活，不是禁止记住。
- **「全片」= 清空时间区间与 `app.slice`**，不再把 `0–片尾` 填进两个输入框：整片任务不该带
  `_00m00s-…s` 的区间后缀，输入框也不该出现「有时间但按整片跑」的歧义。
- **底栏任务条**的范围只读 `app.jobMeta`（提交时锁定的 scope/label），不跟随输入框；Qwen 的逐字
  对齐说明只出现在完成态，非 CTC 引擎不得显示 `0/0` 汇总。
- **「结果处理」三档语义**：档位由 `lib/applyMode.ts` 唯一决定，**没有「自动」这一档**（旧版前端按
  「有没有填区间」自己猜成追加或覆盖，用户既看不到也猜不到）。整片只有 `覆盖整片 / 追加`；区间多
  一档 `替换选区`（默认），对应 `apply=replace_range`——只删区间内旧字幕、写入本次结果、区间外一条
  不动，和「转写选区」同一条服务端路径（`server/jobs.py` 的 `merge_replace_range`）。同步区间到
  转写页时默认选中它。区间任务里选「覆盖整片」等于清空整表，必须有**警示色 + 二次确认**；
  「替换选区」强制 `keep_absolute_timeline=true`（相对时间轴会让新区间字幕从 0 秒起编号，旧句被删、
  新句插到片头）。转写页发起的区间任务（`jobMeta.origin='transcribe'`）完成后跳核对台并选中
  `target_index`；核对台的原地修正（`origin='review'`）停在原处不跳页。
- **转写页 = 「任务编排」**：原来分在四张卡里的决定收成三个轴——`产出`（主稿 / 第二版 / 两版一起）
  × `范围`（整片 / 区间）× `引擎`。`产出=第二版` 取代旧的「去向：放进双引擎复核」，并且**区间任务
  也能写第二版**：单引擎请求以 `apply=replace_range + alt_review` 提交，服务端用
  `set_alt_review(replace_range=…)` 只替换该区间内的 B（`alt_review_range`），核对台一条不动；
  整片则整列替换 B。主稿为空或 `apply=append` 的 alt 请求**直接 422**，不许静默降级成写核对台。
  档位表、破坏性确认、绝对时间轴锁定仍由 `lib/applyMode.ts` 唯一实现；产出 / 范围 / 提示的决策在
  `lib/transcribePlan.ts`（`desktop/test/transcribePlan.test.mjs`）。
- **范围跨切页保留**：`lib/transcribeTask.svelte.ts` 记住「用户明确填入过的那一段」与来源
  （章节名 / 核对台选区 / 手动），换片或点「整片」时清空。误转整片的防线是三处显式提示（范围 chip、
  底栏复述、按钮文案），不再靠「回页面就偷偷清空」。换引擎 / 换片时若用户没亲手选过产出，默认值按
  「已有一稿 → 第二版」推导，避免手一滑把主稿覆盖。
- **底栏任务条与右栏「现在的稿」**：主按钮常驻滚动区底部（内容短时收在卡片下、长时吸底），跑任务时
  状态行替换成阶段 + 百分比，完成 / 失败后按钮仍在（可直接再跑一次）。右栏常驻主稿 / 第二版 /
  最近一次与「已有字幕」入口；「用 X 生成第二版」只切换产出与引擎，**不直接提交任务**。

**转写页视觉口径（No White Frame）**

用户报障过 `03 用哪个引擎` 下方两个分区都是「厚灰底盒子 + 里面白卡」的套娃。按 `DESIGN.md` 的
**No White Frame**：页面里的**分区**只能是「标题 + 1px 发丝线」或一个 well，不再是填充块。

- `components/transcribe/EngineChoiceList.svelte` 的 `.others` 去掉 `--fill` 底与圆角，改成上发丝线
  + 等宽小标题；`.other-chip` 从「白键浮在灰底上」改成单层质感键（`--raise` + 1px `--btn-line` +
  `--raise-bevel`），并与主力引擎行共用一颗单选圈。
- `views/TranscribeView.svelte` 的 `.duo` 同样去掉灰底盒，改成「两版一起 · 谁写哪里」小标题 +
  发丝线；副引擎下拉改成**下沉暗槽**（`--well` + `--well-line` + 自带箭头），与 `02 处理哪一段` 的
  时间输入同一语法。
- 页头的「任务报告 / 快捷键」改成**有轮廓的次级键**（`--raise` 填 + 1px `--btn-line`）并各配一枚
  图标（`report` / `keyboard`）。这条在 `components/PageHeader.svelte` 统一给，导入 / 导出 / 提示词库
  的页头入口一并受益。**不再用 5% 灰底**——那在浅色纸白台面上正是被禁止的「灰底白框」。
- 守卫：`tools/shots/verify_transcribe_clean.mjs`。

**按钮文案不带尾部省略号（全站口径）**

`…` 在本产品里已有两个语义：「正在做」（`覆盖中…`）与「内容被截断」（`…另有 3 条`）。再拿它暗示
「点开对话框」会让三种含义混成一种。所以**动作标签**（按钮 / 菜单项 / 输入框占位）一律不带尾省略号：
`导入原文…` → `导入原文`、`管理引擎…` → `管理引擎`、`用 B 覆盖核对台…` → `用 B 替换当前范围`
（见 ai-proposal §3.7.3.1）；`查找原文…` 这类占位符同步清理。
守卫是 `tests/test_ui_label_hygiene.py`（扫全部 `.svelte`，白名单只留「正在进行」与「截断」两类）。

**服务端结构操作必须同时调整译文轨**

插入 / 删除 / 切割 / 合并都要经 `Session` 的结构性方法调整 `translations`，**禁止**只改
`review_cues` 让译文轨自己错位。断句改动（`_break_costs` / `partition_cues` / VAD 参数）必须有数字：
改之前后用 `tools/eval/score_srt.py` 跑同一区间的 CER / 劈词数 / 最长条，**禁止凭个别样例「看起来
更好」就改**（红线 4）。`HistoryState` 连译文轨一起快照，⌘Z 才能把字幕与译文成对恢复。

**可自定义快捷键**

`desktop/renderer/src/lib/shortcuts.svelte.ts` 是唯一映射，⌘K 打开面板录制新组合（该快捷键本身也可改）。

- 默认：Enter 删除**当前句**（真·块多选 ≥2 时整批删，单击残留不抢目标）、Space 播放 / 暂停、
  ↑↓ 上下句、⌘F 查找、⌘↩ 添加空字幕、⌘G / ⇧⌘G 查找下一处 / 上一处（`scope: 'find'`）。
- 专业剪辑键（见 §3.4.6）：← / → 逐帧、⌘← / ⌘→ 逐秒、Q / E 入点 / 出点、W 切割、⇧Space 试听、
  N 磁吸、⇧Z 全片 / 还原、1 / 3 连续调倍速（⇧ 粗调，`⇧2` 归 1×）。
- 视图键按工作流固定：⌘1 导入 / ⌘2 转写 / ⌘3 核对台 / ⌘4 双引擎复核 / ⌘5 润色 / ⌘6 断句重排 /
  ⌘7 翻译 / ⌘8 导出。润色与翻译是独立页面，不再共用页签；提示词库与任务详报不占键；设置页走系统
  惯例 ⌘,（侧栏「设置」右侧显示提示）。它和 ⌘Z/⇧⌘Z、⌘O、⌘E、⌘Q 一起列在面板「固定快捷键」组，
  录制时被判为冲突并拒绝。
- **菜单里不再给播放 / 上下句 / 视图 / 查找绑固定 accelerator**：否则用户改键后旧键仍然生效。
  视图切换仍在菜单里可点，但按键走渲染层。视图菜单与侧栏顺序一致；核对入口统一叫「核对台」。
- 输入框内只有 `allowInTyping` 的动作（视图切换 / 查找 / 打开面板）生效。

#### 3.4.35 本机 TTS（系统 say → 本地零样本克隆）

- 引擎两层，都在 `core/tts/`：`mac_say.py`（零显存兜底，`say -v ?` 的日语列表）与
  `clone_engine.py`（OmniVoice，Apache-2.0，0.6B，官方建议 3–10 秒参考音频）。**不要把 VoiceStudio
  的 AGPL 代码搬进来**；只借鉴「参考音频克隆 + 音色管理」的产品逻辑。
- `voice_id` 是唯一命名空间：`system:Kyoko` / `clone:<8位id>`；空串由服务端选默认（默认仍是系统
  语音；用户可在设置「TTS 对照」把默认偏好切到克隆音色，存 `kikusub.ttsDefaultKind` /
  `kikusub.ttsDefaultVoiceId`，没有可用克隆音色时回退系统语音）。只有非 macOS 拿不到 `say` 时才
  回退到已有克隆音色。旧接口 `POST /api/tts`（`voice` + `rate`）保留兼容，内部换算成
  `voice_id` + `speed`。
- 音色落在 `{output_dir}/voices/<id>/`：`ref.wav`（24k / 单声道 / PCM16，去首尾静音、参考响度归一
  到 −20 LUFS / −2 dBTP、≤10s）、`meta.json`（名称 / 参考文本 / 时长 / 来源）、`prompt.pt`
  （声线 embedding 缓存，损坏或模型升级后自动重建）。**目录名用 id 不用音色名**——用户会重命名、
  用中文 / 空格。
- 接口族在 `server/routes_tts.py`（voices / synthesize / extract-from-media / upload / ref-text /
  model download / model verify）。`GET /api/tts/model/verify` 是**只读**校验权重，0 字节文件也算缺失——
  设置页「校验 / 补齐」先走它，完整时不再弹下载确认。
- 缓存键 =「引擎 + voice_id + 参考音频指纹(mtime/size) + ref_text + 文本 + 速度 + 响度版本
  （`lufs-v1:-18`）」，命中直接返回文件名；`{output_dir}/tts_cache` 只留最近 240 个。音频流仍是
  `/media/tts/{file}?token=`（`<audio>` 发不了 Authorization 头）。
- **响度统一**（用户报障：克隆朗读比系统语音 / 视频小声一截）：OmniVoice 的输出幅度会跟着参考音频
  走（参考 −27～−40 LUFS 时输出也落在这个区间），和 `say`（≈ −25 LUFS）没有共同基准。两处收口：
  建音色时参考音频经两遍 ffmpeg `loudnorm` 归一到 −20 LUFS；每次合成都先在临时文件上归一到
  −18 LUFS / −1.5 dBTP 再原子替换进缓存。**归一化只是增强项**：没有 ffmpeg、极短或全静音片段都只
  记日志并保留原文件，不能让朗读 500。
- 资源：克隆模型**首次真正合成才加载**；空闲 `KIKUSUB_TTS_IDLE_SECONDS`（默认 300s）自动卸载；
  `JobManager` 的 `on_heavy_job` 在 transcribe / proxy / export 开跑前调 `TTSManager.release()`；
  前端 `loadTtsVoices()` 负责拉音色列表。
  `KIKUSUB_TTS_DEVICE=cpu|mps` 可强制设备，`KIKUSUB_TTS_MODEL_DIR` 可改权重目录
  （默认 `models/omnivoice`）。
- 下载走 `core/tts/model_store.py` 的独立后台线程（**不占** `JobManager` 单槽），进度由
  `/api/tts/voices` 的 `engine.download` 带出；模型约 3.3GB，**不随包分发**。
- 前端 `store.tts` 的 `voiceId`/`speed` 落 `localStorage['kikusub.ttsVoiceId']` /
  `['kikusub.ttsSpeed']`（旧 `ttsVoice`/`ttsRate` 自动迁移）。
- **界面**：`components/inspector/TtsControls.svelte` 常驻「当前条目」操作行——一枚「朗读 / 停止 /
  生成中」按钮 + 音色下拉 + 「⚙」，与「试听原声」同一行（原来那张底部「TTS 对照」大卡片在
  1360×838 下会被底部保存栏截断；那个保存栏已移出检查器）。语速、上传 / 截取 / 音色库（带数量）/
  管理与「下载克隆模型」CTA 收进「⚙」按需展开的面板（`.tts-panel`），默认收起、不占常驻高度；
  音色库用图标动作（试听 / 设为默认 / 管理）而不是一行文字链接。参考音频约束（3–10 秒、单人干声）
  放在上传 / 截取入口的 title 与各自面板提示里，不再常驻一条灰字。字幕表与波形右键「以此句音频
  新建音色…」仍走 `extractTtsVoiceFromCue()`。
- 换句 / 换片仍必须 `stopTts()`；**不做云端 TTS，不读 AI Key**。
- **降级是硬要求**：没装 `omnivoice`、没下模型、MPS 失败（回退 CPU）都只让克隆引擎不可用，系统
  语音与界面不能卡死；合成失败返回可读的 502/503，前端弹 toast。


#### 3.4.4 批量清理标点

转写模型爱在句尾补 `、` `。` `…`，有时补在句中；一行字幕末尾的顿号只会让画面显脏。译文（中文）
也会带多余句读。这是**整轨一次性的文本整理**，不是 AI 提案，做完必须能一步撤回。

- **两套规则，不许互相套用**：`flavor: 'ja'`（原文）与 `flavor: 'target'`（译文）是两个独立分支，
  前后端共用同一份黄金测试集（`tests/fixtures/punctuation_golden.json`）。
- **原文（日语）**：
  - 行首 / 行尾删掉 `、，。．｡､,.` 与残留空白；**行尾省略号默认也算行尾脏字符**（含收尾括号前、
    待清句号前，以及**行尾 `！？!?` 前冗余省略号**，保留日语原感叹 / 问号风格）；**行首省略号也清**
    ——只认真正在行首的，引号内侧的不动；**句尾破折号 `—` / `―` / `–`（含 `——`）也清**，
    行首的半角连字符 + 空格是双人对话标识，不受影响。
  - **句中标记默认直接删掉、不补空格**，标记两侧紧贴的空白一起吃；紧邻英文 / 数字时补 1 个半角空格；
    句中的 `…` 是语气，默认保留。
  - 数字与英文上下文里的 `.` `,` 不动（`3.14` / `1,000` / `No.1` / `v2.0` / `A.I.`）；
    收尾括号 `」』）】》` 前的标点直接删、不补空格；空白只合并、不换宽度。
  - 旧口径（句中换半角 / 全角空格）仍可选。
    （用户报障过：句中 `、` 被换成空格「看着跟没清一样」、行尾 `…` 默认不动——这两类「点了没效果」
    已改为「句中直接删、行尾默认清」，并把半角 `｡` `､` 纳入识别。）
- **译文（中文 / 英文）**：
  - **句中停顿逗号三档可选，默认 `half`（单半角空格，对齐官方 SRT 风格）**：
    `pause = 'half' | 'wide' | 'keep'`。**保护数字与英文格式**：千分位、小数、`Hello, world` 与
    `lang=en` 的整行都不换；连续的 `，，` 先折叠成一个再换成一处停顿；转换后行首尾不留多余空白。
  - **行尾 `！？!?` 前省略号清理 + 中文半角问叹号规范化**：中文行把半角 `?` / `!` 规范化为全角
    （排除 URL 查询串），并清理紧贴行尾标点与收尾括号前的冗余省略号。
  - **句中省略号规范化**：`ellipsis = 'trailing' | 'all' | 'keep'`（默认 `'trailing'`）——
    `'trailing'` 清行首 / 行尾省略号并把中文句中孤立单 `…` 规范为标准 `……`；`'all'` 连句中一起清；
    `'keep'` 全部保留。
  - 只清**行首 / 行尾**的句读与**行尾破折号**；折叠连续重复标点；连续空格压成 1 个（已落下的双全角
    空格除外，保证幂等）；英文缩写点在 `lang=en` 时保护；多行逐行处理；清完无任何字母 / 数字 / 假名 /
    汉字时**回退原文**（绝不产出空行或空引号）。
  - **渲染链路必须原样保留宽空格（当选 `wide` 时）**：核对表 `.c-text` 与视频叠字 `.caption span`
    都是 `white-space: nowrap`，U+3000 不属于 CSS 可折叠空白；SRT / VTT / TXT 由 `cues_to_*` 原样
    写盘；硬字幕 `_wrap_line()` 只在断点处 `rstrip()`。回归：`tests/test_subtitle_spacing.py`。
- **前后端双实现共用黄金集 + 后端 / CLI 唯一内核**：
  - Python 纯内核 `core/punctuation_clean.py`（零 FastAPI / UI 依赖），供
    `POST /api/cues/clean-punct` 与 CLI `kikusub clean-punct` 调用（支持章节 / 时间 / 条号作用域锁、
    双轨单步原子提交、译文 `base` 自动对齐保持 `stale == 0`、敏感模式零正文回显）；
  - 前端纯函数 `desktop/renderer/src/lib/punctuation.ts`（零 import，`node --test` 直接加载），
    与 Python 内核共同校验同一份黄金集；面板预览标红由 `markedSpans()` 算。
- **清理哪一轨是显式选择**：面板顶部「原文 / 译文 / 两轨」。没有译文轨时后两项禁用，
  `effectiveTracks()` 也把请求夹回 `source`（面板说 A、提交按 B 的情况不允许）。默认：用户没自己
  选过时，正在看双语 / 译文就默认「两轨」，只看原文则维持历史行为。
- **偏好存 `localStorage['kikusub.punctClean.v3']`**（v3 缺 `targetPause` = 默认开，不升版本）。
  读一次 v2 迁移；v1 的键不读也不删——它的 `space: 'half'` 会抵消那次修复。
- **一次整轨提交 = 一步历史**：走 `POST /api/cues/replace-all`（与「全部替换」同一条路），两轨一起
  清时把 `cues` + `lang` + `texts` 放在**同一个请求**里，服务端只压一步，
  `label = 清理标点（原文 N 条 / 译文 M 条）`；前端 `applyCueSnapshot` + `loadTranslations` +
  `scheduleDraftSave` + `loadCueHistory` 同一轮刷新，⌘Z 一次退两轨。**条数不变**，已有译文轨不会
  被丢弃。
- **只动句读的原文改动不算「原文已改」**：`Session.replace_review` 在压历史之前用
  `core.i18n.rebase_punctuation_base()` 把 `base` 静默对齐，快照回传 `rebased: {语种: [下标]}`，
  前端只就地改本地 base（不 bump `translationsRevision`，免得回灌正在编辑的输入框）。
  实测：79 条「原文已改」里 0 条真有语义改动。
- **批量替换只重设真正改过的译文 base**：`core.i18n.merge_translation_texts(...,
  sync_unchanged_base=False)` 是唯一实现。没被这次清理碰到的条目保留原来的 `base`——否则一次
  「清标点」会把整条轨的「原文已改」标记全部抹掉，用户再也看不到真需要同步的句子。
- **入口三个，面板一个**：核对台顶栏「清理标点」、`⌘⇧L`（`review.cleanPunct`，⌘K 可改）、编辑菜单
  「清理标点…」（菜单不绑 accelerator，键归渲染层）。**⌘K 不能占**——它是键盘快捷键面板。
- **不改 `ReviewView.svelte` 与 `store.svelte.ts`**（红线 11）：按钮挂在 Toolbar，状态在
  `lib/punctuationPanel.svelte.ts`，UI 在 `components/PunctCleanPanel.svelte`。
- **形态是下拉浮层，不是模态确认框**：本应用里只有快捷键面板与退出确认是模态的。浮层给「清理哪
  一轨」+ 两组口径 + 两行统计 + 两组 before→after 预览；`Enter` 应用、`Esc` 关闭、点外部关闭；
  焦点在浮层里时 `Enter` 交给按钮自己处理，**不能穿透**到「回车 = 删除当前字幕」。
- **回归**：`desktop/test/punctuation.test.mjs`、`tests/test_subtitle_spacing.py`、
  `tools/shots/verify_punct_clean.mjs`、`verify_review_2026_11_27.mjs`（宽空格在表格与叠字里真有
  两字宽）。

#### 3.4.31 句首语气词清理：可审查剥离 + 一条历史

> 触发：用户精校日语成人影片时，转写句首老是带「あっ」「あー」「んっ」。需求不是 ASR 层静默过滤
> （那会丢原始证据），而是**先看命中、再决定删**。

- **三层防线各管一段，互不引用**：L1 转写期是 `core/nonverbal.py` 的 Tier A（默认开）；L2 校对期是
  `core/filler_clean.py`（只在人 / Agent 显式触发）；L3 润色期是 `core/prompts.py` 内置模板的一条口径。
  **L2 绝不复用 Tier A 的判定**——`is_sfx_part("そうそう")` / `("だめだめ")` / `("ぎんぎん")` 实测全部
  返回 `True`（那是给「整条补漏质检」设计的），拿来当句首词表会把用户要保留的实词删掉。
  回归：`tests/test_filler_clean.py::test_does_not_reuse_nonverbal_tier_a`。
- **规则只有一份，前端一行都不写**：`POST /api/cues/clean-fillers` 的 `dry_run` 预览与 `indices`
  提交都走 `core.filler_clean.plan_clean()`，所以「面板上看到的 11 条」与「真跑出来的 11 条」在结构上
  不可能漂开。前端 `lib/fillerClean.svelte.ts` 只做四件事：发请求、勾选、记住偏好、`seq` 丢弃旧回包。
- **提交必须原样回传 `cue.id`**：`id` 由（起止时间 + 文本）算出，改文本必然换号，而疑难句标记 /
  第二版对齐 / 校对断点都按 id 与时间锚点跟随。服务端构造 `SubtitleCue(start=…, end=…, text=新文本, id=旧id)` 在 `server/routes_filler.py`
  完成，一次 `replace_review(record=True)` = 一步统一历史。**禁止**让 `plan_clean()` 自己管 id——它只产出文本。
- **时间码一条不动**：V1 是产品取舍，不是技术限制。`あっ…` 可能是 0.15s 也可能是拖长的 1.2s，按字数
  比例推起点一定会切字，而「字幕晚出半秒」比「早出 0.3 秒」难受得多。真要补走
  `_refine_bounds_by_pauses()` 的语义（Silero 概率曲线 + 1.2s 硬上限），**不是** ForcedAligner、
  更不是按字数比例。V2 触发线写死在方案 §3.5（>3% 条数）。
- **分词表后果自负的那一半交给用户**：`fillers.extra`（一律归安全档，没有 `tier` 字段）与
  `fillers.muted`（优先级最高，先于一切判定）。面板行尾「以后别删「あー」」写的就是 `muted`，
  加完**立刻用 `dry_run` 重算整表**而不是本地过滤——否则用户连着加第二个词时，命中集合会和后端
  不一致。多词命中的按钮显示「以后别删（N 个词）」，点开在该行下方展开每个词一枚 `+ 别删「ん」`。
- **形态是模态 `ModalSheet`（宽 720），不是下拉浮层**：这个操作的核心是逐条看命中，浮层塞不下十一条
  前后对照。**必须挂在 `App.svelte` 根上**——挂在 `Toolbar.svelte` 里会被它的 `backdrop-filter` 另造
  一个 `position: fixed` 包含块，浮窗被夹进 48px 标题栏（实测顶部直接裁掉）。
- **命中列表铺在 `--well` 凹槽里**：Light 与 Dark 下 `well < surface` 都成立，所以「已勾选 =
  `--surface` 浮起」在两种主题里是同一个方向；直接铺在 `ModalSheet` 的 `--raise` 上会反。未勾选只把
  正文压到 `--ink-3`，**不整行降透明度**——否则「以后别删」按钮和条号会一起糊掉。
  `⋯` 菜单第一组「清理句首语气词」与 `⌘⇧J`（`review.cleanFillers`，与 `⌘⇧L` 相邻）。
  动作标签**不带尾部省略号**。
- **sensitive 模式零正文回显**：`hits` 只留 `{index, removed_count}`，`samples` 整块不出现，快照也整块
  省略（`cues_omitted: true`）。`GET/POST /api/fillers` 同理只回条数；`kikusub fillers add` 的明文
  参数被直接拒绝（照抄 `glossary add` 的守卫）。
- **回归**：`tests/test_filler_clean.py`（用例 + golden）、`tests/test_server_filler.py`（含 sensitive
  双路径零泄露、`indices` 子集、命中数、标记与断点存活、⌘Z 全退）、`tests/test_kikusub_cli.py`
  （含一条真 TestClient 桥的端到端）、`tools/shots/verify_filler_clean.mjs`。

#### 3.4.20 译文轨三态与单句补译

> 用户一次报了三件事：① 清理标点后译文区「70 条待更新」，但内容其实没问题；② 双语模式下用
> 「转写选区」补一句，219 条译文被整轨删掉（靠 ⌘Z 救回）；③ 新句只有原文没有译文，逐句精听卡在这里。

- **三态，不许混成一个 stale**：`待译`（`texts[i]` 为空）/ `原文已改`（有译文但 `base[i] != text[i]`）
  / 同步。服务端 `core.i18n.stale_indices(cues, base, texts)` 跳过空译文，`pending_indices()` 单独数
  待译；`/api/translations` 回包带 `pending`。检查器轨道信息显示 `N 条待译`（accent）与
  `M 条原文已改`（warn），都为零才「全部同步」；表里空译文显示灰色「待译」，过期译文才是 warn 色。
- **只动句读 = 不过期**：见 §3.4.4。`rebase_punctuation_base()` 的字符集只含清理标点会动的那几个 +
  空白；加字 / 删字 / 改假名一定仍算改过。恢复草稿时也跑一次，老工程打开即归零。
- **局部转写保留译文轨**：`转写选区 / 重转此句` 的 `apply=replace_range` 走
  `Session.replace_review(keep_translations=True)` → `core.i18n.remap_track()`：整条相同（起止 + 文本）
  原样搬；时间重叠的搬译文、**保留旧 base**（显示「原文已改」，人能对照）；其余新句留空（待译）；
  配不上的旧条目丢弃。整片 / 追加转写仍然整轨丢弃（时间轴全换了，搬过去只会张冠李戴）。前端在 job
  完成时补一次 `loadTranslations()`，否则双语行会整体错位一条。区间**外**的条目（含用户手插、还没打字
  的空占位条）在 `kept` 一侧原样保留，不参与搬运——它们根本没被这次操作碰到。
- **急救「采纳」必须重拉译文轨**（用户报障）：`adoptCandidate()` 走 `apply-range` 时服务端
  `replace_review(keep_translations=True)` 会 `remap_track()` 重排译文，回包 `_snapshot()` 却**不含
  译文**；旧实现只 `refreshCues()`，于是区间内条数一变，双语列就整体错位一条（不报错，只是译文串行）。
  现在采纳后补一次 `loadTranslations()`——与「转写选区」同一条教训。采纳本身**不改显示模式**：用户看到
  的「采纳后跳到原文」是插入那一刻的 `setTrackMode('source')`。
  守卫：`tools/shots/verify_bilingual_insert_and_adopt.mjs`（区间外每条译文逐字比对 + ⌘Z 一步退回）。
- **单句补译**：检查器译文标签行的「AI 补译 / 重译」→ `POST /api/ai/translate-cue`，用**单句判定模型**
  （本机 LM Studio）只翻这一条，材料是前后各 4 条原文 + 邻居已有译文。
  **结果直接落轨**（用户要求「不要出现『未保存，采纳』的提示，直接落框……效果不好我直接撤销就好了」）：
  `requestCueTranslation()` 只请求，`commitCueTranslation()` 一步走 `updateTranslation()`——服务端一步
  历史、⌘Z 可退（原来是「待译」的，退回后仍是待译）；不再有「AI 草稿 · 未保存 / 采纳 / 收起」那一行。
  toast 写明「已补译这一句（⌘Z 可撤销）」；失败仍只写 `.edit-hint` 里的原因，不动译文轨。
  - 点之前**原文框有未保存改动 → 先提交原文再请求**：AI 的依据是原文，不落等于翻旧句。
  - 目标框有未保存输入时**直接覆盖**（与「重译」语义一致；⌘Z 退回上一版已保存译文）。
  - 拿到结果后仍复核 `play.selected`：请求期间换片 / 改句就丢弃结果，不落轨也不提示。
  - `cueTranslate.text` / `.model` 保留作返回值与诊断，UI 不再渲染草稿条。
  接口契约在 [ai-proposal.md](ai-proposal.md) §3.7.2。
- **回归**：`tools/shots/verify_bilingual_insert_and_adopt.mjs`（双语偏写入档、右键添加空字幕不改模式、
  焦点落在原文框、采纳后段控与偏好不变、区间外译文逐字不变、⌘Z 一步退回）、
  `tools/shots/verify_translation_flow.mjs`（两种计数、待译行、标点不过期、真改字过期、补译直接落框
  并落轨、无 `.ai-draft`、toast 文案、⌘Z 一步回到待译、请求材料含邻居译文；假模型跑在独立进程里，
  不需要 LM Studio）、`desktop/test/translation-status.test.mjs`、
  `desktop/test/translation-base.test.mjs`、`tests/test_i18n.py`、
  `tests/test_server_translations.py`、`tests/test_server_jobs_range.py`、
  `tests/test_ai_translate_cue.py`、`tests/test_server_ai.py`。

---

## 3. 质检、复核与 AI 辅助

#### 3.4.3 质检面板：停靠页签 + 可选浮窗

- **默认不再浮在画面上**：`Inspector.svelte` 顶部有「当前条目 / 质检待核」页签，`QaPanel` 以
  `mode="docked"` 填满右栏；不再遮挡预览、底部字幕或右侧按钮。
- **浮窗是显式选项**：页签内点「弹出为浮窗」后 `QaPanel mode="floating"` 才用 `position: fixed` +
  几何；可拖标题栏、拖右下角改大小、双击标题栏或点「归位」恢复默认，点「停靠」回到页签。
  位置 / 尺寸存 `localStorage['kikusub.qaPanel.v2']`。
- **拖动必须用 window 级 pointermove/pointerup**：旧实现把 move/up 挂在标题栏上，面板一旦移出指针
  下方就收不到后续事件（用户报过「拖 100px 只动 10px、位置不落盘」），而且垂直方向算反了。
  新实现只记录起点，在 window 上算位移并 clamp 到可视区；**禁止改回标题栏级 capture**。
- `qa.floating` 持久化；`setView` 离开核对屏时关闭停靠面板（浮窗例外）。`StatusBar` 的「质检」按钮
  对两种模式都走 `toggleQaPanel()`；从其他页面打开会先切回核对屏。
- 质检动作（mark / skip / delete_cue / restore）也进统一历史；`focus` 不记。`_apply_state` 恢复
  `qa_payload` 时必须写回媒体同名 `.qa.json`。
- **纯发声待核**：整条只有喘息 / 笑声 / 拟声、已被字幕剔除的段，以前只计数 `nonverbal_skips` 就静默
  消失；现在由 `core.audit` 生成 `nonverbal` kind（group `low`，最多 20 条），`QaPanel` 提供「保留 /
  确认删除」。保留走 `qa.apply_action` 的 `mark kept`，由 `_audit_ensure_item_cues` 把原文按原时间
  幂等插回，一步 ⌘Z 可退；确认删除只标状态，不动字幕。开关是 `whisper.nonverbal_qa`（默认 true）/
  `qwen.nonverbal_qa`（默认 false：Qwen 对呼吸声敏感，长片容易一次多出二十条，需要时在参数面板打开）。
  **它只影响队列可见性，不改变字幕文本或 CER。**
- **句首静音拉回**：`whisper.enable_start_repair`（默认 true）在 Anime Whisper 逐段循环里，保留 end，
  只按「10ms RMS + 全片底噪」把段首静音向右收。四道闸门：`head_removed`（已被笑声边界挪过）、
  `is_nonverbal_only`、「…」开头且只有单 / 双假名（长叹词保护；三字以上仍按音频证据拉回）、
  单 / 双假名（阈值 0.8s / 最多 40% / 保底 0.8s）。CTC 对齐路径不做（对齐层自己给逐字时间）。
  统计写入 `segment_stats["start_repair"]`，报告有「句首静音拉回」一行；关闭后时间轴与旧版逐字节
  一致，供 A/B。

#### 3.4.5 另一引擎复核：可选引擎 + 逐字差异 + TTS 三方对照

> 触发：用户指出「另一引擎」原来是自动取当前引擎的反面，引擎一多就不成立；上下两版只并排显示文字，
> 差一两个助词时只能肉眼比对；也没法分别听两版 TTS。

- **引擎由用户选，能力只看注册表**：`core.engines.EngineSpec.reviewable` 是唯一能力位（当前
  `whisper` / `qwen` 为 True，`sherpa` 两个中文引擎没有 `transcribe_window`）。`POST /api/jobs` 的
  `kind=compare` 用 `spec.reviewable` 拒绝不支持的引擎，**禁止**在路由里再写
  `{"whisper","qwen"}` 白名单（红线 12）。新引擎只要补上 `transcribe_window()` 并打开 `reviewable`，
  复核下拉与接口自动跟进。
- **候选怎么筛**（前端 `lib/secondOpinion.svelte.ts`）：`reviewable` + 不是当前稿的引擎 + 覆盖当前稿的
  **主语种**（注册表 `languages[0]`，经 `sharesLanguage()` 转为「候选是否支持这个语种」）。只看主语种
  是刻意的：SenseVoice 同时会日语，但中文稿不该把日语引擎推荐成「同语种」——两个引擎都听不清对方在
  说什么。设置里停用或权重未下载的仍列出来但置灰，说明差什么。**当前稿的引擎优先读
  `app.reviewSource.engine`**，导入稿识别不出才退回转写页当前选择——否则用户把转写页切到 B 引擎后，
  核对台这张 A 稿的「另一引擎」会被错误地选成 A 自己。
- **选择要记住**：`localStorage['kikusub.secondOpinionEngine']`（纯界面偏好，与 TTS 音色同层）；用户没
  选过、或选的引擎失效时，退回两日语引擎互斥的默认（`otherEngineKey`）。结果卡片上的引擎名取
  `secondOpinion.engine`（这次结果真实用的那个），不是下拉当前值；下拉换过引擎后「再听一遍」变成
  「换引擎重听」。
- **差异高亮**：`lib/textDiff.ts` 的 `charDiff()` 与 `core/dual_review.char_ops` 同口径
  （`eq` / `del` / `ins`，replace 拆成 del + ins），在两版文本里分别用红底删除线 / 绿底标出，并在备选
  卡头显示「N 处不同」/「两版一致」。单句复核接口只回文本，这里在前端算（两句几十个字，LCS 足够）；
  **不要**为一句 diff 再加一次服务端往返。
- **TTS 三方对照**：当前卡与备选卡各有一个「朗读」chip。当前稿复用 `speakCue()`——它和 TTS 面板读的
  是同一句、同一音色，两个入口的「正在播」必须同步；备选稿是字幕表之外的一段文字，走
  `speakTextTagged(text, tag)`（同一套合成与缓存），`tts.tag` 标记它、`tts.index=-2` 表示不属于字幕表，
  避免被当成当前句。上方「试听」已更名**「试听原声」**：原片声音 / 当前稿 TTS / 另一引擎稿 TTS 三份
  证据同一屏可比。更换选中句仍由 `Inspector` 的 `$effect` 调 `stopTts()`。
- **界面**：卡片抽到 `components/SecondOpinionCard.svelte`（`Inspector` 只负责挂载）。A / B 与 AI 第三版
  合成一张「三版对照」卡里的三行，见 §3.4.11；只在没有可用引擎时给一条 `--warn` 提示并把 CTA 换成
  「去设置启用复核引擎」，避免一个永远灰着的按钮。
- **仍不自动采用**：`adoptAlternative()` 只调 `updateCue()`（服务端一步历史，⌘Z 可退）。
- **点行 / 点块即选中该句时间**：表格行与底部字幕块**纯单击（未拖拽）**都会把时间选区设为该句精确
  `[start, end]`；工具条随即出现，可直接「转写选区 / 同步到转写页」。`⌘` 多选、`⇧` 连选、双击试听、
  框选、方向键步进不变。`Esc` 只清时间选区，不丢当前行 / 多选集合；任务运行中仍优先取消任务。
- **单句 AI 判定**：两版不一致时 `ArbitrationCard.svelte` 作为「三版对照」卡第三行出现在 B 下面，
  见 [ai-proposal §3.7.7](ai-proposal.md)。它只发两版文本与前后各 3 句上下文；**不自动采用**，
  采用走 `updateCue()`。与 B 相同也保留「采用（同 B 版）」；A/B/时间/媒体变化后旧结果自动失效。
- **自动判定开关**：设置 → AI 与技能里的「两版不一致时自动 AI 判定」**默认关闭**。开启后 B 引擎复核
  完成且与 A 不一致时自动触发一次（同一媒体 + 同一句 + 同一 B 文本只跑一次）；切换句子、编辑 A/B、
  卡片卸载或点取消都会用 `AbortController` 中断在途请求。不做提示词库第六类，也不做 QaPanel 入口。

#### 3.4.11 「三版对照」一张卡与判定结果入视野

> 触发：用户报障——点完「AI 重新判定」要自己往下滑才看得到判定结果。根因不是「不够紧」，是**一屏里
> 竖着堆了三块几乎相同的文本**：编辑卡、A 卡、B 卡、AI 结果卡，各自还带自己的标题行。

- **现在的结构**：`SecondOpinionCard` 的外框就是**一张卡**，卡里三行（当前稿 / 另一引擎 / AI 判定），
  行头统一为「角色 + 引擎名 + 徽章 + 朗读 + 复制」；`ArbitrationCard` 只负责第三行 + 线索 + 判定按钮，
  类名保留 `arb-card / arb-text / arb-badge / arb-actions / arb-run / arb-hint`，既有截图回归不用改
  选择器。整块结论用 2px 强调左线标出，不再套第二圈边框。
- **顺序改成「结果优先」**：AI 块里是 **结果 → 提示 → 线索 → 判定按钮**（原来是线索 → 按钮 → 结果，
  结果永远落在折叠线以下）。判定回来时结果就出现在刚才那个按钮的上方，视线不用跳。
- **线索框默认一行**（`rows=1`，聚焦时 `min-height:52px`），「只发文本 · 不进历史」与「重置对话」在
  `:focus-within` 时才显示。模型名收进 `AI 判定` 的 `title`——348px 宽的行头塞不下它。
- **没有译文轨时不再单占一行**：`导入译文…` 收进整轨区右端，译文 / 双语两个灰按钮本身就是解释。
- **兜底**：判定从 running 回到有结果时，结果卡 `scrollIntoView({ block: 'nearest' })` 一次（不做平滑
  动画；本来就在视野里就不动）。换句不会触发，避免把面板莫名滚走。
- **验收判据是几何**：`verify_arbitration.mjs` 断言「三行顺序」与「AI 结果行底边 ≤ `.ins-scroll.clientHeight`」
  ——不是「看起来变紧了」。1360×838 / 原文 / A+B+AI 结果全在时，「采用 AI 版」就在行尾、判定按钮
  进视野；双语（编辑卡更高）仍需滚动，由上面那条 `scrollIntoView` 兜底。
- **回归**：`verify_arbitration.mjs`、`verify_arbitration_dialog.mjs`（三行各自的复制、唯一展开入口、
  追问与清空重判）、`verify_review_defaults.mjs`。

#### 3.4.13 监看舞台 · 检查器去卡片

> **状态列已于当日撤销**（用户裁定）：那张表里最值钱的是字幕文本的横向宽度，而「这一条要不要处理」
> 在右侧「质检待核」里本来就有更完整的信息。`lib/reviewRowStatus.ts` 与其单测一并删除，**不在表里留
> 半套实现**。表格拆分成果（`ReviewTable.svelte` / `lib/reviewTable.ts`）保留。

- **暗底监看舞台**（`lib/stagePrefs.ts`）：通栏 `--stage-bg`，去掉圆角、黑框与投影。画面**严格 16:9 +
  `object-fit: contain`**：拖高时宽度按高度反推，**禁止横向拉伸**、禁止 `overflow` 裁上下画面。默认高度
  同时受窗口比例约束（`--stage-cap`），否则画面会把表格顶出首屏。
  舞台下方**不再有自己的状态条**（同日撤销）：静态度量（分辨率 / 编码 / fps）并入窗口最底部的全局状态
  栏，代理状态与切换入口放在顶栏文件信息旁——舞台与走带之间只留可拖高度分隔条。
  视频区与时间轴之间是 6px 命中区的高度分隔条（1px 视觉线，双击还原），高度记忆在
  `localStorage['kikusub.stageHeight']`，上限 = 窗口高 ×0.55。
- **单行走带**：播放 / 等宽时间码 / 进度 / 时长与缩放 / 全景 / 聚焦 / 跟随合并为一条，中间用 1px 竖
  分隔线（原来拆两行白吃掉垂直高度）。
- **监看画面可以关闭**（用户报障）：画面右上角的 × 把监看区收成一条「监看画面已关闭 / 打开画面」，
  **视频节点不卸载**——声音、字幕、时间轴、跟随与代理都还在，按播放仍能听声音；换片时自动恢复成
  打开态。**不要**改成 `{#if !closed}` 卸载 `<video>`：那会连音频和播放头一起断掉。
- **时间刻度末端不叠字**（用户报障）：`paintRuler()` 的标签默认在刻度右侧；右侧放不下时向左夹到
  `width - 2 - labelWidth`（旧实现移到刻度左边，会和前一个标签叠成「165180:00」）。夹回后仍与上一个
  标签间距不足时只画刻度、跳过该标签，**绝不叠字**。播放头浮标底下的刻度标签直接不画（否则会读成
  「00:04.72005」）——与「太挤就不画字」同一条纪律。
- **检查器去套娃卡片**：当前句、三版对照外层、A / B 两版、字幕剪贴板原来各自一层「白底 + 1px 灰框 +
  蓝左线 / 圆角」，叠起来读成网页表单。现在一律改成 1px 横向分割线分段（走 `--line`，**不是 5% 灰**），
  层级靠字号与留白。**原文 / 译文仍可直接编辑**（还是 textarea，commit 口径未动）。双引擎对照文本
  必须**自动换行不截断**（`.so-text` 是 `pre-wrap` + `break-word`），只有引擎名保留省略号——那是值，
  不是内容。
- **对比度不许靠肉眼**：`--stage-line` 第一版是 0.14 白（对舞台几乎看不见，正是「分隔线退回 5% 灰」的
  同一个错误），实测后提到 3:1 以上。`verify_phase2_shell.mjs` 按令牌实算 1px 线对舞台 ≥3:1、状态条
  文字对条底 ≥4.5:1，亮 / 暗两套主题各跑一遍；暗色下还要求舞台比状态条更暗，否则读不出「这是监看区」。
- **收起态开关与系统红绿灯**：红绿灯是原生绘制、DOM 读不到。收起的左栏只有 52px，而红绿灯占
  x≈19–71，所以**折叠开关必须移出左栏**（挂顶栏最左），否则会被压在红绿灯上点不到。
  - **横向**：顶栏收起态内边距是 `calc(var(--tl-safe-x) - var(--sb-collapsed-w))`，开关左缘落在
    `--tl-safe-x`，与红绿灯右缘净空 16px。`--tl-safe-x` 的注释里写明**必须与
    `desktop/main/main.cjs` 的 `trafficLightPosition.x` 同步**，脚本按同一份常量反算断言。
  - **纵向**：顶栏居中后开关中线比红绿灯中线高，读起来像「悬在灯上面」，加光学校正使中线对齐 ≤1px。
  - **紧凑模式同一套处理**：窗口被拉窄时展开态图标轨与收起态都窄于红绿灯右缘，所以紧凑模式也把开关
    挂到顶栏，顶栏 `padding-left` 按展开 / 收起分别算。
  - **顶部一整块底色**：竖分割线原本从 y=0 画起，收起态正好从黄灯与绿灯之间穿过去。现在收起态顶部
    改由 `.sidebar.collapsed::before` 铺满 `--paper` 并加同一条发丝线，右边框留 transparent（保住 1px
    布局宽度），真正的竖线由 `::after` **从顶栏底边起**画，与顶栏接成直角。
  - **回归**：`verify_phase2_shell.mjs` 覆盖「横向净空」「中线差 ≤1」「`--tl-safe-x` 与主进程常量一致」
    「顶部无边框」「顶带等于 `--paper`」「竖线从顶栏底边起」，另加紧凑模式（同尺寸真窄窗，
    **不是 200% 缩放**）的几何断言。亮 / 暗两套主题 + 紧凑模式各跑一遍。

#### 3.4.30 质检流水线升级与纯拟声过滤

> 长片双语验收暴露的问题里，**检查器外观相关的部分已并入上一节**；这里只留质检与词表。

- **顶层三页签保活与精准徽章**：`当前条目` / `质检待核` / `章节` 首次访问后按 CSS `display:none` 保活
  （浮窗态除外），切页不再销毁子树或丢失子页签 / 筛选 / 滚动位置；顶层 `质检待核` 徽章汇总必核项
  （听写补漏 + 人耳交接）与有效时间轴项（排除已忽略项），并按严重级别区分色阶（仅存在建议级时间轴项
  时**不误亮红 / 琥珀告警**）；底部冗余 `InspectorMeta.svelte` 彻底移除（任务报告走侧栏与顶栏入口）。
- **单行轨控条**：0 或 1 条译文轨时隐藏语种 `<select>`，统一用 `lib/cueTimeNudge.ts` 的
  `trackLangLabel()` 展示人类可读中文名（`zh-Hans` → 简体中文、`zh-Hant` → 繁體中文、`en` → 英文），
  仅 ≥2 条译文轨时才渲染切换器；整轨全部同步时安静不占位，仅在存在待译 / 原文已改时显轻胶囊；
  完整轨读数与导入 / 补译 / 撤销 / 删除收进 `⋯` 菜单。
- **TTS 瘦身与纠偏助手默认展开**：
  - `TtsControls.svelte` 大幅瘦身，核对台仅留朗读触发器与音色 / 语速轻弹出层；重型音色库 CRUD、
    上传参考音、截取建音色与模型下载抽进 `components/tts/TtsVoiceManager.svelte`，复用在「设置 →
    外观与朗读」与核对台独立小窗 `TtsManagerModal.svelte`（`portal` 挂 `body`）。
  - `ReviewAssistant.svelte` **默认展开**（上一版「干净句收成 36px」的收折态结果是新用户永远看不到这个
    功能能做什么）。标题条 = 星标 + 「纠偏助手」+ **状态摘要**（`可用 Qwen3 重听` / `已有 B 版` /
    `B 版 + AI 判定` / `复核中` / `AI 判定中` / `复核失败`）+ 收折开关；展开区直接接
    `SecondOpinionCard`（`embedded`），外壳不再套第二层卡片（1360 宽下那层边框要吃掉约 30px 可读宽度）。
    收折态保留「重听 / AI 判定」两个快捷动作——高频动作不该强制展开才能点。
    收折状态**按句重置**：切到别的句子回到默认（展开），切回来仍是你收起的样子。
- **质检待核统一流水线**（`lib/qaView.svelte.ts` / `lib/timelineQa.ts` /
  `lib/timelineQaDismiss.svelte.ts` / `QaPanel.svelte` / `TimelineQaList.svelte`）：
  - 停靠态砍掉重复的 `.qa-head` 标题栏（保留刷新与弹出浮窗微图标），子页签顺序定为
    「人耳交接 | 时间轴 | 听写补漏」，`handoff.openTrigger` 改为**消费式游标**
    （`consumeHandoffOpenTrigger()`），切页永不乱跳；
  - 听写补漏删去前端硬编码的 `draft` 脱离判断（信任后端 `qa.payload.detached`），补齐统一章节胶囊
    筛选，且 `low` 组为 0 时隐藏冗余二级分组栏；
  - 时间轴体检补齐**平行译文轨** CPS 检测、新增 `newline` 句内硬换行规则（默认跳过超长静态卡）、
    日语闪轴放宽、明确「单条超时」，支持按媒体指纹持久化「忽略 / 恢复」与卡片原地
    `切分 / 快编 / 合为单行 / 一键清理换行`；
  - 标点批量清理与重排 / 翻译入轨默认支持「合并 / 折叠句内换行」（`flatten_newlines` /
    `flattenNewlines`），跳过超长提示卡且双轨一步 ⌘Z 零 stale。
- **纯口腔 / 舔舐拟声单一真源**（`core/nonverbal.py`）：收拢原 `core/transcribe.py` 与
  `core/retry_quality.py` 割裂词表，区分 Tier A（主转写安全静默剔除独立条及句首尾标点附着，保护句中
  口语、疑问句与单字感叹，联动 `nonverbal_qa`）与 Tier B（`retry_quality` / `ensemble` 补漏严格筛查）。
- **回归**：`tests/test_nonverbal_filter.py`、`desktop/test/timelineQa.test.mjs`、
  `desktop/test/cueTimeNudge.test.mjs`、`tools/shots/verify_phase1_newlines.mjs`、
  `verify_phase3_qa.mjs`、`verify_phase4_inspector.mjs`。

#### 3.4.10 / 3.4.21 / 3.4.22 / 3.4.23 检查器结构与视觉精修（合并）

> 四节原本各记一次迭代。合并后保留**现行形态与判据**，日期与过程叙事删掉。

**检查器结构（只拆不改行为）**

| 文件 | 职责 |
| --- | --- |
| `components/Inspector.svelte` | 页签 + 三个页签的内容挂载 |
| `components/inspector/CuePane.svelte` | 「当前条目」：显示模式行、稿纸卡、操作行、字幕剪贴板 |
| `components/inspector/TtsControls.svelte` | 朗读控件：图标按钮 + 音色下拉 + 「⚙」面板（见 §3.4.2） |
| `components/inspector/ReviewAssistant.svelte` | 纠偏助手的挂载点（见 §3.4.5） |
| `components/inspector/InspectorMeta.svelte` | 只读信息来源与质检速览（生效参数与「输出」已删） |
| `components/inspector/TrackBar.svelte` | 整轨状态条（见下） |
| `components/DraftDock.svelte` | 底栏的暂存 / 恢复 |

拆分只搬家：状态与副作用仍只有原处那一份（草稿提交与 `registerCueDraftCommit`、换句 `stopTts()`、
`refreshDraftInfo` / `loadTranslations` / `loadTtsVoices` 的刷新时机、「导入 / 恢复草稿后不引用上一次
转写的报告」的口径都没变）。

**当前条目：两行操作 + 三态时间码**

- 第 1 行「听」= `试听原声` + 朗读 + 音色下拉 + 「⚙」；第 2 行「改」= `聚焦` / `复制` / `删除` /
  `更新此行`。两行合起来比「单行 + 底部 TTS 大卡片」省约 100px，这是「不用滚动就能操作完」的来源。
- **时间码行是读数，不是按钮**：1 小时内用 `MM:SS.mmm`，悬停看完整 `HH:MM:SS.mmm` 与时长。
  **禁止**做成可点击 / 可展开的控件，也**禁止**被 `text-overflow: ellipsis` 截成「⋯」——被截断的时间码
  等于没有读数，窄栏时允许折行（`overflow-wrap: anywhere`）。
- **起止时间只在波形上改**：拖底部字幕块两端或改时间选区手柄，提交走 `applyCueTimes()` 一步 ⌘Z。
  原来的「微调」按钮与展开后的 8 个灰色方块（`±0.1s` / 播放头 / 贴前句 / 贴后句）与配套纯函数
  `nudgeCueStart` / `nudgeCueEnd` / `snapCueStartToPrev` / `snapCueEndToNext` **已整块删除**：两个入口
  做同一件事，按钮版既占宽度又不如直接拖准，还会把时间码挤成省略号。
- 原文与译文角标实时展示字数与 CPS（与 `timelineQa.ts` 同口径），检测到 `
` 自动浮现「合为单行」。
- 取消常驻灰掉的大号「更新此行」按钮，常态零占位，仅 `dirty` 时浮现「保存 ⌘↵ / 还原」条。
- 操作行收敛为单行：`试听` / `聚焦` / `导出` / `复制` / `删除` + 右侧轻量 TTS 组合键 `[🔊|▾]`。
  `切分` 从这一行撤掉（与右键「切割字幕」重复，且占掉了最该给「导出片段」的位置）；`导出` 是带文案的
  次级按钮（旧版是一枚没有文案的喇叭图标，和 TTS 的喇叭同形，用户报「找不到导出按钮」）；
  切分的唯一实现仍是 `chooseSplitTime()` + `splitCueAt()`，入口只在右键菜单（操作行里不再放）。
- **页边（`--cue-margin-w`）接进字幕表**：表头与每一行共用一列，右缘一条 1px `--rule` 竖线；记号与
  序号都在这一列里，当前句在页边落 2px 朱线、序号转朱。
  - **记号只有三种，且全部来自真实状态**（`lib/reviewMargin.ts`）：`warn` = 落在质检队列里且未处理
    （朱点）；`ok` = 对应质检项已处理（打勾）；`ai` = 这一行已有译文（蓝铅笔）。
  - **优先级 `warn > ok > ai`**：一条字幕只留一个记号，先说「需要人动手」。
  - **蓝铅笔只在「原文」模式下点**：双语 / 译文模式里译文已经摊在表里，再点一遍等于给每一行都盖一个
    章（12 条稿就是 12 个铅笔 = 噪音）。它在原文模式里才是信息。
  - 质检项按**时间与字幕相交**匹配（`coverage` / `missed` / `nonverbal` 这类「那里本来就没有字幕」的
    项匹配不到任何行，页边自然不画）；队列总数仍由「质检待核」页签的计数表达。悬停说明只写在一处
    （`cueMarkTitle`）。
  - 当前行 = `play.selected` 或播放头所在的那一块，多选时只有当前行落朱线。
- **表格是一张台本纸**：`.table-area` 用 `.cue-sheet` 原语（纸白 + 1px `--rule` + 圆角），左右只留页边；
  表头用小号标签字，时间码用 mono + `tabular-nums`（Data 档），行分割线用 `--line`。
- **页签是台本的底下划线**：选中 = 深墨 + 2px 蓝铅笔底线（不再涂 `accent-soft`）；计数是等宽数字，
  不是蓝色徽标。理由：同一屏里分段控件已经占用了「白色凸起胶囊」，页签再用第三种选中语法会把「哪个
  控件是分段」搞混。
- **分段控件回到全局语法**：删掉 `CuePane` 里的 `accent-soft` 覆盖，改用灰槽 + 纯白凸起胶囊 + 深墨文字。
- **复核 / AI 两块的 CTA 是二级按钮**：`.so-run` / `.arb-run` 曾是通栏蓝底横幅（一屏三条分不出主操作）。
  现在纸面 + 发丝线、左对齐；一屏唯一的实心蓝仍是「更新此行」。
- **走带 / 时间轴 / 表格共用页边**：各收一档内边距，外框留白只留一次。走带控件声明
  `flex: 0 0 auto` + `nowrap`（窄窗下「全景 / 聚焦 / 跟随中」曾被压成竖排三行）；窗口再窄时先把缩放
  滑杆让出去（± 与倍率读数仍在，滚轮 / 捏合仍可缩放）。
- **浮层**：右键菜单 = 原生菜单形状（小内边距、窄行高、悬停整行强调色 + 白字、右侧说明同色半透明）；
  「以此句音频新建音色」= 360px 小表；选区工具条 = 纸白浮条 + popover 阴影（不再是铺满一行的蓝底）。

**整轨状态条：一行代替两行**（`components/inspector/TrackBar.svelte`）

> 旧形态：左边一行「N 条 全部同步」，下一行右端又散着三个裸文本链接，其中「删除译文」还是朱红；
> 两个对齐方向、三个常驻链接和一条危险色压在单句编辑器正上方。

- **有译文轨**：左 `N 条 · 全部同步`（条目数走 `--ink-2`，状态词各自带色：`全部同步` = `--success`、
  `N 条待译` = `--accent-text`、`M 条原文已改` = `--warn`）；**不折行**，两态同时出现时按
  `原文已改 → 待译` 顺序拼接，超出省略并靠 `title` 补全。右端只在真有缺口时出现一个 `补译` 次级按钮，
  其余低频动作收进 `⋯`。
- **没有译文轨**：左 `暂无译文`，右只有一个安静的 `导入译文…` 次级按钮（回到「一行一个入口」）。
- **危险动作只在菜单里**：`导入译文… / 撤销译文 / —发丝线— / 删除译文`；朱红不再常驻在单句编辑区上方。
- **菜单形状与键盘**：小内边距 / 窄行高 / 悬停整行强调色 + 白字；`aria-haspopup="menu"`、
  `aria-expanded`，打开即聚焦第一项，↑↓ 走项，`Esc` 关闭并把焦点还给 `⋯`——**`Esc` 在这一层
  `stopPropagation`**，不会顺手把核对台选区清掉。
- **一条发丝线分隔「整轨」与「这一句」**：分隔用的仍是 `.cue-card` 原来那条上边线，**没有新增边框**，
  只是上方从两行压到一行。1360×838 下 `.ins-scroll` 的 `scrollHeight == clientHeight`。

**底栏读数项 `.st-item`（不是 `.sb-item`）**

> 触发：回归脚本按「侧栏最后一项」找设置入口，忽然停在「设置页没有打开」。根因是底栏 `StatusBar` 的
> 每个读数 `<span>` 也叫 `.sb-item`，`querySelectorAll('.sb-item')` 末尾拿到的是引擎读数。

- 底栏读数项用 `.st-item`（分辨率 / 帧率那项是 `.st-item.st-spec`），`.sb-item` 专属于侧栏导航。
  **任何「按类名数导航项」的脚本都不会再被底栏读数污染。**

**第一次打开这部片（没有本机现场快照）**

`lib/reviewStart.ts` 的 `planInitialReviewView()` 给默认现场——**选中第 1 条字幕、播放头 seek 到它的
起点、视野 `duration/INITIAL_VIEW_ZOOM`**（与「聚焦」同量级）。

- **短片不缩**：`duration ≤ SHORT_FILM_SECONDS` 保持全片视图（样片 / 片段本来一眼看得完）。
- 视野下限 `MIN_INITIAL_SPAN`（太短的窗口没法拖）。第 1 条字幕放在窗口偏左（左边留 1/4 上下文），
  `viewStart` 夹进 `[0, duration-span]`。
- 只在这部片**还没有快照**时生效；有快照仍优先恢复现场（§3.4.7），显式跳转（`focusRange()`）仍整次
  压过默认态。**没有字幕就先不定位**：等字幕到了再跑一次（`restoreDoneFor` 此时还不记），否则会停在
  片头。
- **`persistViewport()` 在 `restoreDoneFor !== path` 时不写盘**：那一刻视窗还是「全片 1.0×」的复位值，
  写下去会变成快照，下一次打开反而把它当成用户位置恢复，默认态永远出不来。
- **有译文轨就默认双语**：`claimTranslationDefault()` 是进程内一次性名额——本次启动第一次真正满足
  「`app.track === 'source'` 且已挂译文轨」时 `setTrackMode('both')`（**不是**「第一次进核对台」：那时
  译文轨可能还没加载完，抢跑会看不到译文就白烧掉名额）。不落盘：用户明确选回「原文」之后，换片 / 切页
  回来都不许再翻成双语。

**不溢出的判据是可测的**

`tools/shots/verify_review_defaults.mjs` 在 1360×838 里断言从显示模式到 AI 判定的整块
`bottom ≤ .ins-scroll.clientHeight`，检查器里**不再存在** `.save-dock`，且底栏 `.draft-dock` 有暂存入口
与状态文案。只读信息在 AI 已配置或双语稿下仍可能需要滚动——那是信息，不是操作。

**回归**：`desktop/test/reviewMargin.test.mjs`、`reviewStart.test.mjs`；`verify_review_defaults.mjs`
（含状态条单行、`删除译文` 不在常驻区）、`verify_review_transport` / `verify_cue_selection` /
`verify_review_viewport` / `verify_cue_clipboard` / `verify_review_overlays` / `verify_arbitration` /
`verify_phase2_shell` / `verify_reshape_flow` / `verify_translation_flow` 同轮全绿。

---

## 4. 界面外壳、设置与主题

#### 3.4.12 核对台组件拆分与外壳

> 触发：核对台单文件三千多行、检查器 / 走带 / 监看 / 时间轴混在一起，任何动排版都得先读完整份文件
> （红线 11 的「只许变短」正是在说这件事）。Phase 0 只搬家、不改行为；Phase 1 才动外壳。

- **核对台拆分（Phase 0，纯搬运，视觉零变化）**：

  | 文件 | 职责 |
  | --- | --- |
  | `views/ReviewView.svelte` | 状态机与命中判定：擦洗器、拖块、选区 clamp、虚拟列表、查找、右键菜单 |
  | `components/review/ReviewTransport.svelte` | 播放走带行 + 缩放工具行（只读 props + 回调） |
  | `components/review/ReviewStage.svelte` | 视频监看：画面 + 字幕叠加 + 代理闸门（`{@attach}` 传 `bindVideo`） |
  | `components/review/ReviewWaveTrack.svelte` | 波形 / 字幕轨道画布（纯展示 + 事件转发；刻度绘制 `paintRuler` 在 `lib/rulerDraw.ts`） |

  拆分口径：**状态只有一份，仍在 `ReviewView`**；子组件不持有交互状态。验收方式是**无窗口截图的逐像素
  比对**，不是「编译通过」。
- **外壳**：
  - **侧栏可折叠**：`app.sidebarCollapsed`（持久化 `localStorage['kikusub.sidebarCollapsed']`），两个宽度
    档（`app.css` 的 `--sb-collapsed-w`）。收起只留图标条，title 与无障碍名保留。**开关不能放在收起后的
    左栏里**：那 52px 里系统红绿灯占大部分，按钮会被压在红绿灯上点不到——所以收起态改挂顶栏最左
    （`components/SidebarToggle.svelte`，`floating` 为真时钉在展开态的留白区）。入口三处同一个
    `toggleSidebar()`：侧栏按钮 / 顶栏按钮 / ⌃⌘S（渲染层兜底 + 「显示」菜单，主进程 `menu:sidebar`）。
    几何细节见 §3.4.13。
  - **顶栏单行**：文件名 / 条数 / 引擎在左，全局动作在右。顶部与侧栏之间不再有横向分割线；左栏通顶，
    红绿灯落在它的留白区里。
  - **暂存移到底栏**（见 §3.4「核对期保存」）：检查器只剩与当前条目 / 队列 / 章节有关的内容。
- **回归**：`verify_review_transport`、`verify_cue_selection`、`verify_review_viewport`、
  `verify_cue_clipboard`、`verify_review_defaults` 必须全绿；`tests/test_big_file_budget.py` 的
  `views/ReviewView.svelte` 预算同步下调。

#### 3.4.14 设置页：类别列表 + 分组列表

对齐 macOS 设置窗格的形状，**只改界面层**：路由、页签记忆、四个页面内容与所有控件行为都不动。

- `components/settings/SettingsNav.svelte` 取代 `SettingsTabs`：顶部横向分段控件 → 左侧竖向类别列表。
  每类一枚彩色圆角小图标，**颜色只用来「分得开」，不承载状态语义**（不要按选中 / 告警去换色）。
- 键盘方向跟着形状走：横向分段控件用 ←/→，竖向列表用 ↑/↓；`aria-orientation` 必须同步改成
  `vertical`，否则读屏会按横向念。
- `SettingsView` 改成两列（窄窗收窄，更窄时堆叠）。设置项本身是 `.set-group` + `.set-row` 的 Inset 分组
  （1px 行内分割线、左标题右控件），这次只是让它拿到整条内容宽度，不再被顶部一排胶囊压窄。
- **保留全部既有 id**（`set-tab-*` / `set-pane-*`）：三个截图脚本与两个回归脚本
  （`verify_settings_ai_fold` / `verify_cli_settings`）都靠它们定位，**改名等于把验证一起改坏**。

#### 3.4.16 设置四个子页「显示异常」的根因与折叠图标

> 触发：用户报「每个设置子页显示都异常」，附图为引擎页：音色克隆卡的步骤链压住了「打开模型目录」按钮。
> 截图之外的更大面积问题要靠量：四条 `@container` 断点都在，断点也确实是问容器的，所以**不是响应式
> 写法的问题**。

- **根因是 flex 不收缩 + 不折行**，不是断点错：
  - `.set-row-ctl { flex: 0 0 auto }`（控件列永不收缩）配合 `.set-row-main { flex: 1 1 auto }`，在 ~613px
    的内容栏里，一条「路径 + 徽标 + 三个按钮」会把左边说明压到几十像素，正文变成一根竖条。
  - `VoiceClonePanel` 是三列 `1fr | 1.5fr | auto`：`auto` 列吃掉两百多像素，步骤列被压到内容宽度的一半
    → 溢出压住按钮。
- **修法（都在布局源头，不在组件里各写一份）**：
  - `.set-row { flex-wrap: wrap; row-gap: 6px }` + `.set-row-main { flex: 1 1 240px }`：240px 是「说明还能
    读成句子」的下限，放不下时**控件整列换到下一行**，不再压字。
  - `.set-row-ctl { flex: 1 1 auto; flex-wrap: wrap; min-width: 0; margin-left: auto }`：折行后铺满整行
    （路径左对齐到行首、按钮右对齐到行尾），按钮串比行还宽时自己再折。
  - `.set-row-ctl.grow` / `.set-path { flex: 1 1 auto }`：路径是这一列里唯一可以「拿不到整宽就省略」的
    东西（它本来就有 ellipsis + title），动作按钮保持原尺寸留在卡内。原来的 `0 0 auto` 在窗口很窄时会让
    整行溢出。
  - `VoiceClonePanel` 改两行网格：三步链单独占一整行；`@container sheet (max-width: 520px)` 时再竖排三段。
- **验收口径**：不是「编译通过」，而是在真实浮层里扫每一屏，断言 ① 没有任何元素右边界越过内容区、
  ② 没有文字块互相压住、③ `scrollWidth > clientWidth` 的可见文字元素为 0（path 的 ellipsis 是有意的，
  不算）。四页 × 三种窗口尺寸全绿（**不含 200% 缩放**，见 §3.4.19）。
- **折叠开关的图标不是尖角箭头**（同一轮用户追加要求）：`chevron-left/right` 在顶栏会被读成「上一页 /
  下一页」，而它实际是「显隐侧栏」。改用 `Icon` 的 `sidebar-toggle`（圆角外框 + 左列实底），两态同一颗
  图标，状态靠 `aria-expanded` + title 表达。

#### 3.4.17 浅色舞台去黑边 · 检查器编辑框恢复输入框质感

> 两处都是「定型后实机用起来才发现」的视觉细节，改的是观感，**不动任何交互口径**。

- **浅色主题不再有两条黑边**：`--stage-bg` 在浅色下改成比 `--canvas` 深一档的柔和画布；深色与明朝墨
  **保持深色不变**。原因是 16:9 画面放在通栏暗底上，左右与底部会露出纯黑——浅色界面里那两块读成「画面
  没铺满」。现在同一块区域是画布留白，画面浮在上面。
- **1px 分割线跟着换色**：`--stage-line` 浅色下从「白」改成「墨」（对浅画布 3.15:1）。白线是为深色舞台
  算的，放到浅灰上等于消失；暗色仍是白。
- **画面本体独立成 `.frame`**：`.player` 只负责「这一屏分给监看区多高」，`.frame` 才是那个 16:9 的画面块，
  周围**没有暗色外边距**，只有 `inset 0 0 0 1px var(--stage-frame)` + 极轻投影。细边用 inset shadow 而
  不是 border，是为了不吃掉 1px 内容高度——用 border 会让 16:9 的换算差一个像素，截图回归会把它读成
  「拉伸了」。
- **16:9 的两态都要准**（最容易写错的地方）：
  - 默认态：`width: min(100%, calc(var(--stage-cap) * 16 / 9))` + `max-width`。只写 `width:100%` +
    `max-height` 时高度被夹住而宽度不跟着缩，画面会被裁。
  - 拖高态：`width: min(100%, calc(var(--stage-h) * 16 / 9))`，宽度上限要让开（否则拖高后仍只有原宽，
    留一圈没用的画布）。写 `height:100%; width:auto` 同样会破比例。
- **检查器「当前条目」的台词框恢复输入框质感**（不恢复套娃卡片）：`.cue-card` 外层仍然只有一条 1px 上
  分割线。`.cue-text` 本体是**下沉暗槽** `background: var(--well)` + `1px solid var(--well-line)` +
  控制圆角（浅色 `--well-line` 是 transparent，落在纸上仍是一块无边框淡灰；暗色是 7% 白，把暗槽的形状
  勾出来），悬停 `--well-hover`，聚焦走 **`.cue-card:focus-within`** → `--well-focus` + 强调色边框 +
  光晕。**聚焦不再升成 `--raise`**：暗色的 `--raise` 就是按钮 / 浮层那一档，输入框升到那里会和按钮撞层。
  白框不再常驻（检查器里的「白框套白框」正是要消灭的形态）。时间码 `.cue-tc` 留在框外上方。
  **为什么不用 `:focus-visible`**：点进输入框也要亮（那是「这一句现在可改」的提示），而且无窗口截图里
  窗口没有键盘焦点，`:focus` 在取证时永远不触发——`:focus-within` 两者都满足。
- **`verify_phase2_shell.mjs` 的口径同步**：比例现在量 `.frame`（量 `.player` 会把舞台画布留白读成比例
  失真）；新增断言——浅色舞台亮度达标（不再是黑）、画面居中且留白对称、画面本体有 inset 细边且对画布
  ≥1.2:1；暗色新增「舞台仍是深色」与「画面本体仍有细边」。**同轮修掉一个既有漏洞**：那两轮「暗色」
  断言其实从未切到暗色主题（只换了 `user-data-dir`），等于一直在量亮色；现在会把主题注入渲染进程，
  并断言 `activeTheme === 'dark'`。

#### 3.4.18 设置：悬空浮窗（现行形态）

> 这一节记的是一段**来回改过两次**的历史：先被用户否决回退、后来又升级成悬空浮窗。**现行是悬空浮窗**，
> 早期那版的细节见 §8。

- **现行实现**（改设置页之前先认这个）：
  - 状态在 `lib/settings/nav.svelte.ts` 的 `settingsNav`（`open` + `tab`），由 `openSettings()` /
    `closeSettings()` / `toggleSettings()` 驱动；`App.svelte` 顶层挂
    `components/settings/FloatingPreferencesWindow.svelte`，
    `settingsNav.open` 为真时 `portal` 到 `body`。
  - 侧栏「设置」调 `toggleSettings()`（`isActive('settings')` 读 `settingsNav.open`），菜单 `settings` 项
    与 ⌘, 调 `openSettings()`；`Esc` 在 `settingsNav.open` 时关闭浮窗。
  - 浮窗位置 / 尺寸持久化在 `localStorage['kikusub.prefsWindow.v1']`，夹取与最小尺寸是 `lib/floatBox.ts`
    的纯函数（`clampFloatBox` / `parseFloatBox`）。
  - **没有** `lib/settingsOverlay.svelte.ts`（删掉后没再复活）；别再按早期那版居中遮罩层去改。
- **两次往返都保住的结论**（与「整页还是浮窗」无关，**不许一并回退**）：
  - §3.4.14 的**类别列表 + 分组卡片**：左侧竖向类别列表、`.set-group` / `.set-row` 的 Inset 分组、
    彩色小图标；
  - §3.4.16 的**flex 折行修法**（`.set-row` 折行、`.set-row-main` 240px 下限、`.set-row-ctl` 铺满、
    `.set-path` 可省略、VoiceClonePanel 两行网格）。它防的是「说明列被压成竖条」，**浮窗里更容易犯**。
  - `set-tab-*` / `set-pane-*` DOM ID 与 `.settings` 作为滚动容器的角色，`capture_settings_*.sh`、
    `verify_settings_*.mjs` 都不用改选择器。
  - **浮窗内视口宽度不等于应用视口**：媒体查询要问**浮窗自身**（`@container` 或容器宽度），不要再按
    应用视口写断点。
- **回归**：`verify_settings_layout.mjs` 的滚动容器是 `.settings`（内容列自己不滚），
  `verify_settings_ai_fold.mjs` 守 AI 页签折叠态。

#### 3.4.26 / 3.4.28 导入页：大拖放区是唯一主视觉

> 两次迭代合并。**现行口径 = §3.4.28**：用户拿老版与新版的导入页并排对比后拍板，导入页的核心心智
> 只有「拖入新片源或字幕」；第一阶段为「已有工程」加的继续卡把主视觉挤掉了，已撤销。

- **大虚线拖放区是唯一主视觉**：`--accent-line` 虚线 + 面板圆角 + 上下内边距；里面是图标
  （`--accent-soft` 底 + `--accent-text`）、标题「拖入视频或字幕」、五个扩展名 chip。
  **有片时形态不变**——它是老版留下的标志性主视觉，也是本页唯一的主操作（点击打开与 `⌘O` 同一路径）。
- **顺序**：① 拖放区 → ② MKV/HEVC 代理说明（紧跟其后，`--ink-3`）→ ③ 导出文件夹（标题 + 发丝线 +
  台面行；`--well` 只给图标）→ ④ 最近打开（标题 + 发丝线，右侧列表 / 网格切换；缩略图占 `--well`）。
  导出文件夹在最近打开之前：它是「上次的稿在哪」的直接答案。
- **页内分区不再用同色灰砖容器**：一律「标题 + 发丝线 + 落在台面上的行」。主卡是本页唯一一块台本纸
  （`--surface` + 1px `--rule`）。
- **没有 dropstrip、没有五个大药丸、没有继续卡**：换片只有三条路径（整窗口拖放、`⌘O`、最近打开）。
  导入页不再根据「有没有打开的工程」分叉。
- **按钮不带尾部 `…`**：`导入原文…` → `导入原文`。本页没有第二个弹窗 / 继续入口，所以整页不留任何
  省略号（用户口径：即使是打开对话框的次级入口也不加）。
- **视觉语言仍是第一阶段那套令牌**：不退回老版发青的旧蓝，**不新增 rgba**。扩展名 chip 走 Data 档
  （`--font-mono` + `--fill` 底 + 控制圆角）。
- **`verify_*.mjs` 与 `desktop/test/` 里没有断言这张卡**（全仓核查过）。像素基线
  `docs/images/shots/baseline/import-1360x838.png` 要在用户确认截图后重拍；重拍前
  `capture_matrix --compare` 的 import 一张必然为红，**属预期差**。

#### 3.4.24 / 3.4.25 色板与表面语法（合并；色值以 `app.css` 为准）

> 两次真机迭代的结论合并在此。具体 hex **不在文档抄写**——`app.css` 是唯一真源，
> `design-tokens.test.mjs` 与 `theme-preview.test.mjs` 双向对账。

- **暗色是「剪辑台的碳灰阶梯」，不是把浅色反过来**：最深（画面房间）→ 工作区 → 侧栏 / 标题栏 /
  底栏 / 检查器 → 面板 / 台本表 → 按钮 / 浮层，相邻阶差 8–13 色阶，**全部中性**（`R = G`，B 只多一点；
  彩度上限 `C ≤ 0.008`）。
- **凹槽两个房间都往「里」走**：浅色比纸白暗一档，暗色比 `--canvas` 再暗一档，暗色配一条 7% 白极细边。
  **绝不再往白里提亮**——提亮会把输入框 / 滑块底槽 / 标签槽读成「浮在表面」，那正是用户报的
  「泛白青灰雾感」，也是第二次三修的核心。
- **`--bg-inspector` 是独立的一档**：三块并排（侧栏 / 工作区 / 检查器）时每两块之间都有可读明度差，
  靠明度分区而不是靠描边。
- **白底只允许出现在台本纸 / 浮层 / 输入框**：页内分区一律「标题 + 发丝线」或 well。选项块一层填充、
  无边框，选中加 `--accent-line` 细须 + `--accent-soft`；输入框无边框、聚焦才升白 + 蓝须。
- **核对台是三块不同明度的面**：舞台（`--stage-bg`）→ 走带 + 时间轴坞（`--paper`）→ 台本表
  （`--surface`，**不是** `--raise`——那是按钮 / 浮层那一档）。
- **蓝色是 Studio 皇家钴蓝，悬停刻意不取最亮的那个**：更亮的候选配白字只有 4.19:1，压几个色阶肉眼
  不可分辨却把白字拉回 4.56:1。上一版「老式网页蓝」已否。
- **浅色中性底去冷青**：`canvas` / `paper` / `bg-inspector` 三处旧带蓝灰全部换中性档；原先那批带蓝的
  `rgba(21,25,28,…)` / `rgba(15,23,30,…)` / `rgba(236,232,223,…)` 一次性换成中性
  `rgba(0,0,0,…)` / `rgba(255,255,255,…)`——**青灰味主要来自这些带蓝的灰**。
- **双层令牌**：`--surface`（面板 / 台本表）、`--well-line`（凹槽细边）、`--well-focus`（聚焦升一档，
  **不再升到按钮那档**）、`--raise-hover` / `--raise-bevel` / `--raise-seam`（暗色顶边高光与暗缝）。
  **浅色块必须同时声明它们**，否则回落到暗色值。
- **单栏页面居中**：`--measure-page` / `--measure-card` 两档；导入 / 导出 / 提示词库 / 设置 / 任务详报
  统一居中；转写页正文居中且页头同左缘；AI 三页是满屏网格。
- **守卫**（都是断言，不是靠肉眼）：`verify_phase2_shell.mjs` 的五条**亮度方向**断言——亮色 well 比
  台面 / 铬件暗、亮色抬升层不比台面暗、暗色 well 沉在画布与铬件以下、暗色 `--raise` 与 `--surface` 都比
  `--canvas` 亮、暗色主按钮悬停底配白字 ≥4.5:1。这样「把凹槽提亮」这类回归下次会直接红。
  `theme-preview.test.mjs` 的 `card` 对账读 `--surface`（缩略图里那张小卡是台本纸，不是浮层按钮）。
  紧凑模式的 `.player / .table-area / .transport` 规则留在各自组件（Svelte 的 scoped 样式跨不过组件
  边界，写在父组件里等于没写）。

#### 3.4.27 遮罩与浮层的层语义收口

第一阶段封板前把「谁压谁」收敛成**六个令牌**，组件里不再出现自写 rgba：

- **两个中性遮罩**：`--scrim`（弹整窗模态：快捷键表、通用确认浮层、退出面板、检查器遮罩；浅 0.22 /
  暗 0.46）与 `--scrim-soft`（弹出小表：朗读音色；浅 0.14 / 暗 0.34）。**暗色的遮罩必须更重**——底色已
  近纯黑，0.22 几乎压不动，0.46 才把画布压到舞台那一档，抬升层的卡片才跳出来。
  遮罩**不承担颜色语义**，不许带蓝味（旧的带蓝遮罩已全部删掉）。

---

## 5. 个人词库与翻译风格记忆库

#### 3.4.32 个人词库：三要素词汇本 + 遇见统计

> 触发：用户报障「记录全没了」+「AI 补全」25 秒才返回 422 + 分类与多余输入框让「随手记
> 一个词」变成填表 → 词库收回「**日语词 / 语块 + 自动罗马音 + 我的中文释义**」三要素。
> 2026-12-13 再加一轮（重复遇见、词族、复习、体检）。详细实测数字见
> [2026-12-13 清单 §Q2.4.5](../2026-12-13-跨会话问题调研与待执行清单.md)。

- **字段口径**：主流程只认 `term` / `romaji` / `meaning`（+ 可选 `examples` / `note` /
  `tags`）。`reading` / `wrong_forms` / `preferred_zh` / `kind` **降级为静默兼容字段**：
  旧 `lexicon.json` 照读、一条不丢，但不再出现于表单、筛选与主列表。
  2026-12-13 新增（全部可选、零迁移）：`encounters` / `last_seen_at` / `parent_id` /
  `related_ids` / `mastery` / `review_count` / `next_review_at`。
- **带汉字也能秒出罗马音**：`core/ja_romaji.auto_romaji()` 三级管线——纯假名走
  `core.romaji_kana`（零开销）；含汉字走 macOS `CFStringTokenizer`（`ja_JP`，ctypes，纯离线、
  < 1ms）；**非 macOS 只转假名片段，绝不报错、绝不编造**。**保存时只填空字段**，用户手改过的
  罗马音永远不被覆盖。口语纠偏只在**词边界**上做（助词 `は/へ` 读 `wa`/`e`、极小的口语高频词
  覆写表、词尾孤立促音去 `tsu` 拖尾）。
- **重复遇见（2026-12-13）**：**没带 `id` 的同 term 写入 = 又遇见一次**（`encounters += 1`、
  例句**去重追加**（上限 5 → **10**）、释义合并成 `旧；新`、备注换行追加）；**带 `id` 的编辑
  不递增**（改词条时同步纠正派生字段，但用户手写的值绝不覆盖）。理由：实测老例句被整字段覆盖。
- **统计口径**：`GET /api/lexicon` 的 `stats` 含总数 / 有释义 / 待补 / 7 天 / 30 天 /
  **来源片数（按影片名聚合，剥尾部时间码）** / `encounters_total` / `repeated`。旧口径按含
  时间码的完整 `source` 去重，实测把 3 部片报成 48 部。
- **落盘与备份**：`lexicon.json`（0600，`KIKUSUB_LEXICON_PATH` 可覆盖）单文件承载 `cards` +
  `fillers`；「读→改→写」持模块锁；写盘前把上一份**非空**库滚动备份到 `.bak`。
- **状态 Bug 的根本修法**：前端保存后**不再**把 `lexicon.loaded` 置 true；冷启动保存第一条会
  触发一次 `loadLexicon(true)` 拉回全量。
- **搜索口径**：`POST /api/lexicon/search` 匹配 `term` / `romaji`（**忽略空格与连字符**）/
  `reading` / `wrong_forms`（老数据入口）/ `meaning` / `note` / `examples[].jp` / `examples[].source`；
  `kind` 不再是打分维度。
- **导出**：`json / csv / md`；响应只回「路径 / 条数 / 字节数」，**正文不出 HTTP**。
- **回归**：`tests/test_lexicon.py`、`tests/test_lexicon_ops.py`、`tests/test_server_lexicon.py`、
  `tests/test_ja_romaji.py`（macOS 分词器实测真实词条 + 降级路径）。

#### 3.4.33 个人词库交互：一级页面 + 极简录入

- **一级独立页 `views/LexiconView.svelte`（侧栏工具区，`⌘9`）**：与「风格校准」「设置」并列。
- **页头统计条**：`总计 N 条 · 本周 +X · 待补释义 M · 来源 K 部片`；右侧常驻「补齐罗马音（N）」/
  体检 / 开始复习 / 导入 / 导出 / 新建。
- **顶部内联速记条**：`[词条] → [罗马音] → [释义] + 添加 ↵`，词条输入即补读音，`Enter` 落盘。
- **卡片网格（默认）/ 紧凑列表**：卡片三行（大字日语 / 等宽罗马音 / 释义），释义单击原地编辑。
- **背诵遮罩**：`正常 / 遮中文 / 遮日语`，点击单卡揭晓。
- **筛选与排序**：`全部 | 待补释义 | 最近 7 天`；`最近更新 / 最近添加 / 罗马音 A–Z /
  待补释义优先`。搜索保留服务端口径（**前端不重算命中**）。
- **收录弹窗（`LexiconCaptureSheet`）**：三栏 + 折叠例句；顶部保留当前句凹槽，划选「选区填入」/
  「整句填入」；`⌘↵` 保存、`⌘⇧↵` 保存并继续。
  **2026-12-13 修四条用户报障**：① 罗马音状态机判的是「**当前值是不是系统写的**」
  （`lib/lexiconRomaji.ts` 的 `lastAuto`）而非「用户碰过没有」——改词条会重算、**清空框 =
  交还系统并立刻重算**；② 选区填入改听 `document.selectionchange`，**点按钮绝不清空**
  （旧实现在容器的 `onmouseup` 里，点按钮会把选区清掉）；③ `⌘↵` / `⌘⇧↵` 已按页脚提示对齐；
  ④ 例句读弹窗自记的 `captureIndex`，不读 `play.selected`。另有 0ms 重词预警与标签胶囊。
- **词族 / 复习 / 体检（2026-12-13）**：母卡底角 `衍生 N` 胶囊、「按词族」开关聚合成组；
  **删母卡自动解绑子卡**（绝不级联误删笔记）。闪卡复习把「高频遇见 × 未掌握」顶到最前；
  朗读走系统 `speechSynthesis`（**零外网、零模型下载**）。`POST /api/lexicon/near-forms`
  的近形候选**把前缀关系单独标出**（派生建议「设为关联词」）。
- **速查浮层（`⌘⇧Y`）**：只显示词条 / 罗马音 / 释义 + 编辑，不切页不动当前句。
- **批量导入**：每行 `词条<TAB>罗马音<TAB>释义`，默认「并入」；**整表替换必须显式选**。
- **回归**：`tools/shots/verify_lexicon.mjs`、`desktop/test/lexiconRomaji.test.mjs`、
  `desktop/test/lexiconReview.test.mjs`。

#### 3.4.34 翻译风格记忆库

> 与个人词库**完全分离**的第二个库：个人词库退出提示词链路，只给人看；风格库只服务翻译出口。
> 详细契约（schema / 召回算法 / 蒸馏）见 [ai-proposal.md §3.7.15](ai-proposal.md)，
> 2026-12-13 的全链路通电与挖矿见该节的十条**不可退让条款**。

- 一级页面「风格校准」（侧栏工具区）与「双语翻译」页的「风格校准」下拉 + 「收割差异」；
- 核对台单句「记入风格校准」**常驻**（Wave 2 / W2-4）：只要这句有原文就有一个入口，
  有 `hasStyleDiff` 时是文字按钮，否则收成一枚小星——`ai_initial` 为空的老工程
  （`GVH-710` 全片 390 条初译全空）也能直接收，不再整片隐身；
- 右键菜单「记入风格校准」紧邻「收入个人词库」，同样带这一句的时间码出处；
- 全片收割抽屉列出差异候选并写本片初译通过率（`film_metrics`）。
- **2026-12-13（Q2-S4/S5/S6）新增**：翻译页「风格校准」下拉改**三态**；页头「挖出规律」
  是 0-token 挖矿的采纳条（**只建议，采纳才落库**）；列表可勾选 → 底部**批量迁移栏**，
  工具条加「来源」筛选；「提炼风格规则」里加**本机直接提炼**（与「复制给外部模型」并列）；
  核对台改原文后同句旧样本会被同步（只同步 `jp`）。
- **2026-12-14（T2–T5）四条不可退让**：
  1. **分组严格隔离**：`activeExamples()` / `activeTermPrefs()` 与顶栏统计只认
     `row.profile === active`；后端 `sanitize_store()` 去重键带 `profile`，
     `candidates` / `distill_local` / `mine` / `dedupe` 走 `profiles_in_scope()`
     （旧实现并上 `default`，新建空分组会显示默认条目且 `id` 相同，删一条连坐两边）；
  2. **收割全量 + 单次写盘**：`max_items=0` 不截断，抽屉默认全选、可选/新建分组，
     入库一次 `POST /import`——一次收割 = 一次写盘 = 一步撤销；
  3. **复制与粘贴互逆**：`formatStyleExamplesForCopy()` ↔ `parse_triplet_text()`
     （后者跳过 Markdown 围栏 / 表格分隔行 / 表头 / 序号），外部 AI 整理的结果可直接粘回；
  4. **撤销栈独立**：`core/translation_style_history.py` 的 50 步快照栈（按路径隔离），
     **不并进 `Session.history`**；`bump_used` / `record_film_metrics` 不进栈；
     `⌘Z` 在 `app.view === 'style'` 时撤风格库，其余页面仍是字幕历史。
  回归：`desktop/test/styleList.test.mjs`、`tests/test_translation_style.py`、
  `tests/test_server_style_memory.py`。

## 6. 术语与命名（跨节唯一口径）

| 说法 | 指什么 | 不要混用 |
| --- | --- | --- |
| **转写选区** | 在核对台原地对当前时间选区跑一次局部转写 | ≠「同步到转写页」（后者只是把时间写进转写页） |
| **同步到转写页** | 把当前起止时间写进转写页两个输入框并切页，**不提交任务** | 曾叫「填入转写」 |
| **替换选区**（`apply=replace_range`） | 只删区间内旧字幕、写入本次结果，区间外一条不动 | ≠「覆盖整片」 |
| **校对断点** | 全片唯一一条水位线（蓝铅笔） | ≠ 章节 / 时刻点（多点索引） |
| **疑难句**（`uncertain`） | 用户自己按下的「待回听」 | ≠ 质检待核队列 |
| **时间轴体检** | 从当前字幕表实时派生的可读性检查 | ≠ 听写质检（服务端队列） |
| **第二版 / B 版** | 另一引擎的稿 | 产出轴里叫「第二版」，复核卡里叫「B」 |
| **个人词库** | `core/lexicon.py`，用户的语言知识 | ≠ `core/glossary.py`（本片专名词表，进提示词） |
| **专名词表抽屉** | 本片 / 本系列专名的发现与统一 | 非模态：`.workspace` 一列，打开即让宽，不盖画面 |
| **翻译风格记忆库** | 对比三元组 + 召回 + 蒸馏 | ≠ 个人词库 |

---

## 7. 这一域的守卫索引

| 层 | 文件 | 守什么 |
| --- | --- | --- |
| 常量 | `desktop/test/reviewConstants.test.mjs` | 单击容差 / 轨道高度 / 聚焦倍率 / 历史步数 |
| 纯逻辑 | `desktop/test/` 下的 `selection` `timelineView` `scrub` `seekGate` `playbackRate` `review-playback-loop` `videoHealth` `waveformTheme` `cueSnap` `cueEdit` `frameStep` `reviewStart` `reviewViewport` `reviewMargin` `reviewBookmark*` `reviewFlags*` `reviewFlagTable` `timelineQa` `chapter*` `chapterDraft` `chapterEdge` `chapterNaming` `cueClip` `cueInsertPlan` `cueTimeNudge` `punctuation` `translation-*` `audioRescue` `reviewFocus` `cueBatch` `replace-all-cues` `diffCache` | 各功能的行为锁定 |
| 结构 | `popover-open-binding.test.cjs`、`layering.test.mjs`、`style-drift.test.cjs`、`design-tokens.test.mjs` | 单向绑定 / 分层 / 样式漂移 / 令牌 |
| 服务端 | `tests/test_server_history.py`、`tests/test_server_jobs_range.py`、`tests/test_server_cue_paste.py`、`tests/test_review_flags.py`、`tests/test_review_bookmark.py`、`tests/test_chapters.py`、`tests/test_i18n.py`、`tests/test_server_translations.py`、`tests/test_audio_clip.py`、`tests/test_filler_clean.py`、`tests/test_server_filler.py`、`tests/test_lexicon*.py`、`tests/test_ja_romaji.py` | 服务端契约 |
| 真界面 | `tools/shots/verify_review_transport` `verify_cue_selection`
`verify_undo_history` `verify_cue_clipboard` `verify_cue_add_and_flag_return` `verify_review_viewport` `verify_review_defaults` `verify_review_overlays` `verify_review_cue_flags` `verify_review_2026_11_27` `verify_review_chapter_strip` `verify_scrub_pan` `verify_undo_history` `verify_cue_clipboard` `verify_cue_add_and_flag_return` `verify_delete_follows_playhead` `verify_bilingual_insert_and_adopt` `verify_translation_flow` `verify_punct_clean` `verify_filler_clean` `tools/shots/verify_chapters.mjs` `verify_chapters_flow.mjs` `verify_chapter_draft.mjs` `verify_chapter_edge.mjs` `verify_chapter_panel.mjs`
`verify_cue_add_and_flag_return.mjs` `verify_cue_clipboard.mjs` `verify_lexicon.mjs` `verify_style_memory` `verify_phase2_shell` `verify_phase3_qa` `verify_phase4_inspector` `verify_settings_*` `verify_audio_rescue` `verify_import_page` `verify_transcribe_clean` `verify_arbitration*` `verify_glossary` | 无窗口真实界面 |

---

## 8. 已作废的决定（只留「为什么否决」）

| 作废的东西 | 当时怎么做 | 为什么否决 |
| --- | --- | --- |
| 按下即建选区 | `pointerdown` 直接进 `select` | 全局视图下 1px 就是好几秒，用户报障「单击跳转被识别成框选」 |
| 按域拆历史 / 双栈 | 字幕 + 导出设置两条时间线 | 用户没法用 ⌘Z 退回「最近一步」 |
| 字幕轨道加高到 24px | 想靠块高放大抓取热区 | 用户当天报「太高、上下太宽」；抓取该用整条轨道命中 |
| 倍速上限 16× | 跟随 Chromium 上限 | 变速不变调后 4× 以上没有可听性 |
| 「自动」结果处理档位 | 前端按「有没有填区间」猜追加 / 覆盖 | 用户既看不到也猜不到 |
| 时间轴体检的 `LANG_TARGETS` | 另存一份「推荐值」（9/4/17） | 与报警线对不上，等于两套标准；已并入 `LANG_PROFILES` |
| 疑难句常驻横条 / 检查器常驻计数行 | 表格上方一条 26px 筛选条 | 低频个人待办长期吃纵向空间，等于少一整行字幕 |
| 检查器底部「生效参数 / 输出」两段 | 与底栏、标题栏三处重复 | 同一组读数出现三次是噪音 |
| 时间码做成可点 / 可展开控件 | 「微调」按钮 + 8 个 ±0.1s 灰块 | 与拖字幕块两端重复，且把时间码挤成省略号 |
| 检查器里的「TTS 对照」大卡片 | 底部常驻大卡 | 1360×838 下被保存栏截断，用户以为功能没了 |
| 设置做成居中偏好浮层（820×580 + 遮罩） | 方案 A | 用户否决「界面太小、总体效果还是太差」，整体回退；现行是悬空浮窗（§3.4.18） |
| 导入页「继续当前工程」卡 | 已有工程时优先显示 | 把「拖入新片源」的主视觉挤掉了（§3.4.28） |
| 导入页五个扩展名大药丸 + 全宽灰条 | dropstrip | 与「换片…」功能重复，整页读成「白底堆灰砖」 |
| 折叠开关用 `chevron-left/right` | 常见图标 | 在顶栏被读成「上一页 / 下一页」，实际是「显隐侧栏」 |
| 历史面板单向 `open` | `open={cueHistory.open}` + 原语内部 toggle | store 的 open 恒 false，面板永远显示「没有历史」 |
| 标记单独撤销栈 / 只写 localStorage | 疑难句标记另存 | 跨重开与撤销都不可靠 |
| 句首语气词用 Tier A 词表 | 复用 `is_sfx_part` | 它给「整条补漏质检」设计，会把用户要保留的实词删掉 |
| 音色目录用音色名 | 目录名 = 用户起的名字 | 用户会重命名、用中文 / 空格 |
| 加色板时给主题单独换主色 | 某套主题用墨色按钮 | 产品否过一次；按钮、滑杆、开关统一跟主题走 |
| `auto → light → dark → auto` 循环 | 标题栏按钮三态循环 | 跟随系统且系统浅色时要按两下才变暗 |
| 回前台 `+0.001` 与看门狗 `+0.04` 写 `currentTime` | 试图微 seek 唤醒合成层 | 写播放中 `<video>.currentTime` 会物理冲刷音频管线致复读/顿挫；改播放期关 `backgroundThrottling` + 无音频代价重排 |
