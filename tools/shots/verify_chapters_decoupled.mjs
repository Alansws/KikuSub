#!/usr/bin/env node
/**
 * 时刻点与章节解耦（2026-12-15 T1）无窗口回归 + 双模截图。
 *
 * 种子：3 个区间章节（0–20 / 20–40 / 40–60）+ 内部 4 个时刻点（5 / 15 / 25 / 45）。
 * 断言：
 *   1. 检查器「章节」页签只列 3 章（另起「时刻点」分区列 4 个），徽标/计数只数真实章节；
 *   2. 章节行不再有「补起点 / 补终点」按钮，也没有「自动衔接」文案；
 *   3. 「质检待核 → 时间轴」章节胶囊只有 3 章（+ 全部），不出现时刻点假章节；
 *   4. 产出 Light / Dark 两套章节面板与质检待核截图。
 *
 * 用法：
 *   node tools/shots/verify_chapters_decoupled.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_chapters_decoupled.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-chapters-decoupled');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'decoupled.mp4');
const SHOT_DIR = path.join(BASE, 'shots');
const DURATION = 60;

const CUES = [
  { start: 0.5, end: 9.5, text: 'これは長い台詞なのでタイムラインで単条超時になる' },
  { start: 21.0, end: 22.2, text: '二章目の台詞' },
  { start: 45.0, end: 46.2, text: '三章目の台詞' },
];

const CHAPTERS = [
  { id: 'c1', start: 0, end: 20, title: '章节一' },
  { id: 'p1', start: 5, end: null, title: '时刻点A' },
  { id: 'p2', start: 15, end: null, title: '时刻点B' },
  { id: 'c2', start: 20, end: 40, title: '章节二' },
  { id: 'p3', start: 25, end: null, title: '时刻点C' },
  { id: 'c3', start: 40, end: 60, title: '章节三' },
  { id: 'p4', start: 45, end: null, title: '时刻点D' },
];

const COMMON = String.raw`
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
  const tab = (label) =>
    [...document.querySelectorAll('.insp-tab')].find((el) =>
      (el.textContent || '').trim().startsWith(label),
    );
  if (!(await until(() => document.querySelector('.wave-wrap') && document.querySelector('video')))) {
    return JSON.stringify({ error: '种子未加载' });
  }
  await sleep(700);
`;

const CHAPTERS_EVAL = `(async () => { ${COMMON}
  tab('章节')?.click();
  await until(() => document.querySelector('.chapters-panel .item'), 8000);
  await sleep(500);
  const panel = document.querySelector('.chapters-panel');
  const chapterItems = [...panel.querySelectorAll('.list[aria-label="章节列表"] .item')];
  const pointItems = [...panel.querySelectorAll('.point-list .item')];
  const buttons = [...panel.querySelectorAll('button')].map((b) => (b.textContent || '').trim());
  return JSON.stringify({
    chapters: chapterItems.length,
    points: pointItems.length,
    chapterTexts: chapterItems.map((el) => (el.textContent || '').replace(/\\s+/g, ' ').trim()),
    pointTexts: pointItems.map((el) => (el.textContent || '').replace(/\\s+/g, ' ').trim()),
    hasBackfill: buttons.some((t) => t.includes('补起点') || t.includes('补终点')),
    hasAutoJoin: (panel.textContent || '').includes('自动衔接'),
    badge: (tab('章节')?.textContent || '').trim(),
    countText: (panel.querySelector('.count')?.textContent || '').replace(/\\s+/g, ' ').trim(),
  });
})()`;

const QA_EVAL = `(async () => { ${COMMON}
  tab('质检待核')?.click();
  const sourceSel = await until(() => document.querySelector('.qa-panel .qa-source-sel'), 8000);
  if (sourceSel) {
    const opt = [...sourceSel.options].find((o) => (o.textContent || '').includes('时间轴'));
    if (opt) {
      sourceSel.value = opt.value;
      sourceSel.dispatchEvent(new Event('change', { bubbles: true }));
    }
  }
  await sleep(400);
  // Stage 5：章节筛选收进筛选条右侧的漏斗弹层，打开后读取 .chapter-pills .ch-pill。
  document.querySelector('.qa-panel .qa-chapter-btn')?.click();
  await until(() => document.querySelector('.qa-chapter-pop .ch-pill'), 3000);
  await sleep(200);
  const pills = [...document.querySelectorAll('.qa-chapter-pop .chapter-pills .ch-pill, .chapter-pills .ch-pill')].map((el) =>
    (el.textContent || '').replace(/\\s+/g, ' ').trim(),
  );
  return JSON.stringify({ pills });
})()`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) fs.rmSync(MEDIA);
  execFileSync('ffmpeg', [
    '-y', '-v', 'error',
    '-f', 'lavfi', '-i', `color=c=0x223344:s=640x360:d=${DURATION}:r=24`,
    '-f', 'lavfi', '-i', `sine=frequency=440:duration=${DURATION}`,
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac', '-shortest',
    MEDIA,
  ]);
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify({ mediaPath: MEDIA, cues: CUES, chapters: CHAPTERS }, null, 2),
    'utf8',
  );
  return seedPath;
}

function run(evalCode, theme, shotName) {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  fs.mkdirSync(SHOT_DIR, { recursive: true });
  const shot = path.join(SHOT_DIR, shotName);
  fs.rmSync(shot, { force: true });
  const profile = path.join(BASE, `profile-${shotName}`);
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '3200',
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_VERIFY_THEME: theme,
    KIKUSUB_DEV_SEED: ensureSeed(),
    KIKUSUB_DEV_EVAL: evalCode.replace(
      'const sleep = (ms) => new Promise((r) => setTimeout(r, ms));',
      `document.documentElement.dataset.theme = '${theme}'; try { localStorage.setItem('kikusub.appearance', '${theme}'); } catch {} const sleep = (ms) => new Promise((r) => setTimeout(r, ms));`,
    ),
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${shot}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 180_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-1200));
  }
  const evalError = stdout.split('\n').filter((row) => row.startsWith('[eval:error]')).pop();
  if (evalError) throw new Error(evalError);
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error('渲染进程没有回传结果');
  return JSON.parse(line.slice('[eval] '.length));
}

ensureMedia();
const failures = [];
function check(name, condition, detail) {
  if (condition) {
    console.log(`✅ ${name}`);
    return;
  }
  failures.push(name);
  console.error(`❌ ${name}${detail === undefined ? '' : `\n   ${JSON.stringify(detail)}`}`);
}

for (const theme of ['light', 'dark']) {
  const chapters = run(CHAPTERS_EVAL, theme, `chapters-${theme}.png`);
  check(
    `[${theme}] 章节面板：3 章独立分区 + 4 个时刻点独立分区`,
    chapters.chapters === 3 && chapters.points === 4,
    chapters,
  );
  check(
    `[${theme}] 章节徽标/计数只数真实章节（3 章 · 4 点）`,
    /(^|\D)3(\D|$)/.test(chapters.badge || '') &&
      (chapters.countText || '').includes('3 章') &&
      (chapters.countText || '').includes('4 点'),
    { badge: chapters.badge, countText: chapters.countText },
  );
  check(
    `[${theme}] 时刻点行不再出现「补起点/补终点/自动衔接」`,
    chapters.hasBackfill === false && chapters.hasAutoJoin === false,
    { hasBackfill: chapters.hasBackfill, hasAutoJoin: chapters.hasAutoJoin },
  );
  check(
    `[${theme}] 章节分区不含时刻点`,
    (chapters.chapterTexts || []).every((t) => !t.includes('时刻点')),
    chapters.chapterTexts,
  );

  const qa = run(QA_EVAL, theme, `qa-${theme}.png`);
  const pills = qa.pills || [];
  check(
    `[${theme}] 质检待核胶囊仅 3 章（+ 全部），无时刻点假章节`,
    pills.length === 4 && pills[0].startsWith('全部') && pills.slice(1).every((t) => /^章节[一二三] /.test(t)),
    pills,
  );
}

console.log(`\n截图目录：${SHOT_DIR}`);
if (failures.length) {
  console.error(`\n${failures.length} 条失败：${failures.join('、')}`);
  process.exitCode = 1;
} else {
  console.log('全部通过');
}
