---
created: 2026-12-15
updated: 2026-12-15
status: Phase 0–3 已实施，Phase 4–5 待执行（2026-12-15；暂不重打 app）
scope: 个人词库大重构 — 多例句防丢失与独立撤销栈 / 三视角+详情抽屉前端重架构 / 词族工作区与智能发现 / 沉浸式 SRS 复习台 / 原片原声切片 / 单文件精美交互式 HTML 复习包导出与进度回流
---

# 2026-12-15 个人词库深度重构与交互式 HTML 导出（待执行清单）

> **执行纪律**：
> 1. 动代码前必须从 `main` 新开功能分支，并先跑 `bash tools/check/tier.sh l0` 确保基线变绿；
> 2. 全程遵守**无窗口铁律**（`AGENTS.md` §0.5），禁止弹出可见窗口；界面验收走 `--screenshot` + `KIKUSUB_DEV_EVAL` + `read_image`；
> 3. 严守**大文件预算**（`tests/test_big_file_budget.py`）：`core/lexicon.py`（当前 992 / 预算 1078）、`desktop/renderer/src/lib/api.ts`（1131）、`desktop/renderer/src/lib/store.svelte.ts`（2141）、`desktop/renderer/src/views/ReviewView.svelte`（1769）只许降不许涨——新内核逻辑按域放新模块，词库 API 全部放 `lib/lexiconApi.ts`，前端组件彻底拆出 `LexiconView.svelte`；
> 4. 严守**内核与隐私边界**：`core/` 不得 import `fastapi/uvicorn/starlette`；所有导出（含 HTML）**只落磁盘 0600，正文绝不出 HTTP**；敏感模式零外网请求；`ffmpeg` 一律走 `core.paths.ffmpeg_bin()` + `procutil.run_command`（红线 3）；
> 5. 视觉严格遵循 `DESIGN.md` v2（macOS Native Pro Studio）：全量走语义 Token（过 `style-drift.test.cjs` + `design-tokens.test.mjs`），杜绝纯白画布、细灰框平铺与 sticky footer bar。

---

## 0. 背景与实测问题定性（2026-12-15 现网 126 条词库体检）

核查真实用户词库（126 条、4 部片）与源码后，确认以下 5 类根本问题：

1. **多例句数据丢失高危雷与隐藏 Bug**
   - `desktop/renderer/src/lib/lexicon.svelte.ts:285-298`（`openLexiconEdit`）只加载 `card.examples[0]`，且 `447-458`（`draftToCard`）保存编辑时将 `card.examples` 覆写为单元素数组——**在编辑弹窗修改任意字段并保存，会永久抹掉 `examples[1..n]` 所有历史例句**（如 `まだ` 盘上原有 2 部片例句，打开编辑只见最新 1 条，一保存即丢旧例句）。
   - `desktop/renderer/src/views/LexiconView.svelte:798-801` 拿带时间码的 `example.source`（`GVH-710_restored 00:30:07`）与剥离时间码的 `currentSource`（`GVH-710_restored`）做 `===` 比较，导致**所有例句跳回核对台按钮永久 disabled**。
   - `desktop/renderer/src/lib/lexicon.svelte.ts:655-679`（`mergeLexiconCards`）合并两张卡时传了 `id`，后端 `core/lexicon.py:586-589` 见 `is_edit=True` 直接覆盖忽略传入的 `encounters`，且前端未去重例句、未合并释义与标签、未迁移子卡与关联词。
2. **「开始复习」仍停留在原型阶段**
   - 翻面后日语词条与罗马音直接消失，只剩一行孤零零的中文释义；例句、手写笔记、标签、出处与词族全部隐身；
   - `desktop/renderer/src/lib/lexiconReview.ts:46-58`（`reviewOrder`）未读取已落盘的 `next_review_at`，每次开复习均倾倒全部 126 张；`grade=1`（没记住）不会在本轮队列中回流重测；`grade=2` 把 `mastery=1` 误降为 `0`；每评 1 张就触发一次全量 `loadLexicon(true)`；
   - 仅有单一「日→中」题型，无范围筛选、无原地修词、无评分撤回、无战报。
3. **「词族」视图错位、关系割裂、发现太窄**
   - 多列 Grid 下子卡仅靠 `margin-left: 14px` 紧跟母卡，换行即散；列表视图完全无视 `byFamily`；
   - 无法把已有两张卡挂接为父子或解绑；`related_ids` 在体检里写入后全界面不可见、不可编辑；`衍生 N` 胶囊 tooltip 写着「点击只看这一族」实际只切全局开关；
   - `near_form_candidates` 仅识别长度差 ≤2 的前缀，漏掉了库里已自然形成的 10 组真实包含/派生语块（`我慢できない → もう我慢できない`、`耳元で → 耳元で囁く`、`快楽 → 快楽を感じる` 等）；
   - `tags` 在卡片上不展示、主页不可按标签筛选（库内 11 条 `【...】` 手写标签滞留在释义正文里）。
4. **单文件膨胀与缺少撤销保护**
   - `LexiconView.svelte`（1,760 行）与 `lexicon.svelte.ts`（1,202 行）已成单体大泥球；个人词库仍无独立撤销栈，删除/合并不可反悔。
5. **跨设备与大画幅离线复习诉求**
   - 桌面工作台窗口空间有限，且用户希望将「已选中 / 某部片 / 某词族 / 全部」卡片一键导出为**审美在线、独立自包含的交互式 HTML 复习应用**，可在大屏浏览器或 iPad/手机离线沉浸刷词，并能把复习进度回导同步进 KikuSub。

---

## 1. 目标架构与文件拆分蓝图

### 1.1 后端模块拆分（`core/` + `server/`）

| 模块 | 状态 | 职责与预算说明 |
| --- | --- | --- |
| `core/lexicon.py` | 瘦身改造 | `Card` schema（向后兼容扩展 SRS/例句时间戳/原声引用）、模块锁 `_LOCK`、原子读写与 `.bak` 滚动备份、upsert/delete 编排（保持 < 980 行） |
| `core/lexicon_ops.py` | 扩展 | 搜索打分、按影片聚合统计、遇见合并、`merge_cards()` 原子合并（含子卡/关联迁移）、`migrate_bracket_tags()` 批量转正 |
| `core/lexicon_family.py` | **新建** | 词族树与双向 `related_ids` 原子维护（防环检测）、三类本地词族发现算法（包含派生 / 叠词词干 / 近形重复）、忽略对持久化 |
| `core/lexicon_srs.py` | **新建** | 轻量自适应 SRS 调度（4 档评分、`stability_days` / `difficulty` / `lapses` / `last_review_at`，老卡由 `mastery` 无缝折算）、到期队列生成、复习记录回导合并（幂等防倒退） |
| `core/lexicon_history.py` | **新建** | 50 步独立快照撤销栈（按 `lexicon.json` 路径隔离，对齐 `core/translation_style_history.py`，不碰 `Session.history`） |
| `core/lexicon_audio.py` | **新建** | 收录时可选裁剪原片对应单句 2–6s Opus 音频切片（走 `ffmpeg_bin()` + `procutil.run_command`，0600 落盘于 `{data_dir}/lexicon_audio/`），含孤儿清理与字节上限守卫 |
| `core/lexicon_html_export.py` | **新建** | 单文件零依赖交互式 HTML 复习包生成器（3 套精排视觉主题、4 种交互复习题型、词族浏览、全文速查、可选 Base64 原声内嵌、localStorage 进度 + 复习战果 JSON 导出），严格 XSS 转义与 0600 落盘 |
| `server/routes_lexicon.py` | 扩展 | 补齐原子合并、批量操作、词族建议/挂接、SRS 评分/回导、撤销/重做、原声切片读写、HTML/Anki 导出路由 |

### 1.2 前端模块拆分（`desktop/renderer/src/`）

| 模块 | 状态 | 职责 |
| --- | --- | --- |
| `views/LexiconView.svelte` | 重构瘦身（≤ 350 行） | 页面薄壳：挂载三视角（`词库` / `词族` / `复习`）、右侧详情抽屉、全局快捷键分发 |
| `components/lexicon/LexiconHeader.svelte` | **新建** | 顶栏：三视角 `SegmentedControl`（带今日到期徽标）、统计胶囊、撤回/重做、体检、导入/导出菜单、新建 |
| `components/lexicon/LexiconToolbar.svelte` | **新建** | 可折叠内联速记条 + 搜索框 + 状态筛选胶囊 + 影片/标签/排序下拉 + 多选切换与批量操作条（复制/打标签/建词族/导出已选 HTML/删除） |
| `components/lexicon/LexiconCardGrid.svelte` | **新建** | 清爽卡片网格（日语大字、罗马音、原地改释义、掌握度 4 点、标签轻胶囊、`×N` 与影片数、多选复选、悬停动作） |
| `components/lexicon/LexiconCardList.svelte` | **新建** | 高密度紧凑列表（补齐 `×N`、标签、掌握度、多选与 Shift 区间连选、点击右侧展开详情） |
| `components/lexicon/LexiconDetailDrawer.svelte` | **新建** | 右侧 `Inspector` 详情抽屉（`--bg-inspector` + `--surface` 分组卡）：全量多例句时间线（增/改/删/设主例句/逐句朗读与原声回放/跳回核对台）、完整笔记、标签编辑、词族父子与横向关联搜索挂接、掌握度与复习历史 |
| `components/lexicon/LexiconFamilyBoard.svelte` | **新建** | 独立词族工作区：顶部「发现 N 组潜在词族」一键采纳/合并/关联/忽略条 + 词族包裹容器卡片（母词头 + 树枝子卡 + 构词差异高亮 + 横向关联胶囊 + 单族复习入口） |
| `components/lexicon/LexiconReviewStage.svelte` | **新建** | 独立全幅沉浸式 SRS 复习工作台：开场配置条（范围/题型/每日上限/语音开关）+ 翻面展开式语境闪卡（目标词高亮、多例句、笔记、词族）+ 4 档带间隔预览评分 + 本轮错题回流 + `E` 原地修词 + `Z` 撤回 + 复盘战报 |
| `components/lexicon/LexiconHealthSheet.svelte` | **新建** | 体检弹窗：近形重复合并、缺释义连补、括号 `【...】` 标签一键批量转正、孤儿音频清理 |
| `components/lexicon/LexiconExportSheet.svelte` | **新建** | 高级导出弹窗：导出范围（全部 / 当前筛选 / 已勾选 N 张 / 按影片 / 按词族 / 今日到期）、格式（独立交互 HTML / JSON / CSV / Markdown / Anki TSV）、HTML 主题与是否内嵌原声开关、以及「导入离线 HTML 复习进度」入口 |
| `components/review/LexiconCaptureSheet.svelte` | 增强 | 核对台 3 秒极速收录保持轻量；命中已有词时可展开预览旧释义与已有 N 条例句；可选勾选「顺手保存本句原声」 |
| `lib/lexiconApi.ts` | 扩展 | 全部新增类型与 API 方法（绝不增加 `api.ts` 行数） |
| `lib/lexiconStore.svelte.ts` | 从 `lexicon.svelte.ts` 拆出 | 核心状态、CRUD、多选、批量操作、撤销重做、详情抽屉状态（原 `lexicon.svelte.ts` 保留兼容再导出或直接平滑收口） |
| `lib/lexiconReviewStore.svelte.ts` | **新建** | 复习会话状态机（出题、翻面、本轮错题回流队列、`Z` 撤回栈、乐观更新、战报统计） |
| `lib/lexiconSrs.ts` | **新建** | 前端 SRS 间隔预览与题型纯函数（与 `core/lexicon_srs.py` 算法一致，`node --test` 单测） |
| `lib/lexiconFamily.ts` | **新建** | 词族分组、构词差异切片高亮（`diffTermParts(parent, child)`）、多选 Shift 区间计算纯函数（`node --test` 单测） |

---

## 2. Schema 扩展口径（100% 向后兼容、零破坏迁移）

在 `lexicon.json` 现有结构上全部以**可选字段**增量扩展，老文件无需迁移脚本即可直接读取：

### 2.1 `Card` 新增可选字段
```json
{
  "examples": [
    {
      "jp": "ええ　まだまだ",
      "zh": "还早着呢",
      "source": "HJMO-501-U 00:39:38",
      "seen_at": 1797282286.85,
      "cue_start": 2378.12,
      "cue_end": 2380.45,
      "audio_clip": "lex_5a1cd142_a1b2c3.ogg"
    }
  ],
  "stability_days": 4.0,
  "difficulty": 0.3,
  "lapses": 0,
  "last_review_at": 0.0
}
```
- `MAX_EXAMPLES` 由 `10` 放宽至 `20`。
- 老卡缺 `stability_days` 时由现有 `mastery` 自动映射初始值（`0→0, 1→1.0, 2→3.0, 3→7.0`），写回时同步维护 `mastery`（`0–3`）以保证旧组件与导出完全兼容。

### 2.2 顶层新增可选字段（同存于 `lexicon.json` 原子写盘）
```json
{
  "version": 1,
  "cards": [...],
  "fillers": {"extra": [], "muted": []},
  "ignored_pairs": ["lex_aaa|lex_bbb"]
}
```
- `ignored_pairs`：用户在词族/体检中明确点「忽略」的词对键（按字典序拼接 `min(a,b)|max(a,b)`），避免反复推荐。

---

## 3. 分阶段实施清单（Phase 0 → Phase 5）

### Phase 0 · 止血修雷、原子合并与 50 步独立撤销栈（最高优）

> **目标**：彻底消除多例句丢失风险与历史遗留 Bug，给词库装上安全网（`⌘Z` 撤销栈）。

- **P0-1 修复编辑弹窗截断多例句（高危）**
  - `desktop/renderer/src/lib/lexicon.svelte.ts`：`LexiconDraft` 新增 `examples: LexiconExample[]`；`openLexiconEdit(card)` 深拷贝完整 `card.examples`；`draftToCard()` 提交完整数组（不再硬编码只发 `[0]`）。
  - `LexiconCaptureSheet.svelte`：编辑模式下若该卡有 ≥2 条例句，折叠区展示全部例句列表（支持编辑第 1 条或切换/删除任意条），确保保存绝不丢失历史例句。
- **P0-2 修复例句跳回核对台永久失效**
  - `LexiconView.svelte:291-294` & `798-805`：改用 `filmName(example.source) === filmName(currentSource)`（复用 `lib/filmName.ts`）判定是否可跳转；跳转时若例句带 `cue_start` 则优先按时间段精确匹配，否则继续解析尾部时间码；同时 `jumpToExample` 切到核对台后同步 seek 播放头。
- **P0-3 后端原子合并接口与批量接口**
  - `core/lexicon_ops.py` 新增 `merge_cards_in_place(cards, keep_id, drop_id) -> tuple[Card, list[Card]]`：
    - 例句走 `merge_examples(keep.examples, drop.examples, limit=20)`；
    - `encounters = keep.encounters + drop.encounters`；`last_seen_at = max(...)`；`created_at = min(...)`；
    - `meaning` 走 `merge_meaning`，`note` 走 `merge_note`，`tags` 求保序并集；
    - 迁移所有指向 `drop_id` 的子卡 `parent_id → keep_id`（防止自环），迁移双向 `related_ids`；
  - `server/routes_lexicon.py` 新增：
    - `POST /api/lexicon/merge`（`{ keep_id, drop_id }`）；
    - `POST /api/lexicon/batch-delete`（`{ ids }`）；
    - `POST /api/lexicon/batch-tag`（`{ ids, add_tags, remove_tags }`）；
    - `POST /api/lexicon/migrate-bracket-tags`（批量把所有卡释义里的 `【...】` 抽取转正为 `tags` 并清理括号，单次写盘、一步撤销）。
- **P0-4 个人词库独立 50 步撤销栈**
  - 新建 `core/lexicon_history.py`（参照 `core/translation_style_history.py`：按文件绝对路径隔离 `undo_stack`/`redo_stack`，上限 50 步，每次真实写盘前压入 `(deepcopy(payload), label)`）。
  - `core/lexicon.py` 的写入口统一经 `_mutate(path, fn, label=..., record_history=True)`；`hits` 内存累加不进栈；单卡增删改、合并、批量操作、词族变更、括号标签迁移、导入均带中文 `label` 进栈。
  - `server/routes_lexicon.py` 新增 `POST /api/lexicon/undo`、`POST /api/lexicon/redo`，并在 `GET /api/lexicon` 及各写接口响应附带 `history: { can_undo, can_redo, undo_label, redo_label }`。
  - `desktop/renderer/src/App.svelte` 的 `historyStep(kind)` 增加 `app.view === 'lexicon'` 分支，调用 `undoLexicon()` / `redoLexicon()`。
- **验收**：
  - `tests/test_lexicon_ops.py` / `tests/test_lexicon.py` / `tests/test_server_lexicon.py` 补齐：多例句编辑保真、`merge_cards` 遇见次数相加与子卡迁移、50 步 undo/redo 路径隔离、`migrate-bracket-tags` 幂等；
  - 前端实测：编辑 `まだ` 修改释义保存后仍保留 2 条例句；核对台打开 `GVH-710` 时点击 `まだ` 的 `GVH-710` 例句可直接跳回对应句；删卡/合并后 `⌘Z` 秒恢复。

---

### Phase 1 · 主界面拆解重构、右侧详情抽屉与标签/多选闭环

> **目标**：把 1,760 行单体 `LexiconView.svelte` 拆为清晰模块，引入右侧详情抽屉承载多例句与深度笔记，补齐卡片标签、标签筛选与多选批量栏。

- **P1-1 拆解前端状态与视图**
  - 按 §1.2 拆出 `LexiconHeader`、`LexiconToolbar`、`LexiconCardGrid`、`LexiconCardList`、`LexiconDetailDrawer`、`LexiconHealthSheet`；`LexiconView.svelte` 收敛至 ≤ 350 行。
  - 顶栏增加三视角 `SegmentedControl`：`词库` | `词族` | `复习（徽标显示今日到期数）` + 紧凑「撤回 / 重做」图标按钮。
- **P1-2 右侧词卡详情抽屉（`LexiconDetailDrawer.svelte`）**
  - 遵循 `DESIGN.md` 检查器视觉规范（`--bg-inspector` 基底 + `--surface` `InsetGroup` 分组卡，宽 `360–400px`，窄窗下平滑叠加不挤崩网格）。
  - 包含 5 个精致区块：
    1. **头部**：大字日语词条 + 罗马音（支持点击重算/手改）+ TTS 朗读 + 掌握度 4 格状态与下次复习提示；
    2. **释义与笔记**：可随时编辑释义、多行深度笔记（完整呈现 `まだ` 的叠词笔记）；
    3. **标签区**：展示已有标签胶囊 + 快捷预置标签 + 支持回车自定义新标签；
    4. **遇见例句时间线（完整数组）**：倒序列出全部例句（高亮目标词）、每条支持**朗读/播放原声**、**设为首条主例句**、**原地修改/删除**、**跳回核对台**，底部「+ 添加例句」；
    5. **词族与关联区**：展示母卡（可点击切换选中 / 更换母卡 / 解绑）、衍生子卡列表（可点跳 / `+ 添衍生`）、横向关联词胶囊（可搜索添加 / 移除）。
- **P1-3 卡片与列表信息层次升级 + 标签筛选 + 多选模式**
  - 卡片网格回归清爽 4 要素：词条 + `×N` + 掌握度点点 / 罗马音 / 释义（单击原地改 + `Tab` 连打）/ 底栏（标签轻胶囊 + `🎬 K部片 · M例` + `🌿 词族 N`）。
  - 列表视图同步补齐 `×N`、标签、掌握度点点、点击整行在右侧打开详情抽屉。
  - 工具栏补齐：
    - 状态筛选升级为：`全部 | 今日待复习 | 高频 ×2 | 待补释义 | 近 7 天`；
    - 新增「标签」下拉筛选；
    - 新增「多选」开关（支持表头全选、Shift 区间连选），选中后顶栏下方浮现紧凑批量操作条：**`打标签` / `设为词族` / `导出已选（HTML 等）` / `删除已选`**。
  - `LexiconCaptureSheet.svelte`（核对台收录）增强：命中已有词时在重词横幅下方提供可折叠的「已有旧释义 + 已有 N 条例句」预览。
  - `LexiconHealthSheet.svelte` 补齐三页签/区块：`近形重复` / `括号标签转正（一键清理 11 条【...】）` / `缺释义速补`。
- **验收**：
  - `npm run check` + `npm run check:svelte`（0 error）；`desktop/test/style-drift.test.cjs` 与 `design-tokens.test.mjs` 全绿；
  - 无窗口截图覆盖 Light / Dark 双主题：词库网格 + 右侧详情抽屉打开多例句卡片 + 列表多选批量条，经 `read_image` 人工目视把关。

---

### Phase 2 · 「词族」独立工作区与零联网智能聚族引擎

> **目标**：让词族从「错位缩进」升级为真正能帮记忆构词规律的核心工作区，10 秒整理好存量词库。

- **P2-1 后端词族与发现引擎（`core/lexicon_family.py`）**
  - 关系操作（全部原子持锁 + 进撤销栈）：
    - `link_parent(cards, child_id, parent_id)`：设/改/解绑母卡，含环检测（禁止 A→B→A 或自指）；
    - `link_related(cards, a_id, b_id, remove=False)`：双向维护 `related_ids`；
    - `batch_group_family(cards, parent_id, child_ids)`：把多选的几张卡一键挂到指定母卡下；
    - `ignore_pair(data, left_id, right_id)`：写入 `ignored_pairs`。
  - **三类零联网本地词族发现算法**（`discover_family_suggestions(cards, ignored_pairs)`）：
    1. **语块包含派生（`containment`）**：折叠后词 A（有效长度 ≥2）是词 B 的真子串，且尚未存在父子关系（直接识别 `我慢できない → もう我慢できない`、`耳元で → 耳元で囁く`、`快楽 → 快楽を感じる`、`意外と → 意外と優しいんだね` 等）；
    2. **叠词与词干派生（`stem`）**：共享 ≥2 字前缀或叠词关系（`まだ ↔ まだまだ`、`くっぽり ↔ くっぽりと`、`我慢でき…`）；若存在多张共享同一词干但尚无短母卡的组，提示「设为横向关联」或「提炼母词」；
    3. **近形重复（`near_duplicate`）**：高编辑距离相似度（≥0.82 且非长派生），优先建议「合并」而非建族。
  - 自动按母词聚合为「建议簇」（而非散落的两两配对），剔除已关联与已忽略项。
  - 路由：`POST /api/lexicon/family-suggestions`、`POST /api/lexicon/family-link`、`POST /api/lexicon/family-ignore`。
- **P2-2 「词族」独立工作区（`LexiconFamilyBoard.svelte`）**
  - 顶部轻量折叠条：**「发现 N 组潜在词族」**——展示每组建议的母词 → 子词预览，一键执行 `采纳建族` / `设为横向关联` / `合并重复` / `忽略`（均支持 `⌘Z` 撤销）。
  - 主区展示**词族容器卡（Family Cluster Card）**：
    - 顶行母词卡头（大字日语 + 罗马音 + 释义 + 族内总遇见数 + `[复习这一族]` `[+ 添衍生]`）；
    - 下方以树枝导引线展示子卡列表，调用 `lib/lexiconFamily.ts::diffTermParts(parent.term, child.term)` **淡化母词部分、高亮新增构词片段**；
    - 底部展示 `↔ 横向关联` 药丸（点击直接定位关联词卡）；
    - 独立词条折叠归入底部「未归组词条（M）」或支持搜索直接拖拽/一键挂入某词族。
  - 词库主视图中点击任意母卡上的 `🌿 词族(N)` 胶囊，直接切到「词族」视角并高亮滚动到该词族容器。
- **验收**：
  - `tests/test_lexicon_family.py` 覆盖三类发现算法、防环校验、双向关联解绑、忽略对过滤、真实样本（`我慢できない / もう我慢できない / 我慢できなくなってきた`、`まだ / まだまだ`）检出率；
  - `desktop/test/lexiconFamily.test.mjs` 覆盖 `diffTermParts()` 与词族树构建；无窗口截图验收词族容器卡布局。

---

### Phase 3 · 沉浸式语境 SRS 复习工作台（彻底重写「开始复习」）

> **目标**：把简陋弹窗升级为可媲美专业间隔重复软件、且深度结合 KikuSub 例句与语音的桌面复习舞台。

- **P3-1 轻量自适应 SRS 内核（`core/lexicon_srs.py` + `lib/lexiconSrs.ts`）**
  - 4 档评分（`1 没记住` / `2 模糊` / `3 记住了` / `4 秒懂`）：
    - `1 没记住`：`lapses += 1`、`mastery = 0`、`stability_days = 0`、`next_review_at = now`（**本轮队列强制回流重测**）；
    - `2 模糊`：`mastery = max(1, mastery)`、`stability_days = max(1.0, stability * 0.8)`（不再把 `mastery=1` 错降为 0）；
    - `3 记住了`：`mastery = min(3, mastery + 1)`、`stability_days` 按 `1 → 3 → 7 → 15 → 30 → 60+` 乘数递增（受 `difficulty` 调节）；
    - `4 秒懂`：`mastery = min(3, mastery + 1)`，间隔加速（`4 → 10 → 24 → 60+` 天）。
  - `preview_intervals(card, now)` 返回 4 颗按钮的精确文案（`本轮重测 / 1 天 / 4 天 / 10 天`）。
  - 真正读取 `next_review_at` 构建到期队列：
    - `due`（到期优先：高频 `encounters ≥ 2` 且遗忘过的排最前，已到期的早于新卡，未到期不混入今日池）；
    - 默认每日配额 `20` 张（可选 `10 / 20 / 30 / 50 / 全部`）。
  - 接口：`POST /api/lexicon/review/grade`（单张评分落盘，返回更新后的单卡 + 统计，**前端 `patchCard` 乐观更新，告别全量重载**）；支持撤回（`previous_state` 写回）。
- **P3-2 全幅沉浸式复习工作台（`LexiconReviewStage.svelte` + `lexiconReviewStore.svelte.ts`）**
  - **开场速览条**：显示今日到期数 / 待学新卡数 / 已掌握占比，一键选范围（`今日到期` / `高频×2` / `按影片` / `按词族` / `按标签` / `待掌握`）、选题型、选配额，回车或点击「开始复习」。
  - **4 种复习题型**：
    1. **认读（日 → 中）**：正面日语大字 + 可选罗马音开关 + 可选 1 条提示例句；
    2. **回忆（中 → 日）**：正面中文释义 + 目标词挖空例句（`____出るじゃん`）；
    3. **听音辨词（听力）**：正面自动朗读（仅显示音频波纹与重听按钮），练听觉条件反射；
    4. **例句挖空（Cloze）**：仅对有例句的卡生效（无例句自动回落认读），用高亮空白遮住台词中的目标词。
  - **翻面展开交互（不替换正面）**：
    - `Space` 展开下方答案与语境区，上方日语词条与罗马音稳固保留；
    - 答案区按视觉优先级分层：中文释义 → 手写笔记 → **全部遇见例句（目标词高亮 + 逐句 TTS/原声播放按钮 + 来源片名）** → 词族/关联词提示；
    - 底部 4 档评分按钮附带实时下次间隔；按 `1` 后队列徽标提示「已加入本轮重测」，卡片自动插回 3–5 张后重测直到答对。
  - **复习中高频顺手工具**：
    - `R` 重听词条 / `Shift+R` 朗读首条例句；
    - `E` 原地展开紧凑编辑条修释义或补笔记（保存后继续当前卡）；
    - `Z` 撤回上一张误按评分（回退队列指针并还原 SRS 状态）；
    - **本轮战报页**：完成数量、一次通过率、各档分布、错题清单 + `[只重刷这 N 个错词]` + `[明日到期预报]`。
- **验收**：
  - `tests/test_lexicon_srs.py` + `desktop/test/lexiconSrs.test.mjs` 交叉验证 Python 与 TS 两端算法输出完全一致（零漂移）、本轮错题回流、撤回状态一致、未到期卡不进入 `due` 池；
  - 无窗口脚本实测完整走完 1 轮（含翻面不丢词条、`1` 回流重测、`E` 修释义、`Z` 撤回、战报）并截图验证。

---

### Phase 4 · 原片例句原声切片（发挥 KikuSub 独有媒体优势）

> **目标**：核对台收录词条时顺手将当前句 2–6 秒原声裁为极小本地 Opus 切片，让个人词库与离线 HTML 复习都能听原片角色原声。

- **P4-1 后端音频切片与存储（`core/lexicon_audio.py`）**
  - 存储目录：`{user_data_dir}/lexicon_audio/`（文件权限 `0600`，`KIKUSUB_LEXICON_AUDIO_DIR` 可覆盖供单测）。
  - 裁剪参数：走 `core.paths.ffmpeg_bin()` + `procutil.run_command`（严守红线 3），从当前已加载媒体裁剪 `[max(0, start - 0.15), end + 0.15]`（单句硬上限 8 秒），编码 `libopus` 32kbps 单声道 `.ogg`（每句约 12–25 KB，1000 条例句仅 ~18 MB）。
  - 路由：`POST /api/lexicon/capture-clip`（传 `start / end / card_id` 裁剪并返回 `audio_clip` 文件名）、`GET /api/lexicon/audio/{filename}`（走 `?token=` 鉴权，防路径穿越，回 `audio/ogg`）；删卡或删例句时自动回收不再被引用的孤儿切片（保留在撤销栈有效期内延迟清理，防撤销后丢音频）。
- **P4-2 前端与收录联动**
  - `LexiconCaptureSheet.svelte`：在 `cue` 模式下折叠区提供「顺手保存本句原声切片」开关（默认开启，记忆偏好；无媒体时自动隐藏）。
  - 详情抽屉与复习台每条例句的播放按钮：有 `audio_clip` 时显示「原声」图标优先播放原片原声（HTMLAudioElement），无切片或文件缺失时静默无缝回落核对台同款 TTS。
- **验收**：
  - `tests/test_lexicon_audio.py` 用合成测试 wav 验裁剪时长、0600 权限、路径穿越拦截与撤销后音频保留；
  - 实测核对台收录后换片/清空工程，个人词库与复习台仍能正常播放原片原声。

---

### Phase 5 · 独立高颜值交互式 HTML 复习包导出 + 离线进度回流闭环（+ Anki 兼容导出）

> **目标**：让用户能把「已勾选 / 当前筛选 / 某部片 / 某词族 / 全部」词条一键导出为单个零依赖、杂志级审美的离线交互式 HTML 复习应用，在大屏浏览器或 iPad/手机上酣畅复习，并能把复习成果导回 KikuSub 同步 SRS。

- **P5-1 导出范围与弹窗（`LexiconExportSheet.svelte` + `server/routes_lexicon.py`）**
  - 扩展 `POST /api/lexicon/export`（保留原 `GET /api/lexicon/export` 向下兼容），支持精细参数：
    - `format`: `html` | `json` | `csv` | `md` | `anki_tsv`
    - `card_ids`: `list[str] | None`（为空则导出全量；传入则精准导出**已勾选 / 当前筛选 / 某影片 / 某词族 / 今日到期**子集）
    - `html_theme`: `washi`（和纸手账）| `midnight`（暗夜护眼）| `studio`（macOS 浅灰）
    - `embed_audio`: `bool`（默认开启；将所选卡片关联的 Opus 原声切片编码为 Base64 data URI 内嵌进单文件，设体积保护提示如超 20MB 预警）
    - `out`: 绝对路径（原生保存对话框拾取，**只落磁盘 0600、正文不出 HTTP**，响应只回 `{ path, format, count, bytes, audio_count }`）。
  - 导出完成后 toast 提供「在访达中显示」与「在默认浏览器打开」（仅由用户显式点击触发，不自动弹窗）。
- **P5-2 单文件交互式 HTML 复习应用设计（`core/lexicon_html_export.py`）**
  - **绝对离线与安全**：零外网 CDN、零外链字体、零统计脚本；采用系统日文优美字体栈（Hiragino Sans / Hiragino Mincho / YuGothic / PingFang SC + 等宽罗马音）；嵌入数据做完整 `</script>` / `<!--` 转义，所有文本渲染一律经 DOM `textContent` 或转义构造，杜绝 XSS。
  - **三套高审美视觉主题（导出后可在页面右上角实时切换）**：
    1. **和纸手账（Washi Editorial，默认）**：暖米纸质画布（`#F6F3EC`）+ 纸面微景深卡片 + 墨黑日语大字 + 朱红/靛青强调，杂志辞典级留白与行距；
    2. **暗夜护眼（Midnight Studio）**：深炭黑画布 + 微高光卡片 + 柔雾钴蓝高亮，适合夜间全屏专注刷词；
    3. **macOS Studio（Light）**：与 KikuSub 桌面端一脉相承的极简浅灰景深。
  - **完整交互能力（三大标签页，桌面 + 移动端 iPad/iPhone 响应式适配）**：
    1. **沉浸复习（Study）**：
       - 支持全部 4 种题型（认读 / 回忆 / 听音 / 例句挖空）、范围筛选（按影片/标签/高频）、4 档 SRS 评分（带实时间隔预测）与本轮错题回流；
       - 卡片翻面平滑展开，保留日语与罗马音，展示中文释义、完整笔记、目标词高亮的多例句时间线、以及关联词族；
       - 音频播放：有内嵌原声切片直接原生 `<audio>` 零延迟播原片台词，无切片自动调用浏览器 `speechSynthesis` (`ja-JP`) 朗读；
       - 完整键盘快捷键（`Space` / `1-4` / `R` / `Z`）+ 触屏大按钮适配平板/手机。
    2. **词族图谱（Families）**：
       - 按母词包裹展示所有导出范围内的词族树（高亮构词差异片段）与横向关联词点击跳转，点击单族可直接「只复习这一族」。
    3. **画廊速查（Browse）**：
       - 卡片/列表切换、全文搜索（忽略罗马音空格/连字符与平片假名差异）、按影片/标签/掌握度筛选、背诵遮罩（遮中文/遮日语）。
  - **离线复习 ↔ KikuSub 主库进度闭环**：
    - HTML 内置按导出包指纹隔离的 `localStorage` 自动保存进度（刷新不丢）；
    - 页头提供**「导出复习进度（JSON）」**按钮，下载极小体积的进度补丁文件（`{ version: 1, kind: "kikusub_review_sync", records: [{ id, mastery, stability_days, difficulty, lapses, review_count, next_review_at, last_review_at }] }`）；
    - KikuSub 侧新增 `POST /api/lexicon/review/import-progress`（导入菜单里「同步离线 HTML 复习进度」）：按 `id` 匹配卡片，仅当 `incoming.last_review_at > card.last_review_at` 时合并推进 SRS 状态（幂等、防旧进度倒灌、单次写盘进撤销栈）。
- **P5-3 附带 Anki TSV 导出**
  - `format=anki_tsv` 输出 Anki 原生兼容的带头制表符文本（含 `#separator:tab`、`#html:true`、`#tags column:6`，列为 `词条 / 罗马音 / 释义 / 例句HTML / 笔记 / 标签`），零额外依赖即可导入 Anki 桌面/手机端。
- **验收**：
  - `tests/test_lexicon_html_export.py`：验证生成单文件 HTML 无任何 `http://` / `https://` 外链、严格防 `</script>` 注入、0600 权限、仅导出选中 `card_ids` 子集、Base64 原声正确嵌入、复习进度 JSON 回导幂等且进撤销栈；
  - 用无头浏览器 / Node 校验生成的 HTML JS 零语法错误，并用静默截图验收 Washi / Midnight 两套主题的闪卡与词族排版视觉质量。

---

## 4. 风险与守卫清单

| 风险 | 护栏 / 缓解措施 |
| --- | --- |
| 编辑或合并破坏老用户 `lexicon.json` 兼容字段（`reading` / `wrong_forms` / `preferred_zh` / `kind`） | 后端所有更新与合并严格保留未知与兼容字段；写盘前保持非空 `.bak` 滚动备份；单测锁定旧版 fixture 读入再写回零字段丢失 |
| 大文件预算告警（`test_big_file_budget.py`） | `core/lexicon.py` 只做删减与薄转发；新模块独立成文件；前端所有新类型与接口落 `lib/lexiconApi.ts`，不碰 `api.ts` / `store.svelte.ts` / `ReviewView.svelte` |
| 前端样式漂移或暗色凹槽发白 | 全量组件只用 `app.css` 语义 Token，严禁写硬编码 hex；跑 `style-drift.test.cjs` + `design-tokens.test.mjs` + 双主题截图 |
| 单文件 HTML 内嵌大量原声切片导致文件过大卡顿 | 切片用 32kbps 单声道 Opus（~15KB/句），导出弹窗实时显示预估总大小，>20MB 时给出「仅导出词卡、不内嵌原声」提示 |
| 敏感片源内容外泄 | HTML 导出只落盘 0600、正文不出 HTTP、零外部网络请求；日志不打印任何词条与例句正文 |

---

## 5. 全链路验证门禁

每个 Phase 完成后按对应范围执行（全程无窗口）：
1. **L0 静态门禁**：`bash tools/check/tier.sh l0`（边界、大文件预算、无裸二进制、docs 健康度）；
2. **后端单测**：`pytest tests/test_lexicon.py tests/test_lexicon_ops.py tests/test_lexicon_family.py tests/test_lexicon_srs.py tests/test_lexicon_audio.py tests/test_lexicon_html_export.py tests/test_server_lexicon.py`；
3. **前端类型与纯逻辑单测**：`cd desktop && npm run check && npm run check:svelte && node --test test/lexicon*.test.mjs test/style-drift.test.cjs test/design-tokens.test.mjs`；
4. **无窗口界面取证**：`npm run build` 后运行更新后的 `tools/shots/verify_lexicon.mjs` 与 `capture_lexicon_ui.mjs`（覆写浅/深双主题：词库+详情抽屉、词族工作区、沉浸复习台、导出弹窗），全部截图用 `read_image` 核验；
5. **收官同步**：全阶段完成后，同步更新 `docs/contracts/review/lexicon-and-style.md` 契约条款，把本清单移入 `docs/archive/` 并在 `docs/README.md` 登记，跑 `bash tools/check/tier.sh l2` 全量验收并重打侧车与 `.app`。


---

## 6. 执行记录（2026-12-15）

- **Phase 0 · 止血修雷、原子合并与独立撤销栈**：`core/lexicon_history.py`（50 步、按路径隔离）、
  `lexicon_ops.write_payload` / `mutate_store` / `undo_change` / `redo_change`、`merge_cards_in_place`、
  `batch_delete_cards` / `batch_tag_cards` / `migrate_bracket_tags`，路由 undo/redo/merge/batch-* 已落地；
  `LexiconDraft.examples` 深拷贝与编辑弹窗多例句列表 + 增删设主例句；例句跳转按片名 + `cue_start`。
  **未做**：`GET /api/lexicon` 的 history 字段已加；`LexiconCaptureSheet` 命中旧词预览（释义 + 例句）已加。
- **Phase 1 · 主界面拆解与抽屉**：`LexiconView.svelte` 瘦身为页面薄壳（~390 行），
  `components/lexicon/` 下 Header / Toolbar / CardGrid / CardList / DetailDrawer / HealthSheet / ExportSheet
  已建；三视角分段（词库 / 词族 / 复习 + 到期徽标）、撤回重做、标签筛选、多选批量条、体检三页签已接。
  详情抽屉 5 区块 + 逐句 TTS / 设主例句 / 改删 / 跳回核对台 / 词族关联已接。
- **Phase 2 · 词族工作区与发现引擎**：`core/lexicon_family.py`（containment / stem / near_duplicate、
  防环、双向关联、忽略对、建议簇）与路由 `family-suggestions` / `family-link` / `family-ignore` /
  `family-tree` 已落地；`LexiconFamilyBoard` + `lib/lexiconFamily.ts`（`diffTermParts` / `buildFamilyTree`）
  与单测 `desktop/test/lexiconFamily.test.mjs` 已通过；主视图「词族工作区」入口与单族复习入口已接。
- **Phase 3 · 沉浸式 SRS 复习台**：`core/lexicon_srs.py` + `lib/lexiconSrs.ts`（同公式交叉单测）、
  `review/queue` / `grade` / `restore` 路由、`lexiconReviewStore.svelte.ts`（乐观 patch、1 回流、
  Z 撤回、E 原地修词、战报）与 `LexiconReviewStage`（4 题型、翻面展开、间隔预览）已落地。
  `openLexiconReview` 兼容入口改为打开复习台；旧 3 档闪卡弹窗已移除。
- **验证**：`bash tools/check/tier.sh l0` 通过；`l1 --domain server` 通过；`l1 --domain renderer`
  （check + check:svelte）通过；`node --test desktop/test/lexicon*.test.mjs + style-drift + design-tokens
  + svelte-imports` 62 通过；后端 `tests/test_lexicon*.py` + `test_server_lexicon.py` 172 通过；
  无窗口 e2e `verify_lexicon.mjs`（旧回归全绿）与 `verify_lexicon_redesign.mjs`（抽屉 2 条例句 /
  编辑保存保真 / 批量条 / 采纳建族 + ⌘Z / 复习翻面保词条 / 1 回流 / Z 撤回）通过；
  `capture_lexicon_ui.mjs` 浅深双主题 7 状态截图经 `read_image` 人工核验。
  构建产物 `desktop/dist` 为本地验证用；**按用户要求未重打 sidecar / `.app`**。
- **未做（按计划留给后续）**：Phase 4 原片原声 Opus 切片与播放联动；Phase 5 独立 HTML 复习包
  （Washi / Midnight / Studio）、Anki TSV、离线进度回流。
  Phase 1 中「Shift 区间连选」已实现纯逻辑与列表/卡片多选；「详情抽屉窄窗平滑叠加」已用 ≤1080px
  绝对定位叠加实现；「列表点击整行打开详情」已接。
