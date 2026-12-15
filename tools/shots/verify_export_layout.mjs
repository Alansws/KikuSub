#!/usr/bin/env node
/**
 * 导出页布局的无窗口回归（2026-12 前端优化 · B2 / P4 / P3-5）。
 *
 * 这条脚本守的是**导出页这一轮改动的几何**，因为这些改动全靠肉眼很难判断：
 *
 *   - **P4-1**：视频区不留纯黑死区。视频容器自适应撑满卡片高度，横屏时
 *     不再因 `aspect-ratio` 留 letterbox（实测旧版有 70px 死地）。
 *   - **P4-2**：顶部子工具栏整条删掉。「导出范围」与「回到核对台」搬进
 *     预览卡的卡片头，不再和卡片头信息重叠。
 *   - **P4-3 / P4-4**：规格**只留一处**（底部规格卡）。右下角摘要只留
 *     核心预估（`预计 740 KB · 7s`），不再复述分辨率 / 平台推荐。
 *   - **P4-5 / A4**：导出右栏每行 `scrollWidth <= clientWidth`（无横向溢出），
 *     且在**最小窗 1080×680** 下同样成立。`InsetRow` 的 `nowrap` 是**可选**的，
 *     不许全局改成 nowrap（否则设置窗最窄 600px 时会裁切）。
 *   - **P3-5**：右栏宽度 = 全站 `--inspector-w`（348px），与核对台对齐。
 *   - **A4 硬约束**：底部裁切台与规格卡 `flex-shrink: 0` —— 在最小窗下
 *     绝不被视频区压扁或挤出视口。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现。断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_export_layout.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_export_layout.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-export-layout');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'export-layout.png');

const CUES = [
  { start: 1.5, end: 2.5, text: 'よう、久しぶり。' },
  { start: 3.0, end: 4.0, text: 'お前変わったな、本当。' },
  { start: 6.0, end: 7.0, text: 'ここで待っていたんだよ、ずっと。' },
];

/** 量一屏的导出页几何。 */
const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    // 先进导出页（按文案定位，不依赖侧栏索引），再等计划与波形回来
    const navItem = [...document.querySelectorAll('.sb-item')].find(
      (el) => (el.getAttribute('aria-label') || '').startsWith('导出'),
    );
    navItem?.click();
    await sleep(2600);
    const box = (sel) => {
      const el = document.querySelector(sel);
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { x: r.x, y: r.y, w: r.width, h: r.height, top: r.top, right: r.right, bottom: r.bottom };
    };
    const stage = box('.export-stage');
    const scroll = box('.stage-scroll');
    const viewport = box('.viewport-stage');
    const canvas = box('.canvas-box');
    const trim = box('.trim-panel');
    // 2026-12-10 舞台定高：底部规格卡换成固定 64px 任务条（ExportStageStatus）
    const spec = box('.stage-status');
    const inspector = box('.export-inspector');
    const monitorTop = box('.monitor-top');
    const headExtra = box('.monitor-head-extra');
    const headRight = box('.monitor-head-extra') ? null : null;

    // 右栏每一行的横向溢出
    const overflowRows = [];
    for (const row of document.querySelectorAll('.export-inspector .ui-row')) {
      if (row.scrollWidth > row.clientWidth + 1) {
        overflowRows.push({
          label: (row.querySelector('.ui-row-label')?.textContent || '').trim(),
          scrollWidth: row.scrollWidth,
          clientWidth: row.clientWidth,
        });
      }
    }

    // 规格在同屏出现几次
    const specText = (el) => (el?.textContent || '').trim();
    const resolutionOccurrences = [...document.querySelectorAll('.export-inspector .ui-row, .stage-status, .foot-summary')]
      .map(specText)
      .filter((t) => /\d+×\d+/.test(t))
      .map((t) => t.slice(0, 40));

    // 工具栏还有没有独立的子工具栏（.stage-bar）
    const hasStageBar = Boolean(document.querySelector('.stage-bar'));

    // 视口内是否装得下（裁切台与规格卡都必须在视口内）
    const viewH = window.innerHeight;
    const trimVisible = trim ? trim.bottom <= viewH + 1 : null;
    const specVisible = spec ? spec.bottom <= viewH + 1 : null;

    // 视频区里有没有纯黑死区：画面底边到舞台底边的空白高度
    const deadZone = viewport && canvas
      ? Math.max(0, Math.round(viewport.bottom - canvas.bottom))
      : null;

    // 卡片头必须**一行**（窄窗下不许折成三行）。
    // 用竖直中心比顶边：标签与下拉框高度不同，顶边天然差几像素。
    const headCenters = [...document.querySelectorAll(
      '.monitor-top .monitor-head-extra > *, .monitor-top .monitor-title',
    )].map((el) => {
      const r = el.getBoundingClientRect();
      return Math.round(r.top + r.height / 2);
    });
    const headRows = headCenters.length
      ? new Set(headCenters.map((c) => Math.round(c / 12))).size
      : 0;

    // 卡片头里的控件不许被裁切。
    //
    // **下拉框（当前值）必须完整**；标签允许省略号 —— 空间不够时标签先让位
    // （这是刻意设计，不是 bug）。
    const clippedHead = [];
    const headBox = document.querySelector('.monitor-top')?.getBoundingClientRect();
    for (const el of document.querySelectorAll(
      '.monitor-top .monitor-head-extra select, .monitor-top .monitor-head-extra .clip-label',
    )) {
      const r = el.getBoundingClientRect();
      if (headBox && (r.right > headBox.right + 1 || r.left < headBox.left - 1)) {
        clippedHead.push({
          cls: el.className || el.tagName,
          left: Math.round(r.left),
          right: Math.round(r.right),
          headLeft: Math.round(headBox.left),
          headRight: Math.round(headBox.right),
        });
      }
      const isSelect = el.tagName === 'SELECT';
      if (isSelect && el.scrollWidth > el.clientWidth + 1) {
        clippedHead.push({ cls: el.className || el.tagName, clipped: true, isSelect });
      }
    }

    return JSON.stringify({
      stage, scroll, viewport, canvas, trim, spec, inspector, monitorTop, headExtra,
      headRowCount: headRows,
      headCenters,
      clippedHead,
      overflowRows,
      resolutionOccurrences,
      hasStageBar,
      trimVisible,
      specVisible,
      deadZone,
      viewH,
      scopeLabel: (document.querySelector('.scope-main')?.textContent || '').trim(),
      scopeCount: (document.querySelector('.scope-main .scope-count')?.textContent || '').trim(),
      // D2：顶栏不许再有「自定义起止时间」的手输框（F4 的根因之一）。
      manualTimeInputs: [...document.querySelectorAll('.monitor-top input[type="text"]')].length,
      // 右侧只剩 2 个页签，且不再有「字幕样式」这个平级页签。
      inspectorTabs: [...document.querySelectorAll('.inspector-head .seg-item, .inspector-head button')]
        .map((el) => (el.textContent || '').trim())
        .filter(Boolean),
      summary: specText(document.querySelector('.foot-summary')),
      specWell: specText(document.querySelector('.stage-status')),
      statusLines: document.querySelectorAll('.stage-status .status-line').length,
      dock: (() => {
        const name = document.querySelector('.name-preview');
        const dir = document.querySelector('.dock-dir .out-path');
        if (!name || !dir) return null;
        return {
          nameValue: name.value,
          nameTitle: name.getAttribute('title') || '',
          nameFits: name.scrollWidth <= name.clientWidth + 1,
          dirText: specText(dir),
          dirTitle: dir.getAttribute('title') || '',
          dirFont: getComputedStyle(dir).fontFamily,
        };
      })(),
      backToReview: [...document.querySelectorAll('.monitor-top button')]
        .map((b) => (b.textContent || '').trim())
        .filter((t) => t.includes('回到核对台')).length,
      inspectorWidth: inspector ? Math.round(inspector.w) : null,
    });
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  fs.mkdirSync(OUT, { recursive: true });
  if (!fs.existsSync(MEDIA)) {
    execFileSync(
      'ffmpeg',
      ['-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=6',
        '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA],
      { stdio: 'ignore' },
    );
  }
  const seed = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seed,
    JSON.stringify({ mediaPath: MEDIA, cues: CUES }, null, 1),
    'utf8',
  );
  return seed;
}

function run(seed, size) {
  const profile = path.join(BASE, `profile-${size}`);
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    ELECTRON_RUN_AS_NODE: undefined,
    NODE_OPTIONS: undefined,
    KIKUSUB_NO_WINDOW: '1',
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: size,
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_SEED: seed,
    KIKUSUB_DEV_EVAL: EVAL,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${SHOT}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 300_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-1600));
  }
  const evalError = stdout.split('\n').filter((row) => row.startsWith('[eval:error]')).pop();
  if (evalError) throw new Error(evalError);
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error('渲染进程没有回传结果');
  return JSON.parse(line.slice('[eval] '.length));
}

let failures = 0;
function check(label, ok, detail) {
  if (ok) {
    console.log(`✅ ${label}`);
  } else {
    failures += 1;
    console.log(`❌ ${label}`);
    if (detail !== undefined) console.log('   ', JSON.stringify(detail));
  }
}

const seed = ensureMedia();
const wide = run(seed, '1360x838');
const narrow = run(seed, '1080x680');

console.log('== 1360×838 ==');
check('导出页加载成功（不是空壳）', Boolean(wide.stage && wide.inspector), wide);
check(
  'P4-2：独立的顶部子工具栏已删（.stage-bar 不存在）',
  wide.hasStageBar === false,
  { hasStageBar: wide.hasStageBar },
);
check(
  'P4-2：范围胶囊在预览卡卡片头里且单行不空',
  Boolean(wide.headExtra) && Boolean(wide.scopeLabel),
  { headExtra: wide.headExtra, scopeLabel: wide.scopeLabel },
);
check(
  'F4：顶栏没有手输起止时间框',
  wide.manualTimeInputs === 0,
  { manualTimeInputs: wide.manualTimeInputs },
);
check(
  'D2：右侧只有「导出成片 / 导出字幕」2 个页签，无「字幕样式」平级页签',
  wide.inspectorTabs.length === 2 &&
    wide.inspectorTabs.some((t) => t.includes('导出成片')) &&
    wide.inspectorTabs.some((t) => t.includes('导出字幕')) &&
    !wide.inspectorTabs.some((t) => t.includes('字幕样式')),
  { inspectorTabs: wide.inspectorTabs },
);
check(
  'P4-2：「回到核对台」在卡片头右侧出现一次',
  wide.backToReview === 1,
  { backToReview: wide.backToReview },
);
check(
  'P4-1：视频区没有纯黑死区（画面贴住舞台底边，容差 8px）',
  wide.deadZone !== null && wide.deadZone <= 8,
  { deadZone: wide.deadZone, viewport: wide.viewport, canvas: wide.canvas },
);
check(
  '底部 Dock 不再重复「预计」摘要（规格/预计只在左舞台任务条出现一次）',
  wide.summary === '',
  { summary: wide.summary },
);
check('空闲态舞台任务条压成单行摘要', wide.statusLines === 1, { statusLines: wide.statusLines });
check(
  '底部 Dock 文件名独占一行且完整显示（不截断）',
  Boolean(wide.dock?.nameValue) && wide.dock.nameFits === true,
  wide.dock,
);
check(
  '底部 Dock 目录弱化（~ 缩写/中间省略，hover title 为完整路径）',
  Boolean(wide.dock?.dirText) &&
    wide.dock.dirText.includes('…') &&
    wide.dock.dirTitle.length > wide.dock.dirText.length,
  wide.dock,
);
check(
  'P4-3：底部任务条一处说清输出规格与预计体积耗时',
  /输出规格/.test(wide.specWell) && /预计/.test(wide.specWell),
  { specWell: wide.specWell },
);
check(
  'P3-5：右栏宽度 = 348px（与核对台对齐）',
  wide.inspectorWidth === 348,
  { inspectorWidth: wide.inspectorWidth },
);
check(
  'P4-5：右栏没有横向溢出行',
  wide.overflowRows.length === 0,
  wide.overflowRows,
);
check(
  'P4-2：卡片头一行排开（不折成三行）',
  wide.headRowCount === 1,
  { headRowCount: wide.headRowCount },
);
check(
  'P4-2：卡片头里的下拉框没被裁切',
  wide.clippedHead.length === 0,
  wide.clippedHead,
);
check(
  'P4-3：分辨率在右栏 / 摘要里只出现一次（规格卡那处）',
  wide.resolutionOccurrences.length <= 1,
  wide.resolutionOccurrences,
);

console.log('== 1080×680（最小窗）==');
check('导出页加载成功', Boolean(narrow.stage && narrow.inspector), narrow);
check(
  'A4：裁切台在视口内（不被视频区挤出）',
  narrow.trimVisible === true,
  { trimVisible: narrow.trimVisible, trim: narrow.trim, viewH: narrow.viewH },
);
check(
  'A4：任务条在视口内',
  narrow.specVisible === true,
  { specVisible: narrow.specVisible, spec: narrow.spec, viewH: narrow.viewH },
);
check(
  'A4：右栏没有横向溢出行（最小窗更窄，最容易溢出）',
  narrow.overflowRows.length === 0,
  narrow.overflowRows,
);
check(
  'P4-1：最小窗下视频区仍无纯黑死区',
  narrow.deadZone !== null && narrow.deadZone <= 8,
  { deadZone: narrow.deadZone },
);
check(
  'P4-2：最小窗下卡片头仍是一行',
  narrow.headRowCount === 1,
  { headRowCount: narrow.headRowCount },
);
check(
  'P4-2：最小窗下卡片头里的下拉框没被裁切',
  narrow.clippedHead.length === 0,
  narrow.clippedHead,
);

console.log(`\n截图：${SHOT}`);
if (failures) {
  console.log(`\n${failures} 项失败`);
  process.exit(1);
}
console.log('\n全部通过。');
