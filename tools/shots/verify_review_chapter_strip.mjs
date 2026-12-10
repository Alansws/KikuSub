#!/usr/bin/env node
/**
 * 「核对台章节色条不被时刻点切断」无窗口回归（2026-12-10）。
 *
 * 导出页在 2026-12-10 上午已经改用 `lib/chapterStrip.ts` 的唯一实现，但核对台
 * 走的是另一条组件链（`ReviewView → ReviewWaveTrack → ChapterTrack`），
 * `ChapterTrack.items` 还留着 2026-11 的 `mark.end ?? next.start`，于是同一个
 * bug 只死了一半：章节二肚子里有个 57:10 的时刻点，色条就从 70:53 被砍到 57:10，
 * 后面全变灰。
 *
 * 本脚本用用户这部片子的真实几何做种子：
 *   章节一 0–2221.61 / 章节二 2221.61–4253 / 时刻点 3430 / 章节三 4253–7965.19
 *
 * 断言：
 *   1. 章节二的色条宽度 == (4253-2221.61)/7965.19 个轨道宽度（±1px）；
 *   2. 章节二右端 x == 4253 的 x（不是 3430 的 x）；
 *   3. `.range.point` 恰好 1 个，宽 6px（时刻点零宽标记）；
 *   4. 单击时刻点跳到 3430，且不切换章节选中；
 *   5. 抓章节二右端抓手：按下瞬间**不许缩回 3430**，向右拖 100px 不缩；
 *      向左拖 60px 后端点变小但必须仍 > 3430（旧实现会直接夹到 3430）；
 *      松手落库值与拖动中一致。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现。断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_review_chapter_strip.mjs
 *   KIKUSUB_VERIFY_DEBUG=1 node tools/shots/verify_review_chapter_strip.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-review-strip');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'strip.mp4');
const SHOT = path.join(BASE, 'review-strip.png');

const DURATION = 7965.19;
const C1 = { start: 0, end: 2221.61 };
const C2 = { start: 2221.61, end: 4253 };
const POINT = 3430;
const C3 = { start: 4253, end: DURATION };

const CUES = [
  { start: 5.0, end: 7.0, text: '开场第一句' },
  { start: 2300.0, end: 2302.0, text: '章节二里的台词' },
  { start: 4400.0, end: 4402.0, text: '章节三里的台词' },
];

const CHAPTERS = [
  { id: 'ch-1', start: C1.start, end: C1.end, title: '章节一' },
  { id: 'ch-2', start: C2.start, end: C2.end, title: '章节二' },
  { id: 'ch-p', start: POINT, end: null, title: '口射点' },
  { id: 'ch-3', start: C3.start, end: C3.end, title: '章节三' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 40000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(100);
      }
      return null;
    };
    const DURATION = ${DURATION};
    const track = () => document.querySelector('.chapter-track');
    const trackRect = () => track().getBoundingClientRect();
    const ranges = () => [...document.querySelectorAll('.chapter-track .range')];
    const rangeBars = () => ranges().filter((el) => !el.classList.contains('point'));
    const pointBars = () => ranges().filter((el) => el.classList.contains('point'));
    const pointFlag = () => document.querySelector('.chapter-track .flag.point');
    const barRect = (index) => rangeBars()[index].getBoundingClientRect();
    /** 全片视窗下「时间 → 客户端 x」（视窗就是 0..duration，与轨道等宽）。 */
    const xOfTime = (t) => {
      const r = trackRect();
      return r.left + (t / DURATION) * r.width;
    };
    const timeText = () => document.querySelector('.tp-time')?.textContent.trim() ?? '';
    const timeValue = () => {
      const parts = timeText().split(':').map(Number);
      if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
      if (parts.length === 2) return parts[0] * 60 + parts[1];
      return 0;
    };
    const activeScopes = () =>
      [...document.querySelectorAll('.chapters-panel .item')]
        .filter((el) => el.classList.contains('active-scope'))
        .map((el) => (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 20));
    const items = () => [...document.querySelectorAll('.chapters-panel .item')];
    /** 37:01 / 01:00:24 / 00:00:05.000 三种写法都吃。 */
    const parseClock = (text) => {
      const m = (text || '').match(/(\d+):(\d+)(?::(\d+))?(?:\.(\d+))?/);
      if (!m) return null;
      const a = Number(m[1]);
      const b = Number(m[2]);
      const c = m[3] === undefined ? null : Number(m[3]);
      const frac = m[4] ? Number('0.' + m[4]) : 0;
      return c === null ? a * 60 + b + frac : a * 3600 + b * 60 + c + frac;
    };
    const timesOf = (index) => {
      const raw = (items()[index]?.querySelector('.times')?.textContent || '').trim();
      const [left, right] = raw.split('→');
      return { raw, start: parseClock(left), end: parseClock(right) };
    };
    const parseTip = () => {
      const text = document.querySelector('.chapter-track .drag-tip')?.textContent ?? '';
      const m = text.match(/(\d+):(\d+)\.(\d+)\s*→\s*(\d+):(\d+)\.(\d+)/);
      if (!m) return null;
      return {
        start: Number(m[1]) * 60 + Number(m[2]) + Number(m[3]) / 1000,
        end: Number(m[4]) * 60 + Number(m[5]) + Number(m[6]) / 1000,
      };
    };
    const gripOf = (index) => rangeBars()[index]?.querySelector('.grip') ?? null;
    const gripPoint = (index) => {
      const r = gripOf(index).getBoundingClientRect();
      return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
    };
    const tab = (label) =>
      [...document.querySelectorAll('.insp-tab')].find((el) =>
        (el.textContent || '').trim().startsWith(label),
      );

    await waitFor(() => track() && document.querySelector('video'));
    // 波形与章节列表都要回来：等首段色条有真实宽度。
    await waitFor(() => rangeBars().length >= 1 && barRect(0).width > 1);
    await sleep(600);
    tab('章节')?.click();
    await sleep(300);
    // 长片默认视野是「第 1 条字幕 + 片长/50」（约 159s），必须切到全景才能看到
    // 3430 与 4253 这两个关键坐标——断言全在「全片视窗」口径下成立。
    [...document.querySelectorAll('.mini-text')]
      .find((el) => (el.textContent || '').trim() === '全景')
      ?.click();
    await waitFor(() => rangeBars().length >= 3);
    await sleep(500);

    let stage = 'geometry';
    try {
      const r = trackRect();
      const bars = rangeBars();
      const points = pointBars();
      const rel = (el) => {
        const box = el.getBoundingClientRect();
        return { left: box.left - r.left, width: box.width };
      };
      const geometry = {
        trackW: r.width,
        trackLeft: r.left,
        barCount: bars.length,
        pointCount: points.length,
        allRanges: ranges().length,
        barClasses: ranges().map((el) => el.className),
        c1: bars[0] ? rel(bars[0]) : null,
        c2: bars[1] ? rel(bars[1]) : null,
        c3: bars[2] ? rel(bars[2]) : null,
        pointWidth: points[0] ? points[0].getBoundingClientRect().width : 0,
        x4253: xOfTime(4253) - r.left,
        x3430: xOfTime(3430) - r.left,
        c2Right: bars[1] ? bars[1].getBoundingClientRect().right - r.left : null,
        c2WidthRatio: bars[1] ? bars[1].getBoundingClientRect().width / r.width : 0,
        expectedRatio: (4253 - 2221.61) / DURATION,
        videoDuration: document.querySelector('video')?.duration ?? null,
        timeText: timeText(),
        markTitles: [...document.querySelectorAll('.chapter-track .flag')].map((el) =>
          (el.getAttribute('aria-label') || '').slice(0, 60),
        ),
      };
      if (bars.length < 3) {
        return JSON.stringify({ error: '色条数量不足', stage, geometry });
      }

      stage = 'pointClick';
      const beforeScopes = activeScopes();
      pointFlag()?.click();
      await sleep(500);
      const afterScopes = activeScopes();
      const pointClick = {
        time: timeValue(),
        beforeScopes,
        afterScopes,
        items: items().length,
      };

      stage = 'gripDown';
      // 抓章节二右端：按下瞬间不能缩（旧实现 hi=3430 < 当前 end=4253，一按就缩）
      const before = timesOf(1);
      const g = gripPoint(1);
      const base = { bubbles: true, pointerId: 41, pointerType: 'mouse', button: 0 };
      gripOf(1).dispatchEvent(
        new PointerEvent('pointerdown', { ...base, buttons: 1, clientX: g.x, clientY: g.y }),
      );
      await sleep(120);
      const onDown = parseTip();

      stage = 'gripRight';
      gripOf(1).dispatchEvent(
        new PointerEvent('pointermove', { ...base, buttons: 1, clientX: g.x + 100, clientY: g.y }),
      );
      await sleep(160);
      const onRight = parseTip();

      stage = 'gripLeft';
      // 往左 60px：端点必须变小，但仍要 > 3430（时刻点不是上限）
      gripOf(1).dispatchEvent(
        new PointerEvent('pointermove', { ...base, buttons: 1, clientX: g.x - 60, clientY: g.y }),
      );
      await sleep(160);
      const onLeft = parseTip();

      stage = 'gripCommit';
      gripOf(1).dispatchEvent(
        new PointerEvent('pointerup', { ...base, buttons: 0, clientX: g.x - 60, clientY: g.y }),
      );
      await sleep(900);
      const afterCommit = timesOf(1);

      return JSON.stringify({
        geometry,
        pointClick,
        grip: { before, onDown, onRight, onLeft, afterCommit },
      });
    } catch (err) {
      return JSON.stringify({ error: String(err), stage });
    }
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) return;
  // 长片用低帧率 + 小画幅生成：只要时长准确，波形与色条几何就是真的。
  execFileSync('ffmpeg', [
    '-y',
    '-v',
    'error',
    '-f',
    'lavfi',
    '-i',
    `color=c=0x223344:s=160x90:r=2:d=${DURATION}`,
    '-f',
    'lavfi',
    '-i',
    `sine=frequency=440:duration=${DURATION}:sample_rate=8000`,
    '-pix_fmt',
    'yuv420p',
    '-c:v',
    'libx264',
    '-preset',
    'ultrafast',
    '-c:a',
    'aac',
    '-shortest',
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

function run() {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  fs.rmSync(SHOT, { force: true });
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '4000',
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_SEED: ensureSeed(),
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
    console.error(String(error.stderr ?? '').slice(-1200));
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
    return;
  }
  failures.push(name);
  console.error(`❌ ${name}${detail === undefined ? '' : `\n   ${JSON.stringify(detail)}`}`);
}
const near = (a, b, tol = 0.35) => typeof a === 'number' && Math.abs(a - b) <= tol;

ensureMedia();
const result = run();
if (process.env.KIKUSUB_VERIFY_DEBUG) console.error(JSON.stringify(result, null, 2));
if (result.error) {
  console.error(`❌ 渲染进程在「${result.stage}」阶段抛错：${result.error}`);
  process.exit(1);
}

const g = result.geometry;
const px = g.trackW;

check(
  '三条区间色条 + 一个时刻点都在轨道上',
  g.c2.width > 0 && g.c3.width > 0 && g.pointCount === 1,
  g,
);

check(
  '章节二色条宽度 == (4253-2221.61)/片长（±1px，不被 3430 的时刻点截断）',
  Math.abs(g.c2.width - g.expectedRatio * px) <= 1,
  { width: g.c2.width, expected: g.expectedRatio * px, ratio: g.c2WidthRatio },
);

check(
  '章节二右端 x == 4253 的 x（不是 3430 的 x）',
  Math.abs(g.c2Right - g.x4253) <= 1 && Math.abs(g.c2Right - g.x3430) > 20,
  { c2Right: g.c2Right, x4253: g.x4253, x3430: g.x3430 },
);

check(
  '色条首尾相接无灰口（章节三从章节二终点起）',
  Math.abs(g.c3.left - g.c2Right) <= 1 && Math.abs(g.c1.left) <= 1,
  { c1Left: g.c1.left, c3Left: g.c3.left, c2Right: g.c2Right },
);

check('时刻点宽 6px（零宽标记）', Math.abs(g.pointWidth - 6) <= 1, {
  pointWidth: g.pointWidth,
});

check(
  '单击时刻点跳到 3430，且不切换章节选中',
  near(result.pointClick.time, 3430, 1.0) &&
    JSON.stringify(result.pointClick.beforeScopes) ===
      JSON.stringify(result.pointClick.afterScopes),
  result.pointClick,
);

const grip = result.grip;
check(
  '按下右端抓手不缩回时刻点（旧实现会直接夹到 3430）',
  grip.onDown && grip.onDown.end > 4000,
  { before: grip.before, onDown: grip.onDown },
);

check(
  '向右拖 100px：终点被章节三夹住，仍是 4253（不是跳到 3430）',
  grip.onRight && Math.abs(grip.onRight.end - 4253) <= 1,
  grip.onRight,
);

check(
  '向左拖 60px：终点变小但仍 > 3430（时刻点不是上限）',
  grip.onLeft && grip.onLeft.end < 4253 && grip.onLeft.end > 3430,
  { onLeft: grip.onLeft },
);

check(
  '松手落库值与拖动中一致',
  grip.afterCommit && Math.abs(grip.afterCommit.end - grip.onLeft.end) <= 0.35,
  { afterCommit: grip.afterCommit, onLeft: grip.onLeft },
);

if (failures.length) {
  console.error(`\n${failures.length} 项未通过：${failures.join('、')}`);
  process.exit(1);
}
console.log('\n核对台章节色条回归全部通过');
