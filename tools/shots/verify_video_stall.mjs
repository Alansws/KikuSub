#!/usr/bin/env node
/**
 * 「预览画面卡死」无窗口回归（问题二 · C2 §2.6）。
 *
 * 覆盖三条：
 *   1. **连点 40 次时间码跳转**后 2 秒内 `video.currentTime` 与 `play.time` 收敛（差值 < 0.2s）：
 *      单飞闸门保证最后一个落点精确，不会因为 40 个 seek 抢跑而停在半路；
 *   2. 正常播放 2 秒：`currentTime` 单调增长，且**没有**触发 reload
 *      （`window.__kikusubVideoHealth.reload === 0`）——证明看门狗不会误伤正常缓冲；
 *   3. 人为冻结 `video.currentTime` 模拟「字幕在走、画面不动」，1.5–4 秒内必须触发一次 nudge。
 *
 * 前后台场景（切后台 30 秒回来）**无法无窗口自动化**：那一步由用户手动验证，
 * 日志里应出现 `video-recover`。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），桌面上不出现。
 * 断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_video_stall.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_video_stall.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-video-stall');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'video-stall.png');

/** 60 秒片源：40 次「+1 秒」跳转不能撞到片尾，否则两边都被 clamp，测不出收敛。 */
const CUES = [
  { start: 0.5, end: 1.5, text: '深呼吸して' },
  { start: 2.0, end: 3.0, text: '吸って' },
  { start: 4.0, end: 5.0, text: 'もう一回' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 10000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(80);
      }
      return null;
    };
    const video = () => document.querySelector('video');
    const timeValue = () => {
      const text = document.querySelector('.tp-time')?.textContent.trim() ?? '';
      const parts = text.split(':').map(Number);
      if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return -1;
      return parts[0] * 3600 + parts[1] * 60 + parts[2];
    };
    const health = () => window.__kikusubVideoHealth ?? { nudge: 0, reload: 0, giveUp: 0, sampled: 0 };
    const press = async (key, opts = {}) => {
      const target = document.activeElement ?? window;
      target.dispatchEvent(
        new KeyboardEvent('keydown', {
          key,
          code: opts.code ?? '',
          metaKey: Boolean(opts.meta),
          shiftKey: Boolean(opts.shift),
          bubbles: true,
          cancelable: true,
        }),
      );
      await sleep(opts.wait ?? 60);
    };

    await waitFor(() => document.querySelector('video') && document.querySelector('.row'));
    await sleep(600);

    // ── 1) 连点 40 次「+1 秒」：单飞闸门必须把落点收敛，不许停在半路 ──────────
    // 先把播放头停在 1.0s 附近（避免从片头连按撞上 clamp 干扰判读）
    await press('ArrowRight', { code: 'ArrowRight', meta: true, wait: 120 });
    await sleep(400);
    for (let i = 0; i < 40; i += 1) {
      await press('ArrowRight', { code: 'ArrowRight', meta: true, wait: 15 });
    }
    await sleep(2000);
    const burst = {
      videoTime: video().currentTime,
      playTime: timeValue(),
      seeking: video().seeking,
      readyState: video().readyState,
      health: health(),
    };

    // ── 2) 正常播放 + 播放中回跳：currentTime 单调增长，且零 nudge / 零 reload ───
    const origHasFocus = document.hasFocus.bind(document);
    // 截图模式用 showInactive()，hasFocus 默认为 false；这里模拟真实前台焦点，
    // 以便看门狗处于活跃状态并验证回跳不误杀、真冻结能触发无音频代价 nudge。
    document.hasFocus = () => true;
    await press(' ', { code: 'Space', wait: 120 });
    const samples = [];
    for (let i = 0; i < 6; i += 1) {
      samples.push(video().currentTime);
      await sleep(250);
    }
    // 模拟播放中回跳 10 秒再续播 3.5 秒（旧代码必在 +1.5s nudge、+3.0s reload）
    const beforeBack = { ...health() };
    video().currentTime = Math.max(1, video().currentTime - 10);
    await sleep(3600);
    const afterBack = { ...health() };
    const playing = {
      monotonic: samples.every((t, i) => i === 0 || t >= samples[i - 1] - 1e-6),
      advanced: samples[samples.length - 1] - samples[0] > 0.8,
      reload: afterBack.reload,
      backJumpNudge: afterBack.nudge - beforeBack.nudge,
      backJumpReload: afterBack.reload - beforeBack.reload,
      paused: video().paused,
    };
    await press(' ', { code: 'Space', wait: 150 });

    // ── 3) 冻结 currentTime 模拟「字幕在走、画面不动」：前台触发无音频代价 nudge ──
    const node = video();
    const frozenAt = node.currentTime;
    const descriptor = Object.getOwnPropertyDescriptor(node, 'currentTime');
    let nudgeTimeWrites = 0;
    Object.defineProperty(node, 'currentTime', {
      configurable: true,
      get: () => frozenAt,
      set: () => {
        nudgeTimeWrites += 1;
      },
    });
    const nudgeBefore = health().nudge;
    await press(' ', { code: 'Space', wait: 120 }); // 重新开播，让看门狗采样
    await waitFor(() => health().nudge > nudgeBefore, 6000);
    const stall = {
      nudgeBefore,
      nudgeAfter: health().nudge,
      nudgeTimeWrites,
      reload: health().reload,
      gaveUp: health().giveUp,
      frozenAt,
    };
    // 还原真实 currentTime 与 hasFocus，别把后续截图弄成黑屏
    if (descriptor) Object.defineProperty(node, 'currentTime', descriptor);
    else delete node.currentTime;
    document.hasFocus = origHasFocus;
    await sleep(300);

    return JSON.stringify({ burst, playing, stall, lastError: window.__lastError ?? null });
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) fs.rmSync(MEDIA);
  execFileSync('ffmpeg', [
    '-y',
    '-v',
    'error',
    '-f',
    'lavfi',
    '-i',
    'color=c=0x223344:s=640x360:d=60:r=24',
    '-f',
    'lavfi',
    '-i',
    'sine=frequency=440:duration=60',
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

check(
  '连点 40 次跳转后 2 秒内画面与播放头收敛（|Δ| < 0.2s）',
  Math.abs(result.burst.videoTime - result.burst.playTime) < 0.2,
  result.burst,
);
check('连点结束后没有卡在 seeking', result.burst.seeking === false, result.burst);
check('连点结束后已经解出画面（readyState ≥ 2）', result.burst.readyState >= 2, result.burst);
check('正常播放 2 秒 currentTime 单调增长', result.playing.monotonic && result.playing.advanced, result.playing);
check('正常播放期间不触发 reload（不误伤缓冲）', result.playing.reload === 0, result.playing);
check(
  '播放中回跳 10 秒续播 3.6 秒零 nudge 零 reload（P-R1A）',
  result.playing.backJumpNudge === 0 && result.playing.backJumpReload === 0,
  result.playing,
);
check(
  '冻结画面 6 秒内看门狗触发无音频代价 nudge（不写 currentTime）',
  result.stall.nudgeAfter > result.stall.nudgeBefore && result.stall.nudgeTimeWrites === 0,
  result.stall,
);
check('单次停滞不直接 give-up', result.stall.gaveUp === 0, result.stall);
check('冷启动与播放全程零未捕获异常（window.__lastError === null）', result.lastError === null, result.lastError);

if (failures.length) {
  console.error(`\n❌ ${failures.length} 项失败：${failures.join(' / ')}`);
  process.exit(1);
}
console.log(`\n✅ 全部通过（截图：${SHOT}）`);
