#!/usr/bin/env node
/**
 * Wave 5 导出参数体系的**视觉取证**（无窗口）。
 *
 * `verify_export_rate_control.mjs` 断言「点下去会不会变」，这一支负责把
 * Light / Dark 双主题下的三个关键状态落成 PNG，供人用 `read_image` 复核：
 *
 *   1. `quality`：5 档感知胶囊 + 安全带滑杆 + 真实引擎胶囊；
 *   2. `abr-guard`：码率优先填 800 kbps → 原片参照 + 0.7/1.0/1.25× 快捷档 +
 *      「码率过低」防呆条与一键修正；
 *   3. `engine`：高级设置展开 → H.265 + 强制硬件 → 胶囊变 `VT CQ … + 空间 AQ`。
 *
 * 走主进程 `--screenshot` 透明取帧，桌面不出现窗口。
 *
 * 用法：
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/capture_export_rate_plan.mjs
 *   KIKUSUB_W5_SHOT_THEME=dark node tools/shots/capture_export_rate_plan.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-w5-rate-plan');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const DURATION = 20;

const CUES = [
  { start: 0.5, end: 2.0, text: '第一句字幕' },
  { start: 2.5, end: 4.0, text: '第二句字幕' },
];

const ESCAPE = `
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const text = (el) => (el?.textContent || '').replace(/\\s+/g, ' ').trim();
    const waitFor = async (fn, ms = 30000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(80);
      }
      return null;
    };
    const rowByLabel = (label) =>
      [...document.querySelectorAll('.inspector-body .ui-row')].find(
        (row) => text(row.querySelector('.ui-row-label')) === label,
      );
    const buttonByText = (root, needle) =>
      [...(root?.querySelectorAll('button') ?? [])].find((el) => (el.textContent || '').includes(needle));
    try {
      await waitFor(() => document.querySelector('.sb-item'));
      await sleep(700);
      [...document.querySelectorAll('.sb-item')]
        .find((el) => (el.getAttribute('aria-label') || '').startsWith('导出'))
        ?.click();
      await waitFor(() => document.querySelector('.export-view'));
      await sleep(2400);
      STATE_EVAL
      return { ok: true };
    } catch (err) {
      return { ok: false, error: String(err && err.stack ? err.stack : err) };
    }
  })()
`;

const STATES = [
  {
    name: 'quality',
    eval: `void 0;`,
  },
  {
    name: 'abr-guard',
    eval: `
      const rateRow = rowByLabel('码控');
      buttonByText(rateRow, '码率优先')?.click();
      await sleep(700);
      const input = document.querySelector('.inspector-body .bitrate');
      if (input) {
        input.value = '800';
        input.dispatchEvent(new Event('change', { bubbles: true }));
      }
      await waitFor(() => document.querySelector('.guard'), 20000);
      await sleep(500);
    `,
  },
  {
    name: 'engine',
    eval: `
      document.querySelector('.advanced-head')?.click();
      await sleep(500);
      const codecRow = rowByLabel('编码格式');
      buttonByText(codecRow, 'H.265')?.click();
      await sleep(1200);
      const engineRow = rowByLabel('编码引擎');
      const select = engineRow?.querySelector('select');
      if (select) {
        select.value = 'hardware';
        select.dispatchEvent(new Event('change', { bubbles: true }));
      }
      await waitFor(() => /硬编/.test(text(document.querySelector('.quality-block .meta-pill'))), 20000);
      await sleep(400);
    `,
  },
];

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (!fs.existsSync(MEDIA)) {
    execFileSync(
      'ffmpeg',
      [
        '-hide_banner', '-loglevel', 'error', '-y',
        '-f', 'lavfi', '-i', `testsrc2=size=1920x1080:rate=24:duration=${DURATION}`,
        '-f', 'lavfi', '-i', `sine=frequency=330:duration=${DURATION}`,
        '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast',
        '-c:a', 'aac', '-shortest', MEDIA,
      ],
      { stdio: 'pipe' },
    );
  }
}

function run(state, theme) {
  const shot = path.join(OUT, `${state.name}-${theme}.png`);
  const profile = path.join(BASE, `profile-${state.name}-${theme}`);
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(seedPath, JSON.stringify({ mediaPath: MEDIA, cues: CUES }), 'utf8');

  const themePrelude =
    theme === 'dark'
      ? `document.documentElement.dataset.theme='dark';localStorage.setItem('kikusub.appearance','dark');`
      : '';
  const evalScript = themePrelude + ESCAPE.replace('STATE_EVAL', state.eval);
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_NO_WINDOW: '1',
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '9000',
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_SEED: seedPath,
    KIKUSUB_DEV_EVAL: evalScript,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${shot}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 300_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-1200));
  }
  const evalError = stdout.split('\n').filter((row) => row.startsWith('[eval:error]')).pop();
  if (evalError) throw new Error(evalError);
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error('渲染进程没有回传结果');
  const result = JSON.parse(line.slice('[eval] '.length));
  if (!result.ok) throw new Error(result.error);
  if (!fs.existsSync(shot)) throw new Error(`没有生成截图：${shot}`);
  console.log(`✅ ${state.name} · ${theme} → ${path.basename(shot)}`);
}

ensureMedia();
fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(OUT, { recursive: true });
const only = (process.env.KIKUSUB_W5_SHOT_THEME || '').trim();
const themes = only ? [only === 'dark' ? 'dark' : 'light'] : ['light', 'dark'];
for (const state of STATES) {
  for (const theme of themes) run(state, theme);
}
console.log(`\n截图目录：${OUT}`);
