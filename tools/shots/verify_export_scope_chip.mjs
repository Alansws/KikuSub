#!/usr/bin/env node
/**
 * 导出范围胶囊 + 波形章节色条的无窗口回归（2026-12-10）。
 *
 * 守两件用户直接报障的事：
 *
 *  1. **色条被时刻点切断**：旧实现 `mark.end ?? duration` 把时刻点画成「到片尾的
 *     色条」，每个时刻点都盖住它之后的真章节。断言：
 *     - 章节条数量 = 区间章节数（3），时刻点**不**生成 `.chapter-hit`；
 *     - 时刻点单独生成 `.chapter-point`，热区固定 14px（不是铺到片尾）；
 *     - 选中 2 章后，`.chapter-hit.selected` 恰好 2 个（不是被时刻点染成一片）。
 *  2. **胶囊截断 / 换行**：旧文案 `2 个章节（分章）· 982 条` 在 190px 里被截成
 *     `982…`。断言：胶囊文字是 `章节二 + 章节三`，计数徽标 = 2，二段控件出现，
 *     `.scope-bar` 没有横向溢出、没有折行（高度恒 28）。
 *
 * 用法：
 *   node tools/shots/verify_export_scope_chip.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_export_scope_chip.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-export-scope-chip');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'export-scope-chip.png');
const DURATION = 20;

const CUES = [
  { start: 0.4, end: 2.0, text: '第一句' },
  { start: 2.2, end: 3.8, text: '第二句' },
  { start: 4.0, end: 5.6, text: '第三句' },
  { start: 5.8, end: 7.4, text: '第四句' },
  { start: 7.6, end: 9.2, text: '第五句' },
  { start: 9.4, end: 11.0, text: '第六句' },
  { start: 11.2, end: 12.8, text: '第七句' },
  { start: 13.0, end: 14.6, text: '第八句' },
  { start: 14.8, end: 16.4, text: '第九句' },
  { start: 16.6, end: 18.2, text: '第十句' },
];

/** 3 章 + 3 个时刻点：与用户报障时的时间轴同构。 */
const CHAPTERS = [
  { id: 'ch-1', start: 0, end: 7, title: '章节一' },
  { id: 'ch-2', start: 7, end: 14, title: '章节二' },
  { id: 'pt-1', start: 10, end: null, title: '口射点' },
  { id: 'ch-3', start: 14, end: 20, title: '章节三' },
  { id: 'pt-2', start: 17, end: null, title: '后射精点' },
  { id: 'pt-3', start: 19, end: null, title: '射精' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 30000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(80);
      }
      return null;
    };
    const text = (el) => (el?.textContent || '').replace(/\s+/g, ' ').trim();
    try {
      await waitFor(() => document.querySelector('.sb-item'));
      await sleep(900);
      [...document.querySelectorAll('.sb-item')]
        .find((el) => (el.getAttribute('aria-label') || '').startsWith('导出'))
        ?.click();
      await waitFor(() => document.querySelector('.export-view'));
      await sleep(2600);

      const result = {};
      const bar = () => document.querySelector('.scope-bar');
      const main = () => document.querySelector('.scope-main');

      // ---- 1. 全片态 ----
      result.chipAll = text(document.querySelector('.scope-text'));
      result.splitHiddenAtFull = !document.querySelector('.scope-split');
      result.barH = Math.round(bar()?.getBoundingClientRect().height || 0);
      result.barOverflow = bar() ? bar().scrollWidth - bar().clientWidth : -1;

      // ---- 2. 色条：区间章节 vs 时刻点 ----
      result.hitCount = document.querySelectorAll('.chapter-strip .chapter-hit').length;
      result.pointCount = document.querySelectorAll('.chapter-strip .chapter-point').length;
      result.pointW = [...document.querySelectorAll('.chapter-strip .chapter-point')].map((el) =>
        Math.round(el.getBoundingClientRect().width),
      );
      result.hitTitles = [...document.querySelectorAll('.chapter-strip .chapter-hit')].map((el) =>
        text(el.querySelector('.chapter-name')),
      );
      result.selectedAtFull = document.querySelectorAll('.chapter-strip .chapter-hit.selected').length;

      // ---- 3. 打开弹层选两章 ----
      main()?.click();
      const panel = await waitFor(() => document.querySelector('.scope-panel'));
      result.panelHead = text(panel?.querySelector('.scope-head-sum'));
      result.rowCount = document.querySelectorAll('.scope-panel .chapter-row').length;
      const rows = () => [...document.querySelectorAll('.scope-panel .chapter-row')];
      rows().find((el) => text(el).includes('章节二'))?.click();
      await sleep(500);
      rows().find((el) => text(el).includes('章节三'))?.click();
      await sleep(900);

      result.chipTwo = text(document.querySelector('.scope-text'));
      result.countBadge = text(document.querySelector('.scope-count'));
      result.splitVisible = Boolean(document.querySelector('.scope-split'));
      result.selectedTwo = document.querySelectorAll('.chapter-strip .chapter-hit.selected').length;
      result.barH2 = Math.round(bar()?.getBoundingClientRect().height || 0);
      result.barOverflow2 = bar() ? bar().scrollWidth - bar().clientWidth : -1;
      result.mainBtn = text(document.querySelector('.inspector-foot .actions'));

      // ---- 4. 切「分章」 ----
      const splitBtn = [...document.querySelectorAll('.scope-split button')].find((el) =>
        text(el).includes('分章'),
      );
      splitBtn?.click();
      await sleep(800);
      result.mainBtnSplit = text(document.querySelector('.inspector-foot .actions'));
      result.splitPressed = splitBtn?.getAttribute('aria-selected');

      // 关掉弹层，截一张能看见胶囊与色条的图
      document.querySelector('.scope-main')?.click();
      await sleep(600);
      return { ok: true, ...result };
    } catch (err) {
      return { ok: false, error: String(err && err.stack ? err.stack : err) };
    }
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) return;
  execFileSync(
    'ffmpeg',
    [
      '-hide_banner', '-loglevel', 'error', '-y',
      '-f', 'lavfi', '-i', `testsrc2=size=960x540:rate=24:duration=${DURATION}`,
      '-f', 'lavfi', '-i', `sine=frequency=320:duration=${DURATION}`,
      '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast',
      '-c:a', 'aac', '-shortest', MEDIA,
    ],
    { stdio: 'pipe' },
  );
}

function run() {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  fs.rmSync(SHOT, { force: true });
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify({ mediaPath: MEDIA, cues: CUES, chapters: CHAPTERS, devApi: true }),
    'utf8',
  );

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '9000',
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_SEED: seedPath,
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

const failures = [];
function check(name, condition, detail) {
  if (condition) {
    console.log(`✅ ${name}`);
  } else {
    console.log(`❌ ${name}${detail ? ` → ${detail}` : ''}`);
    failures.push(name);
  }
}

ensureMedia();
const res = run();
if (!res.ok) {
  console.error(res.error);
  process.exit(1);
}
console.log(JSON.stringify(res, null, 2));
console.log(`截图：${SHOT}`);

check('全片态胶囊只说「全片」', res.chipAll === '全片', res.chipAll);
check('全片态没有合并/分章控件', res.splitHiddenAtFull === true, String(res.splitHiddenAtFull));
check('胶囊不溢出', res.barOverflow <= 1, `overflow=${res.barOverflow}`);
check('胶囊高度恒 28（没折行）', res.barH === 28, String(res.barH));

check('章节条数量 = 区间章节数 3', res.hitCount === 3, `hit=${res.hitCount}`);
check('时刻点单独成点，不生成章节条', res.pointCount === 3, `point=${res.pointCount}`);
check('时刻点热区固定 14px（没铺到片尾）', res.pointW.every((w) => w === 14), res.pointW.join(','));
check(
  '章节条标题只有真章节',
  res.hitTitles.join('/') === '章节一/章节二/章节三',
  res.hitTitles.join('/'),
);
check('全片导出时所有章节都算在范围内', res.selectedAtFull === 3, String(res.selectedAtFull));

check('弹层头部有摘要（范围 · 时长 · 条数）', /· .*· \d+ 条$/.test(res.panelHead || ''), res.panelHead);
check('弹层列出 3 个可选章节', res.rowCount === 3, String(res.rowCount));
check('选两章后胶囊是「章节二 + 章节三」', res.chipTwo === '章节二 + 章节三', res.chipTwo);
check('选两章后出现计数徽标 2', res.countBadge === '2', res.countBadge);
check('选两章后出现合并/分章二段控件', res.splitVisible === true, String(res.splitVisible));
check('选两章后色条恰好 2 条选中', res.selectedTwo === 2, String(res.selectedTwo));
check('选两章后胶囊仍不折行', res.barH2 === 28 && res.barOverflow2 <= 1, `h=${res.barH2} of=${res.barOverflow2}`);

check('主按钮说「按章导出 2 个文件」', /按章导出 2 个文件/.test(res.mainBtnSplit || ''), res.mainBtnSplit);
check('「分章」按钮处于选中态', res.splitPressed === 'true', String(res.splitPressed));

if (failures.length) {
  console.log(`\n${failures.length} 项未通过`);
  process.exit(1);
}
console.log('\n全部通过');
