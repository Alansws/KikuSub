#!/usr/bin/env node
/**
 * 退出清理弹窗无窗口双主题视觉验收（2026-12-18）。
 *
 * 全程走 `--screenshot` 无窗口模式（AGENTS.md §0.5），绝不弹出可见窗口：
 *   1. 在临时 KIKUSUB_DATA_DIR/outputs 中构造 30 条片段字幕 + 3 条视频代理
 *      （含当前影片代理、可重建代理、≥1h 孤儿 .part.mp4）；
 *   2. 通过 KIKUSUB_DEV_EVAL 切换主题并触发 window.close() → 激活真实 QuitPrompt；
 *   3. 断言双区 .pane 高度差 ≤ 2px 且长列表存在真实滚动溢出（scrollHeight > clientHeight）；
 *   4. 在 Light / Dark 双主题下分别落盘到 build/tmp/quit-prompt-{light,dark}.png。
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const DESKTOP = path.join(ROOT, 'desktop');
const OUT_DIR = path.join(ROOT, 'build', 'tmp');
fs.mkdirSync(OUT_DIR, { recursive: true });

function prepareFixtureDir() {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-quit-shot-'));
  const outputs = path.join(base, 'data', 'outputs');
  const proxies = path.join(outputs, 'web_proxies');
  fs.mkdirSync(proxies, { recursive: true });

  // 1 份非空 workspace.json，让偶数号碎片字幕标记为「已被工程覆盖」
  fs.writeFileSync(
    path.join(outputs, 'EP01.abc123.workspace.json'),
    JSON.stringify({ cues: [{ start: 0, end: 1, text: 'demo' }] }),
  );

  for (let i = 1; i <= 30; i += 1) {
    const stem = i % 2 === 0 ? 'EP01' : `EP${String(i).padStart(2, '0')}_RAW`;
    const m = String(i).padStart(2, '0');
    const name = `${stem}_00m${m}s-00m${String(i + 1).padStart(2, '0')}s.AnimeWhisper.srt`;
    fs.writeFileSync(
      path.join(outputs, name),
      `1\n00:00:${m},000 --> 00:00:${m},500\nテスト字幕 ${i}\n`.repeat(10 + (i % 5)),
    );
  }

  // 3 条视频代理：1 条历史片（可重建）、1 条当前/其它、1 条 ≥1h 孤儿 .part.mp4
  fs.writeFileSync(path.join(proxies, 'EP01_1048576_preview.mp4'), 'x'.repeat(4096));
  fs.writeFileSync(path.join(proxies, 'EP02_2097152_preview.mp4'), 'x'.repeat(8192));
  const stalePart = path.join(proxies, 'EP03_524288_preview.part.mp4');
  fs.writeFileSync(stalePart, 'x'.repeat(2048));
  const twoHoursAgo = new Date(Date.now() - 2 * 3600 * 1000);
  fs.utimesSync(stalePart, twoHoursAgo, twoHoursAgo);

  // 确保 quitCleanup 处于 ask 模式
  fs.writeFileSync(
    path.join(base, 'prefs.json'),
    JSON.stringify({
      version: 1,
      setupCompleted: true,
      modelsDir: path.join(base, 'models'),
      quitCleanup: {
        mode: 'ask',
        fragments: 'superseded',
        proxies: 'non-current',
        skipPromptWhenNothingToClean: true,
      },
    }),
  );

  return base;
}

function buildTestPayload() {
  const files = [];
  for (let i = 1; i <= 30; i += 1) {
    const superseded = i % 2 === 0;
    const stem = superseded ? 'EP01' : `EP${String(i).padStart(2, '0')}_RAW`;
    const m = String(i).padStart(2, '0');
    const name = `${stem}_00m${m}s-00m${String(i + 1).padStart(2, '0')}s.AnimeWhisper.srt`;
    files.push({
      path: `/tmp/kikusub-shot/outputs/${name}`,
      name,
      kind: 'fragment',
      group: 'fragment',
      size: 1800 + i * 120,
      mtime: Date.now() - i * 60_000,
      mediaStem: stem,
      regenerable: superseded,
      superseded,
      current: superseded,
      defaultKeep: !superseded,
    });
  }
  files.push(
    {
      path: '/tmp/kikusub-shot/outputs/web_proxies/EP01_1048576_preview.mp4',
      name: 'EP01_1048576_preview.mp4',
      kind: 'proxy',
      group: 'proxy',
      size: 48 * 1024 * 1024,
      mtime: Date.now() - 10_000,
      mediaStem: 'EP01',
      regenerable: true,
      superseded: false,
      current: true,
      defaultKeep: true,
    },
    {
      path: '/tmp/kikusub-shot/outputs/web_proxies/EP02_2097152_preview.mp4',
      name: 'EP02_2097152_preview.mp4',
      kind: 'proxy',
      group: 'proxy',
      size: 120 * 1024 * 1024,
      mtime: Date.now() - 300_000,
      mediaStem: 'EP02',
      regenerable: true,
      superseded: false,
      current: false,
      defaultKeep: false,
    },
    {
      path: '/tmp/kikusub-shot/outputs/web_proxies/EP03_524288_preview.part.mp4',
      name: 'EP03_524288_preview.part.mp4',
      kind: 'proxy',
      group: 'proxy',
      size: 16 * 1024 * 1024,
      mtime: Date.now() - 2 * 3600 * 1000,
      mediaStem: 'EP03',
      regenerable: true,
      superseded: false,
      current: false,
      orphanPart: true,
      defaultKeep: false,
    },
  );
  return {
    files,
    summary: null,
    policy: 'ask',
    config: {
      mode: 'ask',
      fragments: 'superseded',
      proxies: 'non-current',
      skipPromptWhenNothingToClean: true,
    },
  };
}

function runTheme(theme, outPath) {
  const base = prepareFixtureDir();
  const profile = path.join(base, 'profile');
  const payload = buildTestPayload();
  const evalScript = `
    (async () => {
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      const until = async (fn, ms = 12000) => {
        const end = Date.now() + ms;
        while (Date.now() < end) {
          const hit = fn();
          if (hit) return hit;
          await sleep(60);
        }
        return null;
      };
      document.documentElement.setAttribute('data-theme', ${JSON.stringify(theme)});
      await sleep(150);
      window.dispatchEvent(new CustomEvent('kikusub:test-quit-prompt', { detail: ${JSON.stringify(payload)} }));
      const panesRoot = await until(() => document.querySelector('.quit-panes'));
      if (!panesRoot) return JSON.stringify({ error: 'QuitPrompt did not open' });
      await sleep(300);
      const panes = [...document.querySelectorAll('.quit-panes .pane')];
      const lists = [...document.querySelectorAll('.quit-panes .pane-list')];
      const heights = panes.map((el) => el.getBoundingClientRect().height);
      const scrollStats = lists.map((el) => ({
        scrollHeight: el.scrollHeight,
        clientHeight: el.clientHeight,
      }));
      return JSON.stringify({
        theme: ${JSON.stringify(theme)},
        paneCount: panes.length,
        heights,
        heightDiff: panes.length >= 2 ? Math.abs(heights[0] - heights[1]) : 0,
        scrollStats,
        itemCount: document.querySelectorAll('.quit-panes .item').length,
      });
    })()
  `;

  const env = {
    ...process.env,
    KIKUSUB_NO_WINDOW: '1',
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1080x760',
    KIKUSUB_DATA_DIR: path.join(base, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(base, 'prefs.json'),
    KIKUSUB_DEV_EVAL: evalScript,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '--no-sandbox --disable-gpu')
    .split(/\s+/)
    .filter(Boolean);

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${outPath}`, ...extra],
      { cwd: DESKTOP, env, stdio: 'pipe', timeout: 120_000 },
    ).toString();
  } catch (err) {
    stdout = `${err.stdout ?? ''}`;
    console.error(String(err.stderr ?? '').slice(-1200));
    throw err;
  } finally {
    fs.rmSync(base, { recursive: true, force: true });
  }

  const errLine = stdout.split('\n').filter((r) => r.startsWith('[eval:error]')).pop();
  if (errLine) throw new Error(errLine);
  const line = stdout.split('\n').filter((r) => r.startsWith('[eval]')).pop();
  if (!line) throw new Error(`No [eval] output for theme=${theme}`);
  const result = JSON.parse(line.slice('[eval] '.length));
  if (result.error) throw new Error(result.error);
  if (result.paneCount !== 2) {
    throw new Error(`Expected 2 panes, got ${result.paneCount}`);
  }
  if (result.heightDiff > 2) {
    throw new Error(`Pane height diff ${result.heightDiff}px > 2px (${result.heights.join(', ')})`);
  }
  const fragScroll = result.scrollStats[0];
  if (!fragScroll || fragScroll.scrollHeight <= fragScroll.clientHeight) {
    throw new Error(`Expected fragment list scroll overflow, got ${JSON.stringify(fragScroll)}`);
  }
  if (!fs.existsSync(outPath) || fs.statSync(outPath).size === 0) {
    throw new Error(`Screenshot missing: ${outPath}`);
  }
  console.log(`[ok] ${theme}: panes=${result.heights.map((h) => Math.round(h)).join('/')}px diff=${result.heightDiff.toFixed(2)}px scroll=${fragScroll.scrollHeight}/${fragScroll.clientHeight} -> ${outPath}`);
}

runTheme('light', path.join(OUT_DIR, 'quit-prompt-light.png'));
runTheme('dark', path.join(OUT_DIR, 'quit-prompt-dark.png'));
