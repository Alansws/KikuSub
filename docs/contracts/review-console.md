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

## 子契约路由

| 要改的东西 | 读这份 |
| --- | --- |
| 选区、播放、波形、时间线缩放、Audio-First | [review/playback-timeline.md](review/playback-timeline.md) |
| 编辑、50 步统一历史、删句步进、查找替换 | [review/editing-history.md](review/editing-history.md) |
| 质检队列、疑难句、复核、AI 辅助、急救 | [review/qa-and-assist.md](review/qa-and-assist.md) |
| 检查器外壳、设置、主题令牌 | [review/shell-and-theme.md](review/shell-and-theme.md) |
| 个人词库与翻译风格记忆库入口 | [review/lexicon-and-style.md](review/lexicon-and-style.md) |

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
