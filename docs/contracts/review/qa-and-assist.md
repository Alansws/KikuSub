# 核对台契约 · 质检、复核与 AI 辅助

> 本文件是 [review-console.md](../review-console.md) 的子契约：先读索引里的 §0 不可退让交互事实。
> 小节编号（`§3.4.x`）是稳定 ID，不许改号。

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
  见 [ai-proposal §3.7.7](../ai-proposal.md)。它只发两版文本与前后各 3 句上下文；**不自动采用**，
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

