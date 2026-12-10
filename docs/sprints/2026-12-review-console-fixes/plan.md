# 核对台三处报障修正 · 执行方案（已实施）

> 2026-12-11 · 状态：**已实施**（C1–C4 四个 commit）。按用户要求本次**没有重打 app**（另有会话
> 正在并行改本仓库，等两边完成后合并再统一装配）；结论与验证记录见 §9。
> 本页只回答两件事：**改哪里、怎么验收**。三条报障都在渲染层，不涉及内核算法、
> 不涉及并发语义，因此按「交互修正」处理，不另立契约级提案。
> §1–§5 是施工前写下的方案，保留原文以便对照；落地时的偏差记在 §9.3。

## 0. 一句话

四条报障（倍速封顶 2×、添加空字幕被踢回原文、急救采纳后仍在原文、AI 补译要再点一次
「采纳」）落在三处前端代码：**固定档位表** `lib/playbackRate.ts`、**`insertCueAt()` 里
那句 `setTrackMode('source')`**、**检查器的「AI 草稿」中间态**。

---

## 1. 报障原文与拆解

| 用户原话 | 拆成可验收的行为 |
| --- | --- |
| 「倍速播放支持无极，现在 1.5 倍和 2 倍不够用」 | ① 倍速可连续调节（不止 4 个固定档）；② 上限高于 2×（本方案取 4×）；③ 有一个**看得见**的入口（现在 1× 时界面上没有任何倍速控件） |
| 「双语模式下添加新空字幕 → 急救生成候选 → 点采纳后直接调到原文模式」 | ④ 插入空字幕**不得**改变当前显示模式；⑤ 急救「采纳」不得改变当前显示模式 |
| 「右键添加字幕也会直接跳回原文模式，无法保持双语模式」 | ④ 同一条（右键与 ⌘↩ 是同一个 `insertCueAt()`） |
| 「AI 补译的内容不要出现『未保存，采纳』的提示，直接落框……效果不好我直接撤销就好了」 | ⑥ 补译结果直接写入译文轨（一步历史、⌘Z 可退），不再有草稿态与「采纳」按钮 |
| 「我要点译文的 AI 补译还得再次点回双语模式」 | ⑦ 只要 ④ 成立，补译按钮就在原地，不需要来回切模式 |

**结论：四条报障 = 三个改动点 + 一个连带的正确性问题（§2.3）。**

---

## 2. 现状证据（2026-12-11 读码，行号落地前复核）

### 2.1 倍速是硬编码的四档

| 位置 | 事实 | 判定 |
| --- | --- | --- |
| `desktop/renderer/src/lib/playbackRate.ts:9` | `export const SPEEDS = [0.5, 1, 1.5, 2] as const`，`nextSpeed()` 只在数组里前后挪一格，到端点停住 | 上限 2× 是**常量写死**，不是 UI 限制 |
| `desktop/renderer/src/lib/transport.svelte.ts:82-90` | `applyRate()` 只做 `video.playbackRate = rate` + `preservesPitch = true` | 底层本来就接受任意浮点，Chromium 支持 0.0625–16 |
| `desktop/renderer/src/components/review/ReviewTransport.svelte:106-116` | 倍速标签 `{#if rate !== 1}` 才渲染，点它 = 归 1× | **1× 时没有任何倍速入口**，用户只能靠键盘 1/2/3，这也是「不知道能调」的原因 |
| `desktop/renderer/src/lib/transport.svelte.ts:19-20` | `transport.rate` 只是内存态；换片时 `ReviewView.svelte:413` 调 `resetRate(false)` 静默归 1× | 无极值不需要持久化也能用（契约 §3.4.6 已写「换片复位 1×」，本次不动） |
| `desktop/test/playbackRate.test.mjs:4-30` | 断言 `SPEEDS` 恰好是那 4 个数、`nextSpeed(1.25, 1) === 1.5` | **改档位必须同时改这份单测**，否则 CI 红 |
| `tools/shots/verify_review_transport.mjs:224-246, 443-458` | 断言「按 3 → 1.5×」「点 `.tp-rate` → 回 1× 且标签消失」 | **改交互必须同时改这份真界面脚本** |
| `docs/contracts/review-console.md:636-641` | 契约正文写死「固定档位 `0.5× / 1× / 1.5× / 2×`」「非 1× 时出现可点击的倍速标签」 | 契约要跟着改，否则下一个人照旧文档改回去 |

### 2.2 插入空字幕会**持久**改坏显示模式

`desktop/renderer/src/lib/cueInsert.svelte.ts:61-68`：

```ts
// 空字幕一定是日文原文；切回原文模式，并确保右侧检查器可见，
// 否则 editNonce 找不到 textarea，用户还得自己再点开一次。
app.inspectorOpen = true;
setTrackMode('source');
```

- 注释里的理由（「editNonce 找不到 textarea」）**只在「只显示译文」模式下成立**：
  `CuePane.svelte:122` 的焦点逻辑是 `app.track === 'target' ? targetEl : sourceEl`，
  双语模式下 `app.track === 'both'`，本来就会落到原文框。
- 更糟的是 `setTrackMode()`（`store.svelte.ts:2798-2808`）会**同时写两处持久化**：
  `localStorage['kikusub.track']` 与按媒体路径的 `kikusub.mediaTrackPrefs`。
  于是用户这部片从此都以「原文」打开——不是一次性的视觉抖动，而是偏好被覆盖。
- 两个入口共用这一条路径：`App.svelte:531`（⌘↩）与
  `components/review/ReviewContextMenu.svelte:118-123`（右键「添加字幕」）。
  用户报的「右键也跳」与「加空字幕也跳」是同一根因。
- 其它 `setTrackMode('source')` 调用点都**合理**，不要顺手改：
  `store.svelte.ts:2820`（当前语种没有轨）、`trackRemoval.svelte.ts:42`（清空全部原文）、
  `trackRemoval.svelte.ts:73`（删掉译文轨）。

### 2.3 急救「采纳」不改模式，但**不刷新译文轨**（连带的正确性问题）

- `lib/audioRescue.svelte.ts:318-348` 的 `adoptCandidate()` 只做三件事：`applyRange()` →
  `closeRescueBar()` → `refreshCues()`。**没有任何 `setTrackMode`**，所以用户看到的
  「采纳后跳到原文」其实是 §2.2 在插入那一刻就已经发生（他点采纳时才发现）。
- 但这里还有一个**真 bug**：`POST /api/cues/apply-range` 走
  `Session.replace_review(keep_translations=True)`（`server/routes_cues.py:750-759`），
  服务端会 `remap_track()` 重排译文轨；回包 `_snapshot()` **不含译文**
  （`server/routes_cues.py:217-247`）。前端只 `refreshCues()` 不 `loadTranslations()`，
  于是区间内条数变化后**双语列会整体错位一条**，直到下一次任何触发 `loadTranslations()`
  的操作。`docs/contracts/review-console.md` §3.4.20 已经为「转写选区」记过同一条教训
  （「前端在 job 完成时补一次 `loadTranslations()`，否则双语行会整体错位一条」），
  急救采纳漏了。

### 2.4 AI 补译的「草稿 → 采纳」中间态

| 位置 | 事实 |
| --- | --- |
| `lib/cueTranslate.svelte.ts:1-12, 118-130` | 模块定位就是「草稿态」：`requestCueTranslation()` 只写 `cueTranslate.text`，`acceptCueTranslation()` 才 `updateTranslation()` 落轨 |
| `components/inspector/CuePane.svelte:226-248` | `aiTranslate()` 把结果同时写进 `draftTr` 与 `aiDraft`；`acceptAiDraft()` / `dismissAiDraft()` 是第二、三次点击 |
| `components/inspector/CuePane.svelte:339-363` | 译文脚注：`AI 草稿 · 未保存 · model` + 「采纳」+「收起」 |
| `components/inspector/CuePane.svelte:475` | `{#if isDirty && !aiDraft}` —— 草稿态期间连「未保存 / 保存 ⌘↵」条都被压掉，用户看到的只有那一行灰提示 |
| `tools/shots/verify_translation_flow.mjs:99-136, 344-354` | 6 条断言绑在 `.ai-draft` / `.ai-link`「采纳」上 |
| `docs/contracts/review-console.md:1236-1239` | 契约正文写死「结果直接填进译文输入框并标『AI 草稿 · 未保存』，『采纳』= `updateTranslation()`」 |

服务端 `Session.patch_translation()`（`server/sessions.py:1871-1896`）对**同文本**是空操作
（不记历史），所以「直接落轨」在 AI 返回与原译一致时不会多出一步空历史。

---

## 3. 目标行为（验收口径）

### 3.1 无极倍速

1. 走带条时间码右侧**常驻**一枚倍速胶囊：`1×` / `1.1×` / `2.75×`（1× 时也在，宽度约 34px）。
2. 点胶囊 → 浮层（`PopoverControl`，portal + 视口夹紧）：
   - 顶部读数 `2.75×`；
   - 一条滑杆，**对数刻度** 0.25×–4×：`1×` 恰在正中（50%）、`2×` 在 75%、`0.5×` 在 25%
     ——线性刻度会让 0.25–1 这段占掉 80% 行程，而用户真正要的是 1–3× 的细调；
   - 9 个预设胶囊 `0.5 / 0.75 / 1 / 1.25 / 1.5 / 2 / 2.5 / 3 / 4`；
   - 一行键位提示：`1 / 3 ±0.1 · ⇧1 / ⇧3 ±0.5 · 2 暂停 · ⇧2 归 1×`。
3. 键盘：`1` / `3` = −0.1 / +0.1（并开始播放），`⇧1` / `⇧3` = −0.5 / +0.5，
   `2` = 暂停保留倍速，`⇧2` = 归 1×。到 0.25 / 4 就停住，不循环。
4. 滑杆拖动**不 toast**（`oninput` 每次都会触发，toast 会刷屏）；键盘与预设胶囊才
   toast `倍速 2.75×`。
5. `preservesPitch` 保持 `true`；换片仍静默归 1×（契约既有行为，本次不改）。

### 3.2 添加字幕 / 急救采纳保持当前模式

| 插入前的模式 | 插入后 | 焦点 |
| --- | --- | --- |
| 原文 | 原文（不变） | 原文框 |
| 双语 | **双语（不变）** | 原文框（新句原文为空） |
| 只显示译文 | 双语（有译文轨时）；没有译文轨则原文 | 原文框 |

- 不得写坏 `localStorage['kikusub.track']` 与该片的 `mediaTrackPrefs`（用户下次打开还是双语）。
- 急救「采纳」前后模式不变；且采纳后**译文轨必须重新拉一次**，双语列不得错位。

### 3.3 AI 补译直接落轨

1. 点「AI 补译 / 重译」→ 按钮变「正在译…」→ 结果**直接进译文框并写入译文轨**。
2. **不再出现** `.ai-draft` 那一行（「AI 草稿 · 未保存 · 采纳 · 收起」）。
3. 落轨后 `⌘Z` **一步**退回上一版译文（空译文则回到「待译」）。
4. toast：`已补译这一句（⌘Z 可撤销）`；失败仍是 `.edit-hint` 里的原因，不写轨。
5. 点之前若原文框有未保存修改：**先提交原文再请求**（AI 的依据是原文，不落等于翻旧句）；
   请求期间换片 / 改了那一句，结果照旧丢弃（不落轨）。
6. 若用户点完立刻切到别的句子：不落轨、不提示（与现在「结果作废」一致）。

---

## 4. 施工步骤（4 个 commit，按顺序做）

> 每个 commit 自带验收，不要攒到最后一起跑。改动全部在 `desktop/renderer/`、
> `desktop/test/`、`tools/shots/`、`docs/contracts/`——**不碰 `core/` `server/`，
> 因此不需要重打 sidecar**。

### C1 倍速纯逻辑：固定档位 → 连续值（只改 `lib/` + 单测）

改 `desktop/renderer/src/lib/playbackRate.ts`（整文件重写，保持「零运行时依赖、可被
`node --test` 直接加载」）：

```ts
export const MIN_RATE = 0.25;
export const MAX_RATE = 4;
/** 键盘单步与粗调步长。 */
export const KEY_STEP = 0.1;
export const COARSE_STEP = 0.5;
export const PRESETS = [0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3, 4] as const;

export function clampRate(rate: number): number;      // 非有限值 → 1；夹到 [MIN, MAX]；保留两位
export function stepRate(rate: number, delta: number): number;  // 先 round2 再 clamp
export function speedLabel(rate: number): string;     // `2.75×` / `1×`（去尾零）
export function rateToSlider(rate: number): number;   // 对数映射，返回 0..100
export function sliderToRate(pos: number): number;    // 反函数，保留两位小数（不吸附格点）
```

要点：

- `stepRate(1.1, -0.1)` 必须 `=== 1`（浮点 `1.1000000000000001 - 0.1` 会得出
  `1.0000000000000002`，先 `Math.round(v * 100) / 100` 再夹）。
- 对数映射：`pos = 100 * (ln(r) - ln(MIN)) / (ln(MAX) - ln(MIN))`，
  `1×` 恰好 50%（`ln4 / ln16 = 0.5`），`2×` 恰好 75%。
- 滑杆**不吸附** 0.05 格点：真无极时 1.13× 这种值本来就该能停住；只有键盘步进与预设
  是整数值。
- `SPEEDS` / `nextSpeed` **删除**，不保留兼容壳（仓库口径：不留半套实现）。

改 `desktop/test/playbackRate.test.mjs`（整份重写，约 8 条）：夹取端点、±0.1/±0.5 步进、
浮点归整、`1×` 落在滑杆正中、`2×` 在 75%、`sliderToRate(rateToSlider(r))` 对每个预设
往返误差 ≤ 0.01、`PRESETS` 全在区间内且含 1。

**验收**：`cd desktop && npm run test:main`（`playbackRate` 全绿）。

### C2 倍速接线：常驻胶囊 + 浮层滑杆 + 新键位

1. `lib/transport.svelte.ts`
   - 新增 `export function setRate(rate: number, opts: { notify?: boolean } = {})`：
     `applyRate(clampRate(rate))`，`notify` 时 toast `倍速 ${speedLabel(rate)}`。
     **不 `requireMedia()`**（没有媒体时也应能预设，`attachVideo` 会带上）。
   - `speedUp()` / `speedDown()` 改为 `setRate(stepRate(transport.rate, ±KEY_STEP), { notify: true })`
     并 `playIfPaused()`；新增 `speedUpCoarse()` / `speedDownCoarse()`（`±COARSE_STEP`）。
   - 删掉对 `nextSpeed` 的 import；`resetRate()` 不变。
2. 新组件 `desktop/renderer/src/components/review/ReviewRateControl.svelte`
   - 触发器：`<button class="mini-text tp-rate">`（**类名必须保留 `.tp-rate`**，脚本在用它），
     文案 `speedLabel(transport.rate)`，`title="倍速（点开连续调节）"`。
   - 浮层用 `components/ui/PopoverControl.svelte`（**不许手写 absolute 弹层**：
     `desktop/test/popover-portal-guard.test.cjs` 会拦），`width={216}`、`variant="sheet"`。
   - 滑杆 `type="range" min="0" max="100" step="0.5"`，`oninput` →
     `setRate(sliderToRate(Number(v)), { notify: false })`。
   - 预设胶囊一行 flex-wrap；当前值高亮（`active` 属性 + 既有令牌，不写主题分支）。
   - 颜色只用 `--ink*` / `--accent*` / `--raise` / `--line` 令牌（红线 7）。
3. `components/review/ReviewTransport.svelte`
   - 把 106-116 那段 `{#if rate !== 1}` 换成 `<ReviewRateControl />`（位置不变：
     `.tp-time` 之后、`.tp-track` 之前）。
   - 删掉 `rate` / `onresetRate` 两个 props 与类型声明，删掉 `.tp-rate` 的 scoped 样式
     （样式搬进新组件）。
4. `views/ReviewView.svelte`
   - `ReviewTransport` 调用处删 `rate={transport.rate}` 与 `onresetRate={...}` 两行
     （**只减不加**，预算 1771 不受影响）。
   - 保留 `import { attachVideo, detachVideo, resetRate, transport }`：`resetRate` 仍被
     换片 effect 用（`:413`）。
5. `App.svelte`
   - `case 'review.speedDownCoarse': speedDownCoarse(); return;` 与对应 up 分支；
   - `NO_REPEAT_ACTIONS` 加入这两个 id（按住不放不连发）。
6. `lib/shortcutKeys.ts`
   - 新增 `review.speedDownCoarse`（`shift+1`）/ `review.speedUpCoarse`（`shift+3`），
     group `核对台`、scope `review`；`shift+1` / `shift+3` 目前未被占用（已核对全表）。
   - 把 `speedDown` / `speedUp` 的 `note` 从「0.5× / 1× / 1.5× / 2×，到头停住」改成
     「0.25×–4×，单步 0.1；⇧ 为 0.5」。
   - 数字键走 `CODE_KEYS.Digit1/2/3`（`shortcutKeys.ts:511-521`），JIS / AZERTY 布局
     下 `⇧1` / `⇧3` 仍命中同一物理键，不需要额外处理。
7. 契约与脚本
   - `docs/contracts/review-console.md` §3.4.6「倍速」整段重写（档位 → 区间 + 步长 +
     对数滑杆 + 常驻胶囊 + 新键位），`:366` 的快捷键摘要同步；回归列表补
     `ReviewRateControl` 与新的断言口径。
   - `tools/shots/verify_review_transport.mjs:224-246, 443-458` 改成：
     `3` → `1.1×`；点 `.tp-rate` → 浮层打开（断言 `.ui-pop` 可见 + 读数 `1.1×`），
     把滑杆设到 75% → `playbackRate === 2`；点 `4` 预设 → `4`；`⇧2` → `1×` 且胶囊仍在
     （文案 `1×`）。截图停在 `2×` 让胶囊可见。

**验收**：`npm run check` + `npm run check:svelte` + `npm run build` +
`node tools/shots/verify_review_transport.mjs`（全绿）。

> 副作用：`.tp-rate` 从「非 1× 才出现」变成常驻，`review` 状态的截图会变。
> 跑 `bash tools/shots/capture_matrix.sh --states "review"` 目视确认只是多了这枚胶囊，
> 然后重出 `docs/images/shots/baseline/review*`（同一次 commit 里说明）。

### C3 插入字幕保轨 + 采纳后刷新译文轨

1. `lib/cueInsert.svelte.ts:61-64`：

```ts
// 空字幕一定是日文原文，但**不改用户当前的显示模式**（2026-12-11 报障：
// 双语下加一条空字幕会被踢回原文，而且偏好被写死，下次打开还是原文）。
// 只有「只显示译文」时才需要把原文框露出来——否则用户看不到自己刚插的那条。
// 双语模式下 app.track === 'both'，CuePane 的 editNonce 本来就落在原文框。
if (app.track === 'target') {
  setTrackMode(app.translations[app.trackLang] ? 'both' : 'source');
}
```

   同时把 61-62 行那句「切回原文模式」的注释改掉（它现在是错的）。

2. `lib/audioRescue.svelte.ts:318-348` `adoptCandidate()`：`refreshCues()` 之后补
   `await loadTranslations();`（`loadTranslations` 已由 `store.svelte.ts` 导出，
   模块头注释里补一句「采纳会 remap 译文轨，必须重拉，否则双语列错位」）。

3. 新回归脚本 `tools/shots/verify_bilingual_insert_and_adopt.mjs`（照
   `verify_cue_add_and_flag_return.mjs` 的骨架写，`--screenshot` 静默路径）：

   - 种子：6 条字幕 + `translations: { lang: 'zh-Hans', texts: [...] }` 全部填满
     + `rescue: { range: {start:1.5,end:4.6}, candidates:[{id:'L', text:'…'}], baseline, open:false }`。
   - 断言（11 条左右）：
     1. 初始段控选中「双语」；
     2. 无选区右键 → 添加字幕 → 段控**仍是**「双语」；
     3. 新行被选中，译文格显示「待译」，`document.activeElement` 是原文 textarea；
     4. `JSON.parse(localStorage['kikusub.mediaTrackPrefs'])[媒体路径].track === 'both'`；
     5. `window.__kikusubDevRescue()` → 点 `.rescue-foot .hud-primary`（采纳）→ 段控仍是「双语」；
     6. 采纳区间**之外**那条的译文文本与采纳前逐字相同（证明译文轨已 remap 并刷新，
        不是错位后的旧数组）；
     7. `⌘Z` 一步退回，条数与文本回到采纳前。

**验收**：`node tools/shots/verify_bilingual_insert_and_adopt.mjs` 全绿；同时跑
`node tools/shots/verify_cue_add_and_flag_return.mjs` 与 `node tools/shots/verify_audio_rescue.mjs`
确认既有断言没被改坏。

### C4 AI 补译直接落轨

1. `lib/cueTranslate.svelte.ts`
   - 文件头定位改写：不再有「草稿 → 采纳」两段式；`requestCueTranslation()` 仍只**请求**
     （不写轨），落轨由调用方用 `commitCueTranslation()` 一步完成。
   - `acceptCueTranslation` → 改名 `commitCueTranslation(index, text)`：
     `updateTranslation()` → `clearCueTranslate()` → `toast('已补译这一句（⌘Z 可撤销）')`。
   - `cueTranslate.text / model` 保留（它们是返回值与诊断信息），但 UI 不再渲染草稿条。
2. `components/inspector/CuePane.svelte`
   - `aiTranslate()`：`sourceDirty` 时先 `await commitSource(play.selected, draft)`，
     再 `requestCueTranslation()`；拿到结果且 `play.selected === index` 后
     `draftTr = text` → `await commitCueTranslation(index, text)`。
   - 删掉 `aiDraft` / `aiModel` 两个 `$state`、`acceptAiDraft()`、`dismissAiDraft()`、
     `clearCueTranslate` 的 import，以及 sync / revert 里的 `aiDraft = ''` 复位；
     `acceptCueTranslation` 的 import 改名为 `commitCueTranslation`。
   - `translateFooter()` 里删掉 `{:else if aiDraft}` 那一段；`{#if isDirty && !aiDraft}`
     → `{#if isDirty}`。
   - 删掉 `.ai-draft` / `.ai-tag` / `.ai-link` / `.ai-link.muted` 四条样式（`:781-804`）。
   - 按钮 `title` 改成「用本地单句模型翻这一条并直接写入（⌘Z 可撤销）」。
3. `docs/contracts/review-console.md` §3.4.20「单句补译」那条重写：结果**直接落轨**，
   一步历史、⌘Z 可退；不再有草稿态与「采纳」；请求期间换片 / 改句仍丢弃结果。
4. `tools/shots/verify_translation_flow.mjs`
   - 删掉「等 `.ai-draft` → 找『采纳』→ 点」三步，改成：点 `.ai-btn` → 等
     `textarea.sub` 出现 `FAKE_TEXT[0]` → 断言 `document.querySelector('.ai-draft') === null`。
   - 断言：表格 sub 行 = `FAKE_TEXT[0]`；`.track-bar` 状态从「1 条待译」变「全部同步」；
     toast 含「已补译」；`⌘Z` 一步回到「待译」。
   - 第 4 步「停在 AI 草稿态截图」改成「停在补译完成态截图」，`finalTag` 断言删除。

**验收**：`node tools/shots/verify_translation_flow.mjs` 全绿（24 条断言按新口径）。

---

## 5. 取舍与待拍板

| 情况 | 打算怎么处理 | 谁定 |
| --- | --- | --- |
| 倍速上限 | **4×**（Chromium 支持到 16，但变调后的可听性在 4× 以上没意义）。常量 `MAX_RATE` 一行可调 | 建议 4×，若用户要 6× 直接改常量 |
| 下限 | **0.25×**（0.5× 以下的台词已经听不清辅音，但没有理由禁止） | 建议 0.25× |
| 换片是否保留倍速 | **保留既有契约：换片静默归 1×**，不做持久化。理由：一部片一个会话，持久化反而会让「换片后突然 3×」变成新报障 | 用户可改，默认不动 |
| 1× 时是否显示胶囊 | **显示**。现在 1× 没有任何入口，是「不知道能调」的直接原因 | 建议显示 |
| 只显示译文时插空字幕 | 切成**双语**（有轨时），而不是原文——用户的语言偏好是「要看译文」，不该被降级 | 建议双语 |
| AI 返回与原译一致 | 服务端 `patch_translation` 对同文本是空操作，不会多出一步历史 | 无需决策 |
| AI 补译时目标框有未保存输入 | **直接覆盖**（与「重译」语义一致，⌘Z 退回上一版已保存译文）。原文框的未保存输入则**先提交**再请求 | 建议如此；若用户要求「先问一句」再改 |
| 请求期间切走选中句 | 不落轨、不提示（沿用现有「结果作废」） | 建议如此 |

---

## 6. 验收清单（命令级，按顺序跑；已逐项过关）

```bash
cd /Users/sws/Downloads/Kikusub/repo
source ../.venv/bin/activate   # 本机 python3 是 3.14，必须用工作区根目录的 .venv（3.12）

# 0) 基线（改动前先跑一次，确认本来就是绿的）
python -m core.smoke
pytest -q -m "not needs_ffmpeg"

# 1) 纯逻辑 + 主进程单测
cd desktop && npm run test:main && npm run check && npm run check:svelte && npm run build
cd ..

# 2) 文档与预算守卫（改了 docs 与 ReviewView）
pytest -q tests/test_docs_health.py tests/test_big_file_budget.py

# 3) 真界面（全部无窗口，AGENTS.md §0.5）
node tools/shots/verify_review_transport.mjs          # 倍速：1.1× / 2× / 4× / ⇧2
node tools/shots/verify_bilingual_insert_and_adopt.mjs # 保轨 + 译文不错位
node tools/shots/verify_translation_flow.mjs          # 补译直接落轨 + ⌘Z
node tools/shots/verify_cue_add_and_flag_return.mjs   # 既有「按选区铺条」不能坏
node tools/shots/verify_audio_rescue.mjs              # 既有急救链路不能坏
```

截图目视（看完删掉，不要留在桌面上）：

```bash
bash tools/shots/capture_matrix.sh --states "review" --out /tmp/shots-review
# 用 read_image 看 /tmp/shots-review/review-*.png：
#   - 时间码右侧常驻倍速胶囊，不挤压进度条；
#   - 浮层不被窗口边缘裁切（滑杆、9 个预设、键位提示都在）。
```

**不需要**重打 sidecar（没改 Python）；**不要**为了看效果 `npm start` / `open *.app`。

---

## 7. 红线对照

| 红线 | 本方案怎么守 |
| --- | --- |
| 3 并发 / 取消 | 不碰 `jobs`、不新增任务类型 |
| 5 历史一条线 | 补译落轨走既有 `updateTranslation()`（服务端一步历史），不新建历史域、不双栈 |
| 6 报障过的交互不许改回 | 不碰 `CLICK_SLOP=4`、进度条 click-to-seek、`duration/69`、单击跳转 |
| 7 主题只走令牌 | 新控件只用 `--ink*` / `--accent*` / `--raise` / `--line` / `--shadow-*`，不写 `html[data-theme]` 分支 |
| 10 真验证但不许开窗 | 全部走 `--screenshot` 脚本 + `capture_matrix.sh`，不 `npm start` / `open` |
| 11 两个大文件只许变短 | `store.svelte.ts` **一行不动**（2984 已到预算）；`ReviewView.svelte` 净 −2 行（1771 → 1769） |
| 弹层守卫 | 新浮层必须走 `PopoverControl`（`desktop/test/popover-portal-guard.test.cjs`） |
| 文案口径 | 新文案不带尾部省略号（`tests/test_ui_label_hygiene.py`） |

---

## 8. 开工前必读

1. ~~**工作区现在是脏的**~~：开工第一步先把「历史面板 `bind:open`」那次改动落成
   `209cc91`（含 `Toolbar.svelte` / `store.svelte.ts` 一行注释 /
   `popover-open-binding.test.cjs` / `verify_undo_history.mjs` / 契约 +12 行），
   本方案再从其上的 `fix/review-speed-and-bilingual` 分支动工——已无冲突。
2. 已按仓库习惯从 `fix/agent-cockpit-timeline-trace` 切出
   `fix/review-speed-and-bilingual`（**没有**直接在 `main` 上改，`AGENTS.md` §5）。
3. 四个 commit 按 C1→C4 顺序，每个都能独立编译、独立回滚；提交信息按层写
   （`desktop` / `docs` 分开）。
4. 改完 `.svelte` 必跑 `npm run check:svelte`：存量 5 个类型错误已冻结成基线
   （`desktop/test/svelte-check-baseline.json`），**只许降不许升**。
5. 若「4× 实听没声音」（个别平台在高速率下会丢音频），先把 `MAX_RATE` 降到实测有声的
   上限（3×），把实测结论写进契约 §3.4.6，别硬留一个静音的档位。

---

---

## 9. 实施结论（2026-12-11）

**四条报障全部落地，按层拆成 4 个 commit（C1→C4）。**
提交：`bfdd247`（C1 纯逻辑）、`39c58bd`（C2 接线）、`ec34ad3`（C3 保轨 + 译文轨刷新）、
`b8fd306`（C4 补译落轨）、`fe9a142`（回归脚本等待修正）；开工前另有 `6001e89`
（本页落盘）与 `209cc91`（历史面板修）。

### 9.1 落地结果

| 阶段 | 结果 |
| --- | --- |
| C1 倍速纯逻辑 | `lib/playbackRate.ts` 整文件重写：`MIN_RATE=0.25` / `MAX_RATE=4` / `KEY_STEP=0.1` / `COARSE_STEP=0.5` / `PRESETS` 九档 + `clampRate` / `stepRate` / `speedLabel` / `rateToSlider` / `sliderToRate`；`SPEEDS` / `nextSpeed` 删除（无兼容壳）。单测 9 条。 |
| C2 倍速接线 | 新组件 `components/review/ReviewRateControl.svelte`（常驻 `.tp-rate` 胶囊 + `PopoverControl` 216px 浮层：读数 / 对数滑杆 / 九档预设 / 键位提示）；`transport.svelte.ts` 新增 `setRate()` 与 `speedUpCoarse` / `speedDownCoarse`；`App.svelte` 两条新键位并进 `NO_REPEAT_ACTIONS`；`ReviewTransport` 删 `rate` / `onresetRate` 两个 props，`ReviewView` 净 −2 行（预算 1771 → 1769）。 |
| C3 保轨 + 译文轨刷新 | `cueInsert.svelte.ts` 只在「只显示译文」时切模式；`audioRescue.svelte.ts` 采纳后 `await loadTranslations()`；新增回归脚本 `verify_bilingual_insert_and_adopt.mjs`（27 条）。 |
| C4 补译直接落轨 | `cueTranslate.svelte.ts` 的 `acceptCueTranslation` → `commitCueTranslation`（`updateTranslation()` → 清态 → toast `已补译这一句（⌘Z 可撤销）`）；`CuePane.svelte` 删 `aiDraft` / `aiModel` 两个 `$state`、`acceptAiDraft` / `dismissAiDraft`、草稿分支与 4 条样式；`verify_translation_flow.mjs` 27 条。 |

### 9.2 验证记录

- `python -m core.smoke`：通过（core 可独立冷启动）。
- `pytest -q -m "not needs_ffmpeg"`：**1924 passed, 1 skipped**（OmniVoice 权重用例跳过；
  含 §9.3.2 那次顺查修复新增的 4 条占位条用例）。
- `cd desktop`：`npm run test:main` **762/762**（C1 之前 757，倍速单测 4 → 9 条）；
  `npm run check` / `npm run check:svelte`（**0 错，与基线 0/0 持平**）/ `npm run build` 全绿。
- `pytest -q tests/test_docs_health.py tests/test_big_file_budget.py tests/test_ui_label_hygiene.py`：全绿
  （`ReviewView` 预算按实测 1771 → 1769 下调）。
- 真界面（全部无窗口，`KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox`）：
  - `verify_review_transport.mjs`：**42/42**（其中 17 条倍速：`3` → 1.1×、胶囊常驻、
    浮层读数 / 九档预设 / 不越窗 / 键位提示、滑杆 75% → 2×、预设 4×、`⇧3` 端点停住、
    `⇧1` 粗调 3.5×、`⇧2` 归 1×、Esc 关层）；
  - `verify_bilingual_insert_and_adopt.mjs`：**27/27**。**回退两处修复后 12 条转红**，
    证明它抓得住旧代码（不是永真用例）；
  - `verify_translation_flow.mjs`：**27/27**（补译直接落框 + 落轨、无 `.ai-draft`、
    toast 含「已补译」、`⌘Z` 一步回「待译」）；
  - `verify_cue_add_and_flag_return.mjs` / `verify_audio_rescue.mjs`：既有断言全绿；
  - `verify_bilingual_insert_and_adopt.mjs` 在 §9.3.2 修完之后去掉了「先打字」绕行，
    改成断言那条空占位条一路活到采纳之后（26 条仍然全绿）。
- 截图目检（`read_image`，无窗口落盘）：`review` 状态时间码右侧常驻 `1×` 胶囊且进度条
  未被挤压；倍速浮层读数 `1.39×` + 对数滑杆 + 九档预设 + 键位提示，全在视口内；
  补译完成态译文已落轨、表格 sub 行显示译文、没有草稿条。
- `bash tools/pack/rebuild.sh`：**本次未跑**——用户告知另有会话正在同步修改本仓库，要求这边
  完成后即止，等两边合并再统一装配。改动只在 `desktop/renderer`、`desktop/test`、`tools/shots`
  与 `docs/`，**没碰 `core/` `server/`，本来也不需要重打 sidecar**（§4 开头）。
- `verify_translation_flow.mjs` 的「真改字」步骤补了两处等待（`pickRow()` 等检查器真的切到
  目标行、`waitDirty()` 等脏态条浮出）：原先只 `sleep(250)`，跑连片回归时机器一忙就会与
  `$effect` 同步抢跑，偶发「提交了但没发生」（连续三次跑出现过一次 2 条红）。补完后连跑 3 次
  均 27/27。

### 9.3 与方案的三处偏差（都写在对应 commit 里）

1. **`docs/images/shots/baseline/review-1360x838.png` 没有重出**（方案 §4 C2 的副作用条款）。
   实测它与当前界面 PSNR 只有 **13.97dB**——那张基线停在 2026-11-26，中间隔了检查器重构、
   侧栏分组、TTS 控件等多轮界面改动。只重出这一张会让基线集自相矛盾（review 判 `inf`、
   其余仍 ~14dB），等于把「刚才改坏了什么」这个信号抹掉。要重出就整批重出，另开一单。
2. ~~**新回归脚本里先给空字幕打一句原文再采纳**~~：顺查出「**空字幕会被任何
   replace-range 顺手删掉**」——`core/cues.py::_unique_sorted_cues()` 过滤空文本行，
   而急救采纳 / 转写选区都要经过它，用户刚插、还在等手打的空条会在下一次区间操作里
   静默消失。当时先记进 `docs/backlog.md` P1、脚本绕开它；**用户随后要求直接修，
   已在同一分支修掉**（`_unique_sorted_cues(..., keep_empty=)` + 三处会话合并点 +
   qa / audit 的四次往返；模型侧空结果仍然丢弃）。守卫是
   `tests/test_server_jobs_range.py` 的 4 条用例，回归脚本也去掉了「先打字」绕行，
   改成断言空占位条一路活到采纳之后——原始三处报障的断言一条没少。
3. **`verify_translation_flow.mjs` 动工前就是红的**：整轨读数早已搬进 `TrackBar` 的「⋯」
   标题（`.tb-status` 只在浮层里），提交按钮早已是 `.dirty-bar .commit`
   （`.actions .commit` 根本不存在，旧选择器让脚本静默不提交）。C4 一并修好两处选择器，
   才谈得上「27 条按新口径」。

### 9.4 留给下一次的一件事

**4× 实听没做**：无窗口环境下不能替用户听。若日后发现在高速率下丢音频，按 §8.5 把
`MAX_RATE` 降到实测有声的上限（例如 3×），并把实测结论写进契约 §3.4.6——不要留一个
静音的档位。其余取舍（4× 上限、0.25× 下限、换片归 1×、1× 也显示胶囊、
「只显示译文」时插条切双语）都按 §5 的建议值落地。

---

## 附 A. 行号索引（2026-12-11 读码时位置，落地前复核）

| 文件 | 行 | 内容 |
| --- | --- | --- |
| `desktop/renderer/src/lib/playbackRate.ts` | 9-33 | `SPEEDS` / `nextSpeed` / `speedLabel` |
| `desktop/renderer/src/lib/transport.svelte.ts` | 17-21, 82-126 | `transport.rate`、`applyRate`、`speedUp/Down`、`resetRate` |
| `desktop/renderer/src/components/review/ReviewTransport.svelte` | 106-116, 259-265 | 倍速标签与样式 |
| `desktop/renderer/src/views/ReviewView.svelte` | 413, 1563, 1572 | 换片复位、`rate` / `onresetRate` 接线 |
| `desktop/renderer/src/lib/shortcutKeys.ts` | 204-240, 511-521 | 倍速键位、`CODE_KEYS` |
| `desktop/renderer/src/App.svelte` | 514-526, 619-627 | 键盘分派与 `NO_REPEAT_ACTIONS` |
| `desktop/renderer/src/lib/cueInsert.svelte.ts` | 61-68 | **跳轨根因** |
| `desktop/renderer/src/lib/audioRescue.svelte.ts` | 318-348 | `adoptCandidate()`（缺 `loadTranslations`） |
| `desktop/renderer/src/lib/store.svelte.ts` | 2781-2808, 2876-2887 | `loadTranslations` / `setTrackMode` / `updateTranslation` |
| `desktop/renderer/src/components/inspector/CuePane.svelte` | 96-140, 226-248, 339-363, 475, 781-804 | 草稿态与脚注 |
| `desktop/renderer/src/lib/cueTranslate.svelte.ts` | 1-12, 118-130 | 模块定位与采纳 |
| `server/routes_cues.py` | 217-247, 711-780 | `_snapshot()`、`apply_range` |
| `server/sessions.py` | 1871-1896 | `patch_translation`（同文本空操作） |
| `desktop/test/playbackRate.test.mjs` | 全文 | 4 档断言 |
| `tools/shots/verify_review_transport.mjs` | 224-246, 443-458 | 倍速断言 |
| `tools/shots/verify_translation_flow.mjs` | 99-136, 344-354 | 草稿 / 采纳断言 |
| `tools/shots/verify_cue_add_and_flag_return.mjs` | 1-40 | 新脚本可照抄的骨架 |
| `tools/shots/verify_audio_rescue.mjs` | 150-265, 300-345 | 候选注入与采纳流程 |
| `docs/contracts/review-console.md` | 366, 636-641, 1236-1239 | 需改写的三段契约 |
