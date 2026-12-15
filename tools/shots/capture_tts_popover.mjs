#!/usr/bin/env node
/**
 * 双主题取证：核对台「TTS 弹层展开」与「顶栏三按钮」的静默截图（2026-12-10）。
 *
 * 用户报障两件事，这里用同一屏把修好后的样子落成 PNG，供 `read_image` 肉眼复核：
 *   1. TTS 朗读弹层被检查器左边界裁掉 → 现在 portal 到 body，完整可见；
 *   2. 顶栏「导出」单独加粗发白 → 现在与「清理标点 / 锁轴润色」字重、字色一致。
 *
 * 每张图同时回传几何数据，脚本顺手断言：
 *   · 弹层完整在视口内、挂在 body 下、宽高未坍缩；
 *   · 顶栏三枚按钮的 `font-weight` / `color` 完全一致（同一套 `variant="toolbar"`）。
 *
 * 全程走 `--screenshot` 静默路径，桌面上不出现。
 *
 * 用法：
 *   node tools/shots/capture_tts_popover.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/capture_tts_popover.mjs
 *   node tools/shots/capture_tts_popover.mjs --out docs/images/shots/tts-popover
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-tts-popover');

function arg(name, fallback) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : fallback;
}
const OUT = path.resolve(arg('--out', path.join(BASE, 'out')));
const SIZE = arg('--size', '1360x838');

const MEDIA = path.join(BASE, 'tts.mp4');

const CUES = [
  { start: 0.6, end: 2.0, text: 'よう、久しぶり。' },
  { start: 2.3, end: 3.8, text: 'お前は変わったな、本当に。' },
  { start: 4.1, end: 5.6, text: 'ここで待っていたんだよ、ずっと。' },
  { start: 5.9, end: 7.4, text: '雨の日だけ、君はここに来る。' },
  { start: 7.7, end: 9.2, text: 'だから今日も来てみたんだ。' },
  { start: 9.5, end: 11.0, text: '話したいことがある。' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 20000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) { const v = fn(); if (v) return v; await sleep(60); }
      return null;
    };
    const text = (el) => (el?.textContent || '').replace(/\s+/g, ' ').trim();
    const box = (el) => {
      const r = el.getBoundingClientRect();
      return { left: Math.round(r.left), top: Math.round(r.top), right: Math.round(r.right), bottom: Math.round(r.bottom), w: Math.round(r.width), h: Math.round(r.height) };
    };

    try {
      await waitFor(() => document.querySelector('.sb-item'));
      await waitFor(() => document.querySelector('.wave-wrap'), 30000);
      await sleep(1100);

      const vp = { w: window.innerWidth, h: window.innerHeight };

      // 核对台页头工具条的动作按钮：清理标点 / 导出（Stage 4A 起从窗口标题栏下移到页头）
      const topActs = [...document.querySelectorAll('.review-head .top-act')];
      const acts = topActs.map((el) => {
        const cs = getComputedStyle(el);
        return {
          label: text(el.querySelector('.act-label')) || text(el),
          fontWeight: cs.fontWeight,
          color: cs.color,
          fontSize: cs.fontSize,
          height: Math.round(el.getBoundingClientRect().height),
          box: box(el),
        };
      });

      // 打开 TTS 弹层
      document.querySelector('.tts-slot .tts-more')?.click();
      const panel = await waitFor(() => document.querySelector('.tts-pop'), 4000);
      await sleep(400);
      if (!panel) return JSON.stringify({ error: '弹层没有出现' });
      const pb = box(panel);
      const items = [...panel.querySelectorAll('button, select, .tts-pop-title, .tts-pop-engine')].map((el) => ({
        text: text(el).slice(0, 18),
        box: box(el),
      }));

      return JSON.stringify({
        viewport: vp,
        acts,
        panel: pb,
        panelParentIsBody: panel.parentElement === document.body,
        panelInViewport: pb.left >= 0 && pb.top >= 0 && pb.right <= vp.w && pb.bottom <= vp.h,
        panelNotCollapsed: pb.w >= 80 && pb.h >= 40,
        items,
        inspector: box(document.querySelector('.inspector')),
      });
    } catch (err) {
      return JSON.stringify({ error: String((err && err.message) || err), stack: String(err?.stack || '') });
    }
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  fs.mkdirSync(OUT, { recursive: true });
  if (!fs.existsSync(MEDIA)) {
    execFileSync('ffmpeg', [
      '-y', '-v', 'error',
      '-f', 'lavfi', '-i', 'color=c=0x2a3340:s=1280x720:d=12',
      '-f', 'lavfi', '-i', 'sine=frequency=320:duration=12',
      '-shortest', '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast',
      '-c:a', 'aac', '-b:a', '96k', MEDIA,
    ], { stdio: 'ignore' });
  }
  const seed = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seed,
    JSON.stringify(
      {
        mediaPath: MEDIA,
        cues: CUES,
        tts: { system: ['Kyoko', 'Otoya'], custom: [{ name: '角色 1', duration: 4.7 }], voiceId: 'clone-0' },
      },
      null,
      1,
    ),
    'utf8',
  );
  return seed;
}

let failed = 0;
function check(label, ok, detail) {
  if (ok) console.log(`✅ ${label}`);
  else {
    failed += 1;
    console.log(`❌ ${label}`);
    if (detail !== undefined) console.log('   ', JSON.stringify(detail));
  }
}

const seed = ensureMedia();
const shots = [];

for (const theme of ['light', 'dark']) {
  const shot = path.join(OUT, `review-tts-popover-${theme}.png`);
  const profile = path.join(BASE, `profile-${theme}`);
  fs.rmSync(profile, { recursive: true, force: true });
  const args = ['.', '--no-sandbox', `--user-data-dir=${profile}`, `--screenshot=${shot}`];
  const extra = process.env.KIKUSUB_SHOT_ELECTRON_ARGS;
  if (extra) args.push(...extra.split(' '));

  const evalSrc = EVAL.replace(
    "      await sleep(1100);",
    "      await sleep(1100);\n" +
      `      try { localStorage.setItem('kikusub.appearance', ${JSON.stringify(theme)}); } catch {}\n` +
      `      document.documentElement.dataset.theme = ${JSON.stringify(theme)};\n` +
      '      await sleep(120);',
  );

  const stdout = execFileSync('npx', ['electron', ...args], {
    cwd: path.join(ROOT, 'desktop'),
    env: {
      ...process.env,
      KIKUSUB_WIN_SIZE: SIZE,
      KIKUSUB_DEV_SEED: seed,
      KIKUSUB_SHOT_DELAY: '5600',
      KIKUSUB_DEV_EVAL: evalSrc,
      KIKUSUB_OUTPUT_DIR: path.join(BASE, `outputs-${theme}`),
      KIKUSUB_DATA_DIR: path.join(BASE, `data-${theme}`),
      KIKUSUB_ALLOW_MULTIPLE: '1',
    },
    encoding: 'utf8',
    maxBuffer: 32 * 1024 * 1024,
  });
  const line = stdout.split('\n').reverse().find((l) => l.startsWith('[eval]'));
  if (!line) {
    console.error(`❌ ${theme}：渲染进程没有回传结果`);
    failed += 1;
    continue;
  }
  const r = JSON.parse(line.replace('[eval] ', ''));
  if (r.error) {
    console.error(`❌ ${theme}：采集失败 ${r.error}`);
    failed += 1;
    continue;
  }

  console.log(`\n[${theme}] 视口 ${r.viewport.w}×${r.viewport.h}`);
  check('核对台页头有动作按钮（清理标点 / 导出）', r.acts.length >= 2, r.acts.map((a) => a.label));
  const weights = new Set(r.acts.map((a) => a.fontWeight));
  const colors = new Set(r.acts.map((a) => a.color));
  check(
    `三枚按钮字重一致（${[...weights].join(' / ')}）`,
    weights.size === 1,
    r.acts.map((a) => ({ label: a.label, w: a.fontWeight })),
  );
  check(
    `三枚按钮文字色一致（${[...colors].join(' / ')}）`,
    colors.size === 1,
    r.acts.map((a) => ({ label: a.label, c: a.color })),
  );
  check('TTS 弹层展开且 portal 到 body', r.panelParentIsBody === true, r.panel);
  check('TTS 弹层完整在视口内', r.panelInViewport === true, {
    panel: r.panel,
    viewport: r.viewport,
  });
  check('TTS 弹层未坍缩', r.panelNotCollapsed === true, r.panel);
  const outside = r.items.filter(
    (it) =>
      it.box.w > 0 &&
      (it.box.left < r.panel.left - 1 ||
        it.box.right > r.panel.right + 1 ||
        it.box.top < r.panel.top - 1 ||
        it.box.bottom > r.panel.bottom + 1),
  );
  check('弹层内所有控件都在弹层矩形内（无裁切）', outside.length === 0, outside);

  shots.push(shot);
  console.log(`  截图：${shot}`);
}

console.log('\n产物：');
for (const shot of shots) console.log('  ' + shot);
if (failed) {
  console.error(`\n${failed} 项失败`);
  process.exit(1);
}
console.log('\n全部通过。');
