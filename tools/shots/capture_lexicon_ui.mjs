#!/usr/bin/env node
/**
 * 个人词库新版界面的双主题取证截图（2026-12-11 极简重构）。
 *
 * 四张图，全部走 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit）：
 *
 *   1. `page`        —— 独立大页面（页头统计 + 内联速记 + 卡片网格）；
 *   2. `page-list`   —— 紧凑列表 + 「遮日语」背诵遮罩；
 *   3. `capture`     —— 核对台收录弹窗（原句凹槽 + 三栏 + 折叠例句）；
 *   4. `lookup`      —— `⌘⇧Y` 速查浮层；
 *   5. `drawer`      —— 多例句卡片右侧详情抽屉；
 *   6. `family`      —— 词族工作区（发现建议 + 词族容器卡）；
 *   7. `review`      —— 沉浸式 SRS 复习台（翻面展开）。
 *
 * 每张都跑 Light 与 Dark 两遍。**这个脚本只出图，不做断言**（断言在
 * `verify_lexicon.mjs`）；出来的 PNG 用 `read_image` 人工审阅。
 *
 * 用法：
 *   node tools/shots/capture_lexicon_ui.mjs
 *   KIKUSUB_LEXICON_SHOT_THEME=dark node tools/shots/capture_lexicon_ui.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/capture_lexicon_ui.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-lexicon-shots');
const OUT = path.join(BASE, 'shots');
const MEDIA = path.join(BASE, 'media.mp4');
const SEED = path.join(BASE, 'seed.json');
const LEXICON = path.join(BASE, 'lexicon.json');
const REDESIGN_LEXICON = path.join(BASE, 'lexicon-redesign.json');

const CUES = [
  { start: 0.4, end: 1.6, text: '耳元で囁いて' },
  { start: 1.8, end: 3.2, text: 'もう一回言って' },
  { start: 3.4, end: 5.0, text: '気持ちよくしてあげる' },
];

const THEMES = process.env.KIKUSUB_LEXICON_SHOT_THEME
  ? [process.env.KIKUSUB_LEXICON_SHOT_THEME === 'dark' ? 'dark' : 'light']
  : ['light', 'dark'];

/** 共用前置：进词库页。 */
const OPEN_PAGE = `
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const until = async (fn, ms = 12000) => {
    const end = Date.now() + ms;
    while (Date.now() < end) {
      const hit = fn();
      if (hit) return hit;
      await sleep(80);
    }
    return null;
  };
  const click = (el) => el && el.click();
  const sidebar = (label) =>
    [...document.querySelectorAll('.sb-item')].find((el) =>
      (el.getAttribute('aria-label') || '').startsWith(label),
    );
  click(sidebar('个人词库'));
  await until(() => document.querySelector('[data-lex-page]'));
  await sleep(700);
`;

/** `page`：默认卡片网格。 */
const PAGE = `(async () => { ${OPEN_PAGE} return 'ok'; })()`;

/** `page-list`：紧凑列表 + 遮日语（4E：图标视图切换 + 遮罩菜单）。 */
const PAGE_LIST = `(async () => {
  ${OPEN_PAGE}
  const segs = [...document.querySelectorAll('[data-lex-page] .controls .view-seg .ui-seg-item')];
  segs.find((el) => (el.getAttribute('title') || '').includes('紧凑列表'))?.click();
  await sleep(350);
  document.querySelector('[data-lex-mask-trigger]')?.click();
  await sleep(220);
  document.querySelector('[data-lex-mask-option="term"]')?.click();
  await sleep(350);
  return 'ok';
})()`;

/** `capture`：核对台右键 → 收录弹窗（展开折叠例句）。 */
const CAPTURE = `(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const until = async (fn, ms = 12000) => {
    const end = Date.now() + ms;
    while (Date.now() < end) {
      const hit = fn();
      if (hit) return hit;
      await sleep(80);
    }
    return null;
  };
  await until(() => document.querySelectorAll('.row').length >= 3);
  await sleep(400);
  const row = document.querySelectorAll('.row')[0];
  row?.dispatchEvent(
    new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 520, clientY: 380 }),
  );
  await sleep(320);
  [...document.querySelectorAll('.ctx-menu .ctx-item')]
    .find((el) => (el.textContent || '').includes('收入个人词库'))
    ?.click();
  await until(() => document.querySelector('.ui-sheet [data-lex-term]'));
  document.querySelector('.lx-fold-toggle')?.click();
  await sleep(500);
  return 'ok';
})()`;

/** `lookup`：⌘⇧Y 速查浮层 + 搜一段罗马音。 */
const LOOKUP = `(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const until = async (fn, ms = 12000) => {
    const end = Date.now() + ms;
    while (Date.now() < end) {
      const hit = fn();
      if (hit) return hit;
      await sleep(80);
    }
    return null;
  };
  const click = (el) => el && el.click();
  click([...document.querySelectorAll('.sb-item')].find((el) =>
    (el.getAttribute('aria-label') || '').startsWith('个人词库')));
  await until(() => document.querySelector('[data-lex-page]'));
  await sleep(500);
  window.dispatchEvent(
    new KeyboardEvent('keydown', {
      key: 'y',
      code: 'KeyY',
      metaKey: true,
      shiftKey: true,
      bubbles: true,
    }),
  );
  const pop = await until(() => document.querySelector('.lookup'));
  const input = pop?.querySelector('[data-lx-query]');
  if (input) {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(input, 'kiko');
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
  }
  await sleep(900);
  return 'ok';
})()`;

const OPEN_NEW_PAGE = `
  ${OPEN_PAGE}
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
`;

const DRAWER = `(async () => {
  ${OPEN_NEW_PAGE}
  document.querySelector('[data-lex-card="lex_mada"] .term')?.click();
  await until(() => document.querySelector('[data-lex-drawer]'), 5000);
  await wait(500);
  return 'ok';
})()`;

const FAMILY = `(async () => {
  ${OPEN_NEW_PAGE}
  [...document.querySelectorAll('[data-lex-page] .ui-seg-item')].find((el) => (el.querySelector('.ui-seg-label')?.textContent || el.textContent || '').trim() === '词族')?.click();
  await until(() => document.querySelector('[data-lex-family-board]'), 5000);
  document.querySelector('[data-lex-discover-toggle]')?.click();
  await until(() => document.querySelectorAll('[data-lex-family-suggestion]').length > 0, 8000);
  const adopt = [...document.querySelectorAll('[data-lex-family-suggestion] button')].find((el) => (el.textContent || '').includes('采纳建族'));
  adopt?.click();
  await until(() => document.querySelectorAll('[data-lex-family-root]').length > 0, 8000);
  await wait(700);
  return 'ok';
})()`;

const REVIEW = `(async () => {
  ${OPEN_NEW_PAGE}
  [...document.querySelectorAll('[data-lex-page] .ui-seg-item')].find((el) => (el.querySelector('.ui-seg-label')?.textContent || '').trim() === '复习')?.click();
  await until(() => document.querySelector('[data-lex-flash]'), 8000);
  document.querySelector('[data-lex-flash-flip]')?.click();
  await wait(500);
  return 'ok';
})()`;

const EXPORT_SHEET = `(async () => {
  ${OPEN_NEW_PAGE}
  document.querySelector('[data-lex-more]')?.click();
  await until(() => document.querySelector('[data-lex-export]'), 2000);
  document.querySelector('[data-lex-export]')?.click();
  await until(() => document.querySelector('[data-lex-export-sheet]'), 4000);
  await wait(400);
  return 'ok';
})()`;

const STATES = [
  { name: 'page', eval: PAGE },
  { name: 'page-list', eval: PAGE_LIST },
  { name: 'capture', eval: CAPTURE },
  { name: 'lookup', eval: LOOKUP },
  { name: 'drawer', eval: DRAWER },
  { name: 'family', eval: FAMILY },
  { name: 'review', eval: REVIEW },
  { name: 'export', eval: EXPORT_SHEET },
];

function prepare() {
  fs.mkdirSync(OUT, { recursive: true });
  if (!fs.existsSync(MEDIA)) {
    fs.mkdirSync(BASE, { recursive: true });
    execFileSync('ffmpeg', [
      '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=9',
      '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA,
    ]);
  }
  fs.writeFileSync(
    SEED,
    JSON.stringify({ mediaPath: MEDIA, cues: CUES, qaOpen: false, devApi: true }, null, 2),
  );
  fs.copyFileSync(path.join(ROOT, 'tools', 'shots', 'lexicon-seed.json'), LEXICON);
  fs.copyFileSync(path.join(ROOT, 'tools', 'shots', 'lexicon-redesign-seed.json'), REDESIGN_LEXICON);
}

function run(state, theme) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-lx-shot-'));
  const useRedesign = ['drawer', 'family', 'review', 'export'].includes(state.name);
  if (useRedesign) fs.copyFileSync(REDESIGN_LEXICON, LEXICON);
  const shot = path.join(OUT, `${state.name}-${theme}.png`);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1440x880',
    KIKUSUB_SHOT_DELAY: '2600',
    KIKUSUB_OUTPUT_DIR: path.join(dir, 'out'),
    KIKUSUB_DATA_DIR: path.join(dir, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(dir, 'prefs.json'),
    KIKUSUB_LEXICON_PATH: LEXICON,
    KIKUSUB_LEXICON_AUDIO_DIR: path.join(dir, 'lexicon_audio'),
    KIKUSUB_DEV_SEED: SEED,
    KIKUSUB_DEV_EVAL: theme === 'dark'
      ? `document.documentElement.dataset.theme='dark';localStorage.setItem('kikusub.appearance','dark');\n${state.eval}`
      : state.eval,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  fs.mkdirSync(path.join(dir, 'out'), { recursive: true });
  fs.mkdirSync(path.join(dir, 'data'), { recursive: true });
  try {
    execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${path.join(dir, 'profile')}`, ...extra, `--screenshot=${shot}`],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 120000 },
    );
  } catch (err) {
    const log = path.join(BASE, `${state.name}-${theme}.log`);
    fs.writeFileSync(log, `${err.stdout || ''}\n${err.stderr || ''}`);
    console.error(`✗ ${state.name}-${theme}（见 ${log}）`);
    return;
  }
  console.log(`✓ ${state.name}-${theme}`);
}

prepare();
for (const theme of THEMES) {
  for (const state of STATES) run(state, theme);
}
console.log(`截图目录：${OUT}`);
