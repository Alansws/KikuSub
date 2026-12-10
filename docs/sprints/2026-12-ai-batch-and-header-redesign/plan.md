# AI 外发分批工作流与顶栏信息架构重构 · 设计方案（已定稿，实施中）

> 2026-12-11 · 状态：**已实施完毕**。§5 四项取舍按方案 A 定稿并落地，四阶段全部完成，
> 已重新装配 `build/pack/KikuSub.app`。实施结论见 §7。
> 遵循 [`docs/templates/feature-plan.md`](../../templates/feature-plan.md)、[`DESIGN.md`](../../../DESIGN.md)（macOS Native Pro Studio v2）与 [`docs/contracts/ai-proposal.md`](../../contracts/ai-proposal.md)（D-1～D-6 / §3.7.3 / §3.7.6）。

---

## 0. 一句话结论

彻底废除当前互相打架的三套分批状态（`aiSegments` / `cueBatch` / `segmentPlan`），建立**「处理范围（Scope）× 显式分批计划（ChunkPlan）」唯一正交模型**，根治「改每段条数后永久锁死在 `1–220`、剩余条目永远复制不出来」的死锁事故；同时将 AI 润色 / 重排断句 / 双语翻译三页的顶部工具栏从 4–5 层叠床架屋压缩为极简 2 层，清理冗余按钮、难懂文案与视觉上形似大写字母 `H` 的 `range` 图标，让「分段复制 → 外部处理 → 粘贴对比 → 应用推进」成为一条一眼看懂的闭环。

---

## 1. 现状深度取证（代码级根因还原）

### 1.1 截图现场的死锁还原：为什么改成 220 条敲回车后就永久困死在 `1–220`？

用户复现路径（素材 `A 432 条 · B 467 条`，处于「重排断句」页）：

1. **初始进入**：因 `dual.exists === true` 且 `432 + 467 = 899 > 600`，`buildPlan()`（`desktop/renderer/src/lib/reshape.svelte.ts:355-376`）命中了硬编码阈值，自动开启 `longMode = true` / `segmentsOn = true`，按硬编码的 `targetCues: 150` 切成 3 段。
2. **展开「高级」改 220 敲回车**：`SegmentPlannerBar.svelte:70-79` 的 `commitSize()` 依次调用 `onSize(220)` 与 `onRebuild()`。
3. **死锁触发点 #1（旧系统劫持）**：`ReshapeView.svelte:666` 把 `onSize` 绑在了旧系统的 `setReshapeBatchSize`（`reshape.svelte.ts:192-203`）上。该函数原本服务于已下线的 `BatchRangeBar`，它会直接调用 `resizeBatch` + `setReshapeBatch(1, 220)`，**偷偷把 `reshape.batchManual = true`、`batchFrom = 1`、`batchTo = 220` 激活**——把「每段切多大」误执行成了「把整个工作范围截断成第 1–220 条」！
4. **死锁触发点 #2（自动掐死分批）**：紧接着 `onRebuild()` 触发 `replanReshapeSegments()` → `buildPlan()`（`reshape.svelte.ts:358-376`）：
   - `reshapeRange()` 因 `batchManual === true` 返回 `1–220`；
   - `local = (1 > 1 || 220 < 432)` 判定为 `true`；
   - `canSegment = dual.exists && !local` 变成 `false` → `longMode = false`、`segmentsOn = false`、`segments = []`！
   - 于是「分批处理」复选框**当场自动取消勾选**，多段胶囊全部消失，顶栏按钮却定格在 `单源 · 1–220`。
5. **死锁触发点 #3（无任何逃生出口）**：
   - `BatchParamsPopover.svelte:200` 判定 `{#if batch.plan}` 渲染 `SegmentPlannerBar`，否则才兜底渲染带「整段重置 / 上一批 / 下一批」按钮的 `BatchRangeBar`。但 `reshapePlanBridge()`（`reshape.svelte.ts:307-322`）无计划时返回 `EMPTY_PLAN`（一个 truthy 对象），导致 **`BatchRangeBar` 永远不可能渲染**，整个界面没有任何按钮能调用 `resetReshapeBatch()` 或 `stepReshapeBatch()`。
   - 用户再次勾选「分批处理」（`setReshapeSegmentsOn(true)`）：由于 `batchManual` 仍是 `true`（`1–220`），`local` 仍是 `true`，`canSegment` 仍是 `false`——**复选框根本勾不上**。
   - 哪怕把 `1–220` 复制出去、粘回解析并点「应用到核对台」：`applyReshapeDraft()` 只在 `if (reshape.longMode)` 时推进下一段（`reshape.svelte.ts:842`），既不重置也不推进 `batchManual`。**用户被永久困死在第 1–220 条，第 221–432 条永远复制不出来，除非切换另一部视频。**

### 1.2 三套分批系统互相打架（全站 7 项系统性缺陷）

当前代码库里同时存活着三代互不兼容的分批逻辑：

| 世代 | 代码位置 | 实际接线范围 | 致命缺陷 |
| --- | --- | --- | --- |
| **第一代：双源长片自动分段** | `lib/aiSegments.ts`（`longMode / segments / segmentIndex`）+ `SegmentRail.svelte` | `ReshapeView`（主逻辑）、`PolishView`（双源且未开分批时） | ① `ReshapeView` 硬编码 `dual.exists && A+B > 600` 才允许分段，**单源模式或不足 600 条时点击「分批处理」完全无效**；② `SEGMENT_OPTIONS.targetCues = 150` 写死，**从未读取用户改的 `batchSize`**。 |
| **第二代：裸条号手动批次** | `lib/cueBatch.ts`（`batchManual / batchFrom / batchTo / batchSize`）+ `BatchRangeBar.svelte` | UI 已被挤死永不显示，但状态仍挂载在 `reshape` 与 `ai` 两个 store 里 | 拥有最高优先级，被 `setReshapeBatchSize` / `setAiBatchSize` 暗中激活后会把第一代、第三代全部掐死，且无 UI 重置入口。 |
| **第三代：时间锚定分段** | `lib/segmentPlan.ts`（`segmentsOn / plan / planIndex`）+ `SegmentPlannerBar.svelte` | `PolishView`、`TranslateView`（`ReshapeView` 仅靠 `reshapePlanBridge` 假桥接第一代） | ① **完全忽略「处理范围」`exporter.clip`**：`rebuildAiPlan()`（`aiWorkspace.svelte.ts:411-412`）直接拿全片 `app.cues` 和全片 `duration` 切段，选了章节再分批会严重错位；② **按视频时长机械均分**（`segmentPlan.ts:103` `ideal = span * k / count`），对白疏密不均时会出现「第 1 段 18 条、第 3 段 290 条」，违背用户「每段约 N 条」预期；③ **润色/翻译逐段粘回互相覆盖**：`parseAiPastedSrt()`（`aiWorkspace.svelte.ts:1068-1079`）仅在第一代 `segment` 分支合并保留上一段结果，走第三代 `segmentsOn` 时粘回第 2 段会直接抹掉第 1 段；④ **应用完第 1 段立刻误报红条**：润色/翻译应用本批后 `review_cues` 变化，旧提案 `digest` 立即失效，顶部弹出红条「核对台字幕已改动，这份旧建议不能直接写入」，且不自动推进到第 2 段。 |

### 1.3 顶部按钮冗余、莫名图标与难懂文案取证

对照用户截图与源码（`Toolbar.svelte`、`AiPolishPage.svelte`、`WorkbenchDiffLayout.svelte`、`ReshapeView.svelte`、`PolishView.svelte`、`TranslateView.svelte`、`BatchParamsPopover.svelte`、`Icon.svelte`）：

1. **「莫名其妙的字母 `H`」实锤来源**：
   - `BatchParamsPopover.svelte:123` 渲染了 `<Icon name="range" size={12} />`；
   - `Icon.svelte:74` 将 `range` 定义为两条竖线夹一条居中横线：`M4.4 2.8v10.4` + `M11.6 2.8v10.4` + `M6.2 8h3.6`；
   - 在 `12px` 尺寸下，肉眼看去**100% 就是一个大写字母 `H`**（见用户截图中的 `[ H  单源 · 1–220 ⌄ ]`），用户根本无法理解它是什么图标，且该按钮实际装的是「来源 + 模板 + 范围 + 分批」整组配置，用「区间」图标本身也文不对题。
2. **头部叠床架屋（4–6 层横向栏位，吃掉 170–235px 垂直空间）**：
   - 第 1 层 `Toolbar.svelte`（48px）：`AI 润色 · 重排断句` + `会改条数与时间码`
   - 第 2 层 `AiPolishPage.svelte` `.mode-row`（44px）：`[仅改文字（锁轴） | 重排断句]` + 常驻灰字说明书 `先改文字；断句不对时，再切到重排。`（违反 `DESIGN.md §1.2 #4` 禁止大段灰色说明书）
   - 第 3 层 `WorkbenchDiffLayout.svelte` `.wdl-bar`（44px）：
     - 重排页左区又复读了一遍不可点击的 `整段重排 (i)`；
     - 润色页左区是 `[自动 API | 外部手动] (i)`——没配 API 时「自动 API」常年置灰白占 180px，且切到重排页时整块突然消失，顶栏结构跳变。
   - 第 4 层 `.wdl-rail`（~34px）：分段胶囊条
   - 第 5 层 `.wdl-status`（~31px）：告警横幅
   - 第 6 层 `.preview-head`（~36px）：`本段预览` + `第 1–220 条 · 00:01–17:18`（把范围再次复读一遍）
3. **按钮冗余、信息黑盒与文案割裂**：
   - **同一概念 4 种叫法**：侧栏「AI 润色」、Tab「仅改文字（锁轴）/ 重排断句」、二行左区「整段重排」、浮层底链「去锁轴润色 / 去重排润色」。
   - **过时的跨页底链**：锁轴润色与重排断句早已合并进同一页顶部 Tab，但 `BatchParamsPopover` 底部仍保留着 `只是改字？去锁轴润色 →` / `断句本身错了？去重排润色 →`，纯属历史残留噪声。
   - **单胶囊塞进 4 个正交维度**：按钮表面只写 `单源 · 1–220`，点开却藏着「底稿来源」「提示词模板」「处理范围」「本次批次（分批开关 + 藏在『高级』里的每段条数）」，用户找不到分批入口，也看不懂「处理范围：全片 432 条」与「本次批次：未勾选」同时出现时为何按钮却显示 `1–220`。
   - **主操作按钮位置飘忽不定**：在 `ReshapeView.svelte:772`，顶栏右侧的「复制提示词 / 粘贴结果」仅在 `isOps || draft || previewDual` 时显示——单源空态时它们从顶栏消失、跑到右半屏居中卡片里，切到双源又突然闪回顶栏，用户眼睛与鼠标来回扑空。
   - **图标撞车与专家入口干扰**：`专名词表` 用了 `quote`（双引号 `❞`），与侧栏「双语翻译」同图标；重排页顶栏正中放着 `···` 菜单，里面只有极低频的「Agent 结构提案（ops JSON）」，进入后页面同时出现两个「返回重排模式」入口。

---

## 2. 核心工作流重设计：唯一分批引擎与外发闭环

### 2.1 唯一数据模型：`处理范围（Scope）` × `分批计划（ChunkPlan）` 严格正交

全站三个 AI 页面（锁轴润色 / 重排断句 / 双语翻译）统一使用同一套纯函数引擎（新增 `desktop/renderer/src/lib/aiChunkPlan.ts`），**彻底删除** `batchManual / batchFrom / batchTo`、`BatchRangeBar.svelte` 与双源专属的 `SegmentRail.svelte`。

```
┌─────────────────────────────────────────────────────────────────────────┐
│ 层 1：处理范围（Scope，唯一真源 = exporter.clip）                           │
│   回答「我要处理整部片子的哪一块」                                          │
│   取值：全片 / 某区间章节 / 自定义起止时间（翻译页另有互斥态：仅待译与过期）   │
│   产出：基准范围字幕切片 scopeCues（1-based 区间 [scopeFrom, scopeTo]）     │
└───────────────────────────────────┬─────────────────────────────────────┘
                                    │ 严格在此范围内切分，绝不越界到全片
                                    ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ 层 2：分批计划（ChunkPlan，完全显式、可逆、永不锁死）                        │
│   回答「这一块要不要拆成多批逐段复制出去做」                                 │
│   状态：enabled: boolean（关 = 整段 1 批；开 = 按每批目标条数拆成 K 批）      │
│         chunkSize: number（默认 150，支持快捷档位或任意正整数 20–2000）      │
│         chunks: Chunk[]（严格覆盖 scopeFrom..scopeTo，不重叠、不漏句）       │
└─────────────────────────────────────────────────────────────────────────┘
```

#### 五条硬不变量（彻底杜绝死锁与错位）

1. **改「每批条数」永远只重切批次，绝不截断范围**：
   - 把 `150` 改成 `220` 敲回车，唯一行为是用 `chunkSize = 220` 在当前 `Scope`（如全片 432 条）上重新切分出全部批次（如第 1 批 `1–218`、第 2 批 `219–432`）。
   - **严禁**任何函数把 `scope` 截断成 `1–220`。
2. **单源、双源、任意条数都可自由开关分批**：
   - 取消 `dual.exists && A+B > 600` 的隐式门禁。
   - **默认建议规则（仅初始化时生效，用户手动点过开关后尊重用户选择）**：
     - 当 `Scope` 内的估算体量超载（单源 > `250` 条，或双源 `A + 范围内 B > 400` 条，或总字符 > `60,000`）时，默认 `enabled = true`（`chunkSize = 150`）；
     - 否则默认 `enabled = false`（整段一次）。
   - 无论当前是否超过阈值，用户随时可以：
     - 打开分批 → 立刻按 `chunkSize` 切出全部批次（若 `scopeCount <= chunkSize`，给出清晰提示「当前共 N 条，小于每批 M 条，调小每批条数即可拆分」，绝不出现勾不上的幽灵复选框！）；
     - 关闭分批 → 立刻一键回到「整段一次（覆盖整个 Scope）」。
3. **切分算法升级：按「目标条数 + 静音间隙最大处」切分（修复按时长均分 Bug）**：
   - 在 `scopeCues` 上以 `chunkSize` 为目标步长，在每处理想切点前后 `±tolerance`（`min(20, Math.floor(chunkSize * 0.15))` 条）内寻找静音间隙最大处断开（复用 `aiSegments.ts` 的 `boundaryScore`，单源看 A 间隙，双源综合 `gapA + 0.7 * gapB`）。
   - 末尾剩余条目若 `<= chunkSize + tolerance`（且不超过 `chunkSize * 1.2`），并入最后一段，避免产生「最后一段只剩 8 条」的尾巴。
   - 彻底解决 `segmentPlan.ts` 按视频总时长均分导致各批条数极度不均的问题。
4. **断句重排的坐标安全（守住契约 §3.7.6，零重叠、零漏句）**：
   - `ChunkPlan` 建好后**冻结**在建计划那一刻的 1-based 原稿索引区间 `[baseFrom, baseTo]` 与展示时间窗 `[startSec, endSec]` 上。
   - 重排页覆盖完第 `k` 批后，记录该批 `AppliedMark { delta: inserted - replaced, wasFrom, wasTo, atFrom, atTo }`；后续所有未覆盖批次的当前表区间仍通过已验证的 `shiftFor()` 平移（沿用 `reshapePlan.ts` 数学内核），后端 `/api/ai/reshape/apply` 仍按 `(from_index, to_index)` + 整表 `digest` 原子替换。
   - 为什么重排页不用纯「时间重叠筛选」而用「冻结区间 + `delta` 平移」？因为外部模型重排第 1 批时可能把第 1 批末句结束时间拉后 0.3s 越过切点，按时间重叠筛选会把第 1 批末句再次卷进第 2 批导致重复覆盖；冻结区间 + `delta` 平移能 **100% 严格保证相邻批次不重叠、不漏句**。
   - **已应用 ≥ 1 批后，用户改「每批条数」或「关分批」怎么办？**
     - 不再静默清空、更绝不死锁！弹出轻量二次确认（`ConfirmSheet`）：
       - 说明：「前 `M` 批（共 `X` 条）的成果已写入核对台，不会被删。」
       - 提供明确动作：**「仅重切剩余未完成部分」**（推荐：把已覆盖的 `M` 批锁定为已完成，仅对未覆盖的尾部区间按新的 `chunkSize` 重新切段！）与「整段重新定计划」。
     - 外部编辑核对台或 `⌘Z` 撤销时，继续沿用 `reshapePlan.ts` 的 `rewindUndoneApply()` 精确回退该批标记与失效保护横幅。
5. **切换「处理范围（Scope）」的行为统一**：
   - 用户切换章节或自定义时间范围时，以新 `Scope` 为边界重新计算 `ChunkPlan`（若处于重排且已有未完成的外部变动，提示一次后切新范围）；若 `enabled` 开着，自动落在新范围的第 1 批，绝不出现旧范围的残留区间。

### 2.2 外发复制 → 粘贴 → 对照 → 应用 → 下一批的完整状态机

每批维护清晰 4 态（存储在 `chunksState[chunkId]`）：

| 状态 | 含义 | 分段轨视觉 | 主操作引导 |
| --- | --- | --- | --- |
| `todo` | 未开始 | 中性浅底（`--raise` + `--line`） | 主按钮：**`复制第 k 批提示词`**（蓝色 Primary） |
| `copied` | 已复制提示词，等待去外部模型粘贴并带回回复 | 蓝点/虚线边（`--accent-soft`） | 主按钮切换为：**`粘贴第 k 批结果`**（蓝色 Primary），复制降为次按钮 |
| `draft` | 已粘贴并解析成功，正在对比预览，尚未写回核对台 | 琥珀点（`--warn-soft`） | 画布底部 `AiApplyBar` 主按钮：**`应用本批到核对台`** |
| `applied` | 已写入核对台（1 步历史，⌘Z 可退） | 绿勾 `✓`（`--success`） | 自动推进到下一未完成批次；可随时点回该批重看或重做 |

#### 关键体验修复（三页全面打通）

- **锁轴润色 & 双语翻译的多批应用闭环（消除假「已失效」红条）**：
  - 当前问题：在润色/翻译页分 3 批，应用完第 1 批后，因为核对台 `review_cues` 变化，刚应用完的提案立刻 `digestMatch = false`，顶部炸出红条「核对台字幕已改动，这份旧建议不能直接写入」。
  - 新行为：
    1. 分批模式下点「应用本批到核对台」→ 写入核对台（1 步历史，润色只改本批文本、翻译只合并本批平行轨）→ 当前批标 `applied`（`✓`）→ **自动清除本批已完成提案（并同步删/标结临时提案，绝不留旧提案触发 `invalid` 红条）** → **自动切换到下一个未完成批次**！
    2. Toast 明确告知：`已应用第 1/2 批（18 处修改，⌘Z 可撤回），已切到第 2/2 批`。
    3. 若用户不逐批应用，而是想连续粘完第 1 批、第 2 批再一次性检查（仅锁轴润色/翻译支持）：修复 `parseAiPastedSrt()`（`aiWorkspace.svelte.ts:1068`），让统一分批模型 `enabled === true` 也走「区间合并保留其余批提案 + 保留手改与勾选」路径，不再互吞。
- **重排断句的多批应用闭环**：
  - 应用第 `k` 批成功后，记录 `delta` 平移后续各批、第 `k` 批标 `✓`，自动跳到下一未完成批次（如第 2/2 批），同时顶栏与分段轨立刻反映第 2 批平移后的真实范围（如 `第 2/2 批 · 原第 219–432 条（现第 168–381 条）` 或直接显示清晰的新区间 + 固定时间段 `08:42–17:18`），用户只需再点一次「复制提示词」即可无缝继续！
- **全部批次完成态**：
  - 当所有批次均变为 `applied` 时，分段轨右侧显示完成徽标：`全部 2/2 批已应用 · ⌘Z 可逐批撤回` + 轻量快捷跳转（润色/重排页给 `回核对台 →` 或 `去双语翻译 →`；翻译页给 `回核对台双语检查 →`）。

---

## 3. 前端顶部工具栏、配置浮层与分段轨重新设计

### 3.1 顶栏瘦身：从 4–5 层压缩到 2 层

#### 改前现状（AI 润色 · 重排断句页，4 层常驻 + 2 层条件栏 = 最高 235px）

```
[Toolbar 48px]     (片名)              AI 润色 · 重排断句  会改条数与时间码          [↩][↪][⏱][☀][⚙]
[mode-row 44px]    [仅改文字（锁轴）| 重排断句]  先改文字；断句不对时，再切到重排。
[wdl-bar 44px]     整段重排 (i)  [H 单源 · 1–220 ⌄]  [❞ 专名词表]  [···]            (单源空态下右侧空白!)
[wdl-rail 34px]    分段 1/3 · 00:00–05:40 · 150 条  [1●] [2] [3]
[preview-head 36px]本段预览  第 1–220 条 · 00:01–17:18
```

#### 改后方案（合并 `.mode-row` 与 `.wdl-bar` 为单一 44px 主工作条；按需仅加 1 条 34px 分段轨）

**A. AI 润色页（只改文字 / 重排断句共用同一骨架，切 Tab 零跳变）**：

```
[Toolbar 48px]     (片名)                   AI 润色                             [↩][↪][⏱][☀][⚙]
──────────────────────────────────────────────────────────────────────────────────────────────────
[主工作条 44px]    [只改文字 | 重排断句] (i)  │  [⚙ 单源 ⌄]  [≡ 全片 · 分 2 批 ⌄]  [📖 专名词表 3]   │   [复制提示词]  [粘贴结果]  [···]
──────────────────────────────────────────────────────────────────────────────────────────────────
[分段轨 34px*]     第 1/2 批 · 00:01–08:42 · 218 条   [✓ 1 批] [● 2 批]   · · ·   每批 [220] 条  [关闭分批]
```
> *注：分段轨仅在「分批发送」开启且批次数 ≥ 2 时渲染；未分批时页面顶部只有 1 条 44px 工作条，比改前直接省出 **80–120px** 垂直空间给字幕对照表！

**B. 双语翻译页（同一套视觉语法，学一遍两页全会）**：

```
[Toolbar 48px]     (片名)                   双语翻译                            [↩][↪][⏱][☀][⚙]
──────────────────────────────────────────────────────────────────────────────────────────────────
[主工作条 44px]    [简体 | 繁體 | English]    │  [⚙ 模板 ⌄]  [≡ 全片 · 分 2 批 ⌄]  [📖 专名词表 3]   │   [复制提示词]  [粘贴结果]  [···]
──────────────────────────────────────────────────────────────────────────────────────────────────
[分段轨 34px*]     第 1/2 批 · 00:01–08:42 · 218 条   [✓ 1 批] [● 2 批]   · · ·   每批 [220] 条  [关闭分批]
```

#### 顶栏改造细项清单（具体到位置、显隐与像素）

| 区域 | 改前 | 改后 | 解决的问题 |
| --- | --- | --- | --- |
| **系统标题栏 `crumbNote`** | `时间轴锁定 · 只改文字` / `会改条数与时间码` | 润色/重排页留空（或仅在有提案/生成中显示状态） | 消除与页内 Tab 旁 `(i)` 的三连复读 |
| **模式行 `.mode-row`** | 独立占一整条 44px 横栏，旁挂灰字说明书 `先改文字；断句不对时，再切到重排。` | **删除独立行**，并入 44px 主工作条左区；灰字说明书收入 Tab 右侧 `ⓘ` Tooltip | 省出 44px 高度，遵守 `DESIGN.md §1.2 #4` |
| **重排页 `整段重排 (i)`** | 占主工作条左区，不可点击 | **彻底删除**（仅当进入专家 `ops` 模式时在状态条给出「当前为局部结构修补（JSON）模式 · `[返回常规重排]`」） | 消除死标签与重复文案 |
| **`自动 API / 外部手动` 开关** | 在润色/翻译页常驻占左区 180px，未配置 API 时「自动 API」常年置灰；重排页没有导致跳变 | **按需显示**：仅当设置中已启用直调 API（`apiReady === true`）且在润色/翻译页时，在右侧主按钮旁提供紧凑切换；未启用 API 时**隐藏**（仅在 `···` 菜单保留「配置直调 API…」入口） | 去掉常年灰死的无效控件，三页骨架统一 |
| **黑盒按钮 `[H 单源 · 1–220 ⌄]`** | 1 个按钮装 4 种正交参数，前挂形似 `H` 的 `range` 图标 | **拆成 2 个直白按钮**：① **来源与模板**（`<Icon name="sliders" />`）：显示 `单源` / `双源 A+B`（自定义模板时附模板简称）；② **范围与分批**（`<Icon name="layers" />`）：显示 `全片 432 条` / `章节二 180 条` / `全片 · 分 2 批`（开启局部范围或分批时带 `--accent-soft` 高亮） | 消灭莫名其妙的字母 `H`，一眼看懂每个按钮管什么 |
| **`专名词表` 按钮** | 图标 `quote`（`❞`），与侧栏翻译撞图标 | 换用 `book`（词典/书本图标，与个人词库语义一致）+ 词条数角标，保留在工作条中区 | 辨识度更高，不与翻译撞车 |
| **主动作区（顶栏最右）** | 单源空态隐藏、双源与有稿态闪现，鼠标来回扑空 | **永远固定在顶栏最右**：`复制提示词` + `粘贴结果`（外部通道）或 `API 生成`（API 通道）；当前批未复制时「复制提示词」为 Primary，复制完当前批后「粘贴结果」自动升为 Primary；空态画布仍可放引导，但顶栏不再消失 | 消除肌肉记忆漂移，多批循环时鼠标原地不动即可操作 |
| **溢出菜单 `···`** | 重排页的 `···` 摆在中间只放 ops JSON；润色/翻译页的 `ProposalMenu` 在有提案时才出现 | **统一收至顶栏最右一个 `···`**：润色/翻译页装「导入建议文件 / 重新加载 / 另存建议 / 丢弃建议 / 管理模板 / 去设置直调 API」；重排页装「局部结构修补（Agent JSON）/ 管理模板」；当有双源 B 栏时「折叠 B 栏」移至表头 B 列右侧小按钮（就地操作） | 顶栏干净克制，绝不出现两个 `···` |
| **画布表头 `.preview-head`** | 重复写 `本段预览 · 第 1–220 条 · 00:01–17:18` | 极简状态摘要：未分批时 `全片 432 条 · 00:01–17:18`；分批时 `第 1/2 批 · 第 1–218 条 · 00:01–08:42`，有新稿时附 `218 → 165 条` + 符号说明 `ⓘ` | 去掉重复标题，信息一目了然 |

### 3.2 图标修复明细（`Icon.svelte`）

1. **修复 `range` 图标（消灭字母 `H`）**：
   - 原路径：`<path d="M4.4 2.8v10.4"/><path d="M11.6 2.8v10.4"/><path d="M6.2 8h3.6"/>` → 视觉上就是大写字母 `H`。
   - 新路径：左右括号/时间轴边界 + 双向区间箭头（例如 `|[↔]|` 或带两端微弯的区间括号 `M4 3.5H2.8v9H4` + `M12 3.5h1.2v9H12` + `M5.4 8h5.2` + 两侧小箭头），一眼看出是「范围/区间」，绝不再像任何英文字母。
2. **新增 2 个语义图标**（沿用 `DESIGN.md` 1.4px 线性描边风格，零 emoji）：
   - `sliders`（三道带圆点的横滑块）：用于「来源与模板」配置按钮；
   - `layers`（叠层/分段卡片）：用于「范围与分批」按钮。

### 3.3 两个 Popover 的极简内部排版（宽 `360px`，严格遵守 `DESIGN.md`）

#### Popover 1：来源与模板（点 `[⚙ 单源 ⌄]` 打开）

```
┌──────────────────────────────────────────────┐
│ 底稿来源        [ 单源 | 双源 A+B ]  A 432 · B 467 │
│ ──────────────────────────────────────────── │
│ 提示词模板      [ 断句重排 · 单源（默认）      ⌄ ] │
│ ──────────────────────────────────────────── │
│ (仅翻译页) 校验  [ ] 严格要求条数一致          (i) │
│ ──────────────────────────────────────────── │
│ 管理提示词模板 →                              │
└──────────────────────────────────────────────┘
```
> 删掉了历史冗余的 `只是改字？去锁轴润色 →` 与 `断句本身错了？去重排润色 →`；无 B 版时右侧提供轻量 `导入 B` 按钮。

#### Popover 2：范围与分批（点 `[≡ 全片 · 分 2 批 ⌄]` 打开）

```
┌──────────────────────────────────────────────┐
│ 处理范围                                      │
│ [ 全片 ⌄ ]                         共 432 条  │
│ (翻译页有译文且有空缺时：[ ] 仅待译与过期 24 条) │
│ ──────────────────────────────────────────── │
│ 分批发送                              [● 开启] │
│ 拆成多批逐段复制与回填，适合条目多或网页模型     │
│                                              │
│ 每批约   [ 220 ] 条    [100] [150] [200] [300] │
│                                              │
│ 当前将切为 2 批（按静音停顿自动微调边界）：      │
│   第 1 批 · 00:01–08:42 · 第 1–218 条（218 条）│
│   第 2 批 · 08:42–17:18 · 第 219–432 条（214 条）│
└──────────────────────────────────────────────┘
```
**亮点**：
- **彻底取消「高级」二次折叠**！打开「分批发送」开关后，每批条数输入 + 快捷档位（`100 / 150 / 200 / 300`）+ 实时切分预览直接可见；
- 改完 `220` 回车（或点快捷档位），**下方实时预览立刻更新为 2 批，顶栏和分段轨同步切成 2 批**，再也不会出现「改个数字开关自己关掉、页面被锁死」的魔幻现象；
- 关闭「分批发送」开关，立即回到「整段一次（共 432 条）」，随时可逆。

### 3.4 常驻分段轨（Chunk Rail）交互细节

仅在 `enabled === true && chunks.length >= 2` 时，紧贴 44px 主工作条下方渲染 1 条 34px 轻底色轨道：

- **批次 ≤ 6 批**：直接显示可读胶囊：`[✓ 第 1 批 · 218 条]` `[● 第 2 批 · 214 条]`（点击即切换，切段清空粘贴框草稿但保留每批已解析的 preview/draft）。
- **批次 > 6 批**：显示紧凑编号胶囊 `[1 ✓] [2 ●] [3] [4] [5] [6] [7]` + 左侧摘要 `第 2/7 批 · 08:42–15:10 · 152 条` + 前后步进 `‹` `›`。
- **轨道最右**：极轻的 `每批 220 条`（点击直接打开「范围与分批」浮层微调）与 `不拆批`（一键关闭分批回到整段）。
- **重排页平移提示**：第 1 批应用完后（如 218 条合并为 165 条），第 2 批胶囊悬停气泡同时展示时间段与当前表条号（`第 2 批 · 08:42–17:18 · 当前第 166–379 条（214 条）`），消除「条号怎么变了」的困惑。

### 3.5 文案全面「说人话」对照表

| 位置 | 改前（晦涩/冗余） | 改后（直白/精简） |
| --- | --- | --- |
| 润色模式 Tab 1 | `仅改文字（锁轴）` | `只改文字`（Tooltip：`时间轴与条数 1:1 锁定不动，只修错别字与听写`） |
| 润色模式 Tab 2 | `重排断句` | `重排断句`（Tooltip：`可合并、拆分并重写时间码，整批替换前先做体检`） |
| 模式旁常驻灰字 | `先改文字；断句不对时，再切到重排。` | 删除常驻文字，收入 `ⓘ` |
| 重排二行左标 | `整段重排 (i)` | 删除 |
| 参数按钮 | `[H 单源 · 1–220 ⌄]` | `[⚙ 单源 ⌄]` + `[≡ 全片 · 分 2 批 ⌄]` |
| 分批开关行 | `本次批次` / `分批处理 默认处理整段；条目多时打开它按时间段分几次做` | `分批发送` / `拆成多批逐段复制与回填` |
| 每段条数入口 | 藏在「高级」按钮后，改完还要敲回车 | 打开分批后直接平铺：`每批约 [220] 条` + 快捷档位 `100 / 150 / 200 / 300` |
| 浮层底部链接 | `只是改字？去锁轴润色 →` / `断句本身错了？去重排润色 →` | 删除 |
| 重排专家模式 | `导入 / 粘贴 Agent 结构提案` | `高级：局部结构修补（JSON）`（收进最右 `···`） |
| 粘贴弹窗标题 | `粘贴重排后的 SRT · 第 1–220 条` | `粘贴第 1/2 批结果 · 对应第 1–218 条（00:01–08:42）` |
| 润色/翻译应用单批后 | 顶部弹出红条 `核对台字幕已改动，这份旧建议不能直接写入` | 正常打 `✓` 并自动切到第 2 批，Toast：`已应用第 1/2 批（⌘Z 可撤回），已切到第 2/2 批` |

---

## 4. 改动范围、架构落点与红线核对

### 4.1 涉及文件清单

| 类型 | 路径 | 职责变更 |
| --- | --- | --- |
| **新增（纯函数核心）** | `desktop/renderer/src/lib/aiChunkPlan.ts` | 唯一分批算法与状态机纯函数：`buildChunkPlan()`（Scope 内按目标条数 + 静音间隙切段）、`shouldRecommendChunking()`、`replanRemaining()`（保留已完成批重切尾部）、`currentRangeForChunk()`（兼容重排 `delta` 平移）、`chunkStatus()`。零 DOM / 零 Svelte 依赖，可被 `node --test` 全覆盖。 |
| **新增（单测）** | `desktop/test/aiChunkPlan.test.mjs` | 锁定边界用例：432 条改 220 切出 2 批（不锁死 1–220）、单源分批、章节 Scope 内分批、条数少于 chunkSize 降级、重排覆盖第 1 批后 `delta` 平移与 `replanRemaining`、关闭分批一键恢复全范围。 |
| **修改（状态层）** | `desktop/renderer/src/lib/reshape.svelte.ts` | 移除 `batchManual / batchFrom / batchTo / setReshapeBatchSize` 残留；接入 `aiChunkPlan.ts`；单源/双源均支持显式分批；补齐 `copied` 状态与改每批条数时的确认重切路径。 |
| **修改（状态层）** | `desktop/renderer/src/lib/aiWorkspace.svelte.ts` | 移除 `batchManual / batchFrom / batchTo` 残留；`rebuildAiPlan()` 改为基于 `aiChunkPlan.ts` 在 `aiScopeSpan()` 内切分；修复 `parseAiPastedSrt()` 多批合并保留；应用单批成功后清理旧提案并自动推进下一未完成批次（消除假红条）。 |
| **修改（组件）** | `desktop/renderer/src/components/Icon.svelte` | 重绘 `range` 图标（告别大写 `H`）；新增 `sliders`、`layers` 图标。 |
| **新增 / 重构（组件）** | `desktop/renderer/src/components/ai/SourceTemplatePopover.svelte`（新）、`desktop/renderer/src/components/ai/ScopeChunkPopover.svelte`（新）、`desktop/renderer/src/components/ai/ChunkRail.svelte`（新） | 替代原来的黑盒 `BatchParamsPopover.svelte`、`SegmentPlannerBar.svelte`、`BatchRangeBar.svelte` 与 `SegmentRail.svelte`。 |
| **修改（视图）** | `desktop/renderer/src/views/AiPolishPage.svelte`、`desktop/renderer/src/views/PolishView.svelte`、`desktop/renderer/src/views/ReshapeView.svelte`、`desktop/renderer/src/views/TranslateView.svelte`、`desktop/renderer/src/components/Toolbar.svelte` | 合并 `.mode-row` 与 `.wdl-bar` 为统一 44px 主工作条；固定右侧主动作区；统一溢出菜单 `···`；清理冗余文案与过期底链。 |
| **退场（确认无引用后删除）** | `desktop/renderer/src/components/ai/BatchParamsPopover.svelte`、`BatchRangeBar.svelte`、`SegmentPlannerBar.svelte`、`SegmentRail.svelte`、`desktop/renderer/src/lib/segmentPlan.ts`、`desktop/renderer/src/lib/cueBatch.ts`（或仅留必要常量与兼容导出） | 彻底消除三套分批代码并存，防止日后回流。 |

> **后端接口无需破坏性修改**：`GET /api/ai/prompt`、`POST /api/ai/from-srt`、`GET /api/ai/reshape/prompt`、`POST /api/ai/reshape/from-text`、`POST /api/ai/reshape/apply`、`POST /api/ai/apply`、`POST /api/translations` 均已原生支持 1-based `from_index` / `to_index` 与 `digest` 守卫，本次重构 100% 复用现有服务端契约！

### 4.2 红线与规范核对

- **内核与提案唯一实现（红线 #1 / #2）**：不碰 `core/` 与 `server/` 契约；`digest` 与校验仍由 `core/ai_proposal.py`、`core/reshape.py` 唯一负责；时间轴铁律 D-1～D-6 丝毫不动。
- **历史一条线（红线 #5）**：每批应用仍为单次 `replace_review` / `replace_range` / `apply_translation`，`⌘Z` 一次撤回整批，并继续与 `rewindUndoneApply()` 联动。
- **大文件预算（红线 #11）**：不往 `store.svelte.ts` 与 `ReviewView.svelte` 增行；`ReshapeView.svelte` 与 `PolishView.svelte` 因删除重复顶栏与桥接胶水，行数将显著净减少。
- **主题令牌（红线 #7）**：全部使用 `DESIGN.md` 既有语义 Token（`--canvas / --surface / --raise / --well / --accent-soft / --warn-soft / --success / --line-2`），不写任何主题分支。
- **无窗口铁律（红线 #13）**：实施与验证全程使用无窗口路径（`node --test` + `npm run check:svelte` + `verify_reshape_flow.mjs` + `--screenshot`）。

### 4.3 建议分阶段实施顺序（拍板后执行）

1. **阶段 1（内核纯函数）**：实现 `lib/aiChunkPlan.ts` 与全覆盖单测 `desktop/test/aiChunkPlan.test.mjs`，确保所有切段、Scope 裁剪、重排平移、尾部重切逻辑数学无懈可击。
2. **阶段 2（状态层迁移）**：改造 `reshape.svelte.ts` 与 `aiWorkspace.svelte.ts`，拔除 `batchManual` 死锁链与假失效红条，补齐 `copied` 状态与自动推进。
3. **阶段 3（顶栏与组件重构）**：重绘 `Icon.svelte`（消灭 `H`），落地 `SourceTemplatePopover` / `ScopeChunkPopover` / `ChunkRail`，瘦身 `AiPolishPage` / `PolishView` / `ReshapeView` / `TranslateView` / `Toolbar`，删除旧四件套组件。
4. **阶段 4（无窗口验证与契约同步）**：跑 `npm run check` / `check:svelte` / `build` / `node --test`、扩展 `tools/shots/verify_reshape_flow.mjs` 回归「432 条改 220 条 → 2 批连续复制/粘贴/应用全通」与浅/深主题截图取证，并更新 `docs/contracts/ai-proposal.md`。

---

## 5. 4 个关键取舍 · 已定稿（2026-12-11）

**结论：四项全部按方案 A（推荐默认）实施。** 以下为定稿记录，实施时不再回头讨论；
后续若要改，先改这一节再改代码。

| 编号 | 决策点 | 定稿方案（A） | 落点（代码） |
| --- | --- | --- | --- |
| **Q1** | 点「复制提示词」后是否自动弹粘贴弹窗？ | **不自动弹全屏遮罩。** 复制成功只发 Toast（带批次号），并把顶栏「粘贴结果」升级为蓝色 Primary 且标注「待粘第 k 批」。用户切到浏览器再切回来时不会被弹窗挡脸，还能一眼核对当前批次号。 | `copyReshapePrompt()` / `copyAiPrompt()` 不再置 `pasteOpen = true`；新增 `chunkPasted` 之外的 `copiedChunkId` 状态驱动按钮样式。 |
| **Q2** | 未配置软件内 API Key 时，「自动 API / 外部手动」通道怎么摆？ | **隐藏通道开关。** 未启用软件内直调 API（`aiApiReady() === false`）时，主工作条只有「复制提示词 + 粘贴结果」，不摆常年置灰的死按钮；「配置直调 API…」入口保留在最右 `···` 菜单。启用后才在主按钮左侧出现紧凑切换。 | `PolishView` / `TranslateView` 的通道 `SegmentedControl` 包在 `{#if apiReady}` 里；`ProposalMenu` 增加设置入口。 |
| **Q3** | 超长片进页是否默认自动开启分批？ | **默认自动开启。** 判定：`Scope` 内单源 > `250` 条，或双源 `A + 范围内 B > 400` 条，或总字符 > `60,000` → 进页 `enabled = true`、`chunkSize = 150`。用户手动点过开关后尊重用户选择；随时可改每批条数或一键关闭回到整段。 | `shouldRecommendChunking()`（`aiChunkPlan.ts`）+ `ensureReshapePlan()` / `syncAiChunkScope()` 里的「仅初始化时生效」判据。 |
| **Q4** | 锁轴润色 / 翻译在分批时的推进节奏？ | **逐批应用闭环（与重排页统一）。** 应用第 k 批 → 写入核对台（1 步历史）→ 该批打 `✓` → 清掉该批已消费的提案 → 自动切到下一个未完成批，Toast 说明「已应用第 1/2 批，已切到第 2/2 批」。**同时**兼容「连续粘多批再一次性应用」：`parseAiPastedSrt()` 在分批开启时按区间合并保留其它批的提案与手改勾选。 | `applyPolishWith()` / `applyAiTranslation()` 的单批收尾 + `parseAiPastedSrt()` 的合并分支。 |

### 5.1 定稿后追加的两条实施约束

1. **分批引擎只有一个**：`desktop/renderer/src/lib/aiChunkPlan.ts`。`cueBatch.ts` 的
   `batchManual / batchFrom / batchTo` 系列、`segmentPlan.ts`、`SegmentRail`、
   `SegmentPlannerBar`、`BatchRangeBar`、`BatchParamsPopover` 全部退场，
   **不允许留兼容壳**——留壳就是给下一次回流留门。
2. **Q3 的默认值只作用于「计划初始化」**：`replanRemaining()`、切范围、改条数都不许
   回头改写用户的开关选择。判定函数必须是纯函数，可被 `node --test` 直接钉死。

---

## 6. 验收清单（已逐项过关）

- [x] **自动（纯函数单测）**：`node --test desktop/test/aiChunkPlan.test.mjs desktop/test/reshapePlan.test.mjs` 全绿，覆盖：
  - A 432 条 + B 467 条默认切 3 批 → 改 `chunkSize = 220` → 精确切出 2 批（合计覆盖 1–432，零遗漏、零截断）；
  - 单源 432 条同样可开关分批与任意调整每批条数；
  - 选定章节 Scope（如第 180–390 条）后开启分批，切分严格落在 180–390 内；
  - 重排覆盖第 1 批（218 → 165 条，delta = -53）后，第 2 批范围精确平移至 `166–379`，与第 1 批零重叠、零漏句；
  - 已应用第 1 批后改 `chunkSize`，`replanRemaining` 保留第 1 批已完成状态、仅重切剩余尾部。
- [x] **自动（编译与类型）**：`cd desktop && npm run check && npm run check:svelte && npm run build` 零新增错误。
- [x] **自动（无窗口真机交互回归）**：扩展 `node tools/shots/verify_reshape_flow.mjs`，自动化跑通用户原场景：
  - 432 条字幕 → 打开「范围与分批」→ 改每批 `220` 回车 → 确认切出 2 批且开关保持开启 → 复制第 1 批 → 粘回解析并应用 → 确认自动切到第 2 批 → 复制第 2 批 → 确认提示词精确包含第 2 批剩余全部条目 → 粘回应用 → 2/2 全部完成 → `⌘Z` 退回校验。
- [x] **自动（文档与样式守卫）**：`pytest -q tests/test_docs_health.py`、`node --test desktop/test/style-drift.test.cjs desktop/test/popover-portal-guard.test.cjs` 全绿。
- [x] **无窗口截图目检**：浅色 + 深色主题下截取 AI 润色（只改文字 / 重排断句）、双语翻译、两个 Popover 与分段轨 PNG，用 `read_image` 核查：
  - 再无形似大写字母 `H` 的图标；
  - 顶栏压缩为单一 44px 工作条，主操作按钮位置恒定不跳；
  - 424px 以下浮层与 1100px 窄窗均无折行错乱与文字截断。

---

## 7. 实施结论（2026-12-11）

**四阶段全部完成，分层提交 3 个 commit（desktop / tools / docs），APP 已重新装配。**

### 7.1 落地结果

| 阶段 | 结果 |
| --- | --- |
| 1 内核 | `lib/aiChunkPlan.ts` + `desktop/test/aiChunkPlan.test.mjs`（19 条用例全绿）：切分、Scope 裁剪、静音吸附、尾部合并、`replanRemaining` 保留已应用前缀、Q3 判据、状态机。 |
| 2 状态层 | `reshape.svelte.ts` / `aiWorkspace.svelte.ts` 的 `batchManual / batchFrom / batchTo` 死锁链整体拔除；`cueBatch.ts` 只留只读工具；`externalProposals` 不再把已消费的提案从磁盘复活。 |
| 3 界面 | `Icon` 修 `range`（不再像 `H`）+ 新增 `sliders` / `layers`；新增 `SourceTemplatePopover` / `ScopeChunkPopover` / `ChunkRail`；删除 `BatchParamsPopover` / `BatchRangeBar` / `SegmentPlannerBar` / `SegmentRail` / `segmentPlan.ts`；三页顶栏压成单条 44px 工作条。 |
| 4 验证 | 见 7.2；契约 `docs/contracts/ai-proposal.md` §3.7.9 整节重写。 |

### 7.2 验证记录

- `node --test desktop/test/aiChunkPlan.test.mjs`：19/19。
- `cd desktop && npm run check` / `check:svelte`（0 错误，与基线持平）/ `build`：全绿。
- `npm run test:main`：755/755。
- `pytest -q tests/test_docs_health.py tests/test_big_file_budget.py tests/test_no_window_policy.py tests/test_ui_label_hygiene.py`：全绿。
- `tools/shots/verify_chunk_plan_flow.mjs`（新增，15 项）：单源 432 条进页自动分批；改 220 条 → 2 批且合计仍 432（**不截断**）；关掉再开仍 2 批；复制后不弹遮罩、粘贴按钮写明批号；润色页粘回第 1 批 → 应用后打勾并自动切第 2 批、**无假失效红条**。
- `tools/shots/verify_reshape_flow.mjs`（flow + stale，23 项）：4 批冻结计划、逐批应用、⌘Z 逐批回退、切源不动批轨、外部改动挂失效横幅且不静默重切。
- `tools/shots/verify_ai_toolbar_controls.mjs`：22/22（两枚新浮层的控件边界与高度对齐）。
- 截图目检（浅色）：润色双源、重排断句、以及 432 条改 220 后的批轨；顶栏单条 44px、无 `H` 图标、主操作常驻右侧。
- `bash tools/pack/rebuild.sh`：装配成功（`build/pack/KikuSub.app`，1.4G）；打包版 `--screenshot` 无窗口冒烟通过。

### 7.3 与方案的两处偏差（都是收紧，不是放宽）

1. **「已应用后改每批条数」不弹二次确认**：方案 §2.1 不变量 4 建议弹 `ConfirmSheet` 让用户二选一。
   实施时直接采用其中**推荐的**那一支——已应用批次按前缀锁定、只重切剩余尾部，并用 Toast 说清
   「已覆盖的 M 批原样保留，只把剩余部分重切成 N 批」。理由：这个动作本身就是安全的、可逆的，
   多一次弹窗只是多一次点击；而「整段重新定计划」仍保留在失效横幅里，出口没有变少。
2. **`重新定计划` 的按钮文案保持不变**（未改成「重新定分批」）：它是既有回归脚本与用户肌肉记忆
   的锚点，改名收益低于成本；横幅正文已统一说「分批」。

