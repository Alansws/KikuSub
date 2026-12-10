#!/usr/bin/env node
/**
 * Track A · Phase 3（Step 3.2）无窗口视觉与交互验收脚本：
 *
 * 1. 注入模拟影片、字幕与两条人耳交接记录（1 条含画面文字提示、1 条普通极轻耳语）；
 * 2. 在浅色与深色主题下静默 `--screenshot` 落盘，验证：
 *    - 「人耳交接」列表内，含画面文字提示的条目显示 `画面文字` 徽标与主色「提取画面文字」按钮；
 *    - 普通极轻耳语条目显示次级「提取画面文字」按钮与主色「标记已解决」按钮；
 *    - 点击首条「定位试听」后，选区悬浮条 `SelectionBar` 出现并包含「画面文字」快捷按钮且无横向溢出；
 * 3. 全程走 `--screenshot` 透明取帧路径，严守无窗口铁律。
 */

import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-visual-ocr-ui');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT_LIGHT = path.join(BASE, 'visual-ocr-light.png');
const SHOT_DARK = path.join(BASE, 'visual-ocr-dark.png');

const CUES = [
  { start: 0.5, end: 3.0, text: 'おはようございます' },
  { start: 10.0, end: 13.0, text: '今日もよろしくお願いします' },
  { start: 50.0, end: 53.5, text: 'それでは始めましょう' },
];

const HANDOFFS = [
  {
    start: 28.89,
    end: 48.84,
    reason: '静音区检测到画面文字（has_onscreen_text=true），疑似双声道耳机提示卡',
    tried_attempts: ['whisper+silero', 'threshold=0.05+whole-clip', 'local_vision(has_onscreen_text=true)'],
    raw_dbfs: -37.7,
    vocals_dbfs: -52.4,
  },
  {
    start: 54.0,
    end: 58.2,
    reason: '极轻耳语，3 轮重识未收敛，需人耳听辨',
    tried_attempts: ['whisper+silero', 'separate=to_asr'],
    raw_dbfs: -31.2,
    vocals_dbfs: -38.5,
  },
];

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) return;
  execFileSync(
    'ffmpeg',
    [
      '-hide_banner',
      '-loglevel',
      'error',
      '-f',
      'lavfi',
      '-i',
      'testsrc=size=320x180:rate=10:duration=65',
      '-f',
      'lavfi',
      '-i',
      'sine=frequency=440:duration=65',
      '-shortest',
      '-c:v',
      'libx264',
      '-pix_fmt',
      'yuv420p',
      '-c:a',
      'aac',
      '-y',
      MEDIA,
    ],
    { stdio: 'ignore' },
  );
}

function buildSeed(theme) {
  const file = path.join(BASE, `seed-${theme}.json`);
  fs.writeFileSync(
    file,
    JSON.stringify({
      mediaPath: MEDIA,
      cues: CUES,
      handoffs: HANDOFFS,
      openHandoff: true,
    }),
  );
  return file;
}

function makeEval(theme) {
  return String.raw`
    (async () => {
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      document.documentElement.dataset.theme = ${JSON.stringify(theme)};
      await sleep(600);

      // 确保切到「人耳交接」子页签
      const hoBtns = [...document.querySelectorAll('button')].filter((b) =>
        (b.textContent || '').includes('人耳交接'),
      );
      if (hoBtns[0]) {
        hoBtns[0].click();
        await sleep(350);
      }

      const cards = [...document.querySelectorAll('.ho .item')];
      const firstCard = cards[0];
      const secondCard = cards[1];
      const ocrTags = [...document.querySelectorAll('.ho .ocr-tag')].map((el) =>
        el.textContent?.trim(),
      );
      const firstActs = firstCard
        ? [...firstCard.querySelectorAll('.acts button')].map((b) => ({
            text: b.textContent?.replace(/\s+/g, ' ').trim() || '',
            cls: b.className,
          }))
        : [];
      const secondActs = secondCard
        ? [...secondCard.querySelectorAll('.acts button')].map((b) => ({
            text: b.textContent?.replace(/\s+/g, ' ').trim() || '',
            cls: b.className,
          }))
        : [];

      // 点击第一条「定位试听」触发选区浮条，验证 SelectionBar 内的「画面文字」按钮
      const locateBtn = firstCard?.querySelector('.main');
      if (locateBtn) {
        locateBtn.click();
        await sleep(350);
      }
      const selBar = document.querySelector('.sel-bar');
      const selButtons = selBar
        ? [...selBar.querySelectorAll('button')].map((b) => b.textContent?.replace(/\s+/g, ' ').trim())
        : [];
      const hoEl = document.querySelector('.ho');
      const overflowX = hoEl ? hoEl.scrollWidth > hoEl.clientWidth + 2 : false;

      return {
        theme: document.documentElement.dataset.theme,
        cardCount: cards.length,
        ocrTags,
        firstActs,
        secondActs,
        hasSelBar: Boolean(selBar),
        selButtons,
        overflowX,
      };
    })()
  `;
}

function runTheme(theme, shotPath) {
  const dataDir = path.join(BASE, `data-${theme}`);
  const profile = path.join(BASE, `profile-${theme}`);
  fs.rmSync(dataDir, { recursive: true, force: true });
  fs.mkdirSync(dataDir, { recursive: true });
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '2600',
    KIKUSUB_OUTPUT_DIR: path.join(dataDir, 'outputs'),
    KIKUSUB_SETTINGS_PATH: path.join(dataDir, 'settings.json'),
    KIKUSUB_PREFERENCES_PATH: path.join(dataDir, 'preferences.json'),
    KIKUSUB_DEV_SEED: buildSeed(theme),
    KIKUSUB_DEV_EVAL: makeEval(theme),
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  return new Promise((resolve, reject) => {
    const child = spawn(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${shotPath}`],
      { cwd: path.join(ROOT, 'desktop'), env },
    );
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk) => (stdout += chunk.toString()));
    child.stderr.on('data', (chunk) => (stderr += chunk.toString()));
    const timer = setTimeout(() => {
      child.kill('SIGKILL');
      reject(new Error(`electron ${theme} 超时`));
    }, 120_000);
    child.on('exit', (code) => {
      clearTimeout(timer);
      const line = stdout
        .split('\n')
        .filter((row) => row.startsWith('[eval]'))
        .pop();
      if (!line) {
        reject(new Error(`${theme} 渲染进程无回传 (exit=${code})\n${stderr.slice(-800)}`));
        return;
      }
      resolve(JSON.parse(line.slice('[eval] '.length)));
    });
  });
}

function assertResult(res, shotPath) {
  if (!fs.existsSync(shotPath) || fs.statSync(shotPath).size < 10_000) {
    throw new Error(`截图未生成或异常偏小：${shotPath}`);
  }
  if (res.cardCount !== 2) {
    throw new Error(`期望 2 条人耳交接记录，实际 ${res.cardCount}`);
  }
  if (!res.ocrTags.includes('画面文字')) {
    throw new Error(`未显示「画面文字」徽标：${JSON.stringify(res.ocrTags)}`);
  }
  const hasOcrBtn1 = res.firstActs.some((b) => b.text.includes('提取画面文字'));
  const hasOcrBtn2 = res.secondActs.some((b) => b.text.includes('提取画面文字'));
  if (!hasOcrBtn1 || !hasOcrBtn2) {
    throw new Error(`未找到「提取画面文字」按钮：${JSON.stringify({ first: res.firstActs, second: res.secondActs })}`);
  }
  if (!res.hasSelBar || !res.selButtons.some((t) => (t || '').includes('画面文字'))) {
    throw new Error(`选区工具条未出现「画面文字」按钮：${JSON.stringify(res.selButtons)}`);
  }
  if (res.overflowX) {
    throw new Error(`人耳交接面板出现横向溢出`);
  }
}

async function main() {
  ensureMedia();
  const light = await runTheme('light', SHOT_LIGHT);
  assertResult(light, SHOT_LIGHT);
  const dark = await runTheme('dark', SHOT_DARK);
  assertResult(dark, SHOT_DARK);
  console.log(
    JSON.stringify(
      {
        ok: true,
        shots: { light: SHOT_LIGHT, dark: SHOT_DARK },
        light,
        dark,
      },
      null,
      2,
    ),
  );
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
