"""大文件预算（2026-11-13 起）。

背景：`lib/store.svelte.ts` 与 `views/ReviewView.svelte` 各约 3900 行。它们的风险不是"风格不好"，
而是**任何功能只要碰到它们，agent 都得先读完几千行才能动手**——读完之后，对早期规则的遵循度
就会下降。这正是方法论里"上下文变长之后 AI 对早期规则的遵循度会下降"的具体形态。

一次性拆开是高风险动作（会动正在跑的核对台），所以这里选的是**只许变短**：
新增功能若让这两个文件变长，就必须先把这次用到的那部分纯逻辑抽到 `lib/`——抽出来的东西
是"这次真的要用到的"，不是为拆而拆。这条和 `style-baseline.json`、`AGENTS.md` 体积上限
是同一个套路：基线冻结，数字只许往下走。

真的需要放宽时（例如确认没有可抽的纯逻辑）：调大这里的数字，并在提交信息里写清理由。
那一步本身就是提醒——"又在 4000 行文件里加东西了"。

2026-12-11（G3）把范围从"两个前端文件"扩到 **15 个**：`core/` 里最大的 6 个、
`server/` 里最大的 4 个、`main.cjs`、`lib/api.ts`、`tools/kikusub/kikusub.py`，
加上原有的两个前端文件。挑这 15 个的理由不是"行数好看"，而是它们属于
「AI 要先读几千行才能动手」的重灾区：core/server/main/api/CLI 每一处改动都要跨
多个职责簇。`views/` 与 `components/` 的另外 15 个千行文件**刻意不冻结**——
界面迭代频繁，硬冻结只会让人天天改预算，反而让这条守卫失去威慑。
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# 2026-11-13 冻结值。只许下调；上调要在提交信息里说明为什么这次没法抽。
# 2026-11-14：新增「断句重排」视图，`View` 联合类型必须多一行（没有可抽的纯逻辑）。
# 2026-11-15：代理提示抽成 ProxyGate + videoFallback，导入不再自动压代理。
# 2026-11-16：开发种子注入（applyDevSeed）抽到 `lib/devSeed.ts`，store 降到 3287。
# 2026-11-17：波形绘制 / 时间轴视窗 / 切割校验抽到 lib，ReviewView 降到 3808；
#              同轮专业剪辑操作（逐帧/磁吸/倍速）完成后再降到 3802。
# 2026-11-20：工作现场持久化 + 章节标记落在新 lib / 新组件里，但接线仍需占行，
#              所以先把能抽的两块抽走：画布画法 → lib/waveformCanvas.ts、
#              查找命中计算 → lib/findMatches.ts、旧播放头持久化 → lib/reviewViewport.ts。
#              抽完并接线后的实测值就是新预算（只许再降）。
# 2026-11-20（片段范围）：局部处理 / 导出范围要给 store 加状态与请求字段，先把两块
#              纯逻辑抽走：导出文案标签 → lib/exportLabels.ts、导出样式持久化 →
#              lib/exportStorage.ts（store 先降到 3228），再用腾出的行数接线
#              `exporter.clip` + `setExportClip()`（接线后 3258）。净预算仍是从
#              3278 下调到 3258——这次没有为了加功能而放宽任何行数。
# 2026-11-21（界面重构 Step 3）：核对台的「查找高亮切分」整段搬进
#              `lib/findMatches.ts`（`highlightSegments` 本来就是纯函数），
#              ReviewView 3787 → 3748；再用腾出的行数接线「默认打开态」
#              （`lib/reviewStart.ts`：长片 50× 视野 + 第 1 条 + 有译文轨默认双语）
#              与字幕轨道 17 → 24px（连线后 3780）。净预算 3787 → 3780。
# 2026-11-24（界面原生化 Phase 0）：核对台按「纯搬运、视觉零变化」拆出三个组件——
#              走带 + 缩放行 → components/review/ReviewTransport.svelte，
#              视频监看 → ReviewStage.svelte，波形/字幕轨道 → ReviewWaveTrack.svelte；
#              同时删掉已被 SelectionBar 接管、在本文件里早已没有使用者的
#              .sel-bar / .sel-info / .spin 死样式。每一步都用无窗口截图做像素比对
#              （0.0000% 差异）后才继续。3780 → 3158。字幕表格与查找栏是 Phase 2
#              真正要改列的地方，等那时连同纯逻辑一起抽（红线 11 的「先抽再改」）。
# 2026-11-24（Phase 2）：先把表格的虚拟列表纯逻辑抽到 lib/reviewTable.ts（单独 commit，
#              含 16 条单测，顺手修了 NaN 输入会算出空窗口的 bug），再把整块表格
#              （表头 + 虚拟列表 + 查找栏）搬到 components/review/ReviewTable.svelte。
#              两步都逐像素比对过（0.0000% 差异）。3780 → 3158 → 2644。
# 2026-11-24（Phase 2 暗底舞台）：加「可拖高的监看区」时先抽 lib/stagePrefs.ts
#              （高度偏好 + 上限 + 状态条文案，三条纯函数），再接线的；净 +30 行
#              是舞台状态条与分隔条接线本身，预算按实测值 2645 记。
# 2026-11-24（当日收口）：撤销表格「状态」列与舞台状态条，ReviewView 2645 → 2619；
#              lib/reviewRowStatus.ts 与其 18 条单测一并删除（不留半套实现）。
# 2026-11-25（播放头边缘自动滚动）：擦洗状态机 + 边缘推进器整段搬进 lib/scrub.ts
#              （零运行时相对导入，`node --test` 直接加载），ReviewView 2619 → 2586；
#              接线只多出 scrub/scrubPan 两个构造块，净减 33 行，预算随实测值下调。
# 2026-11-25（章节端点拖动）：给 ChapterTrack 接 `onview` 要占一行，先把两处重复的
#              `xPlayhead()` 换成 `xOf(play.time)` 内联（删 3 行），2586 → 2583。
# 2026-11-25（译文轨三态 / 单句补译）：stale 判定搬进 `lib/translationStatus.ts`、
#              「只动句读」的本地对齐搬进 `lib/translationBase.ts`，store 只留两行接线；
#              3255 → 3252（下调，不是放宽）。
# 2026-11-25（Cue Script 外观模型）：外观偏好的读取 / 迁移搬进 `lib/appearance.ts`
#              （纯函数、可被 node --test 直接加载），响应式状态与落地搬进
#              `lib/appearanceState.svelte.ts`；store 只留解析后的 `app.theme`
#              （核对台波形只认它）。3252 → 3217，预算随实测值下调。
# 2026-11-25（Step 4.1 纯结构拆分）：先把 cue / 画面纯计算搬到 lib/reviewCues.ts
#              （单独 commit，截图 PSNR inf），再把查找 / 替换会话搬到
#              lib/reviewFind.svelte.ts、右键菜单与「新建音色」浮层搬到
#              components/review/；ReviewView 2583 → 1769。两次比对均逐像素一致。
# 2026-11-27（时间轴体检 / 校对断点 / 拖动防碰撞）：断点状态放进服务端快照、
#              store 只加 2 行接线；ReviewView 的新逻辑全部先搬去 lib
#              （邻居边界 / 拖动夹取 / planCueDrag 在 lib/selection.ts，
#              监看流地址在 lib/monitorSource.ts，⌘B 调度在 App.svelte），
#              接线后用原地削减（t0 内联、合并两条 api import）回到 1769；
#              store 从 3217 降到 3192（删掉 importProxyFromFile 后净减）。
# 2026-11-27（收口校准）：合并目标判定搬进 lib/selection.ts 的 mergeTargetsFor()，
#              ReviewView 1769 → 1763；同时把快捷键的表与匹配规则拆到
#              lib/shortcutKeys.ts（零 runes，node --test 可加载）、监看来源的编排
#              搬进 lib/monitorFlow.ts（可注入，无头单测覆盖整条链路）。
#              store 未增长，预算随实测值下调 6 行。
# 2026-12-04（专业导出升级）：新增画幅/构图/编码/色彩/CPU 档位前，先把样式描述、
#              画布尺寸换算、服务端快照合并与请求体构造抽进 lib/exportHelpers.ts 与
#              lib/exportLabels.ts；接线 5 个 setExport* 历史入口后 store 净减至 3151。
# 2026-12-08（疑难句标记 / 指针焦点 / 断点按钮分工）：先把两块纯逻辑抽出去——
#              行投影（虚拟窗口 + 疑难筛选 + 页边记号）→ lib/reviewFlagTable.ts、
#              画布焦点让位 → lib/reviewFocus.ts；再把 ReviewView 的接电压成
#              一行对象 + 一行转发。三个新的 Svelte 组件（筛选条、徽章、检查器
#              标记条）都自己读 store，没往 ReviewView 里堆逻辑。
#              ReviewView 1763 → 1776（净 +13，全是接线）；store 3151 → 3157
#              （+6：`uncertain` 状态一行 + 快照回填一行 + 注释）。都按实测值下调
#              没有放宽，见下面两条预算。
# 2026-12-09（疑难条改零高度 + 断点铅笔修 bug + toast 带动作）：先抽再接线——
#              疑难入口整块重写成表头里的 `components/review/UncertainCueBar.svelte`、
#              断点目标句的算法搬到 `lib/reviewBookmarkPlan.ts`（附 10 条单测）、
#              toast 的计时与动作执行搬进 `lib/toast.ts`。store 3169 → 3160（净 +3：
#              两次接线），ReviewView 不动 1776。
# 2026-12-09（行内疑难 / 导出入口 + 右键菜单夹取）：行内两枚按钮的动作搬进
#              `lib/reviewRowActions.svelte.ts`、右键菜单的「贴光标不越窗」夹取
#              搬进 `lib/reviewCues.ts` 的 `clampMenuPoint()`（两份魔数合一）。
#              ReviewView 先 +12（接线两个回调）再 −12（抽走），净 1776 不变；
#              预算不动，仍是 1776。
# 2026-12-09（按选区添加字幕 + 疑难筛选回位修 bug）：先抽再接线——
#              「添加空字幕」的动作（落点判定 + 请求 + 焦点）整块搬到
#              `lib/cueInsert.svelte.ts`，store 只留一行再导出，3160 → 3118；
#              表格滚动动画搬到 `lib/reviewScroll.ts`、筛选回位算法搬到
#              `lib/reviewFlags.svelte.ts` 的 `refocusAfterFlagFilter()`，
#              ReviewView 1776 → 1771。两处都按实测值下调，没有放宽。
BUDGET = {
    # 2026-12-10（导出重构 Phase 3）：后台抽帧样式预览整块删除——`scheduleStylePreview` /
    #              `refreshStylePreview` / `previewAt` / `previewZoom` / `stylePreview*` 状态与
    #              定时器全部下线，监看区改用 `lib/exportStyleRender.ts` 做前端 1:1 叠字。
    #              实测 3090 → 2997；同轮把「恢复默认样式」的预设解析抽成
    #              `lib/exportStorage.ts::resolveDefaultStyle()`，再降到 2995。
    # 2026-12-10（导出重构收尾）：进度卡要显示实时 ETA 与拆章批次，先按红线 11
    #              把整段事件映射抽成 `lib/exportProgress.ts`（11 条单测），再接线，
    #              实测 2995 → 2986，预算按实测下调。
    # 2026-12-10（导出码控两态）：先抽再接线——码控四个 setter 搬进
    #              `lib/exportRateControl.svelte.ts`、试算的瞬时状态与作废逻辑搬进
    #              `lib/estimateState.svelte.ts`、options 形状改用 `api.ts` 的类型，
    #              实测 2986 → 2984，预算按实测下调。
    # 2026-12-11（S5 人声分离默认值上移）：先把「全局勾选 → 请求体两项」抽成
    #              lib/transcribeDefaults.ts（纯模块，node --test 直接锁请求体），
    #              再在整片 / 选区两条调用链各加一行展开 + 一行说明。净 +6 全是接线，
    #              预算按实测值记 2990（这是红线 11 允许的唯一情形：先抽后接线）。
    # 2026-12-11（无极倍速）：`ReviewTransport` 的 `rate` / `onresetRate` 两个 props
    #              下线，接线由新组件 `ReviewRateControl.svelte` 自己读 store 完成；
    #              ReviewView 净 −2（1771 → 1769），预算按实测下调。
    # ---- 2026-12-11（G3）：下面 13 个按当日实测值冻结，只许降。
    # core/ 里最大的 6 个（职责簇最多的那几个）：
    # 2026-12-12（Wave 4 字体系统重构）：字体的 cmap 解析 / 回退链 / 折行 / 绘制
    #              整块搬进 `core/fonts.py`，`_text_layer` 改成「算行 → 交给 fonts 画」。
    #              实测 3568 → 3264，预算按实测下调。
    # 2026-12-12（Wave 5 编码参数体系）：码率阶梯 / 画质换算 / 编码器参数 / 性能预算
    #              整块搬进 `core/export_codec.py`，这里只留薄转发 + 规划接线。
    #              实测 3264 → 3145（引擎解析、ABR 护栏、零拷贝守卫与按引擎分表的耗时预估已算在内），
    #              仍比 Wave 4 的 3264 净减 122 行，按实测下调。
    # 2026-12-14（T6）：字幕样式 dataclass / 预设与全部图层渲染搬进
    #              `core/video_export_render.py`，源片探测 / 导出规划 / 体积与倍速估算
    #              搬进 `core/video_export_plan.py`；`video_export.py` 只留编码执行并
    #              原样再导出全部符号，实测 3145 → 2509 → 1379，预算按实测下调。
    # 2026-12-28：多段合并 remux/拼接/命名抽离至 `core/export_merge.py` 并删旧雪碧图再导出，1379 → 1375。
    "core/video_export.py": 1375,
    "core/transcribe.py": 1125,
    "core/ai_local_batch.py": 832,
    "core/qwen_ctc.py": 1786,
    # 2026-12-28：_read_payload 改调 asset_io.read_json_with_bak 并补 term_prefs/film_metrics
    #              未知分组收敛与删除迁移，纯接线无整块可抽职责，1584 → 1587。
    "core/translation_style.py": 1587,
    "core/agent_diag.py": 1227,
    "core/lexicon.py": 1078,
    # server/ 里最大的 4 个（路由 + 单槽任务 + 会话状态）：
    # 2026-12-14（T6）：本地视觉 / 本地短批 / 本机模型域搬进 `server/routes_ai_local.py`，
    #              单句 AI 判定与单句补译搬进 `server/routes_ai_arbitrate.py`；
    #              `routes_ai.py` 只留配置/提案/翻译/中转，实测 3227 → 1484 → 1211，预算按实测下调。
    # 2026-12-28：移除 Agent 人工外带中转包（`/api/ai/relay/*`），1211 → 999。
    "server/routes_ai.py": 999,
    "server/routes_ai_local.py": 907,
    # 2026-12-18（Phase 5）：拆出 server/job_registry.py 与 server/job_runners/*.py，
    #              jobs.py 仅留门面与向后兼容再导出，实测 2471 → 386，预算按实测下调。
    "server/jobs.py": 386,
    # 2026-12-19（Phase 1）：抽离 TranslationTrack / ai_initial_base 对齐逻辑到
    #              server/translation_track.py，实测 2118 → 2079，预算按实测下调。
    "server/sessions.py": 774,
    # 2026-12-11（S2）：共享私有实现搬进 server/payloads.py，1599 → 1510。
    "server/routes_cues.py": 1510,
    # 主进程 / 前端传输层 / 对外 CLI：
    # 2026-12-11（S10）：本机存储/偏好/日志搬到 prefs.cjs，1963 → 1769。
    # 2026-12-12（内存生命周期 Phase 0）：退出链路整块抽走——
    #              sidecar 进程树生命周期 → desktop/main/sidecarLifecycle.cjs
    #              （killProcessGroup / processGroupAlive / killSidecarTree /
    #               stopSidecar / stopSidecarAndWait / flushWorkspaceBeforeQuit /
    #               unloadLocalModelBeforeQuit），
    #              退出状态机 → desktop/main/quitCoordinator.cjs
    #              （before-quit / window-close / quit:prompt+ack / quit:confirm /
    #               quit:cancel / 双击 ⌘Q 强制退，共 11 条单测覆盖）。
    #              实测 1769 → 1537，预算按实测下调。
    # 2026-12-12（第二批）：取证参数解析（--screenshot 路径 / 等待 / 窗口尺寸）与
    #              「取证静音」判定搬进 `desktop/main/windowmode.cjs`
    #              （`resolveShotOptions` / `shouldMuteShotAudio`，纯函数、可单测），
    #              实测 1537 → 1529，预算按实测下调。
    "desktop/main/main.cjs": 1529,
    # 2026-12-11（G4 轨 A 首批）：6 个请求体改用生成类型、删掉手写的
    # LocalVisionOcrRequest，3426 → 3416，预算按实测下调。
    # 2026-12-12（Wave 4）：导出域请求体（样式 / 字幕导出）整块搬进
    # `lib/exportTypes.ts`，`api.ts` 只留再导出（+7 行）与删掉的 5 个 interface，
    # 3411 → 3362，预算按实测下调。
    # 2026-12-12（Wave 5 导出参数）：导出成片 API 的类型（源片 / 规划 / 请求体 /
    #              结果）整块搬进 `lib/exportApi.ts`，实测 3397 → 3214，按实测下调。
    # 2026-12-13（Q2 词库 / 风格库两域）：个人词库的类型 → `lib/lexiconApi.ts`，
    #              翻译风格库的类型 + 20 个方法 → `lib/styleMemoryApi.ts`
    #              （方法表由 `api.ts` 用 `...styleMemoryApi(req)` 展开，零运行时环），
    #              实测 3214 → 3016，按实测下调。
    # 2026-12-14（画面文字动态多段）：`LocalVisionOcrSegment` / `LocalVisionOcrResponse`
    #              搬进 `lib/visionOcrTypes.ts`（新增 3 个可选字段也落在那边），
    #              实测 2901 → 2864，按实测下调。
    # 2026-12-14（T6）：本机 TTS 的接口形状/方法 → `lib/ttsApi.ts`，AI 配置/单句判定/
    #              提案/结构建议/断句重排接口 → `lib/aiApi.ts`，字幕/章节/译文轨/复核/词库/质检
    #              → `lib/cuesApi.ts`，任务/报告/交接单/工作区状态 → `lib/opsApi.ts`，设置/诊断/模板
    #              → `lib/settingsApi.ts`（均只 import type 取形状，零运行期环）。实测 2864 → 2521 → 1131。
    # 2026-12-28：移除零调用 `exportStylePreview` 死方法，1131 → 1074。
    "desktop/renderer/src/lib/api.ts": 1074,
    # 2026-12-14（T6）：argparse 整块（930 行）搬到 `tools/kikusub/cmd_parser.py`，
    #              公共基础设施抽到 `cli_common.py`，四大命令族按域拆到
    #              `cmd_cues.py` / `cmd_ai.py` / `cmd_export.py` / `cmd_diag.py`；
    #              `kikusub.py` 只留入口分发与符号再导出，实测 5741 → 4869 → 146。
    "tools/kikusub/kikusub.py": 146,
    # ---- 原有两条（前端，2026-11-13 起冻结）：
    # 2026-12-11（S9 解环）：store 删掉 cueInsert / trackRemoval 两条再导出，2990 → 2988。
    # 2026-12-11（Wave 3 MRU）：切页要记 MRU、离开页要落盘草稿并交还焦点，先把两块
    #              纯逻辑搬走——正则转义改用 `lib/findMatches.ts::escapeRe()`（同一实现，
    #              原 `escapeRegExp` 删除）、toast 文案净化与计时器适配搬进 `lib/toast.ts`；
    #              再用腾出的行数接线 `setView(view, {recordHistory})` + `leaveView()`
    #              + `recordViewVisit()`。实测 2988 → 2986，预算随实测下调。
    # 2026-12-14（T6）：译文平行轨整块搬进 `lib/translations.svelte.ts`，导出面板状态与
    #              `setExport*` / `startExport` 动作搬进 `lib/exportStore.svelte.ts`，
    #              本机 TTS 状态与动作搬进 `lib/ttsStore.svelte.ts`（store 通过 bridge
    #              注入依赖并原样再导出，组件 import 路径不变）。实测 2980 → 2822 → 2141。
    "desktop/renderer/src/lib/store.svelte.ts": 170,
    "desktop/renderer/src/lib/lexicon.svelte.ts": 1840,
    "desktop/renderer/src/lib/styleMemory.svelte.ts": 1789,
    "desktop/renderer/src/lib/aiWorkspace.svelte.ts": 1681,
    "desktop/renderer/src/App.svelte": 1087,
    "desktop/renderer/src/views/ReviewView.svelte": 1769,
}


def _line_count(rel: str) -> int:
    return len((REPO_ROOT / rel).read_text(encoding="utf-8").splitlines())


def test_big_files_do_not_grow():
    offenders: list[str] = []

    for rel, budget in BUDGET.items():
        path = REPO_ROOT / rel
        assert path.exists(), f"预算表里的文件不见了：{rel}（改路径时同步更新 BUDGET）"
        now = _line_count(rel)
        if now > budget:
            offenders.append(f"{rel}: {now} 行（预算 {budget}，超出 {now - budget}）")

    assert offenders == [], (
        "这些文件已经太大，不允许继续变长：\n"
        + "\n".join(offenders)
        + "\n\n正确做法（三选一）：\n"
        "1. 新功能单开独立模块（前端放 `desktop/renderer/src/lib/` 无环纯模块，Python 放同层按域模块）；\n"
        "2. 需改旧逻辑时，整块抽离完整职责（单独 commit，行为不变）再接线，并同步下调 BUDGET；\n"
        "3. 确属少量纯接线、无可整块抽离的逻辑时，直接合理上调 BUDGET 并在提交信息里写清理由。\n"
        "严禁通过删注释、压单行、删空行或拆零碎碎片来凑行数过测试。"
    )


def test_budget_is_not_stale():
    """预算只该随文件变小而下调。比预算小很多说明忘了更新——否则预算会慢慢失去意义。"""
    stale: list[str] = []

    for rel, budget in BUDGET.items():
        now = _line_count(rel)
        if now < budget - 100:
            stale.append(f"{rel}: 现在 {now} 行，预算还写着 {budget}")

    assert stale == [], "文件明显小于预算了，把 BUDGET 调到实际值：\n" + "\n".join(stale)
