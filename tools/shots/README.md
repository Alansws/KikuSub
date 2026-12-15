# 静默截图矩阵

改样式 / 布局时的验收工具：一次截下关键界面，再和基线做像素比对。**编译通过 ≠ 没改坏。**

底层是主进程的 `--screenshot`（透明窗口 + `capturePage` + `app.exit`），**桌面上什么都不出现**、
可以后台跑，也不参与启动失败计数（见 `desktop/main/launchguard.cjs`）。无窗口铁律见
`AGENTS.md` §0.5，守卫是 `tests/test_no_window_policy.py`。

## 0. 先选对入口（90% 的情况是第一条）

| 我想… | 用什么 | 代价 |
| --- | --- | --- |
| 改完看一眼界面 | `bash tools/dev/shot.sh /tmp/x.png` | ~2s，开发态、不构建、不出包 |
| 改完样式要防回归 | `bash tools/shots/capture_matrix.sh --compare docs/images/shots/baseline` | ~80s（12 状态） |
| 验某个具体交互 | 下表的 `verify_*.mjs` | 10–60s |
| 重出 README 成品图 | 见 §3 | 几分钟 |
| 出一个 `.app` | `tools/pack/rebuild.sh` | 分钟级，**不是**看界面的手段 |

`tools/dev/shot.sh` 走 `main.cjs` 的 `pythonPath()`：未打包时直连 `.venv/bin/python -m server`，
改了 `core/` `server/` 重启即生效，不需要重打 sidecar。差别量级见
[verification-tiers §3](../../docs/contracts/verification-tiers.md)。

```bash
bash tools/dev/shot.sh /tmp/x.png
bash tools/dev/shot.sh /tmp/x.png --size 1440x960 --delay 3000
```

## 1. 截图矩阵

```bash
bash tools/shots/capture_matrix.sh                                  # → docs/images/shots/current
bash tools/shots/capture_matrix.sh --out /tmp/shots --states "review settings" --size 1440x960
bash tools/shots/capture_matrix.sh --compare docs/images/shots/baseline   # PSNR：inf 或 >80dB 视为一致
bash tools/shots/capture_matrix.sh --theme dark --states "polish reshape dual"
```

状态名：`import` `transcribe` `review` `dual` `polish` `reshape` `translate` `export` `settings`
`prompts` `lexicon` `style`。

- `--seed` 指定种子（默认 `tools/shots/seed.json`）。**导入 / 转写 / 核对 / 翻译 / 导出五个状态必须带种子**：
  空态的转写与导出页只有一句「先导入媒体」，对验收没有信息量。其余状态靠 `KIKUSUB_DEV_EVAL`
  点侧栏切换，截到的是真实页面而不是空壳。
- **切页按 `aria-label` 文案定位 `.sb-item`，不要按下标**：2026-12-11 侧栏新增词库与风格校准后
  下标整体错位过一轮，`transcribe` 状态一度截的其实是导入页——文件名一直在骗人。
- 导出页额外等 3 秒，让样式预览取回当前帧，否则会截到「渲染中…」+ 纯色底。
- `capture_matrix.sh` **自己不构建**：改了源码不先 `npm run build` 就会截到上一次的 `renderer/dist`（假绿）。
  `tier.sh l3 --shots` 已把顺序固定成「先 build 再对比」。
- 沙箱 / CI 里 Electron 起不来（SIGTRAP 秒退、无 PNG）时统一加：
  `KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox`。**本文件后面不再逐条重复这一句。**

AI 三页（润色 / 断句重排 / 双引擎复核）需要「种子字幕 + 假提案 + B 版边车」，`capture_matrix.sh`
只给 `review` 灌种子，所以这三页单独一个脚本：

```bash
node tools/shots/capture_ai_workbench.mjs --out /tmp/ai-current                     # 三页 × 三主题
node tools/shots/capture_ai_workbench.mjs --out /tmp/ai-current --theme dark --states "polish-dual,dual"
node tools/shots/capture_ai_workbench.mjs --out /tmp/ai-current --compare docs/images/shots/baseline
```

状态：`polish-dual` / `polish-paste` / `reshape-draft` / `reshape-paste` / `translate-proposal` /
`translate-paste` / `dual`。输出名 `<state>-<theme>-<1360x838>.png`，与 `capture_matrix.sh` 一致。
夹具在系统临时目录生成并固定了时间戳，同一台机器上可逐像素复现。

## 2. 界面回归脚本：哪个守什么

改到对应功能时跑一个，比读文档有用。**用法统一是 `node <脚本>`**，各自的可选参数由脚本
`--help` / 头部注释给出（这里只做索引，不抄命令——抄了就会过期）。

全部 67 个脚本（`ls tools/shots/*.mjs`）。表格是**自动抄自脚本头部注释**的索引，可随时重新生成；参数与细节以脚本自己的头部注释为准，不在这里抄第二份。

| 脚本 | 守什么（摘自脚本头部注释） |
| --- | --- |
| `capture_ai_toolbar.mjs` | 「翻译 / 润色 / 断句重排」顶部工作条取证（2026-11-21 界面重构 Step 5） |
| `capture_ai_workbench.mjs` | AI 三页视觉基线矩阵（润色 / 断句重排 / 双引擎复核） |
| `capture_lexicon_ui.mjs` | 个人词库新版界面的双主题取证截图（2026-12-11 极简重构） |
| `capture_palettes.mjs` | 色板取证截图（无窗口）。2026-11-26 第二阶段 Batch 3 |
| `capture_style_memory_ui.mjs` | 「风格校准库」双主题取证截图（录入卡 / 工具条 / 清单 / 采集确认条，2026-12-11 Wave 2） |
| `capture_review_inspector.mjs` | 核对台检查器取证 + 回归：朱红质检徽标、朗读 ⚙ 展开面板、收整后的右栏底部 |
| `capture_transcribe_states.mjs` | 转写页底部执行栏三态取证（运行中带进度条 / 失败报错 / 待开始） |
| `capture_tts_popover.mjs` | 双主题取证：核对台「TTS 弹层展开」与「顶栏三按钮」的静默截图（2026-12-10） |
| `verify_agent_cockpit.mjs` | Agent 实时可见性驾驶舱无窗口视觉与交互回归（Phase 4 · Step 4.3） |
| `verify_ai_toolbar_controls.mjs` | AI 工作台工具栏控件可见性回归（第二阶段 Batch 2，2026-11-26） |
| `verify_arbitration.mjs` | 单句 AI 判定卡片回归：真实界面里的第三版、采用与 B 版徽章 |
| `verify_arbitration_dialog.mjs` | 单句 AI 常驻区 + 多轮对话浮窗的无窗口回归 |
| `verify_audio_rescue.mjs` | 「音频急救候选条」无窗口回归（2026-12-09） |
| `verify_batch_and_align.mjs` | 「手动分批 + 译文时间轴对齐 + 断句重排局部替换」无窗口回归（2026-11-20） |
| `verify_bilingual_insert_and_adopt.mjs` | 「双语下加空字幕 / 急救采纳不再踢回原文」的无窗口回归（2026-12-11） |
| `verify_chapter_draft.mjs` | 「章节草稿：把时刻点补成区间」无窗口回归（2026-11-25） |
| `verify_chapter_edge.mjs` | 「章节区间端点拖动 + 边缘自动平移」无窗口回归（2026-11-25） |
| `verify_chapter_panel.mjs` | 「章节页重做 + 自动命名 + 加入转写选区」无窗口回归（2026-11-25） |
| `verify_chapters.mjs` | 「章节 / 时刻点标记 + 成片写入」无窗口回归（2026-11-20） |
| `verify_chapters_flow.mjs` | Track B · Phase 6（Step 6.3）无窗口章节系统全链路交互与视觉验收脚本 |
| `verify_chunk_plan_flow.mjs` | 「改每批条数不再锁死范围」端到端回归（2026-12-11） |
| `verify_cli_settings.mjs` | 设置页「命令行工具」面板：无窗口截图 + 断言状态来自主进程 |
| `verify_clip_scope.mjs` | 「片段范围」无窗口回归（2026-11-20）：润色 / 翻译 / 导出三段共用同一份范围 |
| `verify_cue_add_and_flag_return.mjs` | 核对台两处用户报障的无窗口回归（2026-12-09） |
| `verify_cue_clipboard.mjs` | 「复制 / 粘贴字幕」无窗口回归（2026-11-17） |
| `verify_cue_selection.mjs` | 核对台「点行 / 点底部字幕块 = 选中该句时间」回归 |
| `verify_delete_follows_playhead.mjs` | 「删错句」无窗口回归（2026-12-10，用户报障） |
| `verify_dual_lowdiff.mjs` | 「双引擎复核」低相似度差异行回归：专名听错 / 整句幻觉要一眼看得到 |
| `verify_dual_scope.mjs` | 双引擎复核「对照范围」回归（2026-11-26 真机报障） |
| `verify_export_interactions.mjs` | 导出页交互的无窗口回归（2026-12，清单 §5.2） |
| `verify_export_layout.mjs` | 导出页布局的无窗口回归（2026-12 前端优化 · B2 / P4 / P3-5） |
| `verify_export_panel_typography.mjs` | 导出右栏排版的无窗口回归（2026-12-10 · R1–R4） |
| `verify_export_rate_control.mjs` | 导出码控两态（画质优先 / 码率优先）的无窗口回归（2026-12） |
| `verify_export_scope_chip.mjs` | 导出范围胶囊 + 波形章节色条的无窗口回归（2026-12-10） |
| `verify_export_stage_height.mjs` | 「舞台定高」的无窗口回归（2026-12-10 · 契约 §3.8.2.3） |
| `verify_external_proposals.mjs` | 外部提案刷新回归：模拟 CLI 往 sidecar 写一份润色提案，界面应在 2 秒内 |
| `verify_filler_clean.mjs` | 「清理句首语气词」端到端回归（2026-12-09）——真实界面里的静默断言 |
| `verify_gap_fill.mjs` | 补译批次（gap fill）的静默回归：2026-11-25 用户工作流 |
| `verify_global_improvements.mjs` | P2/P4 无窗口真实界面验收：Keep-Alive、离线接力卡、异步确认框 |
| `verify_import_page.mjs` | 导入页结构回归（Phase 5 · macOS Native Pro Studio 媒体库启动台） |
| `verify_lexicon.mjs` | 「个人词库」端到端回归（2026-12-11 极简重构版）——真实界面里的静默断言 |
| `verify_media_switch_resume.mjs` | 跨影片无缝续接回归（Batch 1，2026-11-29） |
| `verify_phase1_newlines.mjs` | Phase 1（字幕单条硬换行四道防线）无窗口界面验收脚本 |
| `verify_phase2_shell.mjs` | 外壳几何 + 主题对比度回归（无窗口）。2026-11-25 按 Cue Script 外壳重写 |
| `verify_phase3_qa.mjs` | Phase 3（质检待核 Bug 清零与逻辑升级）无窗口界面验收脚本 |
| `verify_phase4_inspector.mjs` | Phase 4（右侧边栏「当前条目」与外壳彻底重构）无窗口界面验收脚本 |
| `verify_popover_clip.mjs` | 运行期几何防裁切断言（2026-12-10）：所有「贴着触发器展开」的弹层必须 |
| `verify_punct_clean.mjs` | 「清理标点」复现回归：2026-11-17 原料文报障 + 2026-11-25 译文轨接入 |
| `verify_reshape_flow.mjs` | 断句重排「分段计划冻结」端到端回归 |
| `verify_review_2026_11_27.mjs` | 2026-11-27 四项体验 + 两项新功能的无窗口回归 |
| `verify_review_chapter_strip.mjs` | 「核对台章节色条不被时刻点切断」无窗口回归（2026-12-10） |
| `verify_review_cue_flags.mjs` | 核对台字幕编辑与疑难句管理：无窗口界面验收（2026-12-08） |
| `verify_review_defaults.mjs` | 核对台「打开体验 + 右侧栏不溢出」无窗口回归（2026-11-21，Step 3） |
| `verify_review_overlays.mjs` | 核对台浮层（右键菜单 / 新建音色）无窗口回归 |
| `verify_review_audition.mjs` | 试听连点 / 双击 / 切页不自动起播 |
| `verify_review_transport.mjs` | 「核对台专业剪辑操作」无窗口回归 |
| `verify_review_viewport.mjs` | 「核对台工作现场持久化」无窗口回归（2026-11-20） |
| `verify_scrub_pan.mjs` | 「播放头拖到边缘自动滚动」无窗口回归（2026-11-25） |
| `verify_settings_ai_fold.mjs` | 设置页「进阶：单句判定独立模型与本地部署」折叠 + 导出页收尾的无窗口回归 |
| `verify_settings_layout.mjs` | 设置四个子页的布局回归：不许挤出内容区、不许文字互相压住（2026-11-24，§3.4.16） |
| `verify_style_memory.mjs` | 「风格校准库」端到端静默回归（2026-12-11） |
| `verify_transcribe_clean.mjs` | 转写页结构与质感回归（Phase 5 · macOS Native Pro Studio） |
| `verify_transcribe_flow.mjs` | 转写页「任务编排」无窗口回归（2026-11-25） |
| `verify_translation_flow.mjs` | 双语核对的两条 2026-11-25 用户报障回归 |
| `verify_tts_panel_fit.mjs` | 检查器「朗读 ▾」弹层的窄栏几何回归（2026-11-26 真机报障 → 2026-12-10 重写） |
| `verify_undo_history.mjs` | 「撤销 / 重做历史」面板端到端回归（2026-12-11）——真实界面里的静默断言 |
| `verify_visual_ocr_ui.mjs` | Track A · Phase 3（Step 3.2）无窗口视觉与交互验收脚本 |
| `verify_workspace_flush.mjs` | K-1（P0）端到端验收：**写完译文立刻「⌘Q」，重开 100% 恢复** |
| `verify_workspace_sync.mjs` | 工作区实时同步回归（Phase 0 · Step 0.3） |

**这些脚本共享的几条口径**（写在这里，脚本头部不再各写一遍）：

1. **不弹窗**：一律走 `--screenshot`。`tests/test_no_window_policy.py` 会拦「某个脚本没传 `--screenshot`」
   或「脚本里出现 `spawn('open')` / `KIKUSUB_ALLOW_WINDOW`」。
2. **视口用 1440×880，不要 1440×900**：macOS 可视工作区扣掉菜单栏与 Dock 后通常只有 885pt，
   请求 900 会被系统压回 885，而文件名还写着 900——本项目踩过「文件名骗人」的亏。
   设置页脚本的默认值已是 `1440x880`，可用 `KIKUSUB_SETTINGS_SHOT_SIZE` 覆盖。
3. **主题组合**用 `KIKUSUB_UI_COMBOS` / `KIKUSUB_SCOPE_COMBOS`（`色板/明暗` 逗号分隔，
   默认 `cobalt/light,rose-pine/light`）。
4. **截图落在脚本打印的临时目录里**，不写进仓库。

## 3. README 成品图

`assets/images/*.jpg` 由同一套无窗口路径生成，只是种子与片源不同。

- 种子：`tools/shots/readme-seed.json`（12 条演示台词 + 一版中文译文 + 一份「另一引擎」结果，
  时间挪到《言叶之庭》约 2:00 的桥段——不挪的话首帧是黑场，首屏截图是一整块黑）。
- **片源要给浏览器放得出来的容器**。原素材 `测试用_言叶之庭.mkv` 是 MKV + FLAC，Chromium 打不开，
  截出来顶栏会挂「需代理」徽标。先无损转 MP4，再用 `KIKUSUB_SHOT_MEDIA` 指过去：
  `ffmpeg -i 测试用_言叶之庭.mkv -map 0:v:0 -map 0:a:0 -c:v copy -c:a aac -b:a 192k -movflags +faststart /tmp/demo.mp4`
- 主图（`review` / `transcribe` / `export`）走 `capture_matrix.sh` + 上面那条 seed/media；
  AI 三页走 `capture_ai_workbench.mjs --theme light --states "polish-dual,reshape-draft,dual" --size 1440x880`。
- **导出页要先把播放头挪到有台词的地方**，否则监看区全黑：`KIKUSUB_DEV_EVAL` 里取「可见的那个
  `<video>`」（`getBoundingClientRect().width > 0`——核对台那个是 0×0 隐藏节点）设 `currentTime` 再 `play()` 几百毫秒。
- **翻译页用真实片源 + 真粘贴链路**：点「粘贴结果」→ 把与本片时间轴对齐的中文 SRT 灌进
  `.ui-sheet .paste-box` → 点「解析成建议」→ 等提示条自己消失（约 6 秒）再截。
  不要用 `capture_ai_workbench.mjs` 的 `translate-proposal` 夹具（模型名 `fake-demo`、20 秒占位片）。
- 设置页两张（引擎与模型 / AI 与技能折叠态）走 `capture_settings_pages.sh`，要等引擎注册表落地，
  否则截到的是半透明骨架屏。
- 词库 / 风格校准两张用 `*-readme.json` 种子：结构与回归种子相同，只把词条换成普通影视对话
  （仓库首页不该出现成人向示例）。**截图前先给顶部录入框填一句中性示例**并派发 `input` 事件，
  否则占位符会带出产品自带的示例词。
- 落盘是 2× Retina PNG，转 JPG：`sips -Z 2000 -s format jpeg -s formatOptions 82`。

## 4. 基线与比对

`docs/images/shots/baseline/` 有两组基线：**三屏**（`transcribe` / `review` / `settings`，1360×838）
与 **AI 三页**（`polish-dual` / `reshape-draft` / `dual` × `light` / `dark` / `mincho`）。

**有意改视觉时**：先 `--compare baseline` 确认差异只落在预期区域，再把 `current` 覆盖回 `baseline`，
并在提交信息里写清改了什么。两组文件名不冲突，可以各自覆盖。

**已知的非确定性**：`settings` 页有运行时文本（模型目录、日志尾巴），PSNR 在 85–99dB 之间波动，
不是回归。`transcribe` / `review` 同 seed 下逐像素一致（inf）。AI 三页夹具时间戳固定，同机器应接近
逐像素一致；**加速设备（MPS / CPU）会进状态栏，不作为跨机器基线**。
