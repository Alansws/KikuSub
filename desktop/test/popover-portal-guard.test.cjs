'use strict';

/**
 * 守卫：业务组件里不许再手写「高 z-index 的绝对/固定定位弹层」。
 *
 * ## 为什么变成用例
 *
 * 2026-12-10 真机报障：B4 把 TTS 按钮挪到操作行第 2 位后，朗读弹层向左展开，
 * 被 `aside.inspector` 的 `overflow: hidden` 与 `.ins-scroll` 的 `overflow-y: auto`
 * 切掉左半边——只剩半个下拉框。根因不是边距算错，而是**弹层挂在会被裁的容器里**：
 * 只要祖先有 `overflow: hidden/auto/scroll/clip`、`backdrop-filter`、`transform`
 * 或只是一块窄容器，`position: absolute` 的弹层就会被裁 / 被包含块带偏。
 *
 * 同一天的全仓排查又找出译文轨菜单、清理标点、引擎列表、顶栏「⋯」、撤销历史
 * 五处同类隐患（都在带 `backdrop-filter` 或 `overflow` 的祖先里）。这类 bug
 * 编译期完全看不出来：每个组件单看都「对」，只有真机上贴着窗口边才露馅。
 *
 * ## 判据（能机械判，就不该靠人记得）
 *
 * 扫 `desktop/renderer/src/**\/*.svelte` 的 `<style>` 块，凡是同时满足
 *   1. `position: absolute` 或 `position: fixed`，且
 *   2. `z-index` ≥ 20（≥20 意味着它想盖住页面内容，是浮层而不是局部装饰）
 * 的规则，都必须在下面的白名单里。白名单**只许减不许加**：
 *   - 新增浮层一律走 `components/ui/PopoverControl.svelte`（同组件触发器）
 *     或 `lib/popoverAnchor.ts` 的 `use:anchorPopover`（触发器在别的组件）；
 *   - 两者都做了 portal + 视口夹紧，不需要组件自己写 `position` / `z-index`。
 *
 * 例外只有两类，都在 `ALLOWED` 里逐条写清了理由：
 *   - **遮罩**（`inset: 0` 的裸 `button`/`div`）：它的作用就是铺满整个视口；
 *   - **模态 / 独立小窗**：`ModalSheet`（210）、拖放遮罩（300）、首启与引擎安装
 *     向导（320）、Tooltip（320）、可拖动的偏好小窗（120）、浮动质检面板（70）。
 */

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const SRC = path.join(__dirname, '..', 'renderer', 'src');

/**
 * 白名单：`文件::选择器 -> 理由`。**只许减不许加。**
 *
 * 每一条都是「它本来就要盖住整屏」或「它是模态级容器，不是贴着触发器展开的
 * 浮层」。要加新条目，先问：能不能改成 `PopoverControl` / `anchorPopover`？
 */
const ALLOWED = new Map([
  // ---- 已有 portal 的浮层（逃生口已经对了，只是不走 PopoverControl） ----
  ['components/ui/PopoverControl.svelte::.ui-pop', 'Popover 原语本身（280）：portal + 夹紧的唯一实现'],
  ['components/ui/InfoTooltip.svelte::.ui-tip', 'Tooltip 原语（320）：已 portal 到 body 并夹紧'],
  ['components/review/ReviewContextMenu.svelte::.ctx-menu', '右键菜单（71）：use:portal + clampMenuPoint，坐标已夹紧'],
  ['components/review/ReviewContextMenu.svelte::.ctx-backdrop', '右键菜单遮罩（70），与菜单同一个 portal'],
  ['components/import/ImportContextMenus.svelte::.ctx-menu', '导入页右键菜单（71）：use:portal + clampMenuPoint'],
  ['components/import/ImportContextMenus.svelte::.ctx-backdrop', '导入页右键菜单遮罩（70）'],
  ['components/tts/TtsManagerModal.svelte::.tts-modal-root', '音色库独立小窗（60）：use:portal 挂在 body，居中模态'],
  ['components/settings/FloatingPreferencesWindow.svelte::.pref-window', '可拖动 / 可缩放的偏好小窗（120）：portal + clampFloatBox'],
  ['components/review/LexiconLookupPopover.svelte::.lookup-scrim', '词库速查的轻遮罩（270）：use:portal 铺满视口，层级低于 PopoverControl（280）'],
  ['components/review/UncertainNotePopover.svelte::.unc-pop', '疑难备注轻量非模态浮层（311）：use:portal 挂在 body 并按视口夹紧，按动态行坐标定位'],
  ['components/review/UncertainNotePopover.svelte::.unc-pop-backdrop', '疑难备注浮层的透明关闭遮罩（310）：use:portal 铺满视口'],
  // ---- 模态 / 全屏遮罩（作用就是铺满视口，不是贴着触发器展开） ----
  ['App.svelte::.overlay', '首启 / 内核未连接 / 退出中的全屏遮罩（200），必须盖住整窗'],
  ['App.svelte::.fs-exit-veil', '全屏退出 90ms 纯黑溶解幕（9999）：inset: 0; pointer-events: none 整屏遮罩，非触发器浮层'],
  ['components/EngineSetup.svelte::.setup-overlay', '引擎安装向导的模态层（320）'],
  ['components/FirstRun.svelte::.setup-overlay', '首启向导的模态层（320）'],
  ['components/ui/ModalSheet.svelte::.ui-sheet-backdrop', '通用模态纸（210），由 ModalSheet 统一管'],
  ['components/BatchQueueModal.svelte::.bq-backdrop', '批量队列可拖拽独立弹窗遮罩（215）：use:portal 挂在 body，铺满视口'],
  ['components/CommandPaletteHost.svelte::.cmd-scrim', 'Spotlight 风格全局命令面板遮罩（220）：铺满视口的居中模态层'],
  ['components/ui/WindowDropOverlay.svelte::.ui-drop', '整窗拖放提示（300），必须盖住整窗'],
  ['components/review/ReviewVoiceDialog.svelte::.vd', '「新建克隆音色」小表（81）：use:portal 挂在 body，居中模态'],
  ['components/review/ReviewVoiceDialog.svelte::.vd-backdrop', '上面那张小表的遮罩（80）'],
  ['components/ArbitrationDialog.svelte::.arb-dialog', 'AI 判定对话框（70）：可拖动，自带 clampFloatBox'],
  ['components/QaPanel.svelte::.qa-panel.floating', '浮动质检面板（70）：可拖动，自带 clampBox + resize 夹紧'],
  ['components/review/ReviewStage.svelte::.stage .player .frame:fullscreen, .stage .player .frame.is-fullscreen', '核对台全屏 / 剧场全屏容器（90）：整屏覆盖，不是贴着触发器展开的浮层'],
  // ---- 常驻 HUD / 全局提示：不是「点开才出现的弹层」，不存在裁切风险谱系 ----
  ['App.svelte::.toast', '全局 toast（250）：fixed 居中，生命周期由 store 管'],
  ['App.svelte::.lexicon-anchor-wrap', '词库速查的 1×1 定位锚点（60）：不是面板，面板已 portal'],
  ['components/AgentMonitorDrawer.svelte::.agent-drawer', '右下角代理抽屉（60）：fixed 贴边，宽度/高度都按视口算'],
  ['components/Inspector.svelte::.inspector', '右侧检查器本体（20）：布局容器，不是浮层'],
  ['components/ChapterDraftBar.svelte::.draft-hud-anchor', '走带条上方的章节草稿 HUD（35）：活在 .transport 里，宽度按父级夹'],
  ['components/SelectionBar.svelte::.sel-hud-anchor', '走带条上的选区 HUD（30）：同上'],
  ['components/review/AudioRescueBar.svelte::.rescue-hud-anchor', '走带条上方的急救候选 HUD（40）：同上'],
  ['components/ui/FloatingPill.svelte::.ui-pill-bottom-center', 'FloatingPill 的定位变体（40）：常驻提示条，不是触发器弹层'],
  ['components/ui/FloatingPill.svelte::.ui-pill-bottom-right', 'FloatingPill 的定位变体（40）'],
  ['components/ui/FloatingPill.svelte::.ui-pill-top-center', 'FloatingPill 的定位变体（40）'],
  ['components/style/StyleBulkBar.svelte::.bulk-bar', '风格库多选浮动底栏（20）：页面内常驻操作条，不是贴着触发器展开的浮层'],
]);

/** 取 `<style>` 块（首个；这些组件都只有一块）。 */
function styleOf(file) {
  const text = fs.readFileSync(file, 'utf8');
  const m = text.match(/<style>([\s\S]*?)<\/style>/);
  return m ? m[1] : '';
}

function walk(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, out);
    else if (entry.name.endsWith('.svelte')) out.push(full);
  }
  return out;
}

/**
 * 解析出「选择器 -> 声明体」。只认最外层规则（够用，且不引依赖）：
 * 注释先剥掉——这些样式块里写着大段「为什么这么写」，里面会出现
 * `position: absolute` 这类词，不剥会把注释当声明。
 */
function rules(css) {
  const clean = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const out = [];
  // 去掉 @keyframes / @media 的嵌套会把花括号打乱，这里按「最近的选择器」粗糙配对：
  // 本用例只关心最外层规则，@media 里的规则由下面的 stripAtBlocks 处理。
  for (const m of clean.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    out.push({ selector: m[1].replace(/\s+/g, ' ').trim(), body: m[2] });
  }
  return out;
}

/** 找出所有「高 z-index 且绝对/固定定位」的规则。 */
function floatingRules() {
  const found = [];
  for (const file of walk(SRC)) {
    const rel = path.relative(SRC, file).replace(/\\/g, '/');
    const css = styleOf(file);
    if (!css) continue;
    for (const { selector, body } of rules(css)) {
      const positioned = /position\s*:\s*(absolute|fixed)/.test(body);
      if (!positioned) continue;
      const z = body.match(/z-index\s*:\s*(-?\d+)/);
      if (!z || Number(z[1]) < 20) continue;
      // 只取最后一段选择器做键（`.a, .b {` 这种逗号组按整串记，便于白名单精确匹配）
      found.push({ file: rel, selector, z: Number(z[1]) });
    }
  }
  return found;
}

function keyOf(rule) {
  return `${rule.file}::${rule.selector}`;
}

test('没有白名单之外的手写高 z-index 弹层', () => {
  const offenders = floatingRules()
    .filter((rule) => !ALLOWED.has(keyOf(rule)))
    .map((rule) => `${keyOf(rule)}（z-index: ${rule.z}）`);

  assert.deepEqual(
    offenders,
    [],
    [
      '这些组件还在手写会脱离正常层叠流的浮层：',
      ...offenders,
      '',
      '做法（二选一，都能一次解决裁切）：',
      '  · 触发器与面板在同一个组件 → components/ui/PopoverControl.svelte',
      '    （portal 到 body + computePopoverPosition 翻转/夹紧，组件不写 position / z-index）；',
      '  · 触发器在父组件（例如顶栏按钮 + 面板子组件）→ lib/popoverAnchor.ts 的 use:anchorPopover。',
      '',
      '如果确实是「整屏模态 / 遮罩 / 可拖动小窗」，把它加进本文件的 ALLOWED 并写清理由。',
      '白名单只许减不许加：加一条之前先确认它真的不是「贴着触发器展开的浮层」。',
    ].join('\n'),
  );
});

test('白名单里每一条都还在用（防止名单烂掉）', () => {
  const present = new Set(floatingRules().map(keyOf));
  const stale = [...ALLOWED.keys()].filter((key) => !present.has(key));
  assert.deepEqual(
    stale,
    [],
    `这些白名单条目已经不存在了，删掉它们（白名单只许减不许加）：\n${stale.join('\n')}`,
  );
});

test('PopoverControl 是唯一的浮层实现：它必须 portal 并夹紧', () => {
  const text = fs.readFileSync(
    path.join(SRC, 'components', 'ui', 'PopoverControl.svelte'),
    'utf8',
  );
  assert.match(text, /use:portal/, '必须 portal 到 body：否则祖先 overflow 会裁掉它');
  assert.match(text, /computePopoverPosition/, '必须走 floatingPosition 的翻转 + 夹紧纯函数');
  assert.match(
    text,
    /window\.addEventListener\('scroll',\s*onReflow,\s*true\)/,
    "scroll 必须用捕获阶段：祖先容器内部滚动不冒泡到 window",
  );
  assert.match(text, /ResizeObserver/, '内容变高变矮时要重算，不能错位漂浮');
});

test('anchorPopover 也是 portal + 夹紧', () => {
  const text = fs.readFileSync(path.join(SRC, 'lib', 'popoverAnchor.ts'), 'utf8');
  assert.match(text, /document\.body\.appendChild/, '必须挂到 body');
  assert.match(text, /computePopoverPosition/, '必须走同一份夹紧纯函数');
  assert.match(text, /addEventListener\('scroll',\s*place,\s*true\)/, 'scroll 必须用捕获阶段');
});

test('迁移后的弹层不再自己写 position / z-index', () => {
  // 这条守的是「迁了一半」：面板挂进 PopoverControl 了，CSS 里还留着
  // `position: absolute; z-index: 61`——两套定位会互相打架（实测会偏移）。
  const migrated = [
    ['components/inspector/TtsControls.svelte', '.tts-pop'],
    ['components/inspector/TrackBar.svelte', '.tb-menu-inner'],
    ['components/PunctCleanPanel.svelte', '.punct-panel'],
    ['components/EngineSwitch.svelte', '.ec-menu-inner'],
    ['components/review/ReviewHeader.svelte', '.clean-menu-inner'],
    ['components/review/ReviewHeader.svelte', '.sub-menu-inner'],
    ['components/Toolbar.svelte', '.hist-panel-inner'],
  ];

  const offenders = [];
  for (const [rel, selector] of migrated) {
    const css = styleOf(path.join(SRC, rel));
    const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const re = new RegExp(`(?:^|\\n)\\s*\\${'{'}?`.replace('\\{', '{') + escaped);
    void re;
    // 直接按解析出的规则找，避免正则转义踩坑
    const rule = rules(css).find((r) => r.selector === selector);
    if (!rule) continue; // 选择器可能改名，由上面的白名单用例兜住
    if (/position\s*:\s*(absolute|fixed)/.test(rule.body)) {
      offenders.push(`${rel} ${selector}: position 应交给 PopoverControl`);
    }
    if (/z-index\s*:/.test(rule.body)) {
      offenders.push(`${rel} ${selector}: z-index 应交给 PopoverControl`);
    }
  }

  assert.deepEqual(offenders, [], `迁移后的面板还在自己定位：\n${offenders.join('\n')}`);
});
