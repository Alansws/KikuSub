#!/usr/bin/env node
/**
 * Dock 双胶囊徽标的无窗口视觉取证（2026-12-14 P6）。
 *
 * 为什么需要单独一条：字号 / 胶囊几何这类改动**只能靠眼睛验收**，而
 * `desktop/test/dockBadge.test.mjs` 只锁得住几何数字，锁不住「缩到 64px 还认不认得出」。
 *
 * 做法（全程无窗口，符合 AGENTS.md §0.5）：
 *   1. `esbuild` 把 `renderer/src/lib/dockBadge.ts` 打成一段 IIFE；
 *   2. 走主进程 `--screenshot` 静默通道，把这段代码 `executeJavaScript` 进渲染页，
 *      在真 Canvas 上画 256×256 与 64×64 两张图，回传 dataURL；
 *   3. 落盘成一张左右对比 PNG（左 256 原尺寸、右 64 放大到 256 便于看缩小后的可读性）。
 *
 * 用法：
 *   node tools/shots/verify_dock_badge.mjs [--out=/tmp/dock-badge.png]
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const DESKTOP = path.join(ROOT, 'desktop');
const BASE = path.join(os.tmpdir(), 'kikusub-dock-badge');
const outArg = process.argv.find((a) => a.startsWith('--out='));
const OUT = outArg ? outArg.slice('--out='.length) : path.join(BASE, 'dock-badge.png');

fs.mkdirSync(BASE, { recursive: true });

// 1) 打包纯绘制模块
const bundlePath = path.join(BASE, 'dockBadge.iife.js');
execFileSync(
  path.join(DESKTOP, 'node_modules', '.bin', 'esbuild'),
  [
    path.join(DESKTOP, 'renderer/src/lib/dockBadge.ts'),
    '--bundle',
    '--format=iife',
    '--global-name=DockBadge',
    `--outfile=${bundlePath}`,
  ],
  { stdio: 'pipe' },
);

// 2) 在渲染页里画两张图（背景用真实的 app-icon.png，避免纯色底看不出对比）
const EVAL = `${fs.readFileSync(bundlePath, 'utf8')}
(() => {
  const payload = { percentText: '93.7%', etaText: '12:05', state: 'running' };
  const shot = (size) => {
    const canvas = document.createElement('canvas');
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext('2d');
    DockBadge.drawDockBadge(ctx, window.__badgeBase || null, payload, size);
    return canvas.toDataURL('image/png');
  };
  const base = new Image();
  return new Promise((resolve) => {
    base.onload = () => {
      window.__badgeBase = base;
      resolve(JSON.stringify({ big: shot(256), small: shot(64), payload }));
    };
    base.onerror = () => resolve(JSON.stringify({ big: shot(256), small: shot(64), payload }));
    base.src = '/assets/app-icon.png';
  });
})()`;

function run() {
  const profile = path.join(BASE, 'profile');
  const env = {
    ...process.env,
    KIKUSUB_NO_WINDOW: '1',
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '900x700',
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_EVAL: EVAL,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;
  let stdout = '';
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '--no-sandbox --disable-gpu')
    .split(/\s+/)
    .filter(Boolean);
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${path.join(BASE, 'frame.png')}`, ...extra],
      { cwd: DESKTOP, env, stdio: 'pipe', timeout: 180_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-1200));
  }
  const err = stdout.split('\n').filter((r) => r.startsWith('[eval:error]')).pop();
  if (err) throw new Error(err);
  const line = stdout.split('\n').filter((r) => r.startsWith('[eval]')).pop();
  if (!line) throw new Error('渲染进程没有回传结果');
  return JSON.parse(line.slice('[eval] '.length));
}

const result = run();
const writePng = (name, dataUrl) => {
  const file = path.join(BASE, name);
  fs.writeFileSync(file, Buffer.from(dataUrl.split(',')[1], 'base64'));
  return file;
};
const big = writePng('badge-256.png', result.big);
const small = writePng('badge-64.png', result.small);

// 3) 拼一张左右对比图（右边把 64px 用最近邻放大，模拟 Dock 缩小后的观感）
execFileSync(
  'ffmpeg',
  [
    '-y', '-v', 'error',
    '-i', big,
    '-i', small,
    '-filter_complex',
    '[1:v]scale=256:256:flags=neighbor[s];[0:v][s]hstack=inputs=2[out]',
    '-map', '[out]',
    OUT,
  ],
  { stdio: 'pipe' },
);
console.log(`✅ 徽标对比图：${OUT}`);
console.log(`   左 = 256×256 原尺寸，右 = 64×64 最近邻放大（Dock 缩小后的真实观感）`);
