#!/usr/bin/env node
/**
 * 跨影片无缝续接回归（Batch 1，2026-11-29）。
 *
 * 端到端验证用户在真机上的完整痛点链路：
 *   1. 打开影片 A → 修改一句原文 + 切双语模式（已有译文）
 *   2. 立即切到影片 B（未等防抖结束）→ 核实切换到 B 且不串字幕
 *   3. 切回影片 A → 自动恢复影片 A 修改后的原文、译文轨与双语模式
 *   4. 切到导入页截一张最近打开进度摘要图（不弹窗，--screenshot 静默路径）
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-media-switch-verify');
const OUT = path.join(BASE, 'out');
const MEDIA_A = path.join(BASE, 'film_a.mp4');
const MEDIA_B = path.join(BASE, 'film_b.mp4');
const SHOT =
  process.env.KIKUSUB_SWITCH_SHOT ||
  path.join(BASE, 'import-resume.png');

const EVAL = String.raw`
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

    // 1. 等影片 A 种子落地，核对台进入双语模式
    if (!(await until(() => document.querySelectorAll('.row').length >= 2))) {
      return JSON.stringify({ error: '影片 A 核对台未落地' });
    }
    const modeBtns = [...document.querySelectorAll('.display-row .ui-seg-item')];
    const bothBtn = modeBtns.find((b) => b.textContent?.trim() === '双语');
    bothBtn?.click();
    await sleep(150);

    // 改第一句原文，点「更新此行」触发修改，不等待 900ms 防抖就切走
    const srcTa = document.querySelector('.cue-card textarea.cue-text');
    if (!srcTa) return JSON.stringify({ error: '找不到原文输入框' });
    const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
    setter.call(srcTa, 'よう、久しぶり（已精校）');
    srcTa.dispatchEvent(new Event('input', { bubbles: true }));
    await sleep(60);
    const commitBtn = document.querySelector('.commit');
    commitBtn?.click();
    await until(() => document.querySelector('.row .c-text .line')?.textContent?.includes('已精校'));
    await sleep(60);

    // 2. 通过导入页或最近/store 切到影片 B：用开发桥的 openMedia 等价方式（拖放 / 列表）
    // 直接触发 window 拖放影片 B（与用户从 Finder 拖入影片 B 完全同路径）
    const dt = new DataTransfer();
    const fileB = new File([''], ${JSON.stringify(MEDIA_B)});
    Object.defineProperty(fileB, 'path', { value: ${JSON.stringify(MEDIA_B)} });
    // 走真实文件打开链路需要 FileSystemPath 或直接通过最近/接口：用自定义测试钩子不合适，
    // 改用导入页点击或 Electron file-opened：这里通过点击导入页「最近打开」先切到 B，
    // 提前把 B 放进 localStorage recent 列表里，完全模拟真实用户点击。
    const recents = JSON.parse(localStorage.getItem('kikusub.recent') || '[]');
    if (!recents.some((r) => r.path === ${JSON.stringify(MEDIA_B)})) {
      recents.push({
        path: ${JSON.stringify(MEDIA_B)},
        name: 'film_b.mp4',
        size: 1000,
        duration: 4,
        at: Date.now() - 10000,
      });
      localStorage.setItem('kikusub.recent', JSON.stringify(recents));
    }

    // 点侧栏「导入」→ 点影片 B
    document.querySelector('.sb-item[data-sb-view="import"]')?.click();
    if (!(await until(() => [...document.querySelectorAll('.recent-main .rn')].some((el) => el.textContent?.includes('film_b.mp4'))))) {
      return JSON.stringify({ error: '导入页未列出 film_b.mp4' });
    }
    const rowB = [...document.querySelectorAll('.recent-main')].find((el) => el.textContent?.includes('film_b.mp4'));
    rowB?.click();
    await until(() => document.querySelector('.doc-title')?.textContent?.includes('film_b.mp4'));
    await sleep(400);
    const filmB_cues = document.querySelectorAll('.row').length;

    // 3. 切回导入页 → 点影片 A，验证自动恢复修改后的原文 + 译文 + 双语模式
    document.querySelector('.sb-item[data-sb-view="import"]')?.click();
    await until(() => [...document.querySelectorAll('.recent-main .rn')].some((el) => el.textContent?.includes('film_a.mp4')));
    await sleep(350);
    const recentProgressA =
      [...document.querySelectorAll('.recent-main')]
        .find((el) => el.textContent?.includes('film_a.mp4'))
        ?.querySelector('.rb')
        ?.textContent?.trim() || '';

    const rowA = [...document.querySelectorAll('.recent-main')].find((el) => el.textContent?.includes('film_a.mp4'));
    rowA?.click();
    if (!(await until(() => document.querySelectorAll('.row').length >= 2))) {
      return JSON.stringify({ error: '切回 film_a.mp4 后字幕未自动恢复' });
    }
    await sleep(300);

    const restoredText = document.querySelector('.row .c-text .line')?.textContent?.trim() || '';
    const restoredTr = document.querySelector('.row .c-text .line.sub')?.textContent?.trim() || '';
    const activeMode = [...document.querySelectorAll('.display-row .ui-seg-item')]
      .find((b) => b.classList.contains('active'))
      ?.textContent?.trim() || '';

    // 停在导入页截一张最近打开进度摘要图
    document.querySelector('.sb-item[data-sb-view="import"]')?.click();
    await until(() => document.querySelectorAll('.recent-row').length >= 2);
    await sleep(350);

    return JSON.stringify({
      filmB_cues,
      recentProgressA,
      restoredText,
      restoredTr,
      activeMode,
    });
  })()
`;

function ensureMedia(target) {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(target)) return;
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=4',
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', target,
  ]);
}

function main() {
  ensureMedia(MEDIA_A);
  ensureMedia(MEDIA_B);
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify({
      mediaPath: MEDIA_A,
      cues: [
        { start: 0.0, end: 1.4, text: 'よう、久しぶり。' },
        { start: 1.5, end: 2.9, text: 'ここで待っていたんだよ。' },
      ],
      translations: {
        lang: 'zh-Hans',
        texts: ['你好，好久不见。', '我一直在这里等你。'],
      },
    }),
    'utf8',
  );

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '4000',
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_SEED: seedPath,
    KIKUSUB_DEV_EVAL: EVAL,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  const stdout = execFileSync(
    'npx',
    ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${SHOT}`, ...extra],
    { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 180_000 },
  ).toString();
  const line = stdout.split('\n').filter((r) => r.startsWith('[eval]')).pop();
  if (!line) throw new Error('渲染进程未回传结果');
  const data = JSON.parse(line.slice('[eval] '.length));
  if (data.error) throw new Error(data.error);

  console.log('verify_media_switch_resume result:', data);
  if (data.filmB_cues !== 0) throw new Error(`filmB 不应带入 A 的字幕: ${data.filmB_cues}`);
  if (!data.recentProgressA.includes('2 条') || !data.recentProgressA.includes('含译文')) {
    throw new Error(`导入页最近进度摘要异常: ${data.recentProgressA}`);
  }
  if (!data.restoredText.includes('已精校')) {
    throw new Error(`切回 A 后修改的原文未恢复: ${data.restoredText}`);
  }
  if (data.restoredTr !== '你好，好久不见。') {
    throw new Error(`切回 A 后译文未恢复: ${data.restoredTr}`);
  }
  if (data.activeMode !== '双语') {
    throw new Error(`切回 A 后未保持双语模式: ${data.activeMode}`);
  }
  console.log('✅ 跨影片无缝续接回归全部通过');
}

main();
