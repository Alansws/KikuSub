# 静默截图矩阵

改样式/布局时的验收工具：一次截下关键界面，再和基线做像素比对。**编译通过 ≠ 没改坏。**

底层用的是主进程自带的 `--screenshot`（透明窗口 + `capturePage` + `app.exit`），
**桌面上什么都不出现**、可以后台跑，也不参与启动失败计数（见 `desktop/main/launchguard.cjs`）。

## 只想看一眼界面？用 `tools/dev/shot.sh`

这个目录是**矩阵/基线**工具（一次 12 屏 + PSNR 比对，77s）。日常「改完看一眼」不要用它，
也不要用 `rebuild.sh`（那是出包，199s）：

```bash
bash tools/dev/shot.sh /tmp/x.png              # 2.3s，开发态、无窗口、不出包
bash tools/dev/shot.sh /tmp/x.png --size 1440x960 --delay 3000
```

差别在 `main.cjs` 的 `pythonPath()`：未打包时直连 `.venv/bin/python -m server`，改了
`core/` `server/` 重启即生效，不需要重打 sidecar。详见
[contracts/verification-tiers.md](../../docs/contracts/verification-tiers.md) §3。

## 用法

```bash
# 1) 生成一套截图（默认到 docs/images/shots/current）
bash tools/shots/capture_matrix.sh

# 2) 换视口 / 指定状态 / 输出目录
bash tools/shots/capture_matrix.sh --out /tmp/shots --size 1440x960 --states "review settings"

# 3) 和基线比（PSNR；inf 或 >80dB 视为一致，<35dB 基本可判定改坏了）
bash tools/shots/capture_matrix.sh --compare docs/images/shots/baseline

# 4) 一次跑三套主题：文件名带 -light / -dark / -mincho 后缀
bash tools/shots/capture_matrix.sh --theme dark --states "polish reshape dual"

# 5) 重出 README 成品图（见下一节）
KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox bash tools/shots/capture_matrix.sh \
  --seed tools/shots/readme-seed.json --delay 12000 \
  --states "import transcribe review translate export settings"
```

沙箱或 CI 里 Electron 起不来时，用 `KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox` 追加启动参数；
脚本会为每张图使用独立的临时 `--user-data-dir`，不会落到用户的 Application Support。

`--theme` 的 `polish / reshape / dual` 拍的是**空态**。带字幕、B 版与提案的 AI 三页基线用
下一节的专用脚本。

状态名：`import` `transcribe` `review` `dual` `polish` `reshape` `translate` `export` `settings`
`prompts` `lexicon` `style`。

## 专项回归（改对应功能时跑）

| 脚本 | 守什么 |
| --- | --- |
| `verify_export_rate_control.mjs` | 导出码控两态：码控切换真的换控件、画质拖到 90 后规格卡与等效刻度（RF/CQ）跟着变、试算体积回填 `≈`、平均码率填 8000 变 `8.0 Mbps`、字幕配色两个色块不展开折叠也可见。 |
| `verify_dual_scope.mjs` | 双引擎复核的「对照范围」：多章节主稿 636 条 + 只有章节三的 B 220 条时默认聚焦章节三、统计只算本段、「用 B 替换当前范围」不伤前两章、⌘Z 一次退回。**片源必须长过最后一段**（脚本自带 3400s 的 1fps 占位片）。 |
| `verify_transcribe_clean.mjs` | 转写页不再有「灰底套白框」（`.others` / `.duo` 背景透明 + 1px 发丝线、下拉与胶囊单层）、页头入口有轮廓且对比度达标、整页无尾省略号。 |
| `verify_import_page.mjs` / `verify_ai_toolbar_controls.mjs` | 各自页面无尾省略号（全站口径的守卫是 `tests/test_ui_label_hygiene.py`）。 |
| `verify_cue_add_and_flag_return.mjs` | 「按选区添加字幕」（框选后右键，字幕条起止 = 选区两端；无选区才 0.8 秒）与「疑难筛选进出后回到原句」（含退出筛选后在波形上点同一条仍能跟随）。 |
| `verify_review_2026_11_27.mjs` | 时间轴体检（CPS/闪轴/死轴/碰撞/间隙、筛选、定位、一键贴齐 + ⌘Z）、校对断点（⌘B / ⇧⌘B / 表格行线 / 刻度记号 / 重开影片从边车恢复 / 导入页摘要）、中文标点宽空格（表格与叠字）、监看胶囊 title、波形 ⌘ 多选右键合并、拖动相邻防碰撞（左右端 + 整体平移，拖动中 == 落盘）。`--theme dark` 出暗色截图。 |

两个新脚本都接受 `KIKUSUB_UI_COMBOS` / `KIKUSUB_SCOPE_COMBOS`（`色板/明暗` 逗号分隔，
默认 `cobalt/light,rose-pine/light`），截图落在脚本打印的临时目录里。
`--seed` 指定种子（默认 `tools/shots/seed.json`；`--seed tools/shots/readme-seed.json` 是 README 成品图那份）。
**导入 / 转写 / 核对 / 翻译 / 导出这五个状态都用种子**：空态的转写与导出页只有一句「先导入媒体」，
对验收和 README 都没信息量。其余状态靠 `KIKUSUB_DEV_EVAL` 点侧栏切换，截到的是真实页面而不是空壳。

> 早期 `transcribe` 状态其实没有点侧栏，截出来是导入页——文件名一直在骗人。现在每个状态都显式点
> `.sb-item`（**按 `aria-label` 文案定位，不用下标**：2026-12-11 侧栏新增「个人词库（⌘9）」与
> 「风格校准」后下标整体错位过一轮）；导出页额外等 3 秒，让样式预览取回当前帧，否则会截到
> 「渲染中…」+ 纯色底。

## README 成品图

`docs/images/*.jpg` 由同一套无窗口路径生成，只是种子不同：

- `tools/shots/readme-seed.json`：12 条演示台词 + 一版中文译文 + 一份「另一引擎」结果，时间挪到
  《言叶之庭》约 2:00 的那座桥——不挪的话首帧是黑场，首屏截图会是一整块黑。
- **片源要给浏览器放得出来的容器**。原素材 `测试用_言叶之庭.mkv` 是 MKV + FLAC，Chromium 打不开，
  截出来顶栏会挂一枚「需代理」徽标；README 主图先无损转成 MP4 再拍：
  ```bash
  ffmpeg -i 测试用_言叶之庭.mkv -map 0:v:0 -map 0:a:0 -c:v copy -c:a aac -b:a 192k \
    -movflags +faststart /tmp/kikusub-readme-demo.mp4
  ```
- 主图 `review`、`transcribe`、`export` 用上面第 5 条命令，**加 `KIKUSUB_SHOT_MEDIA`
  指向转好的 MP4**；双引擎 / 润色 / 断句重排用
  `capture_ai_workbench.mjs --theme light --states "polish-dual,reshape-draft,dual" --size 1440x880`。
- **导出页要先把播放头挪到有台词的地方**，否则监看区是一整块黑：`KIKUSUB_DEV_EVAL` 里点完侧栏后
  取「可见的那个 `<video>`」（`getBoundingClientRect().width > 0`；核对台那个是 0×0 的隐藏节点）
  设 `currentTime` 再 `play()` 几百毫秒，截到的就是带叠字的画面。
- **翻译页用真实片源 + 真粘贴链路**，不要用 `capture_ai_workbench.mjs` 的 `translate-proposal`：
  那份夹具的模型名是 `fake-demo`、片源是 20 秒占位片。做法是点「粘贴结果」→ 把与本片时间轴
  对齐的中文 SRT 灌进 `.ui-sheet .paste-box` → 点「解析成建议」，等提示条自己消失（约 6 秒）再截。
- 设置页两张（引擎与模型 / AI 与技能折叠态）单独一个脚本——要等引擎注册表落地，否则会截到
  半透明骨架屏：`bash tools/shots/capture_settings_pages.sh docs/images/shots/baseline`
  （加 `KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox` 可在沙箱里跑）。
- 词库 / 风格校准两张（`lexicon.jpg` / `style.jpg`）用 `lexicon-seed-readme.json` 与
  `style-seed-readme.json`：结构与回归种子相同，只把词条换成普通影视对话——仓库首页不该出现
  成人向示例。**截图前先给顶部录入框填一句中性示例**（`KIKUSUB_DEV_EVAL` 里给 `input` 赋值并派发
  `input` 事件），否则占位符会带出产品里自带的示例词。
- **视口用 1440×880，不要 1440×900**：macOS 可视工作区扣掉菜单栏与 Dock 后通常只有 885pt，
  请求 900 会被系统压回 885，文件名却还写着 900——本项目踩过「文件名一直骗人」的亏。
  设置页脚本已把默认值改成 `1440x880`，可用 `KIKUSUB_SETTINGS_SHOT_SIZE` 覆盖。
- 落盘是 2× Retina PNG，转 JPG 用 `sips -Z 2000 -s format jpeg -s formatOptions 82`。

## AI 三页专用矩阵

润色 / 断句重排 / 双引擎复核的代表状态需要「有种子字幕 + 一份假提案 + 一份 B 版边车」；
`capture_matrix.sh` 只给 `review` 灌种子，所以这三页单独一个 Node 脚本：

```bash
# 默认三页 × 三主题 → docs/images/shots/current-ai
node tools/shots/capture_ai_workbench.mjs --out /tmp/ai-current

# 只跑青空深 / 只跑某几页
node tools/shots/capture_ai_workbench.mjs --out /tmp/ai-current --theme dark --states "polish-dual,dual"

# 沙箱 / CI
node tools/shots/capture_ai_workbench.mjs --out /tmp/ai-current --no-sandbox

# 采完直接和基线做 PSNR
node tools/shots/capture_ai_workbench.mjs --out /tmp/ai-current --compare docs/images/shots/baseline
```

状态：`polish-dual`（A 12 / B 9 / AI 终稿）、`polish-paste`（锁轴页展开粘贴框）、
`reshape-draft`（粘入 9 条新稿后的新旧对照）、`reshape-paste`（重排页展开粘贴框）、
`translate-proposal`（双语翻译已有译文提案）、`translate-paste`（翻译页展开粘贴框）、
`dual`（双引擎差异表）。输出名 `<state>-<theme>-<1360x838>.png`，与 `capture_matrix.sh` 一致。
夹具在系统临时目录生成，固定了提案与 B 版边车的时间戳，因此同一台机器上可逐像素复现。
`translate-proposal` / `translate-paste` 需要 `media.zh-Hans.ai-translate.json` 夹具（脚本自动生成）。

## 断句重排分段计划回归

用户报障过的交互（2026-11-15「覆盖两段后切单源再切回双源，4 段变 3 段」）有专门的行为回归：
501 条 A + 516 条 B，在真实界面里跑「切换源 / 覆盖两段 / ⌘Z 撤回 / 核对台删一条」，
断言段轨、勾选、失效横幅与出口按钮。

```bash
# 两个场景（flow：冻结与 ⌘Z 同步；stale：外部改动横幅）
node tools/shots/verify_reshape_flow.mjs

# 只跑一个场景
node tools/shots/verify_reshape_flow.mjs --scenario stale
```

同样走 `--screenshot` 静默路径（透明窗口 + `capturePage` + `app.exit`，桌面上不出现），
断言失败退出码非 0。契约口径见 `docs/contracts/ai-proposal.md` §3.7.6。

## 外壳几何与主题对比度（Phase 2）

核对台改过外壳之后，有三件事既有脚本看不到：**52px 收起态与系统红绿灯的安全区**、
**暗底监看舞台的比例与状态条**、**1px 分割线 / 状态条文字的对比度**。
红绿灯是原生绘制、DOM 读不到，所以脚本量的是渲染层能负责的那一半（开关必须移出左栏
且让出安全区、与三颗灯同一水平线、品牌图标与第一个导航项的位置）；对比度则按 CSS 令牌
**实算** WCAG 比值，不靠肉眼。

```bash
node tools/shots/verify_phase2_shell.mjs
# 沙箱 / CI：KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_phase2_shell.mjs
```

40 条断言，亮 / 暗两套主题 + 紧凑模式（880px 真实窄窗）各跑一遍，失败退出码非 0。收起态除了「开关必须移出左栏」，
还断言它与红绿灯的**横向净空 ≥16px、中线差 ≤1px**，以及顶部 40px 是一整块底色
（竖分割线从 y=40 起，不横穿红绿灯）。口径见
`docs/contracts/review-console.md` §3.4.13。

## 导入页结构回归（第二阶段 Batch 1）

导入页在第二阶段回到「大拖放区是唯一主视觉」：第一阶段那张「继续核对 ⌘3 / 换片…」卡与
12px 换片提示已整张删除，顺序恢复为 拖放区 → MKV/HEVC 代理说明 → 导出文件夹 → 最近打开。
这个脚本把口径冻成 15 条断言（**不点任何会开原生对话框的按钮**）：

```bash
node tools/shots/verify_import_page.mjs
# 沙箱 / CI：KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_import_page.mjs
```

断言的是：有片时拖放区仍是 760 宽（不被收窄）、`.resume` / `.drop-hint` 不存在、
三块顺序与分区标题、五个扩展名 chip、本页按钮无尾 `…`、列表 / 网格切换仍可用。
截图落在系统临时目录的 `kikusub-import-verify/import.png`。契约口径见
`docs/contracts/review-console.md` §3.4.28，批次记录见 `docs/frontend-refactor-2026-11.md` §8.10。

## AI 工作台控件可见性回归（第二阶段 Batch 2）

亮色 `--well-line` 曾是 `transparent`，而 `--well #F2F2F7` 与工具栏 `--paper #F5F5F7` 只差两个
色阶，于是所有 `<select>` / 数字框在灰底上隐身，只剩一枚三角。这个脚本**读计算样式**而不是
看截图，把整类问题冻住（亮 / 暗各 11 条）：

```bash
node tools/shots/verify_ai_toolbar_controls.mjs
# 沙箱 / CI：KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_ai_toolbar_controls.mjs
```

断言：`--well-line` alpha ≥0.10；`--font-cue` 以 Hiragino Sans 起头；`.aiw-page` / `.aiw-head`
与 `--canvas` 同色、`.aiw-cmd-row` 透明且只有 1px 发丝线；`.aiw-head` 里每个下拉 / 输入控件都
有 ≥1px、alpha ≥0.10 的边线（或与真实台面 ≥0.025 明度差）；纸白键同样有边线；下拉框与按钮
同为 28px；工具栏动作按钮无尾 `…`。批次记录见 `docs/frontend-refactor-2026-11.md` §8.11。

## 清理标点回归

用户报障过的两类行（2026-11-17「句中顿号被换成空格」「行尾省略号点了不动」）有专门的
行为回归：种子字幕里放上截图那几句 + 两个反例，在真实界面里打开「清理标点」浮层，断言
统计、三条 before→after、标红字符、两组口径（句中 / 省略号）切换、v2 偏好键。

```bash
node tools/shots/verify_punct_clean.mjs
# 沙箱 / CI：KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_punct_clean.mjs
```

截图落在 `/tmp/kikusub-punct-verify/punct-clean.png`。契约口径见
`docs/contracts/review-console.md` §3.4.4。

## 译文轨三态与单句补译回归

2026-11-25 用户报障的两件事：清理标点后译文区一堆「待更新」（其实内容没问题）、
局部转写补一句把整条译文轨删掉。脚本在真实界面里断言：待译 / 原文已改两种计数分开、
只改标点不过期、真改字才过期、待译行显示「待译」、AI 补译的草稿进输入框并能采纳、
请求材料只带前后几行原文 + 邻居已有译文。AI 那一跳指向脚本自己起的假模型
（独立进程），不需要 LM Studio 或网络。

```bash
node tools/shots/verify_translation_flow.mjs
# 沙箱 / CI：KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_translation_flow.mjs
```

截图落在系统临时目录的 `kikusub-translation-flow/translation-flow.png`。契约口径见
`docs/contracts/review-console.md` §3.4.20。

## 复制 / 粘贴字幕回归

气声句（吸って / 入って）从「偶尔转对的一条」复制到两个播放头位置，是 2026-11-17 的新流程。
脚本在真实界面里断言：检查器复制按钮与 `⌘⇧C` 都会先提交未失焦的草稿、粘贴后是 4 条 /
再粘 5 条、一次撤回回到 4 条、播放头与缩放不变、新句被选中。

```bash
node tools/shots/verify_cue_clipboard.mjs
# 沙箱 / CI：KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_cue_clipboard.mjs
```

截图落在系统临时目录的 `kikusub-cue-clipboard/cue-clipboard.png`（macOS 通常是
`$TMPDIR/kikusub-cue-clipboard/`）。契约口径见 `docs/contracts/review-console.md` §3.4.2。

## 核对台专业剪辑回归

`←/→` 逐帧、`⌘←/⌘→` 逐秒、`Q/E` 入出点、`W` 切割、`⇧Space` 试听、`N` 磁吸、
`⇧Z` 全片切换、`1/2/3` 倍速，以及「高速连按以同步 `play.time` 为基准」和
「方向键不触发 WebView 前进/后退」。脚本生成 24fps 测试片，断言真实界面里的时间码、
字幕行、`video.playbackRate / preservesPitch` 与 URL/history。

```bash
node tools/shots/verify_review_transport.mjs
# 沙箱 / CI：KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_review_transport.mjs
```

截图落在系统临时目录的 `kikusub-review-transport/review-transport.png`。契约口径见
`docs/contracts/review-console.md` §3.4.6。

## 播放头拖到边缘自动滚动回归

把播放头拖过波形左右缘后，视窗与播放头一起继续推进（指针压住不动也走）。脚本用
合成 `PointerEvent` 覆盖：单击刻度条不自动滚、右缘推进时播放头钉住且缩放不变、
松手立刻停、松手后画面落在最终位置、往左对称。

```bash
node tools/shots/verify_scrub_pan.mjs
```

截图落在系统临时目录的 `kikusub-scrub-pan/scrub-pan.png`。契约口径见
`docs/contracts/review-console.md` §3.4.6「拖到边缘自动滚动」。

## 章节草稿（把时刻点补成区间）回归

先找到场景结束（插时刻点），再回头找开始——两个端点分别落位，不用把 14 分钟塞进一屏。
脚本覆盖：补起点 / 补终点、`I` / `O` 落端点、时间轴虚线预览、端点越界拦截、
Esc 撤草稿、保存后 ⌘Z 退回时刻点。

```bash
node tools/shots/verify_chapter_draft.mjs
```

截图落在系统临时目录的 `kikusub-chapter-draft/chapter-draft.png`。契约口径见
`docs/contracts/review-console.md` §3.4.9「章节草稿」。

## 章节页（自动命名 / 加入转写选区）回归

章节页重做后的回归：新建区与行内操作、时刻点补成区间时的自动命名（章节二 / 章节三）、
「加入转写选区」跳到转写页并填好起止、设置里改模板后新章节按新模板命名（场景四）。

```bash
node tools/shots/verify_chapter_panel.mjs
```

截图落在系统临时目录的 `kikusub-chapter-panel/chapter-panel.png`。契约口径见
`docs/contracts/review-console.md` §3.4.9「自动命名 / 加入转写选区」。

## 章节区间端点拖动回归

区间章节两端直接在 6px 色条上拖：旗标拖过 4px 改起点（单击仍是跳转），右端抓手改终点；
拖到边缘时视窗自己平移。脚本覆盖拖动、⌘Z 撤销、压住右缘继续推进、拖动不 seek。

```bash
node tools/shots/verify_chapter_edge.mjs
```

截图落在系统临时目录的 `kikusub-chapter-edge/chapter-edge.png`。契约口径见
`docs/contracts/review-console.md` §3.4.9「端点拖动」。

## 点行选区与单句 AI 判定回归

2026-11-20 新增两条用户报障/新流程的静默回归：

```bash
# 点表格行 / 点底部字幕块 → 选区工具条；Esc 只清选区、不丢当前行
node tools/shots/verify_cue_selection.mjs

# 按删除删的是「播放头当前那一句」，不是上一次点过的那一句（2026-12-10 用户报障）
# 同时验真·多选（≥2 块）仍然整批删除
node tools/shots/verify_delete_follows_playhead.mjs

# A/B + 第三版卡片：徽章、理由、朗读、采用按钮（dev seed，不加载模型）
node tools/shots/verify_arbitration.mjs

# 常驻 AI 区（B 返回空也能用）+ 听音线索草稿缓存 + 多轮对话浮窗拖动/缩放/Esc
# 以及：发送追问 / 清空重判彻底分离（重判请求体无旧 history）、撤销追问后结果卡同步、
# 复制按钮、文本可选中、右侧只保留一个对话入口
node tools/shots/verify_arbitration_dialog.mjs
```

都走 `--screenshot` 静默路径；沙箱环境加
`KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox`。截图落在系统临时目录的
`kikusub-cue-selection/`、`kikusub-arbitration/` 与 `kikusub-arbitration-dialog/`。

## 片段范围（局部处理 / 导出）回归

「只处理 / 只导出这一段」的三页联动（润色 / 翻译 / 导出）有专门回归：区间章节设为范围后，
字幕条数变成 `4 / 5`、润色与翻译表格只剩 4 行、仅封装给出关键帧说明、字幕导出的 SRT
已归零且只含这一段、成片 ffprobe 时长 = 12s 且「发射点」平移到 8.5s、章节面板
「仅处理此片段」一键带入。

```bash
node tools/shots/verify_clip_scope.mjs
# 截图停在润色页 / 翻译页
KIKUSUB_FINAL_VIEW=polish node tools/shots/verify_clip_scope.mjs
# 沙箱 / CI
KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_clip_scope.mjs
```

截图落在系统临时目录的 `kikusub-clip-scope/clip-scope.png`。契约口径见
[ai-proposal.md](../../docs/contracts/ai-proposal.md) §3.7.8 与
[export-and-prompt.md](../../docs/contracts/export-and-prompt.md) §3.8.2。

## 手动分批 / 译文时间轴对齐 / 局部重排回归

润色页手动批次（1–2 → 下一批 → 3–4，复制 / 粘回只含本批，润色仍严格等条数）、
翻译页默认按时间轴对齐（4 条原文贴 3 条：合并覆盖 / 空缺 / 范围外高亮，严格开关
打开后回到 422）、断句重排页接入处理范围（越界高亮、只替换本段、范围外尾部译文
保持对齐，总条数 6 → 5）。

```bash
# 沙箱 / CI 环境
KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_batch_and_align.mjs
```

截图落在系统临时目录的 `kikusub-batch-align/batch-align.png`。契约口径见
[ai-proposal.md](../../docs/contracts/ai-proposal.md) §3.7.9–§3.7.11。

## 设置页专用矩阵

设置页的取证要「先切主题、再切页签」（主题卡只在外观页里），所以单独一个脚本：

```bash
bash tools/shots/capture_settings_matrix.sh --out /tmp/kikusub-settings-shots
# 只跑其中几张：
bash tools/shots/capture_settings_matrix.sh --only light-engines,dark-env
```

产出 3 主题 × 4 页签 + 4 张展开态/窄视口，共 16 张 PNG。仓库里提交的是转成 WebP 的同一批
（体积约 1/3），转换命令与当次结论见
`docs/sprints/2026-11-settings-redesign/落地记录.md`。

## 设置 AI「进阶」折叠 + 导出页收尾回归

2026-11-21（界面重构 Step 6）新增。四件在真实界面里断言：

- 全新配置时「进阶：单句判定独立模型与本地部署」默认收起，顶层只剩核心配置；
- 预置判定地址 / 模型 + 自动判定时默认展开（既有高级配置不会因为折叠而消失）；
- 点开 / 收起都生效，收起后摘要是「跟随全局 / 已单独配置 / 本机 LM Studio · 自动判定开/关」；
- 导出页底部不再有「为什么在 KikuSub 里导出」，无译文轨时置灰的「译文 / 双语」旁有引导。

```bash
node tools/shots/verify_settings_ai_fold.mjs
# 沙箱 / CI
KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_settings_ai_fold.mjs
```

截图落在系统临时目录的 `kikusub-settings-ai-fold/`：`settings-ai-fold-collapsed.png`、
`settings-ai-fold-configured.png`、`export-track-hint.png`、`export-bottom.png`。
契约口径见 [ai-proposal.md](../../docs/contracts/ai-proposal.md) §3.7.7 与
[export-and-prompt.md](../../docs/contracts/export-and-prompt.md) §3.8.2。

## 设置四页布局回归（不越界 / 不重叠 / 不挤成竖条）

2026-11-24 新增。用户报「设置每个子页都显示异常」时，真正坏的不是断点，是
`.set-row-ctl { flex: 0 0 auto }` 让控件列永不收缩：一条「路径 + 徽标 + 三个按钮」
把左侧说明压成 46–160px、9–11 行的竖条，音色克隆卡的步骤链还会压住右侧按钮。
这个脚本不比较像素（字体微调就会红），只断言三条布局不变量：

- 内容区里没有元素的右边界越过 `.set-content`；
- 没有两块可见文字（按钮 / 徽标 / 步骤 / 标题 / 说明 / 输入框）互相压住；
- 没有可见文字元素 `scrollWidth > clientWidth`（`.set-path` 的省略号是有意的，放行）。

四页 × 三种视口条件（1440×900 / 1120×800 / 1000×700）；**不含 200% 缩放**（红线 14，见下），
每个视口里都把折叠区展开再量。修复前会红 13 条。

```bash
node tools/shots/verify_settings_layout.mjs
KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_settings_layout.mjs
```

契约口径见 [review-console.md](../../docs/contracts/review-console.md) §3.4.16。

> **不看 200% 页面缩放**（2026-11-24，`AGENTS.md` 红线 14 / desktop-lifecycle §3.7.1）：
> 应用没有缩放菜单，200% 的视口只有 680×419，布局必然塌。它**不是**验收条件，
> 不要在脚本里加 `zoom200` / `KIKUSUB_ZOOM=2` 用例（只会稳定报假红）。
> `KIKUSUB_ZOOM` 取证开关仍在，但要手动看一眼时才用。

## 转写页执行栏三态（2026-11-26 真机实测收口）

`capture_transcribe_states.mjs`。`capture_matrix.sh` 的 `transcribe` 只能截到「待开始」，
而用户真机反馈的关键两态（**运行中的水平进度条**、**失败报错**）要真跑一次 Anime Whisper
才出现。脚本用 `KIKUSUB_DEV_SEED` 的 `job` 字段灌一份任务快照（页面走的仍是真实的
`TranscribeView` → `RunDock` 渲染），一次拍三张并断言：

- 运行中：`.dock .meter` 存在、`aria-valuenow=47`、填充宽 / 轨宽 ≈ 47%（±2%）、
  主按钮是「中途打断」；
- 失败：`.status.err` 存在、失败原因可见、**没有**进度条（不假装还在跑）、主按钮仍可重跑；
- 底部栏几何：色带（`.dock-wrap`）与内容区左右同宽（不是内缩贴片）、
  贴住内容区底缘、内容列与 `.page-wrap` 同一左缘（±1px）。

```bash
node tools/shots/capture_transcribe_states.mjs --out /tmp/transcribe-states
node tools/shots/capture_transcribe_states.mjs --theme dark --size 1440x960
KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/capture_transcribe_states.mjs
```

## 弹层裁切：运行期几何断言（2026-12-10 真机报障，系统性根治）

**现场**：B4 把 TTS 按钮挪到检查器操作行第 2 位后，点开朗读弹层，它向左展开，
被 `aside.inspector` 的 `overflow: hidden` + `.ins-scroll` 的 `overflow-y: auto`
切掉左半边（只剩半个下拉框和 `x | 1.2x`、管理音色）。

**根因不是边距**：只要弹层挂在有 `overflow: hidden/auto/scroll/clip`、
`backdrop-filter`、`transform` 或窄容器的祖先里，`position: absolute` 就注定被裁。
所以口径定死：触发器锚定的浮层一律
- 同组件触发器 → `components/ui/PopoverControl.svelte`（portal 到 body + `computePopoverPosition` 翻转/夹紧）；
- 触发器在别的组件 → `lib/popoverAnchor.ts` 的 `use:anchorPopover`（同一份夹紧公式）。

两道防线：

| 防线 | 位置 | 守什么 |
| --- | --- | --- |
| 静态 | `desktop/test/popover-portal-guard.test.cjs` | 业务组件里不许再手写「`z-index ≥ 20` 的 absolute/fixed 弹层」；白名单只许减不许加 |
| 运行期 | `tools/shots/verify_popover_clip.mjs` | 弹层真的挂在 `body` 下、四边在视口内、尺寸未坍缩、祖先里没有会裁它的 `overflow` |

```bash
(cd desktop && node --test test/popover-portal-guard.test.cjs)
KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_popover_clip.mjs
```

`verify_popover_clip.mjs` 覆盖 TTS 朗读弹层、译文轨菜单、清理标点、引擎列表、
顶栏「⋯」、撤销历史、右键菜单，并在 1080×680（最小窗口）与 1360×838 两个尺寸、
Light/Dark 两套主题下各跑一遍。**7 个弹层 × 4 组配置全绿**。

## 朗读 ▾ 弹层在 348px 检查器里不溢出（2026-11-26 真机报障 → 2026-12-10 重写）

`verify_tts_panel_fit.mjs`。这一屏的产品级断言：检查器固定 348px 时，
弹层里的**音色名标题、引擎标签、音色下拉框、`0.8×/1.0×/1.2×` 三档、两个底部动作**
都真的可见、宽度 > 0、且都落在弹层矩形内；弹层本身 portal 到 body 并完整在视口内。
种子只往 `tts` 里灌一个假克隆音色——真建一个要装 3.3GB OmniVoice 权重。

```bash
node tools/shots/verify_tts_panel_fit.mjs
KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_tts_panel_fit.mjs
```

## 双主题取证：TTS 弹层 + 顶栏三按钮（2026-12-10）

`capture_tts_popover.mjs`。一次拍 Light/Dark 两张，同一屏里既有展开的 TTS 弹层，
也有顶栏「清理标点 / 锁轴润色 / 导出」三连。顺手断言：

- 三枚按钮的 `font-weight` 与 `color` **完全一致**（「导出」不再单独加粗发白）；
- 弹层挂在 body 下、完整在视口内、内部控件没有越界。

```bash
node tools/shots/capture_tts_popover.mjs --out /tmp/tts-shot
KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/capture_tts_popover.mjs
```

## 核对台检查器取证（徽标 / 朗读面板 / 底部收尾区）

`capture_review_inspector.mjs`。2026-11-26 真机报障的三件事同框取证：
「质检待核 4」朱红微胶囊、展开的朗读 ⚙ 面板、被 `margin-top: auto` 钉在底缘的
`.meta-foot` 收尾区（真空洞不再吊在最后一行下面）。

断言：徽标显示 4 且颜色不是 `--ink-3` 灰、有底色、圆角 ≥ 7px（胶囊）；
面板内按钮全在检查器内；检查器无横向溢出；收尾区存在且贴底（与滚动区底缘差 ≤ 18px）、
漏检 / 低置信 chips 与「任务报告」入口都在收尾区里。

```bash
node tools/shots/capture_review_inspector.mjs --out /tmp/review-inspector
node tools/shots/capture_review_inspector.mjs --theme dark --size 1360x838
```

## 基线

`docs/images/shots/baseline/` 现在有两组基线：

- **三屏基线**（2026-11-13）：`transcribe` / `review` / `settings`，1360×838，文件名 `<state>-1360x838.png`。
- **AI 三页基线**（2026-11-15）：`polish-dual` / `reshape-draft` / `dual` × `light` / `dark` / `mincho`，
  文件名 `<state>-<theme>-1360x838.png`。

**改动有意的视觉调整时**：先跑一遍 `--compare baseline` 确认差异只落在预期区域，再把新的
`current` 覆盖回 `baseline`，并在提交信息里写清改了什么。AI 三页的覆盖命令：

```bash
node tools/shots/capture_ai_workbench.mjs --out /tmp/ai-current
node tools/shots/capture_ai_workbench.mjs --out /tmp/ai-current --compare docs/images/shots/baseline
# 人工确认差异只落在预期区域后：
node tools/shots/capture_ai_workbench.mjs --out docs/images/shots/baseline
```

旧的 `capture_matrix.sh --compare docs/images/shots/baseline` 仍用于三屏基线；两组文件名不冲突。

## 已知的非确定性

`settings` 页有少量运行时文本（模型目录、日志尾巴），PSNR 会落在 85–99dB 之间波动，
不是回归。`transcribe` / `review` 在同样 seed 下是逐像素一致的（inf）。AI 三页的夹具时间戳固定，
同一台机器上应接近逐像素一致；状态栏的加速设备（MPS / CPU）随机器不同，不作为跨机器基线。

## 核对台工作现场持久化回归

切去别的页面再回来，波形包络**不重新请求**、缩放 / 播放头 / 选区按原样恢复，快照按
媒体路径写进 localStorage（最近 50 部）。脚本在真实界面里统计 `/peaks` 请求数并读回
`localStorage['kikusub.reviewViewports']`。

```bash
node tools/shots/verify_review_viewport.mjs
# 沙箱 / CI：KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_review_viewport.mjs
```

截图落在系统临时目录的 `kikusub-review-viewport/review-viewport.png`。契约口径见
`docs/contracts/review-console.md` §3.4.7。

## 核对台「打开体验 + 右侧栏不溢出」回归

2026-11-21（界面重构 Step 3）新增。10 分钟「长片」+ 已挂译文轨的种子，断言：

- 没有本机现场快照时默认**聚焦第 1 条字幕 + ~50× 视野**，并且真的 seek 到第 1 条
  （不再停在片头黑场）；短片（≤60s）仍保持全片视图；
- 有译文轨时默认**双语**，且只生效一次（手动切回原文后，换页回来不许再翻回去）；
- 1360×838 下从显示模式到 AI 判定整块**不用滚动**就能操作，也不会滑到底部保存栏下面；
- 操作行里「试听原声 / 朗读 / 音色 / ⚙」同一行，朗读面板默认收起、点开后也在可视高度内。

```bash
node tools/shots/verify_review_defaults.mjs
# 沙箱 / CI：KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_review_defaults.mjs
```

截图落在系统临时目录的 `kikusub-review-defaults/review-defaults.png`。契约口径见
[review-console.md](../../docs/contracts/review-console.md) §3.4.10。

## 章节 / 时刻点标记与成片写入回归

检查器「章节」页签 + 波形顶部旗标：播放头插时刻点、选区设为章节（回车添加）、
编辑标题、⌘Z 一次撤回、旗标单击跳转；随后用「仅封装」真实导出一次，再用
`ffprobe -show_chapters` 读回容器里的章节（标题 / 起止 / 有序不重叠）。

```bash
node tools/shots/verify_chapters.mjs
# 只截导出页（看「写入章节标记 N 个」开关）
CHAPTERS_FINAL_VIEW=export node tools/shots/verify_chapters.mjs
# 沙箱 / CI：KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_chapters.mjs
```

截图落在 `kikusub-chapters/chapters-review.png` 与 `chapters-export.png`。
契约口径见 `docs/contracts/review-console.md` §3.4.9 与 `export-and-prompt.md` §3.8.2。

## 个人词库回归（三个入口）

2026-12-09 加的个人词库跨三个界面：收录面板 / `⌘⇧Y` 速查浮层 / 设置第 5 页签。
脚本用一条真实种子（一句 `ぐちゅぐちゅ言ってる` 带译文、一句带 `kingking`）跑完用户
会手点的六步，36 条断言：

```bash
node tools/shots/verify_lexicon.mjs
# 沙箱 / CI：KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_lexicon.mjs
# 深色取证：KIKUSUB_LEXICON_THEME=dark node tools/shots/verify_lexicon.mjs
```

覆盖：右键「收入个人词库」预填当前句 JP / ZH → 存一张卡 → 「保存并继续收录」保留例句、
清空其余字段 → 同一句再录第二个词 → `⌘⇧Y` 用**罗马音**（`guchuguchu`）与**错写**
（`kingking`）两条路径都能搜到，且**都不切走当前句** → 浮层底部「+ 收录当前句」直达
核对台右键收录 → **顶部原句槽划选取词**（纯假名自动出罗马音）→「整句填入」→
设置页「+ 新建词条」（不绑字幕）→ 筛选「待补全」→ 单击展开 / 右键「编辑词条」
补错写与释义并保存（同一条不新增）→ 批量导入弹窗（默认「并入」）→ ⌘⇧Y 速查浮层
行尾「编辑」。截图在系统临时目录的 `kikusub-lexicon-verify/`。

双主题四界面取证（只出图，断言在上面那个脚本里）：

```bash
node tools/shots/capture_lexicon_ui.mjs
# 沙箱 / CI：KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/capture_lexicon_ui.mjs
```

出 10 张（Light / Pro Dark × 收录面板 / **编辑弹窗** / **批量导入弹窗** /
设置 720px（含展开态卡片）/ 速查浮层），落在系统临时目录的
`kikusub-lexicon-shots/shots/`。契约口径见
`docs/contracts/review-console.md` §3.4.32。
