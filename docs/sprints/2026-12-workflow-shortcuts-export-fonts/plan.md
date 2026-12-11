---
created: 2026-12-11
status: ready-for-execution
scope: 风格校准与词库 / 全局快捷键与Option+Q / 导出字幕Bug与压制参数 / 字体系统重构
---

# KikuSub 综合优化总待执行清单（4 大专项 · 5 个独立交付波次）

> 本文档面向后续分步接手执行的智能体（Agent）。所有根因均已通过源码审计、本机用户真实数据（`GVH-710` / `translation_style.json` / `lexicon.json`）、本机 FFmpeg VideoToolbox 参数探测及系统字体 `cmap` 缺字扫描完成实证。
>
> **使用方式**：按下方 **Wave 1 → Wave 5** 顺序，每次让一个 Agent 独立开分支执行一个 Wave、跑完对应门禁与无窗口截图验收后再合入 `main`。每个 Wave 之间已理清依赖与大文件预算，可直接独立派发。

---

## 0. 全局根因速查与交付排期

| 用户问题 | 实证根因摘要 | 对应 Wave | 预估风险 | 前置依赖 |
| :--- | :--- | :---: | :---: | :---: |
| **问题 3A**：导出字幕点「译文/原文」点不动 | `ExportSubtitlePanel.svelte:45-50` Svelte 5 `$effect` 同时读取 prop `defaultTrack` 与本地 `$state` `track`，点击修改 `track` 立刻触发 `$effect` 把值弹回 `defaultTrack`；另存在与 `ExportView.svelte` 双按钮割裂及 `keepAbsolute` 传 `0..0` 导全片 Bug | **Wave 1**（快修先行） | 低 | 无 |
| **问题 1**：特定句加入风格校准失败 + 词库/风格校准系统与 UI 重做 | `core/translation_style.py:_clip()` 将原文双空格 `やばい  やばやばやば` 折叠为单空格写入盘，但 `server/routes_style_memory.py:171` 用未折叠空格的 `fold(raw["jp"])` 反查返回 `example: null`，前端 `submitStyleQuick()` 静默 `return false`（实际已落盘导致用户连点产生 4 条重复）；`GVH-710` 的 `ai_initial` 全空且 `CuePane.svelte:304` 强依赖 `hasStyleDiff` 隐藏了一键收录按钮；两页及弹窗共 11 处输入框误用 `--well` 暗灰凹槽违反 `DESIGN.md` §2.1 | **Wave 2** | 中 | 无 |
| **问题 2**：`Option+Q` 上一页往返切换 + 全软件快捷键架构与面板重做 | `setView()` 无 MRU 历史且 6 处代码绕过 `setView` 直写 `app.view =`；`CODE_KEYS` 仅覆盖 9 键导致 macOS `⌥+字母` 输出死键/重音符失效；离页未统一 blur/flush 易泄露焦点；非快捷键面板的 ModalSheet 打开时按键会穿透到背景核对台；`Sidebar` 硬编码快捷键不跟自定义走；`ShortcutsDialog` 无搜索/分类/单项重置 | **Wave 3** | 中高 | 建议在 Wave 2 后（可直接接入 `view.style` 与一键收录快捷键） |
| **问题 4**：「日式放送」中文显示方框叉（`☒`）+ 字体系统彻底重构 | 实测 `GVH-710`（477 唯一非 ASCII 字符）：`BIZ_UDGothic` 缺 **72 个常用简体字**、`TsukushiBMaruGothic` 缺 **87 字**；其余 6 款中文字体均缺日语波浪号 `〜`（U+301C）。前端预览靠浏览器自动回退看起来正常，但后端烧录用 Pillow 单字体 `draw.text` **零逐字回退**直接画 `.notdef` 乱码；字体定义在 3 个文件硬编码重复；双语不支持主副行独立字体 | **Wave 4** | 中高 | 无（且先从 `core/video_export.py` 抽离 `core/fonts.py` 可为 Wave 5 腾出大文件预算） |
| **问题 3B**：画质 0–100 误导（100%≈HB CQ 76）、硬件 CQ/ABR 质量与性能平衡防呆重构 | 现有 0–100 滑杆前 65%（RF 51–28 / VT q 1–44）全是不可用烂画质，4 个快捷档挤在 78–96；VideoToolbox 缺失 `-spatial_aq 1` 与 `-coder cabac`；`max` 性能档隐式传 `-prio_speed 1` / `libx264 veryfast` 变相牺牲画质；ABR 裸填 kbps 无原片码率参照和 `bpp` 防糊下限；用户无法按需选用 CPU 软编 CRF | **Wave 5** | 高 | 依赖 Wave 4 腾出 `core/video_export.py` 预算，且需先跑 VMAF/SSIM 实测脚本再定档 |

### 0.1 所有执行 Agent 必须遵守的硬红线（摘自 `repo/AGENTS.md`）

1. **无窗口铁律（绝对红线）**：严禁运行 `npx electron .`、`npm start`、`open *.app`、`rebuild.sh --open`。所有 UI 验证必须走 `--screenshot` 透明取帧或 `tools/shots/*.mjs` 静默脚本，截图落盘后用 `read_file` / `read_image` 查验。
2. **Python 环境**：统一用 `python`（3.12 / `.venv`），不要用 `python3`（3.14 缺依赖）。
3. **大文件预算（`tests/test_big_file_budget.py`）**：以下文件当前已贴死或接近上限，**只许变短、禁止增长**（若净减超过 100 行必须同步下调 `BUDGET`，否则 `test_budget_is_not_stale` 会红）：
   - `core/video_export.py`：**3568 / 3568** → Wave 4 必须先抽 `core/fonts.py`，Wave 5 必须先抽 `core/export_codec.py`。
   - `desktop/renderer/src/lib/store.svelte.ts`：**2988 / 2988** → Wave 3 必须新建 `lib/viewHistory.ts` + `lib/viewHistory.svelte.ts`。
   - `desktop/renderer/src/lib/api.ts`：**3411 / 3411**、`desktop/main/main.cjs`：**1769 / 1769**、`server/routes_cues.py`：**1510 / 1510**。
4. **内核与传输边界**：`core/` 严禁 import `fastapi` / `gradio` / `starlette`；禁止引入 `requirements.txt` 之外的运行期重依赖（如 `fontTools` 未在 `requirements.txt` 中，禁止后端运行期硬依赖）。
5. **设计系统单一真源（`DESIGN.md` v2）**：所有输入框统一用 `--input-bg` / `--input-bg-hover` / `--input-bg-focus` / `--well-line` / `--input-shadow`，严禁用 `--well` 画输入框；组件不写死主题分支；通过 `style-drift.test.cjs` 与 `design-tokens.test.mjs`。
6. **历史与导出红线**：所有导出 UI 变更必须走 `setExport*` 进入 50 步统一历史，禁止直写 `exporter.*`。
7. **分域提交与门禁**：`core,server` / `desktop` / `docs` 拆开 commit；改动前新开分支；完成后跑 `bash tools/check/tier.sh l0` + 对应域 L1 + `cd desktop && npm run build && npm run check && npm run check:svelte && npm run test:main`。

---

## Wave 1：导出页「导出字幕」轨道按钮点不动 & 割裂 Bug 根治（问题 3A）

### 1.1 实证根因（4 个连环 Bug）

1. **核心 Bug — Svelte 5 `$effect` 响应式回弹**：
   - 文件：`desktop/renderer/src/components/export/ExportSubtitlePanel.svelte:44-50`
   - 现状代码：
     ```ts
     $effect(() => {
       if (defaultTrack !== track && !busy) track = defaultTrack;
     });
     $effect(() => {
       if (defaultLang && defaultLang !== lang) lang = defaultLang;
     });
     ```
   - 根因：`$effect` 同时读取了外部 prop `defaultTrack` 与本地 `$state` `track`。当用户点击「译文」或「原文」触发 `track = v` 时，由于 `track` 是该 `$effect` 的依赖，Svelte 5 立刻重跑该 `$effect`，判断 `defaultTrack !== track` 为真，瞬间把 `track` 强行覆写回 `defaultTrack`！`lang` 下拉存在完全相同的回弹 Bug。
2. **架构割裂 — 屏幕上同时存在两颗「导出字幕」按钮且状态脱节**：
   - `ExportSubtitlePanel.svelte:169-179` 自己渲染了一颗 `<MacButton class="go-btn">导出 {format} 字幕</MacButton>`，读写自身本地 `format / track / lang / keepAbsolute`。
   - 同时 `ExportView.svelte:103-105` 维护了另一套已废弃的 `subFormat / subTrack / subLang`，且 `ExportView.svelte:508-512`（`dockSummary`）和 `ExportView.svelte:903-913`（底部 Dock 主按钮）读的都是那套僵尸变量！导致底栏按钮导出的永远是默认的 `SRT + source` 而非用户在面板里选的选项。
3. **范围截断 Bug — 「保持原片」时间轴坐标导致导出全片**：
   - `ExportSubtitlePanel.svelte:71-72` 写了 `clipStart: scoped && !keepAbsolute ? clip.start : 0`、`clipEnd: scoped && !keepAbsolute ? clip.end : 0`。
   - 但服务端 `server/routes_cues.py:1374-1390` 在 `keep_absolute_timeline=True` 时**仍然需要 `clip_start / clip_end` 来筛选区间内的字幕**，传 `0, 0` 会让 `clip_window()` 返回 `None`，静默导出整部影片而非所选片段！
4. **遗漏接线 — 字幕「按章拆分」开关无效**：
   - `ExportSubtitlePanel.svelte:138-146` 渲染了「按章拆分」`ToggleSwitch`，但 `run()` 调用 `exportCues()` 时从未传递 `splitByChapter`（需确认后端 `/api/cues/export` 是否支持多章分文件输出，若不支持则补齐或明确前端行为）。

### 1.2 待执行改造清单

- [ ] **W1-1 状态收口为单一真源**（`ExportView.svelte` + `ExportSubtitlePanel.svelte`）：
  - 将字幕导出配置（`subFormat`、`subTrack`、`subLang`、`subKeepAbsolute`、`subBusy`、`lastSubtitle`）统一提升到 `ExportView.svelte`（或新建轻量 `desktop/renderer/src/lib/exportSubtitle.svelte.ts`），通过 props + 回调（或 `$bindable`）传给 `ExportSubtitlePanel.svelte`。
  - 修复默认联动逻辑：仅追踪 `prevDefaultTrack` / `prevDefaultLang`（或用 `untrack` 仅在 `exporter.track` / `exporter.lang` **真正变化**时同步一次，绝不在用户手动修改 `subTrack` / `subLang` 时回弹）。
- [ ] **W1-2 删除重复主按钮，统一由底部 Dock 承接**（符合 `DESIGN.md` §1.2 与 `contracts/export-and-prompt.md` D2）：
  - 移除 `ExportSubtitlePanel.svelte:169-179` 内的重复 `.sub-actions` / `.go-btn`。
  - 确保 `ExportView.svelte` 底部 Dock 的 `dockSummary` 实时显示当前 `subFormat · subTrackLabel · 条数`（不再错误读取 `exporter.track`），且唯一主按钮 `exportSubtitle()` 使用真实 `subFormat / subTrack / subLang / subKeepAbsolute`。
- [ ] **W1-3 修复 `keepAbsolute` 区间筛选与 `ASS` 预览联动**：
  - 调用 `exportCues()` 时，只要 `scoped` 为真，无论 `keepAbsolute` 是否开启，均必须传 `clipStart: clip.start, clipEnd: clip.end` + `keepAbsolute: scoped && subKeepAbsolute` + `segments`。
  - 修复 `ExportView.svelte:438-441` 的 `showStyleEditor` / `showBilingualStyle`，使其读取同步后的 `subFormat` / `subTrack`（当在「导出字幕」页签选 `ASS` + `双语` 时，左侧监看舞台也正确切换双语预览）。
- [ ] **W1-4 处理字幕「按章拆分」闭环**：
  - 检查 `server/routes_cues.py` 的 `export_cues` 接口：若当前不支持 `split_by_chapter`，则在后端补齐按章分别写出多个 SRT/ASS/VTT/TXT 并返回 `outputs` 列表（沿用成片按章命名规则与 `next_available_path`），或在前端 `exportCues` 中串行按章调用并汇总提示（优先后端统一口径，保证 CLI 与 GUI 一致）。

### 1.3 验收标准与测试命令

- [ ] 新增前端纯逻辑单测（验证 `defaultTrack` 变化时跟随，用户点击切换 `source` / `target` / `both` 时不被弹回）。
- [ ] 新增后端单测（验证 `POST /api/cues/export` 在 `clip_start/clip_end + keep_absolute_timeline=True` 时只导出范围内字幕且保留原片时间戳）。
- [ ] 静默无窗口 UI 回归（更新或新增 `tools/shots/verify_export_interactions.mjs` 断言）：切到「导出字幕」页签 → 点击「原文」「译文」「双语」均能真实切换 `aria-checked="true"` → 屏幕仅存在 1 颗「导出字幕」主按钮 → `dockSummary` 随之同步变化。
- [ ] 门禁：`bash tools/check/tier.sh l0 && cd desktop && npm run build && npm run check && npm run check:svelte && npm run test:main` + `pytest tests/test_export_segments.py`。

---

## Wave 2：风格校准「加入库失败」根治 + 个人词库 & 风格校准系统与 UI 全面重做（问题 1）

> **执行记录（2026-12-11，分支 `feat/wave2-style-lexicon-redesign`）**：W2-1～W2-7 全部落地。
> 根因确认与清单一致：`fold()` 不折叠连续空白（与落盘 `_clip()` 不同源）+ 服务端二次反查；
> 双语 SRT 导入漏写 `ai_initial`；`CuePane` 的采集入口被 `hasStyleDiff` 卡死；
> 5 个文件 11 处可编辑输入框误用 `--well`。修复后 `POST /examples` 对双空格 / Tab /
> 换行 / 全角空格 / 超 240 字输入 100% 回非空 `example` + `action`，重复提交只 update。
> 验证：`pytest` 相关 137 例全绿（新增 7 例）、L0 9 项 7.3s、`test:main` 872 条全绿、
> `verify_style_memory.mjs` / `verify_lexicon.mjs` 全过；双主题截图见
> `tools/shots/capture_style_memory_ui.mjs` 与 `capture_lexicon_ui.mjs`。

### 2.1 实证根因与真实用户画像洞察（基于 `GVH-710` 实机数据）

#### A. 为什么这句加入库失败（100% 精准复现）
- 用户输入：
  - 原文：`やばい すごい出ちゃう…やばい  やばやばやば`（注意 `やばい` 与 `やばやばやば` 之间有**两个连续半角空格** `  `）
  - 译文 1：`糟糕，真的要射出来了…糟了糟了糟了`
  - 译文 2：`不行，真的要射了`
- 失败链路：
  1. `core/translation_style.py:177` `StyleExample.from_mapping()` 调用 `_clip(data.get("jp"), MAX_JP)`，其中 `_clip()`（第 108 行）执行 `_SPACES.sub(" ", ...).strip()[:240]`，将双空格折叠为单空格写入 `translation_style.json`（实测磁盘上已有 `sty_d3187fd1`）。
  2. 但 `server/routes_style_memory.py:165-176` 写入后反查刚保存的记录时，执行：
     `style_store.fold(row.get("jp")) == style_store.fold(raw.get("jp"))`
  3. `core/translation_style.py:111-117` 的 `fold()` **没有折叠连续空格、也没有截断到 `MAX_JP`**！于是 `fold(已存单空格)` ≠ `fold(原始双空格)`（同理，凡含多空格、Tab、换行、全角空格组合或超 240 字的输入全部必中！），导致接口返回 `{"ok": true, "example": null, ...}`！
  4. 前端 `desktop/renderer/src/lib/styleMemory.svelte.ts:218-239` 收到 `data.example === null` 后，`saveStyleEntry()` 直接返回 `null` 且不报任何错；`submitStyleQuick()` 遇到 `if (!saved) return false` **静默退出**——输入框不清空、无 toast、列表不刷新！用户以为没加上反复修改点击，在磁盘上留下了 4 条重复变体（`sty_015a0a64` / `sty_7d0e4f15` / `sty_5efe6177` / `sty_d3187fd1`）。

#### B. 基于用户真实数据的深度工作流洞察（`~/Library/Application Support/KikuSub/`）
- **`translation_style.json`（27 条，全部来自 `GVH-710`）**：
  - 全部落在 `default` 分组；`pinned: 0`、`reason: ""`、`terms: []`、`source: ""`、`term_prefs: []`、`film_metrics: []`、`used_count: 0`。
  - **为什么用户完全没用上核对台的「记入风格校准」按钮？**
    1. 查 `GVH-710_restored.09a3e0295c5bf496.workspace.json`：`translations["zh-Hans"].entry == "manual"`，且 390 条 `ai_initial` **全部为空串 `""`**！（原因包含：老工程迁移 / `server/routes_cues.py:420` 双语 SRT 导入未写 `ai_initial`）。
    2. `CuePane.svelte:304` 写了 `{#if hasStyleDiff(play.selected)}`，只要 `ai_initial` 为空、或用户**还没改译文就想先记一条对照**，按钮就完全隐身！
    3. `ReviewContextMenu.svelte` 有「收入个人词库」，但根本没有「记入风格校准」！
  - **用户的真实风格偏好**：追求**自然口语、直接不委婉、短句节奏、常以空格代替生硬标点**（例如 `在临界点停住哦？ → 快射的时候停住哦？`、`量好多啊 → 射了好多`、`还在往外冒嘛 → 还在往外射啊`、`多吊着你才更爽嘛 → 多忍一忍，待会儿才会更舒服`、`不能让肉棒射出来 要自己停住哦`）。用户最核心的诉求是**边核对边以最低摩擦力沉淀对照句**，而不是先去填「纠偏备注」「词锚」等重表单字段。
- **`lexicon.json`（25 条，来自 `DMOW-132` 与 `GVH-710`）**：
  - 每一条都带有准确的 `examples[0].source`（如 `GVH-710_restored 00:29:40`）与原句中日例句，证明用户非常高频且顺手地使用核对台右键 `收入个人词库` + `⌘↵` 连续收录同一句里的多个词（如 `00:29:40` 连续收了 `思いっきり` / `おちんぽ` / `汁` / `出して`）。
  - `preferred_zh` / `wrong_forms` / `tags` / `note` 全部为空，有 3 条（`パンパン` / `耳元で` / `興奮`）`meaning` 留空待补——说明用户的词库核心用途是**看片随手记词 + 罗马音读音 + 释义 + 例句回看/复习**。
  - **视觉痛点实证**：用户吐槽「这两个页面那个输入框那个灰色的特别丑」，经 grep 确认，`StyleMemoryView.svelte`（4 处）、`LexiconView.svelte`（4 处）、`LexiconCaptureSheet.svelte`（2 处）、`StyleCaptureSheet.svelte`（1 处）共 **11 处可编辑输入框**全部违规写了 `background: var(--well)`（凹槽暗灰，应仅用于分段轨道），违反了 `DESIGN.md` §2.1（输入框必须用 `--input-bg` + `1px solid var(--well-line)` + `var(--input-shadow)`，参考 `CuePane.svelte:715-751`）。

### 2.2 待执行改造清单

#### 后端与核心层（`core/translation_style.py`、`server/routes_style_memory.py`、`server/routes_cues.py`）
- [x] **W2-1 彻底修复 `upsert_example` 返回与 `fold()` 归一化不一致**：
  - `core/translation_style.py:fold()` 必须统一做 `_SPACES.sub(" ", _norm(text))` 折叠空白（与 `_clip()` 保持完全同源口径）。
  - 新增 `upsert_example_with_item()`（或让 `upsert_example` 明确返回 `(store, saved_dict)`，保留旧签名兼容或加参数），`server/routes_style_memory.py:save_example()` 直接返回本次写入的 `saved_dict`，**彻底消除靠二次 `next(...)` 猜测反查的脆弱逻辑**。
  - 针对 `StyleExample` 同步支持 `bad_zh` 更新（当 `jp` + `good_zh` 已存在且用户更新了 `bad_zh` / `reason` / `pinned` 时能明确返回 `action: "created" | "updated"`，前端据此提示「已收录 1 条」或「已更新已有样本」，绝不再静默失败）。
- [x] **W2-2 补齐 `ai_initial` 采集链与 `used_count` 闭环**：
  - `server/routes_cues.py:420` 双语 SRT/ASS 导入创建 `TranslationTrack` 时，补充传入 `ai_initial=list(bilingual_targets)`（与 `routes_translations.py:206` 导入译文轨保持一致）。
  - 检查 `core/ai_translate.py` / `server/routes_ai.py` 真正注入风格样本发出翻译请求后，推进命中样本的 `used_count`（`preview-match` 仍不推进），让前端看板数据真实可信。
- [x] **W2-3 列表默认排序口径**：
  - `GET /api/style-memory` 或前端 `activeExamples()` 统一按 `updated_at` 降序排列（刚加的永远在最顶上，刷新页面不跳到底部），同时支持切换排序（最近更新 / 置顶优先 / 命中次数）。
  - 增加近重复检测辅助（同一 `jp` 不同 `good_zh` 时在 UI 上给轻量提示或合并编辑能力，方便清理已产生的重复样本）。

#### 核对台零摩擦采集闭环（彻底消除来回切页手工复制粘贴！）
- [x] **W2-4 核对台随时可「记入风格校准」（不强依赖 `ai_initial`）**：
  - `CuePane.svelte:304`：只要当前句有原文（`cue?.text.trim()`），无论 `ai_initial` 是否为空、无论用户是否已经改过译文，都提供一个轻量常驻入口（如译文标题行的小星/校准图标按钮，有 `hasStyleDiff` 时高亮提示，无 `ai_initial` 时也允许点击直接打开预填窗口！）。
  - 智能预填规则（`lib/styleMemory.svelte.ts::openStyleCapture(index)`）：
    - 情形 1（有 `ai_initial` 且与当前译文不同）：`jp = 原文`、`bad_zh = ai_initial`、`good_zh = 当前译文`（完美自动三列齐备，用户按 `⌘↵` 一秒收下）。
    - 情形 2（`ai_initial` 为空，或当前译文未修改）：`jp = 原文`、`bad_zh = 当前译文`（当前机翻直接当反例）、`good_zh = ""` 并自动聚焦到 `good_zh` 输入框，且提供一个勾选框「☑ 同时将我的理想译文写回当前句译文轨」（勾选后按 `⌘↵` **一步同时完成「改译文 + 入风格库」**，彻底消灭来回切页！）。
  - `StyleCaptureSheet.svelte`：解除 `jp` 的 `readonly` 限制（允许顺手修去错字/标点），焦点自动落到待填框，支持 `⌘↵` 提交。
  - `ReviewContextMenu.svelte`：在「收入个人词库」紧邻位置新增「记入风格校准」菜单项（同样带当前句时间码 `source`）。

#### 前端 UI 彻底重做（`StyleMemoryView.svelte`、`LexiconView.svelte`、`StyleCaptureSheet.svelte`、`LexiconCaptureSheet.svelte`、`StyleHarvestSheet.svelte`）
- [x] **W2-5 全面根除 `--well` 灰框输入框，建立统一的 macOS Native Pro Studio 表单质感**：
  - 所有文本 `<input>` / `<textarea>` / 搜索框 / 内联编辑框统一替换为：
    `background: var(--input-bg); border: 1px solid var(--well-line); box-shadow: var(--input-shadow);`
    Hover：`background: var(--input-bg-hover);`
    Focus：`background: var(--input-bg-focus); border-color: var(--accent-ui); box-shadow: 0 0 0 3px var(--accent-soft);`
  - 同时在 Light Mode 与 Pro Dark Mode 下双主题截图验证，确认无「灰雾禁用感」。
- [x] **W2-6 重做 `StyleMemoryView.svelte` 页面布局与交互**：
  - **顶部录入卡（`--surface` 卡片 + `--shadow-card`）**：
    - 三列由单行截断 `<input>` 升级为**自适应高度的 2 行 `<textarea>`**（长日语/中文完整可见、不横向裁切），分别带清爽语义色标签（`日语原文` / `✕ AI 不理想（选填）` / `✓ 我的理想译文`）；
    - 支持 **`⌘↵`（或单行回车）直接提交入库**，提交成功后自动清空并焦点回填第一框、立即刷新顶部列表并给出明确 toast；失败/重复/更新均给出清晰反馈（绝不静默）；
    - 右侧操作区精炼为「置顶星标 + 主按钮『加入库 ⌘↵』」。
  - **新增工具筛选条**：搜索框（搜原文 / 避免 / 理想 / 备注，支持假名折叠）、分段筛选（`全部` / `黄金置顶` / `带反例`）、排序下拉（`最近更新` / `黄金优先` / `使用最多`）。
  - **对照清单（`--surface` 圆角画布，符合 `DESIGN.md` 骨架 B）**：
    - 支持**单击或点编辑按钮原地/弹窗编辑已有样本**（修复目前只能删不能改的痛点！）；
    - 每条清晰呈现三列排版 + 底部低调元信息（来源影片/时间码、置顶标记、命中次数），行内操作（置顶 / 编辑 / 复制 / 删除）Hover 浮现；
    - 底部「高频词译法偏好」升级为独立 `InsetGroup` 卡片，输入框同样改用 `--input-bg`。
- [x] **W2-7 重做 `LexiconView.svelte` 页面视觉与体验打磨**：
  - 统一升级顶部内联速记卡、搜索框、行内编辑框、`LexiconCaptureSheet` 全部改用 `--input-bg` 体系，消除灰框感；
  - 卡片模式升级为 `--surface` 质感浮卡 + 清晰排版层级（大字日语 `--font-cue` + 胶囊等宽罗马音 + 清晰可点编辑的中文释义 + 底部来源胶囊 + 点击展开例句）；
  - 增强「待补释义」工作流：点击卡片释义框保存后可按 `Tab` 快速跳下一张待补词条；列表模式增强列对齐与来源筛选（可按影片如 `GVH-710` / `DMOW-132` 过滤）。

### 2.3 验收标准与测试命令

- [x] 后端单测（`tests/test_server_style_memory.py` + `tests/test_translation_style.py`）：
  - 用用户原句 `やばい すごい出ちゃう…やばい  やばやばやば`（双空格）、含 Tab/换行、超 240 字分别调用 `POST /api/style-memory/examples`，断言 100% 返回非空 `example` 对象且不产生重复条目。
  - 验证双语 SRT 导入后 `ai_initial` 非空。
- [x] 静默无窗口端到端回归（更新 `tools/shots/verify_style_memory.mjs` + 新增词库截图脚本）：
  - 在 Light 与 Dark 双主题下截屏 `StyleMemoryView`、`LexiconView`、`StyleCaptureSheet`、`LexiconCaptureSheet`，用 `read_image` 人工视觉验收；
  - 自动化断言双空格原句在前端点击「加入库」后清空表单、弹出 toast、列表首行立刻出现新条目；
  - 自动化断言编辑已有样本、核对台点击「记入风格校准」（即使 `ai_initial` 为空）并同步写回当前句译文均成功。
- [x] 门禁：`pytest tests/test_server_style_memory.py tests/test_translation_style.py` + `bash tools/check/tier.sh l0` + `cd desktop && npm run build && npm run check && npm run check:svelte && npm run test:main`。

---

## Wave 3：`Option+Q`（MRU 往返切换）+ 全局快捷键系统与面板重构（问题 2）

### 3.1 架构现状诊断与 `Option+Q` 复杂边界全景

1. **为什么 `Option+Q` 很容易出 Bug（必须全部在纯状态机中锁死）**：
   - **坑 1 — macOS `Option+Q` 字符劫持**：macOS 英文键盘按 `⌥Q` 时 `e.key === 'œ'`（中文/日语输入法下可能不同）。必须基于 `e.code === 'KeyQ'` + `e.altKey && !e.metaKey && !e.ctrlKey && !e.shiftKey` 匹配，并在 `keydown` 立刻 `e.preventDefault()` 阻止 `œ` 落入当前输入框！
   - **坑 2 — 输入框内必须可用 + 离页焦点清理与草稿保存**：用户典型场景是刚在风格校准页输入完或刚在核对台检查器复制完文本，焦点还在 `<input>` / `<textarea>` 里直接按 `⌥Q`。
     - `view.toggleLast` 必须设 `allowInTyping: true`。
     - 切页瞬间必须先执行 `flushCueDraft()`（若离开 `review`），再主动 `blur()` 离开视图内聚焦的输入框——否则因为 `App.svelte` 用 `.view-hidden` 隐藏旧视图而非销毁 DOM，焦点会滞留在隐藏的 `<input>` 上，导致回到核对台后 `Space / Q / E / W / ↑↓` 全线瘫痪！
   - **坑 3 — 6 处绕过 `setView()` 直写 `app.view = ...` 的漏网之鱼**：
     - `desktop/renderer/src/lib/store.svelte.ts:1279, 1302`
     - `desktop/renderer/src/lib/workspaceSync.svelte.ts:373, 378`
     - `desktop/renderer/src/lib/chapters.svelte.ts:439`
     - `desktop/renderer/src/lib/qaView.svelte.ts:79`
     - `desktop/renderer/src/views/ReviewView.svelte:1355`
     - 必须全部收口走 `setView(view, { recordHistory?: boolean })`，否则 MRU 历史必然错乱！
   - **坑 4 — 冷启动自动跳转污染**：`restoreLastSession()` 从 `import` 自动跳 `review` 时，应传 `{ recordHistory: false }`，避免用户从未进过导入页、一按 `⌥Q` 莫名弹回空导入页。
   - **坑 5 — 同页点击自指**：当前已在 `review`，再按 `⌘3` 或点侧栏「核对台」，必须 `if (next === current) return` 绝不把 `lastView` 覆盖成 `review`！
   - **坑 6 — 浮窗与模态层边界**：
     - `settings` 是悬浮窗（`settingsNav.open`），不属于 `app.view` 切换；若用户开着设置浮窗按 `⌥Q`，应保持清晰策略（默认有模态/确认框打开时拦截切页，避免在遮罩底下偷换页面；设置浮窗为无遮罩工具窗，切页时可选保持或收起，需在契约写明）。
     - **顺带修复现有重大隐患**：`App.svelte:771-780` 目前只拦截了 `shortcuts.open`，未拦截其他已打开的 `ModalSheet`（`StyleCaptureSheet` / `StyleHarvestSheet` / `LexiconCaptureSheet` / `ConfirmSheet` / `ArbitrationDialog` / `QuitPrompt` 等），导致弹窗期间按 `Space / Delete / Enter / ⌘1..9` 会穿透到背景核对台误删字幕！
   - **坑 7 — 按住连发抖动**：`view.toggleLast` 必须加入 `NO_REPEAT_ACTIONS`，防止长按 `⌥Q` 在两页间每秒狂闪 20 次。
   - **坑 8 — 日语/中文 IME 组合态**：保留 `onKey` 顶部 `if (e.isComposing || e.keyCode === 229) return;` 守卫，输入法选词中不抢键。

2. **现有快捷键系统的 6 大系统性缺陷**：
   - `CODE_KEYS`（`shortcutKeys.ts:535-545`）只写了 9 个键，导致用户自定义绑定任意其他 `⌥+字母`（如 `⌥S` / `⌥D` / `⌥R`）全部因为 macOS 特殊字符失效。
   - `viewMeta.ts` 与 `Sidebar.svelte` 写死了 `'⌘1'`..`'⌘9'` 静态字符串，用户改键后侧栏提示完全不同步；且 `风格校准` 根本没有快捷键条目！
   - `Sidebar` 合并了「AI 润色」后从 `⌘5` 直接跳到 `⌘7`（跳过 `⌘6`），视觉与心智割裂。
   - 散落在组件里的隐形快捷键未入表（`⌃⌘S` 切换侧栏、`ExportView` 专属键 `I / O / X / [ / ] / , / .`、`Delete/Backspace` 删除字幕、`⌘↵` 提交保存等），用户在面板里根本查不到。
   - `ShortcutsDialog.svelte` 过于简陋：580px 窄单栏长滚、无搜索、无分组页签、无法单项恢复默认、无法清除/解绑、无法区分已自定义项、无冲突一键交换、`.sc-key` 用了灰暗的 `--well`。
   - `comboFromEvent` 将 `e.metaKey || e.ctrlKey` 合并为 `mod`，在 macOS 上无法区分 `⌃`（Control）和 `⌘`（Command）导致无法支持 `⌃⌘S` 一类组合进注册表。

### 3.2 待执行改造清单

#### 模块一：视图 MRU 导航引擎（遵守 `store.svelte.ts` 大文件预算）
- [ ] **W3-1 新建纯状态机 `desktop/renderer/src/lib/viewHistory.ts`（零 runes，可被 `node --test` 直测）**：
  - 维护 `mru: View[]`（栈顶 `mru[0]` 为当前页，`mru[1]` 为最近上一个页，去重保留最近 12 步）。
  - 提供纯函数：`recordVisit(stack, next, { recordHistory })`、`toggleLastView(stack)`（严格互换 `mru[0] ↔ mru[1]`）、`previousViewOf(stack)`、`resetHistory(initial)`。
- [ ] **W3-2 新建状态层 `desktop/renderer/src/lib/viewHistory.svelte.ts` 并在 `setView()` 接线**：
  - 将全仓库 6 处直写 `app.view = ...` 全部替换为 `setView(..., { recordHistory })`。
  - 离开当前页时：若离开 `review` 则调用 `flushCueDraft()`；同时检测 `document.activeElement` 是否在页面主容器内的可编辑控件中，若是则 `blur()`，杜绝跨页焦点泄露。
  - 冷启动 `restoreLastSession` 自动跳转传 `{ recordHistory: false }`。
  - 首次切页前按 `⌥Q`：安静不报错（或轻量提示「还没有可返回的上一页」）；切页后每次按 `⌥Q` 稳定在最近两页间无感往返（支持 `review ⇄ style`、`review ⇄ lexicon`、`review ⇄ translate`、`review ⇄ export` 等任意组合）。

#### 模块二：全局快捷键系统架构重构（`shortcutKeys.ts` + `shortcuts.svelte.ts` + `App.svelte`）
- [ ] **W3-3 升级物理键位解析（`shortcutKeys.ts`）**：
  - 扩展 `CODE_KEYS` 覆盖全部 `KeyA`–`KeyZ`、`Digit0`–`Digit9` 及常用标点物理键（`Minus`, `Equal`, `BracketLeft`, `BracketRight`, `Backslash`, `Semicolon`, `Quote`, `Comma`, `Period`, `Slash`, `Backquote`）。
  - 明确区分 `mod`（macOS `⌘` / Win `Ctrl`）与可选 `ctrl`（macOS `⌃`），把 `⌃⌘S`（切换侧边栏）纳入统一固定/可查清单，消除 `App.svelte` 里的零散特判。
- [ ] **W3-4 全面梳理与升级快捷键注册表（`SHORTCUT_DEFS` + `FIXED_SHORTCUTS` + 迁移逻辑）**：
  - **新增核心快捷键**：
    - `view.toggleLast`：`alt+q`（`⌥Q`）——「在当前页与上一页间往返切换」（`scope: 'global'`、`allowInTyping: true`、加入 `NO_REPEAT_ACTIONS`）
    - `view.style`：`mod+0`（`⌘0`）或可自定义空默认（推荐给 `⌘0`，与 `⌘1..⌘9` 完整连续，且不冲突 macOS 缩放——见 `contracts/desktop-lifecycle.md` §3.7.1 本应用无缩放菜单！）
    - `review.captureStyle`：`mod+shift+e` 或 `alt+s`（核对台一键将当前句记入风格校准，需在核对台文本框内也可用 `allowInTyping: true`）
    - `review.captureLexicon`：`alt+d` 或 `mod+shift+d`（核对台一键将当前句/选词收入个人词库，`allowInTyping: true`）
  - **重新审视全套按键分组与默认映射**（升级为清晰 6 大分组，取代杂乱的 4 组）：
    1. `页面与导航`（`⌥Q` 往返上一页、`⌘1`–`⌘9` + `⌘0` 各视图、`⌘K` 快捷键面板、`⌃⌘S` 侧栏、`⌘,` 设置）
    2. `播放与走带`（`Space` 播放/暂停、`⇧Space` 试听、`←/→` 逐帧、`⌘←/⌘→` 逐秒、`1/2/3` & `⇧1/⇧2/⇧3` 倍速、`⇧Z` 全片适应）
    3. `字幕与时间轴编辑`（`↑/↓` 上下句、`Q/E` 入出点、`W` 切割、`N` 磁吸、`I/O` 章节起止、`⌘↩` 添加空字幕、`⌘⇧C/V` 复制粘贴字幕、删除键说明）
    4. `核对、标记与收集`（`⌘B / ⌥⌘B / ⇧⌘B` 校对断点、`⌥⌘U / ⌥⌘↑↓` 疑难句、`⌘⇧K` 质检、`⌘⇧Y` 词库速查、一键收录词库/风格校准）
    5. `查找与批量清理`（`⌘F` 查找替换、`⌘G / ⇧⌘G` 上下匹配、`⌘⇧L` 清理标点、`⌘⇧J` 清理语气词）
    6. `导出页专用 & 系统固定`（只读展示 `ExportView` 走带/裁切键 `Space / I / O / X / [ / ] / , / .` 以及完整同步的 `main.cjs` 菜单固定键）
  - **旧键安全注意**：`review.deleteCue` 目前默认 `enter`（且有历史用户肌肉记忆与测试）；若优化为 `backspace` / `delete` 或保留默认，必须写明**显式版本号迁移策略（`kikusub.shortcuts.v2`）**并在文档中标出，**绝不静默覆盖用户自定义过的映射**。
- [ ] **W3-5 统一模态拦截守卫 & 侧栏动态同步**：
  - 新建纯判断 `hasBlockingModalOpen()`（聚合 `shortcuts.open`、`confirmSheet`、`styleMemory.captureOpen/harvestOpen/importOpen/distillOpen`、`lexicon.captureOpen/importOpen`、`arbitration.dialogOpen`、`quitFiles.length > 0` 等），在 `App.svelte:onKey` 分发 `resolveShortcut` 之前统一拦截，彻底杜绝弹窗打开时误触发核对台操作或背后切页！
  - `Sidebar.svelte` 与 `viewMeta.ts` 解耦硬编码按键字符串：侧栏与 tooltip 统一调用 `formatCombo(comboOf('view.' + item.view))`，用户改键后侧栏立刻实时更新。
  - 支持单条清除/解绑（设为 `""`）与单条恢复默认，冲突检测按作用域精细化（如 `find` 作用域仅与 `find` / `global` 冲突，不误报与非重叠作用域冲突）。

#### 模块三：快捷键面板（`ShortcutsDialog.svelte`）彻底重做
- [ ] **W3-6 全新 macOS Pro Studio 快捷键面板 UI**：
  - 弹窗宽度扩展至 `720px`（`max-height: 78vh`），顶部配备实时搜索框（`--input-bg`，支持按功能名、说明、快捷键符号如 `⌥Q` / `⌘B` 过滤）+「仅看已修改」筛选切换。
  - 左侧轻量分类导航栏（或顶部 `SegmentedControl` 分组胶囊），点击直达/过滤对应分组，告别 55 行漫长滚动。
  - 每行视觉重做：左侧标题 + 简洁副说明 + `已自定义` 微胶囊；右侧升级为**物理键帽渲染**（按组合拆分成独立 `<kbd>` 键帽，如 `[⌥] [Q]`，`--raise` + `--btn-line` + `--shadow-btn`，告别丑陋的 `--well` 灰块！）；Hover 浮现「单条恢复默认 ↺」与「解绑 ✕」微按钮。
  - 录制体验升级：点击键帽进入监听态，按 `Esc` 取消，按 `Backspace` 清空；遇到冲突时除行内警告外，提供**「直接替换（清除原占用）」**快捷按钮，降低改键摩擦。

### 3.3 验收标准与测试命令

- [ ] 新增 `desktop/test/viewHistory.test.mjs`：覆盖 2 页往返、3 页 MRU 切换、同页点击不覆写、冷启动 `recordHistory: false`、空栈安全无操作。
- [ ] 新增/扩充 `desktop/test/shortcutKeys.test.mjs`：覆盖全 26 字母 + 数字的 `⌥+Key`（模拟 macOS `e.key='œ'`, `e.code='KeyQ'`, `altKey=true`）、`allowInTyping`、冲突判定、作用域隔离、单条重置与解绑、旧版 `v1 → v2` 迁移不覆盖用户自定义。
- [ ] 静默无窗口 UI 回归（新增 `tools/shots/verify_shortcuts_and_mru.mjs`）：
  - 核对台 → 点击风格校准 → 在风格校准输入框打字并按 `⌥Q` → 断言切回核对台、风格校准输入框未落入 `œ`、焦已 blur 且核对台按 `Space` 仍可用 → 再按 `⌥Q` 回到风格校准；
  - 打开 `StyleCaptureSheet` 按 `Space` / `⌥Q` 断言不穿透到背景；
  - 截取 Light / Dark 双主题的新版 `ShortcutsDialog` 面板截图并用 `read_image` 查验。
- [ ] 门禁：`bash tools/check/tier.sh l0 && cd desktop && npm run build && npm run check && npm run check:svelte && npm run test:main` + `pytest tests/test_big_file_budget.py`。

---

## Wave 4：「日式放送」中文乱码根治 + 全软件字体系统彻底重构（问题 4）

> **执行记录（2026-12-12，分支 `feat/wave4-fonts-system`）**：W4-1～W4-5 全部落地。
> 根因确认与清单一致：本机 `BIZ UDGothic` 缺 53 个、`TsukushiBMaruGothic` 缺 59 个
> 常用简体字，苹方缺 `♪♡`，冬青黑 / 华文黑体 / 宋体缺 `〜`（U+301C）——Pillow 单字体
> `draw.text` 对缺字直接画 `.notdef`，前端靠 Chromium 的 CSS 回退所以「预览正常」。
> 落地：新增 `core/fonts.py`（零依赖 cmap/name 解析 + 按风格配的回退链 + 整行统一基线
> + 两遍绘制 + 覆盖审计）；字体清单三处手抄合并为一份；`SubtitleStyle.secondary_font`
> 让双语主/副行独立取字体；ASS 对外部播放器按覆盖审计换中文安全字体；
> 前端字体下拉分组 + 覆盖标签 + 缺口提示，监看改用后端 `css_stack` 做到 1:1。
> 验证：`tests/test_fonts.py` 32 例（含与 FreeType `.notdef` 位图逐码位对账、
> 任意内置字体 missing=0）、相关 pytest 146 例全绿、L0 9 项 8.5s、L1（--base wave3）
> 81 个 pytest 文件 + `test:main` 896 条全绿；无窗口回归
> `tools/shots/verify_export_fonts.mjs` 15 条断言通过，截图见 `wave4-shots/`
> （含按旧实现复现的 `.notdef` 对照图）。`core/video_export.py` 3568 → 3264 行。

### 4.1 实证根因与真实缺字报告

1. **本机 `GVH-710` 真实双语字幕（477 个唯一非 ASCII 字符）全字体扫描结果**：
   - `biz-ud`（`BIZ_UDGothic.ttc[1]`，日式放送）：**缺失 72 个常用简体字**（`丝丢为们偷兴净凑刚别办动劲势厉发变吗哪嗯够头奋对应态惩憋摆撸攒时显样欢浓满热爱盯简线细经给绝继续缩罚...`）
   - `tsukushi-maru`（`TsukushiBMaruGothic.ttc[1]`，筑紫丸黑）：**缺失 87 个常用简体字**（连 `你/么/吧/呢/啊/喂/帮` 都缺失！）
   - `lantinghei` / `hiragino` / `heiti` / `yuanti` / `songti`（其余 5 款中文字体）：在常见日语字幕中**全部缺失波浪号 `〜`（U+301C）**，且遇 JIS 生僻汉字或 `♪ / ♡ / ○` 等符号同样缺字！
2. **为什么前端预览没乱码、烧录出来全是方框叉 `☒`？**
   - 前端 `ExportMonitor.svelte` 通过 Chromium/CoreText 的 CSS `font-family: "BIZ UDGothic", var(--font-cue)` 自动做**逐字符回退**（缺字无缝切到 PingFang SC）。
   - 后端硬字幕烧录 `core/video_export.py:1981-2044` 使用 Pillow `ImageDraw.text(..., font=single_font)`，FreeType 对单字体**完全不做回退**，遇到 `cmap` 里没有的码位直接渲染 `.notdef`（矩形框打叉 `☒`）！
3. **现行字体系统的 3 个架构债**：
   - 字体清单在 `core/video_export.py:265`、`core/ass.py:10`、`desktop/renderer/src/lib/exportStyleRender.ts:24` **三处手工复制维护**，极易漂移；
   - `SubtitleStyle` 只有一个 `font` 字段，双语字幕的「中文主行」与「日文副行」被迫强绑同一字体（导致用户想给日文用日式放送风，中文就跟着全崩）；
   - 不支持发现用户自己在 macOS 装的高质量开源/商用字体（`~/Library/Fonts`、`/Library/Fonts` 里的思源黑体、霞鹜文楷、更纱黑体、方正等）。

### 4.2 待执行改造清单

#### 阶段 A：抽离独立字体内核 `core/fonts.py`（零新增第三方依赖，同时给 `core/video_export.py` 减重 250+ 行）
- [ ] **W4-1 新建 `core/fonts.py`（纯内核模块，零 UI/FastAPI/fontTools 运行期依赖）**：
  - 实现轻量、零依赖的 **OpenType/TrueType/TTC 二进制 `cmap` 解析器**（`struct.unpack` 读取 `ttcf` 头与表目录，解析 `cmap` Format 4（BMP）与 Format 12（Full Unicode），`@lru_cache` 按 `(path, face_index)` 缓存为 `frozenset[int]` 或区间表，实测单字体解析 < 2ms，PyInstaller 打包态 100% 可用）。
  - 统一 `FontFamily` 数据模型，每个内置字体显式声明：
    - `key`, `label`, `hint`, `files`, `faces`（regular/medium/bold）
    - `ass_name`（ASS 导出字体名）、`css_family`（前端 CSS 主名）
    - `script_tags`（如 `("zh-Hans", "ja")` vs `("ja",)`）
    - **`fallback_keys`（风格匹配的回退链）**：
      - `biz-ud`（日式放送·无衬线）→ `("pingfang", "hiragino", "heiti", "symbol")`
      - `tsukushi-maru`（筑紫丸黑·圆体）→ `("yuanti", "pingfang", "symbol")`（圆黑配圆体，视觉统一不违和！）
      - `songti`（宋体·衬线）→ `("hiragino-mincho", "pingfang", "symbol")`（新增内置 `Hiragino Mincho ProN` 供日文衬线/波浪号回退）
      - `pingfang` / `lantinghei` / `hiragino` / `heiti` / `yuanti` → `("pingfang", "hiragino-jp", "symbol")`（补齐 `〜` U+301C、日文异体汉字、`♪ ♡ ★ ○` 等符号！新增 `Hiragino Sans` 日文版与 `Apple Symbols` / `Arial Unicode` 兜底）
  - 支持扫描用户自定义字体（`~/Library/Fonts`、`/Library/Fonts` 中合法 `.ttf/.otf/.ttc`，按 family 名去重，提供 `source: "builtin" | "user"`，同样自动挂载 CJK+Symbol 回退链，绝不因用户字体缺字出方框）。
- [ ] **W4-2 实现多字体 Run 切分 + 基线对齐的 Pillow 文本布局与渲染引擎（`core/fonts.py`）**：
  - `segment_runs(text, font_chain) -> list[tuple[FontFace, str]]`：逐字符查询缓存 `cmap`，将连续命中同一字体的字符合并为单个 Run（兼顾性能与正确性，保留字距 kerning；对空白字符跟随前一个 Run 避免无意义切碎）。
  - `measure_runs(runs)` 与 `wrap_line_runs(text, font_chain, max_width)`：替代旧单字体 `_wrap_line()`，沿用既有行首去空与标点优先断行契约（保证 `tests/test_subtitle_spacing.py` 100% 绿）。
  - **基线对齐绘制（核心细节）**：绘制混合 Run 时，**禁止**各自用 `anchor="mm"`（会导致主字体与回退字体上下错位跳动！）。改为整行统一基线 `y_baseline`（根据主字体的 `ascent / descent` 计算），每个 Run 使用 `anchor="ls"`（Left-Baseline）顺序推进 `x += run_font.getlength(seg)`。
  - **两遍绘制消除描边压字**：
    1. 阴影层（若开启）：整行所有 Run 画完后统一高斯模糊再合成；
    2. **第一遍描边（Stroke Pass）**：绘制所有 Run 的外描边；
    3. **第二遍填充（Fill Pass）**：绘制所有 Run 的正文填充（彻底消除前一个字的填充被后一个字粗描边吃掉的锯齿瑕疵！）。
  - 提供 `audit_glyph_coverage(texts, font_key, weight) -> GlyphAuditResult`：统计总唯一字符数、主字体命中率、触发回退的字符数及回退目标字体名、以及最终仍无法渲染的极端码位数（0 乱码守卫）。

#### 阶段 B：双语独立字体 & ASS / 预览 1:1 单一真源对齐
- [ ] **W4-3 `SubtitleStyle` 增加可选 `secondary_font`（双语原文/副行字体）**：
  - `secondary_font: str = "auto"`（向后兼容旧配置：`from_mapping` 缺省 `"auto"`）。
  - `"auto"` 语义：双语烧录/ASS 时，中文主行用用户所选 `style.font`（若用户选了 `biz-ud` / `tsukushi-maru` 等日语特化字体作为主字体，主行仍靠 Run 回退无乱码，同时提示或智能配对）；副行（日文原文）自动配风格一致的日文字体（如选 `pingfang`/`lantinghei` 副行自动配 `Hiragino Sans` 或 `BIZ UDGothic`，选 `yuanti` 副行配 `Tsukushi B Round Gothic`，选 `songti` 副行配 `Hiragino Mincho ProN`）——也可手动指定任意字体！
  - `core/ass.py`：删掉重复硬编码 `_ASS_FONT_NAMES`，直接调用 `core.fonts.ass_font_name()`；双语导出时 `Default`（中文主行）与 `Secondary`（日文副行）分别写入对应字体（当中文主行选用日语特化字体如 `biz-ud` 导出 ASS 给外部播放器时，若检测到缺字在响应 warnings 里提示或自动切换 ASS `Default` 到对应中文安全字体，避免外部老播放器缺字）。
- [ ] **W4-4 `core/video_export.py` 接线瘦身 + 同步更新 `BUDGET`**：
  - 删除 `core/video_export.py` 中的旧 `FONT_FAMILIES` / `_find_font_file` / `_face_index` / `_resolve_face` / `_load_font` / `_wrap_line`（保留公开函数名作薄转发以兼容旧单测 import），改由 `core.fonts` 提供。
  - 在 `tests/test_big_file_budget.py` 中将 `core/video_export.py` 的 `BUDGET` 下调至实际行数。
- [ ] **W4-5 前端预览与样式面板升级（`exportStyleRender.ts` + `ExportStyleInline.svelte` + `ExportMonitor.svelte`）**：
  - `GET /api/export/styles` 为每个字体返回完整 `css_stack`（与后端回退链完全一致，如 `biz-ud` 返回 `"BIZ UDGothic", "PingFang SC", "Hiragino Sans GB", sans-serif`）、`coverage` 标签（`中日全覆盖` / `日语风格 · 中文自动补全` / `本机字体`）及 `fallback_label`。
  - `desktop/renderer/src/lib/exportStyleRender.ts` 优先读取后端下发的 `css_stack`（本地静态表仅作离线兜底），同时支持 `secondary_font` 在双语监看中独立渲染副行字体，实现**监看与成片 1:1 所见即所得**。
  - `ExportStyleInline.svelte`：
    - 字体下拉分组展示（`内置中日全覆盖` / `内置日式风格（中文自动补全）` / `本机已安装字体`），选择日语特化字体时展示一行克制提示（例如 `中文缺字将自动以同字重苹方补全，无方框乱码`）；
    - 双语模式下在「原文比例 / 原文颜色」旁增加「原文字体」（默认 `自动匹配日式字体`）。

### 4.3 验收标准与测试命令

- [ ] 新增核心单测 `tests/test_fonts.py`：
  - 验证纯 Python `cmap` 解析器与本机所有内置 TTC/TTF 字体一致，不依赖 `fontTools`；
  - 用 `GVH-710` 全部 72 个 `BIZ_UDGothic` 缺失汉字 + `TsukushiBMaruGothic` 87 个缺失汉字 + `〜♪♡` 跑 `segment_runs()` 与 `_text_layer()`，断言 **0 个 `.notdef` 缺失字符**；
  - 渲染测试 PNG 落盘（包含 `biz-ud` 渲染中文 `糟糕，真的要射出来了…不行，快点给我撸起来！` + 双语上下行），使用 `read_image` 目视确认**绝无矩形叉乱码且中英日基线齐平、描边不互压**；
  - 验证双语 `cues_to_ass()` 正确写出 `Default` 与 `Secondary` 独立字体。
- [ ] 更新 `desktop/test/exportStyleRender.test.mjs` 锁前后端字体栈与比例对账。
- [ ] 门禁：`pytest tests/test_fonts.py tests/test_export.py tests/test_ass.py tests/test_subtitle_spacing.py tests/test_big_file_budget.py` + `bash tools/check/tier.sh l0` + `cd desktop && npm run build && npm run check && npm run check:svelte && npm run test:main`。

---

## Wave 5：视频压制与导出参数体系重构（高性能 + 防呆防崩）（问题 3B）

> **执行记录（2026-12-12，分支 `feat/wave5-encode-params`）**：W5-1～W5-5 全部落地。
> 实测基准脚本 `tools/eval/bench_export_quality.py` 对 52 个编码组合逐帧 VMAF/SSIM 对拍
> （`言叶之庭` 1080p 暗部树影 + 人物 + 高频纹理 20s），结论写入
> `docs/export-benchmark-2026-12.md` §5：
> ① 感知 5 档的 VT 锚点按「等 VMAF」校准为 **66/71/76/80/82**（旧文档 60/66/72/78/84
> 偏低）；② `-spatial_aq 1` 在本机 VMAF/码率**无可测差异**（保留但不作画质承诺）；
> ③ SDR 不默认 10-bit——同 q 体积 **+40%～75%**（推翻「+5%」假设），main10 只留给
> HDR「保持原色彩」；④ H.264 画质优先默认软编（同画质比硬编省约 14%），H.265 默认硬编
> （软编仅 1.8×，硬编 8.2×）。
> 落地：抽出 `core/export_codec.py`（码率阶梯 / 画质换算 / 编码器参数 / 性能预算 /
> 防呆护栏），`core/video_export.py` 3264 → **3122** 行（BUDGET 同步下调）；
> 新增 `encoder_engine` 三态（auto/hardware/software）与「性能档不再换画质」
> （高画质档禁止 `-prio_speed`、H.264 不再降 `veryfast`）；VT 参数按能力探测启用
> `-spatial_aq 1` / `-coder cabac`；ABR 新增 `bpp` 下限、原片码率参照、安全区间与
> `bitrate_health`；修复零拷贝路径被 `-color_*` 触发 `auto_scale` 而静默回退的隐患
> （顺带让零拷贝真正生效）。
> 验证：新增 `tests/test_export_codec.py` 26 例 + 扩写 `tests/test_export_quality.py`
> （42 例全绿），`tests/test_export*.py` 65 例全绿；前端新增
> `desktop/test/exportPresets.test.mjs` 并更新 `exportRateControl.test.mjs`；
> 无窗口回归 `verify_export_layout` / `verify_export_stage_height` /
> `verify_export_interactions` / `verify_export_rate_control` 全过；
> Light/Dark 双主题证据见 `tools/shots/capture_export_rate_plan.mjs`
> （`quality` / `abr-guard` / `engine` 三态 × 两主题）。
> 大文件：`api.ts` 3397 → 3214（导出 API 类型搬进 `lib/exportApi.ts`）、
> `store.svelte.ts` 2984 → 2975（编码三动作搬进 `exportRateControl.svelte.ts`）。


### 5.1 深度技术诊断（实测现状问题）

1. **画质 0–100 滑杆存在严重认知陷阱**：
   - 现有 `quality_to_crf(q) = 51 - 0.35q`、`quality_to_vt_q()` 将 `0–65` 映射为 `RF 51–28` / `VT q 1–44`（纯马赛克不可用区！），而全部 4 个可用快捷档（78 / 84 / 90 / 96）挤在最右侧 18% 区间；拉满 100 仅得 `RF 16` / `VT q 76`，与用户对 HandBrake 的心智严重错位。
2. **Apple VideoToolbox 硬件编码器参数未榨干，且 `max` 性能档暗中降画质**：
   - 实测本机 `ffmpeg -h encoder=hevc_videotoolbox` 与 `h264_videotoolbox` 均支持 **`-spatial_aq 1`**（空间自适应量化，显著改善暗部色带、皮肤与静态背景观感），H.264 支持 **`-coder cabac`**，HEVC 支持 **`-profile:v main10`（10-bit）**——但现有 `_encoder_args()` **全部没开**！
   - 现有 `max` 性能档对 HEVC 强制 `-prio_speed 1`（显式告诉 VT 牺牲压缩质量换速度），对 H.264 强制切 `libx264 -preset veryfast`（画质效率明显弱于 `medium`/`slow`）。用户以为「性能拉满 = 调用更多算力加速」，实际却被偷偷降了画质！
3. **硬编 CQ vs 硬编 ABR vs 软编 CRF 的本质差异未向用户合理封装**：
   - 硬件 VideoToolbox CQ（`-q:v`）在低中档下先天弱于 `libx264 / libx265` CRF（缺多帧前瞻 lookahead，暗部与细纹理易涂抹），但在高档位 + `-spatial_aq 1`（尤其 HEVC 10-bit）下速度极快且观感优秀；
   - 硬件 ABR（`-b:v` + `-maxrate 1.45×` + `-bufsize 2.5×`）能精准控体积（误差 < 0.2%），但现有 UI 仅给一个裸数字框 `300–100000 kbps`，**不显示原片码率**、**没有最小健康码率下限（`bpp` 护栏）**，用户极易填崩（如 1080p 填 800 kbps 糊成一团，或 720p 填 30000 kbps 体积暴涨 8 倍）！
   - Apple Silicon（如 M4 Pro）全核 CPU 跑 `libx264 -preset fast/medium` 速度非常可观且画质/体积比吊打 `h264_videotoolbox` CQ，但目前完全没有提供「编码引擎策略」让用户按需选择「硬件极速 / 软件精压 / 智能自动」。

### 5.2 先行步骤：量化实测基准（必须先测再定曲线，严禁拍脑袋！）

- [ ] **W5-1 编写并运行实测基准脚本 `tools/eval/bench_export_quality.py`**：
  - 使用真实日语影视片源（如 `GVH-710` 或仓库 1080p 含暗部/人脸/文字/动态的 20s 片段），用 FFmpeg `libvmaf`（若无则用 `ssim` + `psnr`）+ 导出倍速 + 输出体积对比以下矩阵：
    1. `hevc_videotoolbox`：`q=55/62/68/74/80` × (`spatial_aq=0` vs `1`) × (`8-bit` vs `10-bit main10`) × (`prio_speed=0` vs `1`)
    2. `hevc_videotoolbox` ABR：`0.7× / 1.0× / 1.3× source_bitrate` + `-spatial_aq 1`
    3. `h264_videotoolbox`：`q=58/65/72/78` + `-spatial_aq 1 -coder cabac` vs ABR
    4. `libx264`：`crf=24/22/20/18/16` × (`preset=fast` vs `medium`)
    5. `libx265`：`crf=26/24/22/20/18` × (`preset=fast` vs `medium`)
  - 将实测数据表（倍速、体积比、SSIM/VMAF）写入 `docs/export-benchmark-2026-12.md` 追加章节，作为下方全部映射锚点的唯一科学依据。

### 5.3 待执行架构与前端改造清单

#### 后端与核心层（先抽 `core/export_codec.py`，确保 `core/video_export.py` 净瘦身！）
- [ ] **W5-2 抽离 `core/export_codec.py`**：
  - 将码率阶梯、`compute_video_bitrate`、`quality_to_crf`、`quality_to_vt_q`、`_encoder_args`、性能预算与新增防呆校验逻辑全部迁入 `core/export_codec.py`，在 `core/video_export.py` 中薄转发并下调 `BUDGET`。
- [ ] **W5-3 升级 VideoToolbox 与软编管线参数（最大化性能且绝不暗中降质）**：
  - VideoToolbox 候选统一探测/启用 **`-spatial_aq 1`**（启动探测一次不支持则自动省略，零回归风险）；`h264_videotoolbox` 显式加 **`-coder cabac`**。
  - **解耦「性能档位」与「画质妥协」**：
    - `quiet`（后台省电）：`-power_efficient 1` + 低 `filter_threads` + `nice 10`；
    - `balanced`（均衡默认）：默认全速硬件 + 适中滤镜并行 + `nice 5`；
    - `max`（全速冲刺）：`-power_efficient 0` + 全核滤镜/字幕 PNG 渲染并行 + `nice 0`；**不再在「高画质/无损近源」档下暗中塞入 `-prio_speed 1` 或把 H.264 降成 `veryfast`**！
  - **新增 `encoder_engine` 选项（默认 `"auto"`，向后兼容旧请求）**：
    - `auto`（智能推荐）：
      - 选 H.265 → `hevc_videotoolbox`（`-spatial_aq 1`，根据 W5-1 实测决定是否在 ≥ 高画质档开启 10-bit `main10` 消色带）；
      - 选 H.264 + 画质优先 → 根据 W5-1 实测决定：在多核 Apple Silicon 上默认走 `libx264 -preset fast`（或 `medium`）CRF（兼顾高速与远超硬编 CQ 的画质！）并在 `quiet` 档走 `h264_videotoolbox` 降功耗；
      - 选 H.264 + 码率优先 → `h264_videotoolbox -coder cabac -spatial_aq 1`。
    - `hardware`（强制硬件加速）：始终优先 Apple VideoToolbox，追求极致低功耗/高倍速；
    - `software`（软件精压 x264/x265）：始终走 CPU `libx264` / `libx265` CRF，追求同体积下极限画质与暗部纯净度。
- [ ] **W5-4 重构「防呆防崩」画质档位与码率护栏体系**：
  - **画质优先（CQ / CRF）— 告别 0–100 误导陷阱**：
    - 升级为 **5 个清晰、跨编码器对齐的感知档位**（具体数值由 W5-1 实测校准锁定，下为目标口径）：
      1. `compact`（**紧凑分享**）：≈ x264 RF 24 / x265 RF 26 / VT q 60（保底清晰不糊，体积最小）
      2. `standard`（**标准均衡 · 推荐**）：≈ x264 RF 21.5 / x265 RF 23 / VT q 66（平台上传/日常留档甜点）
      3. `high`（**高清细节**）：≈ x264 RF 19.5 / x265 RF 21 / VT q 72（保留皮肤/纹理/暗部）
      4. `near_lossless`（**视觉无损**）：≈ x264 RF 17.5 / x265 RF 19 / VT q 78（近源收藏，体积适度）
      5. `archive`（**母版收藏**）：≈ x264 RF 16 / x265 RF 17 / VT q 84（极限留档，附体积预警提示）
    - **安全微调滑杆**：将 UI 滑杆严格约束在**有效画质安全带内**（如 `1–100` 仅映射 `RF 25.0 → RF 15.5` / `VT q 58 → 86` 的有效区间，而不是从 `RF 51` 起步！），确保**哪怕用户把滑杆拉到最左端也不会糊成马赛克，拉到最右端也真实达到高画质而非虚标 76**；滑杆下方以清晰胶囊实时展示实际引擎与原生刻度（如 `H.265 硬件 · VT CQ 72 · Spatial AQ` 或 `H.264 软编 · CRF 20.0`）。
    - 向后兼容旧 API 字段：`quality`（0–100）与旧 preset key（`small/balanced/high/ultra`）在服务端自动平滑映射，不破坏历史快照与 CLI。
  - **码率优先（ABR）— 原片感知 + `bpp` 防崩护栏**：
    - `plan_export()` 显式返回源片真实码率 `source_video_bitrate`、推荐安全区间 `[safe_min_kbps, safe_max_kbps]` 与当前 `bpp`（bits per pixel per frame）健康评级 `bitrate_health: "low" | "ok" | "high"` 及可读建议文案。
    - 前端 ABR 区提供一键相对原片快捷档：**`原片 0.7×`（省空间） / `原片 1.0×`（保真推荐） / `原片 1.25×`（防二压） / `自定义`**，并直显原片参数（如 `原片 1080p · 5.4 Mbps`）。
    - 当用户手动输入的码率触发 `bpp < 0.055`（H.264）或 `< 0.038`（H.265）时，显示醒目防崩警告「码率过低，画面将明显糊块，建议 ≥ X.X Mbps」并提供「一键修正为推荐值」按钮；高于 `1.5× 原片码率` 时给柔和提示「高于原片码率，文件变大但不会提升清晰度」。

#### 前端 UI 调整（`ExportVideoPanel.svelte` + `lib/exportRateControl.svelte.ts`）
- [ ] **W5-5 重塑 `ExportVideoPanel.svelte` 画质卡片与高级设置**：
  - 画质区清晰展示：码控切换（`画质优先（推荐）` | `目标码率`）→ 5 档感知快捷胶囊（两行整齐排列不截断，或 5 档分段）→ 安全带微调滑杆 → 真实引擎/原生参数胶囊（如 `H.265 硬件 + AQ · CQ 72`）→ 体积试算行。
  - 高级设置折叠区新增「编码引擎」（`智能自动` | `硬件加速` | `软件精压`），折叠头摘要同步显示实际引擎策略。
  - 所有变更严格经 `setExport*`（`exportRateControl.svelte.ts` / `store.svelte.ts`）写入统一历史，遵守红线 8。

### 5.4 验收标准与测试命令

- [ ] 实测基准结论落盘至 `docs/export-benchmark-2026-12.md`，更新 `_baseline_speed_x()` 预估表。
- [ ] 新增后端单测 `tests/test_export_codec.py`：
  - 验证安全滑杆两端（min / max）都不会产生 RF > 26 或 VT q < 56 的崩坏参数；
  - 验证 `encoder_engine` 三态（`auto / hardware / software`）生成的 FFmpeg 参数包含 `-spatial_aq 1` / `-coder cabac`，且高画质档不被 `-prio_speed 1` 降质；
  - 验证 `bitrate_health` 对过低 `bpp` 返回 `"low"` 及安全建议值，对过高于原片返回 `"high"`；
  - 验证旧 preset (`small/balanced/high/ultra`) 与旧请求体 100% 向后兼容。
- [ ] 静默无窗口 UI 回归：`tools/shots/verify_export_layout.mjs`、`tools/shots/verify_export_stage_height.mjs`、`tools/shots/verify_export_interactions.mjs` 全部通过（舞台高度跳动 ≤ 1px、348px 右栏零横向溢出），双主题截图查验。
- [ ] 门禁：`pytest tests/test_export*.py tests/test_big_file_budget.py` + `bash tools/check/tier.sh l2`。

---

## 附录：分步派发给执行 Agent 的标准指令模板

每次只需把下面对应 Wave 的一段话发给新会话的 Agent 即可（按 Wave 1 → 5 顺序推进）：

```text
请先阅读 repo/AGENTS.md 及待执行清单 docs/sprints/2026-12-workflow-shortcuts-export-fonts/plan.md，
本次只执行【Wave X】（不要顺手改动其他 Wave 的范围）。
请严格遵守无窗口铁律与大文件预算，新开分支开发，完成后跑完该 Wave 列出的全部单测、无窗口截图验证与门禁，并向我汇报改动文件、验证结果与截图。
```
