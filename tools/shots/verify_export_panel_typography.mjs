#!/usr/bin/env node
/**
 * 导出右栏排版的无窗口回归（2026-12-10 · R1–R4）。
 *
 * 用户两张截图报的是「按钮顶到卡片外框 / 文字看着不居中 / 出现没有任何样式的
 * 小字」。这些都是 348px 里的像素问题，肉眼复核不可靠，所以用断言钉死：
 *
 *   1. R1：`.preset-grid` 左边界 == 分组标题左边界（±1px），
 *      右边界 == 卡片右边界 − 16（±1px）——按钮不再压在圆角上；
 *   2. R2：`.export-inspector button` 一律 `scrollWidth <= clientWidth + 1`（不裁切），
 *      单段文字按钮的文本包围盒中心与按钮中心 `|dx| <= 1`、`|dy| <= 2`；
 *   3. R3：`≈ RF` 技术读数必须在 `.meta-pill` 里（不再裸挂在滑杆下方）；
 *   4. R3：`.color-hex` 有底色（不是透明裸文本）；
 *   5. 348px 面板内不存在 `scrollWidth > clientWidth` 的元素（无横向溢出）。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现。断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_export_panel_typography.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_export_panel_typography.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-export-typography');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'export-typography.png');

const CUES = [
  { start: 1.5, end: 2.5, text: 'よう、久しぶり。' },
  { start: 3.0, end: 4.0, text: 'お前変わったな、本当。' },
  { start: 5.5, end: 6.5, text: 'ここで待っていたんだよ、ずっと。' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 30000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(100);
      }
      return null;
    };
    const navItem = [...document.querySelectorAll('.sb-item')].find(
      (el) => (el.getAttribute('aria-label') || '').startsWith('导出'),
    );
    navItem?.click();
    await sleep(1500);
    await waitFor(() => document.querySelector('.exp-subtab'));
    await sleep(900);

    const inspector = document.querySelector('.export-inspector');
    if (!inspector) return JSON.stringify({ error: '没有 .export-inspector' });

    const round = (n) => Math.round(n * 10) / 10;
    const subtab = (label) =>
      [...inspector.querySelectorAll('.exp-subtab')].find((el) =>
        (el.textContent || '').trim().startsWith(label),
      );

    // 3) 技术读数必须在 .meta-pill 里（位于「常规」子页签画质 headerAction）
    const rfNode = [...inspector.querySelectorAll('*')].find(
      (el) => el.children.length === 0 && /≈ RF/.test(el.textContent || ''),
    );
    const rfInfo = rfNode
      ? {
          text: (rfNode.textContent || '').trim(),
          inPill: Boolean(rfNode.closest('.meta-pill')),
          cls: String(rfNode.className || ''),
        }
      : null;

    const clipped = [];
    const offCenter = [];
    const overflows = [];
    let totalButtons = 0;

    const scanTab = () => {
      const buttons = [...inspector.querySelectorAll('button')].filter(
        (el) => el.offsetParent !== null || el.getClientRects().length > 0,
      );
      totalButtons += buttons.length;
      for (const el of buttons) {
        const label = (el.textContent || '').trim().slice(0, 18);
        if (el.scrollWidth > el.clientWidth + 1) {
          clipped.push({ label, cls: String(el.className).slice(0, 40), scrollWidth: el.scrollWidth, clientWidth: el.clientWidth });
        }
        const onlyText =
          el.childNodes.length === 1 && el.firstChild.nodeType === Node.TEXT_NODE;
        if (!onlyText || !label) continue;
        const range = document.createRange();
        range.selectNodeContents(el);
        const textBox = range.getBoundingClientRect();
        const box = el.getBoundingClientRect();
        if (!textBox.width || !box.width) continue;
        const dx = textBox.left + textBox.width / 2 - (box.left + box.width / 2);
        const dy = textBox.top + textBox.height / 2 - (box.top + box.height / 2);
        if (Math.abs(dx) > 1 || Math.abs(dy) > 2) {
          offCenter.push({ label, dx: round(dx), dy: round(dy) });
        }
      }
      for (const el of inspector.querySelectorAll('*')) {
        if (!(el instanceof HTMLElement)) continue;
        if (el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0) {
          const style = getComputedStyle(el);
          if (style.overflowX === 'auto' || style.overflowX === 'scroll') continue;
          if (style.textOverflow === 'ellipsis' && style.overflowX === 'hidden') continue;
          overflows.push({
            tag: el.tagName.toLowerCase(),
            cls: String(el.className).slice(0, 40),
            scrollWidth: el.scrollWidth,
            clientWidth: el.clientWidth,
          });
        }
      }
    };

    // 0) 形式卡内圆标光学左缘与下方 InsetRow label 对齐（16px ± 1px，消灭 32px 双缩进）
    const firstModeCheck = inspector.querySelector('.mode-card .mode-check');
    const firstRowLabel = inspector.querySelector('.mode-cards ~ .ui-row .ui-row-label');
    const modeAlign = firstModeCheck && firstRowLabel
      ? {
          checkLeft: round(firstModeCheck.getBoundingClientRect().left),
          rowLeft: round(firstRowLabel.getBoundingClientRect().left),
          delta: round(firstModeCheck.getBoundingClientRect().left - firstRowLabel.getBoundingClientRect().left),
        }
      : null;

    // 扫描「常规」
    scanTab();

    // 切到「编码」扫描无横向溢出
    subtab('编码')?.click();
    await sleep(300);
    scanTab();

    // 切到「样式」等待 .preset-grid，测 R1 预设网格 + R3 hex + 按钮 + 溢出
    subtab('样式')?.click();
    await waitFor(() => document.querySelector('.preset-grid'));
    await sleep(300);
    scanTab();

    // 1) 预设网格 vs 分组标题 vs 卡片
    const grid = document.querySelector('.preset-grid');
    const group = grid?.closest('.ui-group');
    // 光学锚点是标题文字本身：.ui-group-head 的盒子含 16px 内边距，直接比盒子会差一个 16
    const head = group?.querySelector('.ui-group-title') ?? group?.querySelector('.ui-group-head');
    const card = grid?.closest('.ui-group-card');
    const gridBox = grid?.getBoundingClientRect() ?? null;
    const headBox = head?.getBoundingClientRect() ?? null;
    const cardBox = card?.getBoundingClientRect() ?? null;
    const presets = grid ? [...grid.querySelectorAll('.style-preset')] : [];
    // 网格自身的 padding 也要看：content-box 才是按钮真正的左缘
    const gridStyle = grid ? getComputedStyle(grid) : null;
    const padL = gridStyle ? parseFloat(gridStyle.paddingLeft) : 0;
    const padR = gridStyle ? parseFloat(gridStyle.paddingRight) : 0;
    const gridInfo = gridBox && headBox && cardBox
      ? {
          gridLeft: round(gridBox.left),
          contentLeft: round(gridBox.left + padL),
          contentRight: round(gridBox.right - padR),
          headLeft: round(headBox.left),
          cardLeft: round(cardBox.left),
          cardRight: round(cardBox.right),
          padL: round(padL),
          padR: round(padR),
          presetCount: presets.length,
          // 第一个/最后一个按钮的实际边缘，防止 padding 与 grid 列宽打架
          firstBtnLeft: presets.length ? round(presets[0].getBoundingClientRect().left) : null,
          lastBtnRight: presets.length
            ? round(presets[presets.length - 1].getBoundingClientRect().right)
            : null,
        }
      : null;

    // 4) hex 有容器（有底色）
    const hexes = [...inspector.querySelectorAll('.color-hex')].map((el) => {
      const bg = getComputedStyle(el).backgroundColor;
      return {
        text: (el.textContent || '').trim(),
        bg,
        transparent: bg === 'rgba(0, 0, 0, 0)' || bg === 'transparent',
      };
    });

    // 断言都取完了：把「字幕样式」滚进视野，截图里能看到这轮改的那几块
    grid?.scrollIntoView({ block: 'center' });
    await sleep(400);

    return JSON.stringify({
      inspectorWidth: Math.round(inspector.getBoundingClientRect().width),
      modeAlign,
      gridInfo,
      buttonCount: totalButtons,
      clipped,
      offCenter,
      rfInfo,
      hexes,
      overflows: overflows.slice(0, 8),
      overflowCount: overflows.length,
    });
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  fs.mkdirSync(OUT, { recursive: true });
  if (!fs.existsSync(MEDIA)) {
    execFileSync(
      'ffmpeg',
      ['-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=8',
        '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA],
      { stdio: 'ignore' },
    );
  }
  const seed = path.join(BASE, 'seed.json');
  fs.writeFileSync(seed, JSON.stringify({ mediaPath: MEDIA, cues: CUES }, null, 1), 'utf8');
  return seed;
}

function run(seed) {
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_NO_WINDOW: '1',
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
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
    return;
  }
  failures += 1;
  console.log(`❌ ${label}`);
  if (detail !== undefined) console.log('   ', JSON.stringify(detail));
}

const seed = ensureMedia();
const r = run(seed);
if (process.env.KIKUSUB_VERIFY_DEBUG) console.error(JSON.stringify(r, null, 2));
if (r.error) {
  console.error(`❌ ${r.error}`);
  process.exit(1);
}

const g = r.gridInfo;
check('导出右栏宽度 = 368px', r.inspectorWidth === 368, { w: r.inspectorWidth });
check(
  '形式卡左缘与下方 InsetRow 标签对齐（±1px，无双缩进）',
  Boolean(r.modeAlign) && Math.abs(r.modeAlign.delta) <= 1,
  r.modeAlign,
);
check('六个字幕预设都在', g && g.presetCount === 6, g);

check(
  'R1：预设网格左边界 == 分组标题左边界（±1px）',
  Boolean(g) && Math.abs(g.contentLeft - g.headLeft) <= 1,
  g && { contentLeft: g.contentLeft, headLeft: g.headLeft },
);
check(
  'R1：预设网格右边界 == 卡片右边界 − 16（±1px）',
  Boolean(g) && Math.abs(g.contentRight - (g.cardRight - 16)) <= 1,
  g && { contentRight: g.contentRight, cardRight: g.cardRight },
);
check(
  'R1：首尾按钮真的落在 16px 基线内（不被圆角裁）',
  Boolean(g) &&
    Math.abs(g.firstBtnLeft - g.headLeft) <= 1 &&
    Math.abs(g.lastBtnRight - (g.cardRight - 16)) <= 1,
  g && { firstBtnLeft: g.firstBtnLeft, lastBtnRight: g.lastBtnRight },
);

check(
  `R2：右栏 ${r.buttonCount} 个按钮都不裁切（scrollWidth <= clientWidth + 1）`,
  r.clipped.length === 0,
  r.clipped,
);
check('R2：单段文字按钮的文字包围盒居中（|dx|≤1, |dy|≤2）', r.offCenter.length === 0, r.offCenter);

check(
  'R3：≈ RF 技术读数在 .meta-pill 容器里',
  r.rfInfo ? r.rfInfo.inPill === true : true,
  r.rfInfo,
);
check(
  'R3：颜色 hex 有底色容器（不是裸文本）',
  r.hexes.length >= 2 && r.hexes.every((h) => !h.transparent),
  r.hexes,
);
check('368px 面板内没有横向溢出元素', r.overflowCount === 0, r.overflows);

console.log(`\n截图：${SHOT}`);
if (failures) {
  console.log(`\n${failures} 项失败`);
  process.exit(1);
}
console.log('\n全部通过。');
