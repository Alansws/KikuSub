#!/usr/bin/env node
/**
 * 专名词表抽屉的双主题取证截图（2026-12-13 · Q1-S3）。
 *
 * 出四张图，全部走 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit，
 * 桌面上不会出现任何一帧，见 `AGENTS.md` §0.5）：
 *
 *   1. `drawer-entities` —— 核对台打开右侧抽屉的「角色」分区（实体卡）；
 *   2. `drawer-discover` —— 「发现人名」分区（主稿 / 副稿两种写法并排）；
 *   3. `drawer-scan`     —— 「全片巡检」分区（L1 确定命中 + L2 疑似队列）；
 *   4. `drawer-verify`   —— 同样内容再截一张，供脚本断言抽屉**不遮挡**画面。
 *
 * 每张跑 Light 与 Dark。**这个脚本只出图，不做断言**；断言在
 * `verify_glossary_drawer.mjs`，图用 `read_image` 人工审阅。
 *
 * 用法：
 *   node tools/shots/capture_glossary_drawer.mjs
 *   KIKUSUB_GLOSSARY_SHOT_THEME=dark node tools/shots/capture_glossary_drawer.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-glossary-shots');
const OUT = path.join(BASE, 'shots');
const MEDIA = path.join(BASE, 'media.mp4');
const SEED = path.join(BASE, 'seed.json');

/**
 * 夹具台词刻意用中性占位句：这里要取证的是**布局与信息层次**，
 * 不需要真实素材，也不该把真实素材带进仓库。
 */
const CUES = [
  { start: 0.4, end: 2.0, text: 'こんばんは' },
  { start: 2.2, end: 4.4, text: '私の名前は甘夏' },
  { start: 4.6, end: 6.8, text: '私の名前はエリ' },
  { start: 7.0, end: 9.2, text: '甘夏と同じ部屋なんだね' },
  { start: 9.4, end: 11.6, text: 'こんなの言うと' },
  { start: 11.8, end: 14.0, text: '栞菜の言う通り' },
  { start: 14.2, end: 16.4, text: 'やはり甘夏は強い' },
  { start: 16.6, end: 18.8, text: 'この部屋は静かだ' },
];

const THEMES = process.env.KIKUSUB_GLOSSARY_SHOT_THEME
  ? [process.env.KIKUSUB_GLOSSARY_SHOT_THEME === 'dark' ? 'dark' : 'light']
  : ['light', 'dark'];

const PRELUDE = `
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
  const byText = (root, sel, text) =>
    [...root.querySelectorAll(sel)].find((el) => (el.textContent || '').trim().includes(text));
`;

/**
 * 夹具：走产品自己的 `api` 客户端写两张实体卡。
 * 不直接拼 fetch——token / 会话头 / 错误翻译都是产品代码已经做对的部分。
 */
const SEED_ENTITIES = `
  await devApi.saveGlossaryEntities({
    entities: [
      { kind: 'person', canonical: 'カンナ', reading: 'かんな', target: '环奈',
        aliases: ['甘夏', '栞菜', '栞那', '叶'], note: '看守 · 抖S', asr_hint: true },
      { kind: 'person', canonical: 'エリ', reading: 'えり', target: '艾理',
        aliases: ['エリー'], note: '另一位看守', asr_hint: true },
    ],
    scope: 'series',
  });
  await devApi.reloadGlossary();
`;

const OPEN_DRAWER = `
  const btn = byText(document.querySelector('.review-head') || document, 'button', '专名');
  click(btn);
  await until(() => document.querySelector('.gl-drawer'));
  await sleep(600);
`;

/** 1：核对台 + 抽屉「角色」分区。 */
const ENTITIES = `(async () => {
  ${PRELUDE}
  const devApi = window.__kikusubDevApi;
  await until(() => document.querySelectorAll('.row').length >= 4);
  await sleep(500);
  ${SEED_ENTITIES}
  ${OPEN_DRAWER}
  return 'ok';
})()`;

/** 2：发现人名分区。 */
const DISCOVER = `(async () => {
  ${PRELUDE}
  const devApi = window.__kikusubDevApi;
  await until(() => document.querySelectorAll('.row').length >= 4);
  await sleep(400);
  ${SEED_ENTITIES}
  ${OPEN_DRAWER}
  click(byText(document.querySelector('.gl-drawer'), '.ui-seg-item', '发现人名'));
  await sleep(300);
  click(byText(document.querySelector('.gl-drawer'), 'button', '开始发现'));
  await until(() => document.querySelector('.dg-card'));
  await sleep(700);
  return 'ok';
})()`;

/** 3：全片巡检分区（跑一次巡检，把两层都填满）。 */
const SCAN = `(async () => {
  ${PRELUDE}
  const devApi = window.__kikusubDevApi;
  await until(() => document.querySelectorAll('.row').length >= 4);
  await sleep(400);
  ${SEED_ENTITIES}
  ${OPEN_DRAWER}
  click(byText(document.querySelector('.gl-drawer'), '.ui-seg-item', '全片巡检'));
  await sleep(300);
  click(byText(document.querySelector('.gl-drawer'), 'button', '开始巡检'));
  await until(() => document.querySelector('.sq-row'));
  await sleep(800);
  return 'ok';
})()`;

const STATES = [
  { name: 'drawer-entities', eval: ENTITIES },
  { name: 'drawer-discover', eval: DISCOVER },
  { name: 'drawer-scan', eval: SCAN },
];

function prepare() {
  fs.mkdirSync(OUT, { recursive: true });
  fs.mkdirSync(BASE, { recursive: true });
  if (!fs.existsSync(MEDIA)) {
    execFileSync('ffmpeg', [
      '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=20',
      '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA,
    ]);
  }
  fs.writeFileSync(
    SEED,
    JSON.stringify({ mediaPath: MEDIA, cues: CUES, qaOpen: false, devApi: true }, null, 2),
  );
}

function run(state, theme) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-gl-shot-'));
  const shot = path.join(OUT, `${state.name}-${theme}.png`);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1440x880',
    KIKUSUB_SHOT_DELAY: '2800',
    KIKUSUB_OUTPUT_DIR: path.join(dir, 'out'),
    KIKUSUB_DATA_DIR: path.join(dir, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(dir, 'prefs.json'),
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
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 180000 },
    );
  } catch (err) {
    const log = path.join(BASE, `${state.name}-${theme}.log`);
    fs.writeFileSync(log, `${err.stdout || ''}\n${err.stderr || ''}`);
    console.error(`✗ ${state.name}-${theme}（见 ${log}）`);
    return false;
  }
  return fs.existsSync(shot);
}

prepare();
let ok = 0;
for (const state of STATES) {
  for (const theme of THEMES) {
    if (run(state, theme)) {
      ok += 1;
      console.log(`✅ ${state.name}-${theme}.png`);
    }
  }
}
console.log(`\n输出目录：${OUT}（${ok}/${STATES.length * THEMES.length}）`);
process.exit(ok === STATES.length * THEMES.length ? 0 : 1);
