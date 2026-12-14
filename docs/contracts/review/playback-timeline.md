# 核对台契约 · 选区、播放与时间轴

> 本文件是 [review-console.md](../review-console.md) 的子契约：先读索引里的 §0 不可退让交互事实。
> 小节编号（`§3.4.x`）是稳定 ID，不许改号。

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
- **导出**：见 [export-and-prompt.md](../export-and-prompt.md) §3.8.2。导出页开关走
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
  （它是点，不是可处理的片段）。契约见 [ai-proposal.md](../ai-proposal.md) §3.7.8。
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

