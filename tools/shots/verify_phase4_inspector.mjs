#!/usr/bin/env node
/**
 * Phase 4（右侧边栏「当前条目」与外壳彻底重构）无窗口界面验收脚本。
 *
 * 全程走主进程 `--screenshot` 透明无窗路径，验证全部核心改造点：
 *   1. 单译文轨时不渲染神秘 `zh-Hans` 下拉框，译文标题显示可读中文名 `译文 · 简体中文`，
 *      顶部 `.display-row` 收敛为 32px 单行轨控条（全同步时静默、`⋯` 菜单内保留完整读数与操作）；
 *   2. 底部 `.meta-foot`（InspectorMeta）已彻底移除；
 *   3. 当前句卡片支持展开起止时间微调条（8 键：起止 ±0.1s / 播放头 / 贴齐邻句），微调即时生效并进历史；
 *   4. 文本框角标实时展示字数与 CPS，检测到 `\n` 浮现「合为单行」一键清理；
 *   5. 常态隐藏大号灰掉的「更新此行」按钮，仅 dirty 时浮现「保存 ⌘↵ / 还原」条；
 *   6. 操作行（试听 / 聚焦 / 切分 / 复制 / 删除 + 轻量 TTS `[🔊|▾]`）全员一行不折行、不溢出；
 *      点「切分」可在播放头/中点把字幕一分为二；
 *   7. 轻量 TTS 弹出层（音色 / 语速 / 截取建音色 / 管理音色）及独立音色管理小窗正常开关；
 *   8. 纠偏助手默认收折为 36px 紧凑条，手动展开/收起正常，有 B 稿差异时自动展开；
 *   9. 顶层三页签保活切换不丢失子页签状态；
 *  10. 采集亮/暗双主题截图供视觉复核。
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-phase4-inspector');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');

const CUES = [
  { start: 0.5, end: 3.5, text: '脳みそが\n気持ちいいこと求め出してる' }, // 含 \n，测试合为单行 + 切分 + 微调
  { start: 4.0, end: 5.0, text: 'あいうえお' }, // 译文 16 字/1s → CPS 超标高亮
  { start: 5.5, end: 8.2, text: 'もっと近くで聞いてくれる？' }, // 干净句（测试默认收折 36px）
  { start: 9.0, end: 11.4, text: 'ずっとここにいてね' },
];

const ZH = [
  '脑子已经开始\n渴望快感了呢',
  '一二三四五六七八九十十一十二十三',
  '能再靠近一点听吗？',
  '一直留在这里吧',
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const until = async (fn, ms = 10000) => {
      const end = Date.now() + ms;
      while (Date.now() < end) {
        const hit = fn();
        if (hit) return hit;
        await sleep(80);
      }
      return null;
    };
    const text = (el) => (el ? el.textContent.trim().replace(/\s+/g, ' ') : null);
    const rows = () => [...document.querySelectorAll('.row')];
    const inspTabs = () => [...document.querySelectorAll('.insp-tab')];
    const findInspTab = (label) => inspTabs().find((b) => (b.textContent ?? '').includes(label));
    const setVal = (el, value) => {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
      setter.call(el, value);
      el.dispatchEvent(new Event('input', { bubbles: true }));
    };

    if (!(await until(() => rows().length >= 4 && document.querySelector('.line.sub')))) {
      return JSON.stringify({ error: '种子未加载', rows: rows().length });
    }
    await sleep(300);

    const out = {};
    const inspectorRect = document.querySelector('.inspector')?.getBoundingClientRect();

    // 1. 顶部 32px 单行轨控条 & 无神秘 zh-Hans 下拉
    const displayRow = document.querySelector('.display-row');
    out.displayRowHeight = displayRow ? Math.round(displayRow.getBoundingClientRect().height) : 0;
    out.hasLangSelectOnSingleTrack = Boolean(document.querySelector('.display-row .lang-sel'));
    out.targetHeaderLabel = text(document.querySelectorAll('.cue-card .edit-label')[1]?.querySelector('span'));
    out.hasRawZhHansInCuePane = (document.querySelector('.ins-scroll')?.textContent ?? '').includes('zh-Hans');

    // 打开 ⋯ 菜单校验整轨状态与菜单项
    document.querySelector('.track-bar .tb-more')?.click();
    await sleep(150);
    out.trackMenuHead = text(document.querySelector('.tb-menu .tb-menu-head'));
    out.trackMenuItems = [...document.querySelectorAll('.tb-menu button[role="menuitem"]')].map((b) => text(b));
    // 菜单关闭：面板现在由 PopoverControl 管，透明 backdrop 已经删掉；
    // 再点一次触发器就是关（原语的 toggle 语义）。
    document.querySelector('.track-bar .tb-more')?.click();
    await sleep(120);

    // 2. 彻底移除底部 InspectorMeta（时间码不截断移到第 7 步，按新的只读读数判定）
    out.hasInspectorMeta = Boolean(document.querySelector('.inspector .meta-foot'));

    // 3. 纠偏助手**默认展开**（2026-12-09 用户要求），且可手动收起再展开
    const assistantEl = document.querySelector('.assistant');
    out.assistantDefaultExpanded =
      Boolean(assistantEl?.classList.contains('expanded')) &&
      Boolean(document.querySelector('.assistant .second-opinion'));
    out.assistantExpandedHeight = assistantEl ? Math.round(assistantEl.getBoundingClientRect().height) : 0;
    out.assistantStatus = text(document.querySelector('.assistant .ra-status'));
    document.querySelector('.assistant .ra-toggle')?.click();
    await sleep(200);
    out.assistantCollapsedHasCard = Boolean(document.querySelector('.assistant .second-opinion'));
    out.assistantCollapsedHeight = assistantEl ? Math.round(assistantEl.getBoundingClientRect().height) : 0;
    // 收折态保留两个快捷动作（重听 / AI判定）
    out.assistantQuickButtons = [...document.querySelectorAll('.assistant .ra-acts button')]
      .map((b) => text(b))
      .filter(Boolean);
    document.querySelector('.assistant .ra-toggle')?.click();
    await sleep(180);
    out.assistantReexpanded = Boolean(document.querySelector('.assistant.second-opinion, .assistant.expanded .second-opinion'));

    // 4. 操作行全员单行且不溢出右侧检查器
    const actBtns = [...document.querySelectorAll('.cue-actions button')].filter(
      (b) => b.getBoundingClientRect().width > 0,
    );
    const actRects = actBtns.map((b) => b.getBoundingClientRect());
    const minTop = Math.min(...actRects.map((r) => r.top));
    const maxTop = Math.max(...actRects.map((r) => r.top));
    const maxRight = Math.max(...actRects.map((r) => r.right));
    out.actionRowCount = actBtns.length;
    out.actionRowSingleLine = maxTop - minTop <= 4;
    out.actionRowFitsInspector = inspectorRect ? maxRight <= inspectorRect.right + 1 : false;

    // 5. 实时字数 / CPS 与句内「合为单行」
    out.cue0Metrics = [...document.querySelectorAll('.cue-card .metric-pill')].map((el) => text(el));
    out.cue0FlatBtnCount = document.querySelectorAll('.cue-card .flat-btn').length;
    document.querySelector('.cue-card .flat-btn')?.click();
    await until(() => document.querySelectorAll('.cue-card .flat-btn').length === 1, 5000);
    await sleep(200);
    out.cue0FlatBtnAfterSourceFlatten = document.querySelectorAll('.cue-card .flat-btn').length;
    out.cue0SourceAfterFlatten = document.querySelector('.cue-card textarea:not(.sub)')?.value ?? '';

    // 切到第 2 句（超速中文译文），检查 metric-pill 告警色
    rows()[1].click();
    await sleep(220);
    const trMetricEl = document.querySelectorAll('.cue-card .metric-pill')[1];
    out.cue1TargetMetricText = text(trMetricEl);
    out.cue1TargetMetricAlert = Boolean(
      trMetricEl?.classList.contains('warn') || trMetricEl?.classList.contains('error'),
    );

    // 6. 常态隐藏保存条；仅 dirty 时浮现，支持还原与保存
    out.dirtyBarInitiallyHidden = !document.querySelector('.cue-card .dirty-bar');
    const srcArea = document.querySelector('.cue-card textarea:not(.sub)');
    const origSrc = srcArea.value;
    setVal(srcArea, origSrc + '！');
    await sleep(120);
    out.dirtyBarShownWhenEdited = Boolean(document.querySelector('.cue-card .dirty-bar'));
    document.querySelector('.cue-card .dirty-revert')?.click();
    await sleep(120);
    out.revertedBackToOrig = srcArea.value === origSrc && !document.querySelector('.cue-card .dirty-bar');

    // 7. 时间微调条已整块移除（2026-12-09）：时间码是读数，起止直接在波形上拖
    rows()[2].click();
    await sleep(220);
    out.nudgeRemoved = !document.querySelector('.cue-card .tc-nudge');
    out.nudgeToggleRemoved = !document.querySelector('.cue-card .tc-toggle');
    out.nudgeChipCount = document.querySelectorAll('.cue-card .tc-chip').length;
    out.tcIsNotButton = !document.querySelector('.cue-card .cue-tc-btn');
    const tcEl = document.querySelector('.cue-card .cue-tc');
    out.tcText = text(tcEl);
    // 读数不截断：没有 text-overflow: ellipsis，且没有被压成「⋯」
    out.tcNotTruncatedText = Boolean(out.tcText) && !out.tcText.includes('…') && !out.tcText.includes('...');
    out.tcFitsOrWraps = tcEl ? tcEl.scrollWidth <= tcEl.clientWidth + 1 || tcEl.scrollHeight > tcEl.clientHeight : false;
    out.tcTitle = tcEl?.getAttribute('title') ?? '';

    // 8. 轻量 TTS 弹出层 + 独立音色管理小窗
    document.querySelector('.tts-slot .tts-more')?.click();
    await sleep(180);
    out.ttsPopOpened = Boolean(document.querySelector('.tts-pop'));
    document.querySelector('.tts-pop .tts-manage-btn')?.click();
    await sleep(200);
    out.ttsModalOpened = Boolean(document.querySelector('.tts-modal-card'));
    document.querySelector('.tts-modal-head button')?.click();
    await sleep(150);
    out.ttsModalClosed = !document.querySelector('.tts-modal-card');

    // 9. 检查器操作行：切分已撤掉；导出片段 / 删除收进 ⋯ 菜单（Stage 5），菜单项带文字与 title
    out.inspectorHasSplitBtn = Boolean(document.querySelector('.cue-actions .split-cue'));
    out.cueActionsHasMore = Boolean(document.querySelector('.cue-actions .cue-more'));
    document.querySelector('.cue-actions .cue-more')?.click();
    await until(() => document.querySelector('.cue-more-menu [data-export-clip]'), 3000);
    await sleep(120);
    const clipBtn = document.querySelector('.cue-more-menu [data-export-clip]');
    out.inspectorExportLabel = text(clipBtn);
    out.inspectorExportTitle = clipBtn?.getAttribute('title') ?? '';
    out.inspectorMenuHasDelete = Boolean(document.querySelector('.cue-more-menu [data-cue-delete]'));
    document.querySelector('.cue-actions .cue-more')?.click();
    await sleep(150);
    // 切分仍在右键菜单里（不是消失，只是不再占用检查器的高频操作行）。
    // 2026-12-09 同时修了「表格行右键时切分项不出现」的老 bug（判据原本拿的是
    // 这句的起点）。这里直接从表格行右键，不许先挪播放头。
    document.querySelectorAll('.row')[2].dispatchEvent(
      new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 400, clientY: 400 }),
    );
    await sleep(320);
    out.menuHasSplit = [...document.querySelectorAll('.ctx-menu .ctx-item')].some((b) =>
      (b.textContent ?? '').includes('切割字幕'),
    );
    out.menuHasFlag = Boolean(document.querySelector('[data-ctx-flag]'));
    out.menuHasClip = Boolean(document.querySelector('[data-ctx-clip]'));
    out.menuLabels = [...document.querySelectorAll('.ctx-menu .ctx-item')].map((b) => text(b));
    document.querySelector('.ctx-backdrop')?.click();
    await sleep(200);

    // 10. 顶层页签保活验证（切去质检→时间轴→章节→质检→当前条目）
    findInspTab('质检待核')?.click();
    await until(() => document.querySelector('.qa-panel.docked .qa-source-sel'));
    const srcSel = document.querySelector('.qa-panel.docked .qa-source-sel');
    if (srcSel) {
      const opt = [...srcSel.options].find((o) => (o.textContent ?? '').includes('时间轴'));
      if (opt) {
        srcSel.value = opt.value;
        srcSel.dispatchEvent(new Event('change', { bubbles: true }));
      }
    }
    await sleep(160);
    findInspTab('章节')?.click();
    await sleep(160);
    findInspTab('质检待核')?.click();
    await sleep(180);
    const srcSel2 = document.querySelector('.qa-panel.docked .qa-source-sel');
    out.qaSourceKeptAlive = srcSel2 ? text(srcSel2.options[srcSel2.selectedIndex]) : '';

    // 回到「当前条目」并选中第 1 句，留在干净默认态供亮色截图复核
    findInspTab('当前条目')?.click();
    await sleep(180);
    rows()[0].click();
    await sleep(250);

    return JSON.stringify(out);
  })()
`;

function ensureMedia() {
  if (fs.existsSync(MEDIA)) return;
  fs.mkdirSync(BASE, { recursive: true });
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=15',
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA,
  ]);
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify(
      {
        mediaPath: MEDIA,
        cues: CUES,
        translations: { lang: 'zh-Hans', texts: ZH },
        qaOpen: false,
      },
      null,
      2,
    ),
    'utf8',
  );
  return seedPath;
}

function runShot(theme, evalScript) {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  const profile = path.join(BASE, `profile-${theme}`);
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const shotPath = path.join(BASE, `phase4-inspector-${theme}.png`);
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '2500',
    KIKUSUB_APPEARANCE: theme,
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, `data-${theme}`),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, `prefs-${theme}.json`),
    KIKUSUB_DEV_SEED: ensureSeed(),
    KIKUSUB_DEV_EVAL: evalScript,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      [
        'electron',
        '.',
        `--user-data-dir=${profile}`,
        `--screenshot=${shotPath}`,
        ...extra,
      ],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 180_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-800));
  }
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error(`渲染进程没有回传结果 (${theme})`);
  return { data: JSON.parse(line.slice('[eval] '.length)), shotPath };
}

const failures = [];
function check(name, condition, detail) {
  if (condition) console.log(`  ✓ ${name}`);
  else {
    failures.push(`${name}${detail ? ` → ${JSON.stringify(detail)}` : ''}`);
    console.error(`  ✗ ${name}${detail ? ` → ${JSON.stringify(detail)}` : ''}`);
  }
}

function main() {
  ensureMedia();
  const { data, shotPath: lightShot } = runShot('light', EVAL);
  if (data.error) throw new Error(`${data.error} (${JSON.stringify(data)})`);

  check('顶部轨控条为 ≤36px 单行且无单轨 zh-Hans 下拉框', data.displayRowHeight <= 36 && data.hasLangSelectOnSingleTrack === false, data);
  check('译文标题显示可读中文名「译文 · 简体中文」且检查器无裸 zh-Hans', data.targetHeaderLabel === '译文 · 简体中文' && data.hasRawZhHansInCuePane === false, data);
  check('⋯ 菜单展示完整轨读数与操作项', (data.trackMenuHead ?? '').includes('简体中文') && (data.trackMenuHead ?? '').includes('全部同步') && (data.trackMenuItems ?? []).includes('删除译文'), data.trackMenuHead);
  check('底部冗余 InspectorMeta (.meta-foot) 已彻底移除', data.hasInspectorMeta === false, data);
  check(
    '纠偏助手默认展开，可手动收起（≤40px）再展开，收折态保留快捷动作',
    data.assistantDefaultExpanded === true &&
      data.assistantCollapsedHasCard === false &&
      data.assistantCollapsedHeight <= 40 &&
      data.assistantReexpanded === true,
    data,
  );
  check('高频操作行全员单行且不溢出检查器右缘', data.actionRowSingleLine === true && data.actionRowFitsInspector === true, data);
  check('实时字数/CPS 角标与「合为单行」按钮生效', data.cue0FlatBtnCount === 2 && data.cue0FlatBtnAfterSourceFlatten === 1 && !data.cue0SourceAfterFlatten.includes('\n'), data);
  check('超速中文译文角标高亮告警色', data.cue1TargetMetricAlert === true && (data.cue1TargetMetricText ?? '').includes('字/s'), data);
  check('常态隐藏保存条、dirty 时浮现并支持一键还原', data.dirtyBarInitiallyHidden === true && data.dirtyBarShownWhenEdited === true && data.revertedBackToOrig === true, data);
  check('起止时间微调条与「微调」按钮已整块移除', data.nudgeRemoved === true && data.nudgeToggleRemoved === true && data.nudgeChipCount === 0, data);
  check('时间码是不可点的读数、不被截成省略号，并带完整时间悬停提示', data.tcIsNotButton === true && data.tcNotTruncatedText === true && /时长/.test(data.tcTitle ?? ''), data);
  check('轻量 TTS 弹出层与独立音色管理小窗开关正常', data.ttsPopOpened === true && data.ttsModalOpened === true && data.ttsModalClosed === true, data);
  check(
    '切分已从检查器操作行撤掉，但右键菜单里仍在',
    data.inspectorHasSplitBtn === false && data.menuHasSplit === true,
    data,
  );
  check(
    '导出片段 / 删除收进操作行 ⋯ 菜单，菜单项带文字与说明',
    data.cueActionsHasMore === true &&
      (data.inspectorExportLabel ?? '').includes('导出') &&
      /导出这一句的音频片段/.test(data.inspectorExportTitle ?? '') &&
      data.inspectorMenuHasDelete === true,
    {
      label: data.inspectorExportLabel,
      title: data.inspectorExportTitle,
      hasDelete: data.inspectorMenuHasDelete,
    },
  );
  check('右键菜单带疑难标记与音频片段两个入口', data.menuHasFlag === true && data.menuHasClip === true, data.menuLabels);
  check('顶层三页签切换保活，质检子页签严格停留在「时间轴」', (data.qaSourceKeptAlive ?? '').includes('时间轴'), data.qaSourceKeptAlive);

  // 补拍暗色主题截图
  const darkEval = String.raw`
    (async () => {
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      const until = async (fn, ms = 10000) => {
        const end = Date.now() + ms;
        while (Date.now() < end) { if (fn()) return true; await sleep(80); }
        return false;
      };
      await until(() => document.querySelectorAll('.row').length >= 4);
      await sleep(250);
      document.documentElement.dataset.theme = 'dark';
      try { localStorage.setItem('kikusub.appearance', 'dark'); } catch {}
      await sleep(250);
      return JSON.stringify({ ok: true, theme: document.documentElement.dataset.theme });
    })()
  `;
  const { shotPath: darkShot } = runShot('dark', darkEval);

  console.log(`\n亮色截图：${lightShot}`);
  console.log(`暗色截图：${darkShot}`);
  if (failures.length) {
    console.error(`\n${failures.length} 项失败`);
    process.exit(1);
  }
  console.log('\n全部通过');
}

main();
