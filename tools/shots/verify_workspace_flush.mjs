#!/usr/bin/env node
/**
 * K-1（P0）端到端验收：**写完译文立刻「⌘Q」，重开 100% 恢复**。
 *
 * 这是清单 §3.2 写死的 P0 判据，在真机上的那一份验证（另一份是
 * `tests/test_workspace_persistence.py` 里的进程级回归）。
 *
 * 链路刻意走得「最坏」：
 *   1. 打开影片 → 在核对台里改一句原文 + 挂一份译文；
 *   2. **不等防抖**，直接调 `/api/session/flush` 再 `app.exit(0)`——等价于 ⌘Q 的两阶段 Flush；
 *   3. 用同一个数据目录、同一个 `--user-data-dir` 重启，看核对台是否原样回来。
 *
 * 全程 `--screenshot` 静默路径，桌面不出现任何窗口（AGENTS.md §0.5）。
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-k1-flush-verify');
const DATA = path.join(BASE, 'data');
const MEDIA = path.join(BASE, 'k1_movie.mp4');
const SHOT_1 = path.join(BASE, 'k1-before-quit.png');
const SHOT_2 = path.join(BASE, 'k1-after-restart.png');

/** 第一程：打开影片，改原文、挂译文，然后 Flush + 立刻退出。 */
const EVAL_1 = String.raw`
  (async () => {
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

    if (!(await until(() => document.querySelectorAll('.row').length >= 3))) {
      return JSON.stringify({ error: '种子字幕未落地' });
    }

    // 改第一句原文：走核对台的真实提交按钮
    const srcTa = document.querySelector('.cue-card textarea.cue-text');
    const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
    setter.call(srcTa, 'おはよう、いい天気だね（改）');
    srcTa.dispatchEvent(new Event('input', { bubbles: true }));
    await sleep(80);
    document.querySelector('.commit')?.click();
    await until(() => document.querySelector('.row .c-text .line')?.textContent?.includes('（改）'));

    // 挂一份译文（含一条**空译文**，这正是旧 SRT 往返会吃掉的那一条）
    const dev = window.__kikusubDevApi;
    if (!dev) return JSON.stringify({ error: '没用上 devApi（seed 需要 devApi: true）' });
    const api = dev.api;
    const texts = ['早上好，天气真好（改）', '', '再见', '再见二'];
    const cues = await api.getCues();
    await api.applyTranslation({
      lang: 'zh-Hans',
      texts: texts.slice(0, cues.cues.length),
      base: cues.cues.map((c) => c.text),
    });

    // **不等 900ms 防抖**：直接走退出 Flush（与主进程 before-quit 同一条接口）
    const flushed = await api.flushSession('verify-k1', true);
    const before = {
      rows: document.querySelectorAll('.row').length,
      first: document.querySelector('.row .c-text .line')?.textContent?.trim() || '',
      flushedOk: Boolean(flushed && flushed.ok),
      flushedTranslations: flushed?.translations || [],
    };
    return JSON.stringify(before);
  })()
`;

/** 第二程：同一份数据目录重启，核对台应原样恢复。 */
const EVAL_2 = String.raw`
  (async () => {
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

    const landed = await until(() => document.querySelectorAll('.row').length >= 3);
    await sleep(400);
    const dev = window.__kikusubDevApi;
    const api = dev?.api;
    const cues = api ? await api.getCues() : null;
    const tracks = api ? await api.getTranslations() : null;
    const zh = tracks?.items?.find((t) => t.lang === 'zh-Hans');

    return JSON.stringify({
      landed: Boolean(landed),
      rows: document.querySelectorAll('.row').length,
      first: document.querySelector('.row .c-text .line')?.textContent?.trim() || '',
      cueCount: cues?.count ?? 0,
      cueTexts: (cues?.cues || []).map((c) => c.text),
      zhTexts: zh?.texts || [],
      zhCount: zh?.texts?.length ?? 0,
    });
  })()
`;

function ensureMedia(target) {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(target)) return;
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x2a3b4c:s=640x360:d=4',
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', target,
  ]);
}

/**
 * 第一程的种子：给 4 条字幕（含一条空文本）。
 * 第二程**不能再喂字幕**：`devSeed` 会 `replaceCues(seed.cues)`，那等于用夹具把
 * 刚恢复出来的工作区覆盖掉，测的就不是恢复了。
 */
function writeSeed(seedPath, cuesLen) {
  fs.writeFileSync(
    seedPath,
    JSON.stringify({
      mediaPath: MEDIA,
      devApi: true,
      cues: [
        { start: 0.0, end: 1.4, text: 'おはよう、いい天気だね。' },
        { start: 1.5, end: 2.9, text: 'ここで待っていたんだよ。' },
        // 空文本条：旧 SRT 往返会把它吃掉，导致译文轨整条被丢弃
        { start: 3.0, end: 4.2, text: '' },
        { start: 4.4, end: 5.8, text: 'またね。' },
      ].slice(0, cuesLen),
      translations: { lang: 'zh-Hans', texts: [] },
    }),
    'utf8',
  );
}

function runElectron({ seedPath, evalScript, shot, profile }) {
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '4500',
    KIKUSUB_OUTPUT_DIR: path.join(DATA, 'outputs'),
    KIKUSUB_DATA_DIR: DATA,
    KIKUSUB_PREFERENCES_PATH: path.join(DATA, 'prefs.json'),
    KIKUSUB_DEV_SEED: seedPath,
    KIKUSUB_DEV_EVAL: evalScript,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  const stdout = execFileSync(
    'npx',
    ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${shot}`, ...extra],
    { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 180_000 },
  ).toString();
  const line = stdout.split('\n').filter((r) => r.startsWith('[eval]')).pop();
  if (!line) throw new Error('渲染进程未回传结果');
  return JSON.parse(line.slice('[eval] '.length));
}

function main() {
  ensureMedia(MEDIA);
  fs.rmSync(DATA, { recursive: true, force: true });
  fs.mkdirSync(DATA, { recursive: true });
  // 两程共用同一个 user-data-dir：等价于「关掉 App 再打开」
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const seedPath = path.join(BASE, 'seed.json');
  writeSeed(seedPath, 4);
  // 第二程只给媒体路径，不给字幕 / 译文：恢复必须完全来自工作区快照。
  const seedPath2 = path.join(BASE, 'seed-restart.json');
  fs.writeFileSync(seedPath2, JSON.stringify({ mediaPath: MEDIA, devApi: true }), 'utf8');

  const first = runElectron({ seedPath, evalScript: EVAL_1, shot: SHOT_1, profile });
  if (first.error) throw new Error(first.error);
  console.log('first run:', first);
  if (!first.flushedOk) throw new Error('退出 Flush 未成功');
  if (!first.flushedTranslations.includes('zh-Hans')) {
    throw new Error(`Flush 时译文轨不在会话里: ${JSON.stringify(first.flushedTranslations)}`);
  }

  const second = runElectron({ seedPath: seedPath2, evalScript: EVAL_2, shot: SHOT_2, profile });
  if (second.error) throw new Error(second.error);
  console.log('second run:', second);

  if (!second.landed) throw new Error('重开后核对台没有字幕');
  if (!second.first.includes('（改）')) {
    throw new Error(`重开后修改过的原文没回来: ${second.first}`);
  }
  if (second.zhCount !== second.cueCount) {
    throw new Error(`译文轨条数与字幕不一致: ${second.zhCount} vs ${second.cueCount}`);
  }
  if (second.zhTexts[0] !== '早上好，天气真好（改）') {
    throw new Error(`译文第 1 条不对: ${second.zhTexts[0]}`);
  }
  if (second.zhTexts[2] !== '再见') {
    throw new Error(`空行之后的译文错位了: ${JSON.stringify(second.zhTexts)}`);
  }
  if (!second.cueTexts.includes('')) {
    throw new Error('含空文本的字幕条在恢复时被吃掉了（旧 SRT 往返的结构性 Bug 复发）');
  }
  console.log('✅ K-1 退出 Flush 与含空行字幕的译文恢复全部通过');
  console.log(`截图：${SHOT_1} / ${SHOT_2}`);
}

main();
