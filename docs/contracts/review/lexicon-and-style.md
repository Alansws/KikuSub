# 核对台契约 · 个人词库与翻译风格记忆库

> 本文件是 [review-console.md](../review-console.md) 的子契约：先读索引里的 §0 不可退让交互事实。
> 小节编号（`§3.4.x`）是稳定 ID，不许改号。

## 5. 个人词库与翻译风格记忆库

#### 3.4.32 个人词库：三要素词汇本 + 遇见统计

> 触发：用户报障「记录全没了」+「AI 补全」25 秒才返回 422 + 分类与多余输入框让「随手记
> 一个词」变成填表 → 词库收回「**日语词 / 语块 + 自动罗马音 + 我的中文释义**」三要素。
> 2026-12-13 再加一轮（重复遇见、词族、复习、体检）。详细实测数字见
> [2026-12-13 清单 §Q2.4.5](../../archive/2026-12-13-跨会话问题调研与待执行清单.md)。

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
  朗读走核对台同款 TTS（零外网；系统日语音色）。`POST /api/lexicon/near-forms`
  的近形候选**把前缀关系单独标出**（派生建议「设为关联词」）。
- **速查浮层（`⌘⇧Y`）**：只显示词条 / 罗马音 / 释义 + 编辑，不切页不动当前句。
- **批量导入**：每行 `词条<TAB>罗马音<TAB>释义`，默认「并入」；**整表替换必须显式选**。
- **回归**：`tools/shots/verify_lexicon.mjs`、`desktop/test/lexiconRomaji.test.mjs`、
  `desktop/test/lexiconReview.test.mjs`。

#### 3.4.33a 个人词库深度重构（P0–P5，2026-12-15）

- **多例句保真与原子合并**：`LexiconDraft.examples` 全量读写，编辑绝不截断 `examples[1..n]`（`MAX_EXAMPLES=20`）；`POST /api/lexicon/merge` 原子累加 `encounters`、保序合并例句（保留带 `audio_clip` 者）/释义/标签并迁移子卡与双向 `related_ids`；例句跳回核对台走 `filmName(source) === filmName(current)` + `cue_start`。
- **50 步独立撤销栈**：`core/lexicon_history.py` 按 `lexicon.json` 路径隔离，`core/lexicon_ops.py::mutate_store()` 统一压栈（含单卡删改、合并、批量操作、词族变更、括号标签迁移、离线进度回导），`⌘Z` 在 `app.view === 'lexicon'` 时撤词库，不进 `Session.history`。
- **三视角与右侧详情抽屉**：`LexiconView` 拆为顶栏/工具栏/网格/列表/抽屉/词族板/复习台/体检/导出；`LexiconDetailDrawer` 用 `--bg-inspector` + `--surface`（注意避免使用全局 `.field` 28px 定高类）；体检支持近形重复、`【...】` 括号标签一键转正、缺释义速补、孤儿原声统计清理。
- **词族与零联网发现**：`core/lexicon_family.py` 维护树形 `parent_id`（防环）与双向 `related_ids`，本地三类聚族（`containment` / `stem` / `near_duplicate`）与 `ignored_pairs` 忽略对。
- **沉浸式 SRS 复习台**：`core/lexicon_srs.py` 与 `lib/lexiconSrs.ts` 同口径（4 档评分、1 回流重测、2 不把 `mastery=1` 清零、`next_review_at` 真到期队列、Z 撤回、E 原地修词）。
- **原片原声切片（0600）**：`core/lexicon_audio.py` 走 `ffmpeg_bin()` + `procutil.run_command` 裁剪 `[start-0.15, end+0.15]`（硬上限 8s，32kbps 单声道 Opus `.ogg`）落 `{user_data_dir}/lexicon_audio/`（`KIKUSUB_LEXICON_AUDIO_DIR` 可覆盖）；`GET /api/lexicon/audio/{filename}` 走 `?token=` + 正则白名单防穿越；删卡/删例句记 `.orphans.json` 7 天宽限期，护撤销后不丢音频。
- **单文件交互 HTML 与进度回流**：`POST /api/lexicon/export` 支持 `card_ids` 子集、`anki_tsv` 与 `html`（`washi`/`midnight`/`studio` 三主题、可选 Base64 内嵌原声）；生成 HTML 零外链、`</script>`/`<!--` 转义、DOM `textContent` 渲染、`localStorage` 隔离保存，并可导出 `kikusub_review_sync` JSON 经 `POST /api/lexicon/review/import-progress` 幂等回导（仅 `incoming.last_review_at > card.last_review_at` 生效，单次写盘进撤销栈）。
- **回归**：`tests/test_lexicon*.py`、`tests/test_server_lexicon.py`、`desktop/test/lexicon*.test.mjs`、`tools/shots/verify_lexicon_redesign.mjs`。

#### 3.4.34 翻译风格记忆库

> 与个人词库**完全分离**的第二个库：个人词库退出提示词链路，只给人看；风格库只服务翻译出口。
> 详细契约（schema / 召回算法 / 蒸馏）见 [ai-proposal.md §3.7.15](../ai-proposal.md)，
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

