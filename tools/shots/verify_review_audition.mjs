#!/usr/bin/env node
/**
 * 「行内试听」与「播放状态镜像」的无窗口回归（2026-12-12 第二批）。
 *
 * 现场（用户报障，已复现）：
 *   1. 行内 ▶ 与双击字幕都跳到**片段结尾**，再点也播不动；
 *   2. 试听自动停在出点之后，走带条按钮仍显示「暂停」，切到别的页面时
 *      暂停着的片子会**自己开始播**。
 *
 * 根因两条，互相咬合：
 *   - `seekGate` 的去重只看自己的记账（`lastTarget`），而出点判定会直接改
 *     `video.currentTime` 绕开闸门 → 再点同一句时请求被整条丢弃，`play()` 从出点起播
 *     又立刻被判停 → 永远卡在出点；
 *   - 出点判定 `pause()` 之后没把 `play.playing` 归零，而条件帧泵不会再跑一帧来纠正，
 *     于是切页守卫读到「还在播」，用 toggle 把暂停的片子拉起来。
 *
 * 断言（六条，任一条红就说明其中一半又回去了）：
 *   A. 首次试听：中途采样到「明显早于出点」的位置，最后停在出点 ±0.08；
 *   B. **同一句再点一次仍然能播**（这是本次 bug 的核心）；
 *   C. 双击另一句同样能播（与行内按钮共用 `previewRange`，一起看守）；
 *   D. 暂停后 `video.paused` 与走带条按钮文案一致（镜像不许说谎）；
 *   E. 试听播完 → 切「风格校准」→ 不许自动起播；
 *   F. 回核对台后仍然是暂停态。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），桌面上不出现。
 * **并且全程静音**：断言只读 `paused` / `currentTime` / `seeking`，与有没有出声无关，
 * 所以默认带 `--mute-audio`（Chromium 的输出静音开关，不改 `video.muted` 等任何
 * JS 可见状态）——否则每次跑验证都会在用户耳机里放一段正弦波。
 *
 * 用法：
 *   node tools/shots/verify_review_audition.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_review_audition.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-review-audition');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'review-audition.png');

/** 3 条字幕：第 1 句 0.5–1.5 是「同一句连点」的主角，第 2 句给双击用。 */
const CUES = [
  { start: 0.5, end: 1.5, text: '深呼吸して' },
  { start: 2.0, end: 3.0, text: '吸って' },
  { start: 4.0, end: 5.0, text: 'もう一回' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 12000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) { const v = fn(); if (v) return v; await sleep(80); }
      return null;
    };
    const rows = () => [...document.querySelectorAll('.row')];
    const video = () => document.querySelector('video');
    const wave = () => document.querySelector('.wave-wrap');
    const playBtn = () =>
      document.querySelector('button[aria-label="播放"], button[aria-label="暂停"]');
    const btnLabel = () => playBtn()?.getAttribute('aria-label') ?? '';
    const snap = () => ({
      t: Number((video()?.currentTime ?? -1).toFixed(3)),
      paused: Boolean(video()?.paused),
      btn: btnLabel(),
    });
    /** 边播边采样：既要知道「播到过哪」，也要知道「最后停在哪」。 */
    const sample = async (ms, step = 100) => {
      const out = [];
      const t0 = Date.now();
      while (Date.now() - t0 < ms) { out.push(snap()); await sleep(step); }
      return out;
    };
    const seekTo = async (t) => {
      const rect = wave().getBoundingClientRect();
      const x = rect.left + (t / 8) * rect.width;
      const y = rect.top + 40;
      for (const type of ['pointerdown', 'pointerup']) {
        wave().dispatchEvent(new PointerEvent(type, {
          bubbles: true, clientX: x, clientY: y, pointerId: 1, button: 0, pointerType: 'mouse',
        }));
      }
      await sleep(320);
    };
    const auditionBtn = (i) =>
      document.querySelector('.row[data-i="' + i + '"] .row-btn[aria-label="试听此句"]');
    const sidebar = (label) =>
      [...document.querySelectorAll('.sb-item')].find((el) => (el.textContent || '').trim().includes(label));
    const minT = (trace) => Math.min(...trace.map((s) => s.t));
    const anyPlaying = (trace) => trace.some((s) => !s.paused);

    await waitFor(() => rows().length >= 3);
    await sleep(1200);

    const out = {};

    // ---------- A：从片尾附近点第 1 句（入点 0.5 / 出点 1.5） ----------
    await seekTo(6.0);
    out.beforeFirst = snap();
    auditionBtn(0)?.click();
    const first = await sample(1600, 100);
    out.first = { trace: first, min: minT(first), playing: anyPlaying(first), end: snap() };

    // ---------- B：同一句再点一次（旧代码从这里开始永远卡在出点） ----------
    auditionBtn(0)?.click();
    const second = await sample(1500, 100);
    out.second = { trace: second, min: minT(second), playing: anyPlaying(second), end: snap() };

    // ---------- C：双击第 2 句（2.0–3.0） ----------
    await seekTo(6.5);
    document.querySelector('.row[data-i="1"]')?.dispatchEvent(
      new MouseEvent('dblclick', { bubbles: true, cancelable: true }),
    );
    const third = await sample(1500, 100);
    out.third = { trace: third, min: minT(third), playing: anyPlaying(third), end: snap() };

    // ---------- D：暂停镜像必须与 DOM 一致 ----------
    await sleep(300);
    out.mirror = snap();

    // ---------- E/F：试听播完后切页，不许自动起播 ----------
    auditionBtn(2)?.click();
    await sleep(1600);
    out.beforeLeave = snap();
    sidebar('风格校准')?.click();
    await sleep(700);
    out.onStylePage = snap();
    await sleep(600);
    out.onStylePageLater = snap();
    sidebar('核对台')?.click();
    await sleep(600);
    out.backOnReview = snap();

    // 截图停在核对台（有字幕、暂停态），便于人工对照
    document.querySelector('.row[data-i="1"]')?.click();
    await sleep(300);

    return JSON.stringify(out);
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) return;
  execFileSync('ffmpeg', [
    '-y',
    '-v',
    'error',
    '-f',
    'lavfi',
    '-i',
    'color=c=0x223344:s=640x360:d=8:r=24',
    '-f',
    'lavfi',
    '-i',
    'sine=frequency=440:duration=8',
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
  fs.writeFileSync(seedPath, JSON.stringify({ mediaPath: MEDIA, cues: CUES }, null, 2), 'utf8');
  return seedPath;
}

/**
 * 默认静音：断言与声音无关，而验证常常跑在用户戴着耳机的时候。
 * `--mute-audio` 是 Chromium 的输出层开关，`video.muted` 仍是 false，不影响任何断言。
 */
const QUIET_ARGS = ['--mute-audio'];

function run() {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  fs.rmSync(SHOT, { force: true });
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const extra = [
    ...QUIET_ARGS,
    ...(process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean),
  ];
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '3000',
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
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 240_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-1500));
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

ensureMedia();
const result = run();

// A：首次试听真的播过（中途必须明显早于出点），并停在出点附近
check(
  '首次试听从中途播起（不是一帧未播）',
  result.first.playing && result.first.min < 1.5 - 0.3,
  { min: result.first.min, playing: result.first.playing },
);
check(
  '首次试听停在出点 ±0.08',
  result.first.end.paused && Math.abs(result.first.end.t - 1.5) < 0.08,
  result.first.end,
);

// B：同一句连点的核心回归
check(
  '同一句再点一次仍然能播（旧代码在这里永久卡在出点）',
  result.second.playing && result.second.min < 1.5 - 0.3,
  { min: result.second.min, playing: result.second.playing, trace: result.second.trace.slice(0, 6) },
);
check(
  '第二次同样停在出点 ±0.08',
  result.second.end.paused && Math.abs(result.second.end.t - 1.5) < 0.08,
  result.second.end,
);

// C：双击走的是同一条链
check(
  '双击字幕试听能播（2.0 → 3.0）',
  result.third.playing && result.third.min < 3.0 - 0.3,
  { min: result.third.min, playing: result.third.playing },
);

// D：镜像与 DOM 同源
check(
  '暂停态下走带条按钮显示「播放」（镜像不许说谎）',
  result.mirror.paused && result.mirror.btn === '播放',
  result.mirror,
);

// E/F：切页不许自动起播
check(
  '试听播完后确实是暂停态',
  result.beforeLeave.paused === true,
  result.beforeLeave,
);
check(
  '切到「风格校准」页不会自己起播',
  result.onStylePage.paused === true && Math.abs(result.onStylePage.t - result.beforeLeave.t) < 0.2,
  { before: result.beforeLeave, after: result.onStylePage },
);
check(
  '停留在风格校准页也不会偷偷播起来',
  result.onStylePageLater.paused === true,
  result.onStylePageLater,
);
check(
  '回核对台后仍然是暂停态',
  result.backOnReview.paused === true,
  result.backOnReview,
);

console.log(`\n截图：${SHOT}`);
if (failures.length) {
  console.error(`\n${failures.length} 项失败：${failures.join(' / ')}`);
  process.exit(1);
}
console.log('全部通过。');
