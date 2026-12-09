#!/usr/bin/env node
/**
 * 个人词库三个新界面的双主题取证截图（2026-12-09）。
 *
 * 六张图，全部走 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit）：
 *
 *   1. `LexiconCaptureSheet`：收录面板（预填当前句 JP / ZH 例句）
 *   2. `LexiconLookupPopover`：⌘⇧Y 速查浮层（罗马音命中）
 *   3. 设置窗「个人词库」页签 @ 720px（默认宽度）
 *   4. 设置窗「个人词库」页签 @ 600px（`minW`，5 页签最紧的一档）
 *
 * 每张都跑 Light 与 Pro Dark 两遍。**这个脚本只出图，不做断言**
 * （断言在 `verify_lexicon.mjs`）；出来的 PNG 用 `read_image` 人工审阅：
 * 布局、对比度、5 页签有没有折行挤压。
 *
 * 用法：
 *   node tools/shots/capture_lexicon_ui.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/capture_lexicon_ui.mjs
 *   KIKUSUB_LEXICON_SHOT_THEME=dark node ...   # 只跑一个主题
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

const CUES = [
  { start: 0.0, end: 1.4, text: 'おはよう、今日も元気だね' },
  { start: 1.5, end: 3.4, text: 'ぐちゅぐちゅ言ってる' },
  { start: 3.5, end: 5.0, text: 'ちょっと待ってくれる' },
  { start: 5.1, end: 6.8, text: 'あの kingking やばい' },
  { start: 7.0, end: 8.4, text: 'もう一回言って' },
];
const TRANSLATIONS = [
  '早上好，今天也很有精神呢',
  '咕啾咕啾地说着',
  '等我一下好吗',
  '那个涨得好硬啊',
  '再说一遍',
];

/** 预置三张卡：两种 kind + 一张带错写与例句，列表与浮层都不空。 */
const CARDS = [
  {
    term: 'ぐちゅぐちゅ',
    romaji: 'guchuguchu',
    meaning: '咕啾咕啾（湿黏的声音）',
    wrong_forms: ['guchuguchu', 'ぐちゅぐちゅ'],
    kind: 'mishearing',
    examples: [
      { jp: 'ぐちゅぐちゅ言ってる', zh: '咕啾咕啾地说着', source: 'media 00:00:01' },
    ],
  },
  {
    term: 'ギンギン',
    romaji: 'gingin',
    meaning: '硬邦邦的',
    preferred_zh: '涨得好硬',
    wrong_forms: ['kingking', 'キンキン'],
    kind: 'mishearing',
    examples: [
      { jp: 'あの kingking やばい', zh: '那个涨得好硬啊', source: 'media 00:00:05' },
    ],
  },
  {
    term: '気持ちよくしてあげる',
    meaning: '让你舒服',
    preferred_zh: '会让你舒服的',
    kind: 'chunk',
  },
];

const THEMES = process.env.KIKUSUB_LEXICON_SHOT_THEME
  ? [process.env.KIKUSUB_LEXICON_SHOT_THEME === 'dark' ? 'dark' : 'light']
  : ['light', 'dark'];

const PREP = String.raw`
  (async () => {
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
    const rows = () => [...document.querySelectorAll('.row')];
    if (!(await until(() => rows().length >= 5))) return JSON.stringify({ error: 'no rows' });
    // 预置卡片：走产品同一套 api 客户端（devApi），假名不出现在夹具里也能自动补
    const devApi = window.__kikusubDevApi;
    for (const card of ${JSON.stringify(CARDS)}) await devApi.saveLexiconCard(card);
    await devApi.reloadLexicon();
    rows()[1]?.click();
    await sleep(300);
    return JSON.stringify({ ok: true });
  })()
`;

/** 打开收录面板（预填当前句）。 */
const OPEN_CAPTURE = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const until = async (fn, ms = 8000) => {
      const end = Date.now() + ms;
      while (Date.now() < end) {
        const hit = fn();
        if (hit) return hit;
        await sleep(80);
      }
      return null;
    };
    const rows = () => [...document.querySelectorAll('.row')];
    rows()[1]?.dispatchEvent(
      new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 520, clientY: 380 }),
    );
    await sleep(320);
    [...document.querySelectorAll('.ctx-menu .ctx-item')]
      .find((el) => (el.textContent ?? '').includes('收入个人词库'))
      ?.click();
    const ok = Boolean(await until(() => document.querySelector('.ui-sheet [data-lx-term]')));
    await sleep(420);
    return JSON.stringify({ ok });
  })()
`;

/** 打开速查浮层并搜一段罗马音。 */
const OPEN_LOOKUP = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const until = async (fn, ms = 8000) => {
      const end = Date.now() + ms;
      while (Date.now() < end) {
        const hit = fn();
        if (hit) return hit;
        await sleep(80);
      }
      return null;
    };
    window.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'y', code: 'KeyY', metaKey: true, shiftKey: true, bubbles: true }),
    );
    await until(() => document.querySelector('[data-lx-query]'));
    const el = document.querySelector('[data-lx-query]');
    if (el) {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      setter.call(el, 'gin');
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    }
    await sleep(900);
    return JSON.stringify({ ok: Boolean(document.querySelector('.lx-hit')) });
  })()
`;

/**
 * 打开设置第 5 页签，并可选把浮窗拖到指定宽度。
 *
 * 宽度必须靠**拖缩放角**（`.pref-resize`）来改，而不是写 localStorage：
 * `box` 在组件初始化时读一次，之后只被 `clampFloatBox` 修正——改 localStorage 不会
 * 影响已经挂载的实例。拖拽路径与 `verify_settings_layout.mjs` 的标题栏拖动同款。
 */
function openSettingsTab(width) {
  return String.raw`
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
    [...document.querySelectorAll('.sb-item')].pop()?.click();
    await until(() => document.querySelector('.pref-window'));
    await sleep(2200);
    document.querySelector('#set-tab-lexicon')?.click();
    await sleep(900);
    const win = document.querySelector('.pref-window');
    const target = ${width};
    if (win && target) {
      const before = win.getBoundingClientRect();
      const dx = Math.round(target - before.width);
      if (Math.abs(dx) > 2) {
        const handle = win.querySelector('.pref-resize');
        const hr = handle.getBoundingClientRect();
        const sx = hr.left + hr.width / 2;
        const sy = hr.top + hr.height / 2;
        handle.dispatchEvent(
          new PointerEvent('pointerdown', { bubbles: true, button: 0, clientX: sx, clientY: sy }),
        );
        window.dispatchEvent(
          new PointerEvent('pointermove', { bubbles: true, clientX: sx + dx, clientY: sy }),
        );
        window.dispatchEvent(
          new PointerEvent('pointerup', { bubbles: true, clientX: sx + dx, clientY: sy }),
        );
        await sleep(320);
      }
    }
    // 滚到顶：截图里要看到标题 + 注入开关 + 导入框，而不是列表中段
    document.querySelector('.settings')?.scrollTo(0, 0);
    await sleep(300);
    const after = document.querySelector('.pref-window')?.getBoundingClientRect();
    return JSON.stringify({ w: Math.round(after?.width ?? 0), tab: document.querySelector('#set-tab-lexicon')?.getAttribute('aria-selected') });
  })()
`;
}

function ensureMedia() {
  if (fs.existsSync(MEDIA)) return;
  fs.mkdirSync(BASE, { recursive: true });
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=9',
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
        translations: { lang: 'zh-Hans', texts: TRANSLATIONS },
        qaOpen: false,
        devApi: true,
      },
      null,
      2,
    ),
    'utf8',
  );
  return seedPath;
}

function shoot(name, theme, evalScript) {
  const profile = path.join(BASE, `profile-${theme}-${name}`);
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });
  // 词库与设置都按「每张图独立」清一遍：上一张留下的注入开关 / 卡片会让下一张
  // 的取证不干净（`settings.json` 落在 OUTPUT_DIR.parent）。
  const runDir = path.join(BASE, 'runs', `${theme}-${name}`);
  fs.rmSync(runDir, { recursive: true, force: true });
  fs.mkdirSync(runDir, { recursive: true });
  const shot = path.join(OUT, `lexicon-${name}-${theme}.png`);

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const themeEval =
    `document.documentElement.dataset.theme='${theme}'` +
    `;localStorage.setItem('kikusub.appearance','${theme}');` +
    `document.documentElement.dataset.palette='cobalt';` +
    `localStorage.setItem('kikusub.palette','cobalt');`;
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '2600',
    KIKUSUB_OUTPUT_DIR: runDir,
    KIKUSUB_DATA_DIR: path.join(BASE, `data-${theme}`),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_LEXICON_PATH: path.join(BASE, `lexicon-${theme}-${name}.json`),
    KIKUSUB_DEV_SEED: ensureSeed(),
    KIKUSUB_DEV_EVAL: themeEval + PREP + ';\n' + evalScript,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${shot}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 240_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-700));
  }
  const evals = stdout.split('\n').filter((row) => row.startsWith('[eval'));
  const line = evals.filter((row) => row.startsWith('[eval]')).pop();
  const payload = line ? line.slice('[eval] '.length) : '';
  console.log(`  ${name.padEnd(18)} ${theme.padEnd(6)} → ${shot}`);
  if (payload && process.env.KIKUSUB_VERIFY_DEBUG) console.log(`    ${payload.slice(0, 220)}`);
  return shot;
}

console.log('个人词库界面取证（Light / Pro Dark）\n');
ensureMedia();
ensureSeed();
fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(OUT, { recursive: true });

for (const theme of THEMES) {
  shoot('capture-sheet', theme, OPEN_CAPTURE);
  shoot('lookup-popover', theme, OPEN_LOOKUP);
  shoot('settings-720', theme, openSettingsTab(0));
  shoot('settings-600', theme, openSettingsTab(600));
}

console.log(`\n全部落到：${OUT}`);
