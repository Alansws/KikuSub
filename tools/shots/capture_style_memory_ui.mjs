#!/usr/bin/env node
/**
 * 「风格校准库」双主题取证截图（2026-12-11 · Wave 2 重做）。
 *
 * 两张图 × Light / Dark：
 *
 *   1. `page`    —— 独立大页面（录入卡 + 工具条 + 三列对照清单 + 词偏好卡片）；
 *   2. `capture` —— 核对台单句「记入风格校准」确认条（三列预填 + 写回译文勾选）。
 *
 * 与 `capture_lexicon_ui.mjs` 同一套口径：**只出图，不做断言**（断言在
 * `verify_style_memory.mjs`）。全程走 `--screenshot` 静默路径，桌面上不出现窗口；
 * 出来的 PNG 用 `read_image` 人工审阅。
 *
 * 用法：
 *   node tools/shots/capture_style_memory_ui.mjs
 *   KIKUSUB_STYLE_SHOT_THEME=dark node tools/shots/capture_style_memory_ui.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/capture_style_memory_ui.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-style-shots');
const OUT = path.join(BASE, 'shots');
const MEDIA = path.join(BASE, 'media.mp4');
const SEED = path.join(BASE, 'seed.json');
const STORE = path.join(BASE, 'translation_style.json');

const CUES = [
  { start: 0.4, end: 1.6, text: '我慢汁出ちゃってるなの？' },
  { start: 1.8, end: 3.2, text: 'すっごい立ってるわ' },
  { start: 3.4, end: 5.0, text: '焦らされて怒ってるでしょ' },
];
const AI_TEXTS = ['先走汁都流出来啦？', '翘得好厉害呀', '被吊着胃口不爽了吧'];

const STORE_SEED = {
  version: 1,
  active_profile: 'default',
  profiles: [
    { id: 'default', name: '通用默认', description: '', max_inject: 12, max_pinned: 5 },
    { id: 'pf_adul', name: '成人互动', description: '直白、口语、不委婉', max_inject: 12, max_pinned: 5 },
  ],
  examples: [
    {
      id: 'sty_a1', profile: 'default', jp: '我慢汁出ちゃってるなの？',
      bad_zh: '先走汁都流出来啦？', good_zh: '前列腺液都流出来了？',
      reason: '生理词直译', terms: ['我慢汁'], pinned: true, source: 'GVH-710_restored 00:29:40',
      used_count: 7, created_at: 1796800000, updated_at: 1796800000,
    },
    {
      id: 'sty_a2', profile: 'default', jp: 'すっごい立ってるわ',
      bad_zh: '翘得好厉害呀', good_zh: '勃起得好厉害',
      reason: '直白度对齐', terms: ['立ってる'], pinned: true, source: 'GVH-710_restored 00:12:05',
      used_count: 3, created_at: 1796810000, updated_at: 1796820000,
    },
    {
      id: 'sty_a3', profile: 'default', jp: '焦らされて怒ってるでしょ',
      bad_zh: '被吊着胃口不爽了吧', good_zh: '被我们这样挑逗，受不了吧',
      reason: '保留人称与语序', terms: [], pinned: false, source: 'DMOW-132 00:41:18',
      used_count: 0, created_at: 1796820000, updated_at: 1796830000,
    },
    {
      id: 'sty_a4', profile: 'default', jp: 'やばい すごい出ちゃう…やばい  やばやばやば',
      bad_zh: '糟糕，真的要射出来了…糟了糟了糟了', good_zh: '不行，真的要射了',
      reason: '短句节奏 · 空格代替标点', terms: ['やばい'], pinned: false,
      source: 'GVH-710_restored 00:33:02', used_count: 1, created_at: 1796840000, updated_at: 1796845000,
    },
    {
      id: 'sty_a5', profile: 'default', jp: 'どうしたの、そんなに見つめて',
      bad_zh: '', good_zh: '怎么了，这么盯着我看',
      reason: '', terms: [], pinned: false, source: '', used_count: 0,
      created_at: 1796850000, updated_at: 1796855000,
    },
  ],
  term_prefs: [
    { id: 'tp_1', profile: 'default', jp: '我慢汁', prefer: '前列腺液', avoid: ['先走汁'], updated_at: 1796800000 },
    { id: 'tp_2', profile: 'default', jp: 'ちんぽ汁', prefer: '精液', avoid: [], updated_at: 1796810000 },
  ],
  film_metrics: [
    {
      media_key: 'k1', media_name: 'GVH-710_restored', profile: 'default',
      total_cues: 420, ai_accepted_as_is: 355, human_edited: 65, pass_rate: 0.845,
      recorded_at: 1796800000,
    },
  ],
};

const THEMES = process.env.KIKUSUB_STYLE_SHOT_THEME
  ? [process.env.KIKUSUB_STYLE_SHOT_THEME === 'dark' ? 'dark' : 'light']
  : ['light', 'dark'];

const HELPERS = `
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const until = async (fn, ms = 15000) => {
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
`;

/** `page`：风格校准页（录入卡 + 工具条 + 清单 + 词偏好）。 */
const PAGE = `(async () => {
  ${HELPERS}
  click(sidebar('风格校准'));
  await until(() => document.querySelector('[data-sty-page]'));
  await until(() => document.querySelectorAll('[data-sty-row]').length >= 5);
  // 录入卡默认折叠：截图时点开「记一条对比」展示展开态
  click(document.querySelector('[data-sty-quick-toggle]'));
  await sleep(200);
  // 展开词偏好卡片，让「独立 InsetGroup 卡片」也进画面
  click(document.querySelector('[data-sty-prefs-toggle]'));
  await sleep(700);
  return 'ok';
})()`;

/** `capture`：核对台 → 改一句 → 打开「记入风格校准」确认条。 */
const CAPTURE = `(async () => {
  ${HELPERS}
  const dev = await until(() => window.__kikusubDevApi, 20000);
  if (dev) {
    await dev.api.patchTranslation('zh-Hans', 1, '硬得不得了');
    await dev.reloadTranslations();
  }
  click(sidebar('核对台'));
  await until(() => document.querySelectorAll('.row').length >= 3);
  await sleep(600);
  [...document.querySelectorAll('.row')][1]?.click();
  await sleep(800);
  const btn = await until(() => document.querySelector('[data-style-capture]'));
  click(btn);
  await until(() => document.querySelector('[data-sty-capture-bad]'));
  await sleep(600);
  return 'ok';
})()`;

const STATES = [
  { name: 'page', eval: PAGE },
  { name: 'capture', eval: CAPTURE },
];

function prepare() {
  fs.mkdirSync(OUT, { recursive: true });
  fs.mkdirSync(BASE, { recursive: true });
  if (!fs.existsSync(MEDIA)) {
    execFileSync('ffmpeg', [
      '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=9',
      '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA,
    ]);
  }
  fs.writeFileSync(STORE, JSON.stringify(STORE_SEED, null, 2));
  fs.writeFileSync(
    SEED,
    JSON.stringify(
      {
        mediaPath: MEDIA,
        cues: CUES,
        translations: { lang: 'zh-Hans', texts: AI_TEXTS },
        qaOpen: false,
        devApi: true,
      },
      null,
      2,
    ),
  );
}

function run(state, theme) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-sty-shot-'));
  const shot = path.join(OUT, `${state.name}-${theme}.png`);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1440x880',
    KIKUSUB_SHOT_DELAY: '2600',
    KIKUSUB_OUTPUT_DIR: path.join(dir, 'out'),
    KIKUSUB_DATA_DIR: path.join(dir, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(dir, 'prefs.json'),
    KIKUSUB_STYLE_MEMORY_PATH: STORE,
    KIKUSUB_LEXICON_PATH: path.join(dir, 'lexicon.json'),
    KIKUSUB_DEV_SEED: SEED,
    KIKUSUB_DEV_EVAL:
      theme === 'dark'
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
  if (!fs.existsSync(shot)) {
    console.error(`✗ ${state.name}-${theme}: 没有生成截图`);
    return;
  }
  console.log(`✅ ${state.name}-${theme} · ${path.basename(shot)}`);
}

prepare();
for (const state of STATES) {
  for (const theme of THEMES) run(state, theme);
}
console.log(`\n截图目录：${OUT}`);
