# 核对台契约 · 编辑、撤销与文本整理

> 本文件是 [review-console.md](../review-console.md) 的子契约：先读索引里的 §0 不可退让交互事实。
> 小节编号（`§3.4.x`）是稳定 ID，不许改号。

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
- **删句后当前句 = 顶上来的下一句，右侧检查器不许消失**（2026-12-14 二次修复）。旧实现删完把
  `play.selected` 设成 `-1`，`CuePane` 因此把整栏编辑区卸载成一张「这一条已删除」白卡；撤销 /
  重做 / 历史跳转只夹上界不夹下界，`⌘Z` 找回来也恢复不了。现在删除成功后 `play.selected`
  落到 `Math.min(anchor, count-1)`（删光才 `-1`），`lastRevealed = -1` 并 bump `selectNonce`；
  `undo` / `redo` / `jumpCueHistory` 统一走 `clampSelectedIndex()`（`lib/selection.ts`）。
- **删除后的 `↓` / `↑` 锚点**（2026-12-14 用户报障）：`stepIndexAfterDelete()` 决定落点
  （`↓` → `min(anchor, count-1)`，`↑` → `max(0, anchor-1)`），锚点跨「字幕表版本 +
  译文轨版本」记录（`lib/reviewDelete.ts::markCueDeleted(at, cuesRev, trRev)`）；
  `takeDeleteAnchor()` 只要两版本都没变就消费一次并返回（**不再要求 `selected < 0`**），
  任一版本变化（改了 C 的原文 / 译文）或显式选句（`clearDeleteAnchor()`）即作废。
  效果：删 B 后右侧立刻显示 C；紧接着按 `↓` 仍落到 C（不跳过），编辑 C 后再按 `↓` 落 D。
  检查器的垃圾桶按钮不再自己删，走 `ReviewView.deleteSelectedNow()` 同一路径。
  回归：`desktop/test/selection.test.mjs`（含 `reviewDelete` 锚点用例）。
- **检查器内防误删**：物理 `Backspace / Delete` 与默认 `Enter`（`review.deleteCue`）在
  `.inspector` / `[data-inspector]` 内与按钮焦点上不触发删句（`lib/reviewFocus.ts::isInsideInspector`）；
  左侧波形 / 字幕表的 `Enter` / `Backspace` 肌肉记忆不受影响。删句失败（`deleteCue` 返回
  false / 批量 removed=0）不得清空选中。
- **译文提交防重入**：`CuePane.commitTarget()` 按 `lang:cueId:text` 锁住同毫秒的
  `flushCueDraftForCanvas` + `onblur` 双 PATCH（与 `commitSource` 同一模式），一次编辑只压一步历史。
  回归：`desktop/test/reviewFocus.test.mjs` + `selection.test.mjs`。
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
  接口契约在 [ai-proposal.md](../ai-proposal.md) §3.7.2。
- **回归**：`tools/shots/verify_bilingual_insert_and_adopt.mjs`（双语偏写入档、右键添加空字幕不改模式、
  焦点落在原文框、采纳后段控与偏好不变、区间外译文逐字不变、⌘Z 一步退回）、
  `tools/shots/verify_translation_flow.mjs`（两种计数、待译行、标点不过期、真改字过期、补译直接落框
  并落轨、无 `.ai-draft`、toast 文案、⌘Z 一步回到待译、请求材料含邻居译文；假模型跑在独立进程里，
  不需要 LM Studio）、`desktop/test/translation-status.test.mjs`、
  `desktop/test/translation-base.test.mjs`、`tests/test_i18n.py`、
  `tests/test_server_translations.py`、`tests/test_server_jobs_range.py`、
  `tests/test_ai_translate_cue.py`、`tests/test_server_ai.py`。

---

