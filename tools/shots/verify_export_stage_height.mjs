#!/usr/bin/env node
/**
 * 「舞台定高」的无窗口回归（2026-12-10 · 契约 §3.8.2.3）。
 *
 * 用户报障：黑框高度不固定，切「硬字幕 / 仅封装」时随底部信息条上下横跳。
 * 根因是视频区高度 = 容器剩余高度，而它下面的每一块（规格卡 / 警告行 /
 * 进度卡 / 完成卡）高度都会变。这一轮把舞台拆成「四条固定带 + 一条弹性带」，
 * 视频区是唯一的弹性带 —— 于是它的高度只由窗口高度决定。
 *
 * 断言：
 *   1. 依次切 burn / soft / copy 各 3 次，`.viewport-stage` 高度 max−min ≤ 1px；
 *   2. 注入 0 / 1 / 3 条 `plan.warnings` 各测一次，仍 ≤ 1px；
 *   3. 真跑一次导出（copy 模式，8s 素材），完成态高度与空闲态相同（≤ 1px）；
 *   4. 1080×680 最小窗下 `.trim-panel` 与 `.stage-status` 都完整在视口内。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现。断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_export_stage_height.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_export_stage_height.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-export-stage-height');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'export-stage-height.png');

const CUES = [
  { start: 0.5, end: 1.5, text: 'よう、久しぶり。' },
  { start: 2.0, end: 3.0, text: 'お前変わったな、本当。' },
  { start: 4.0, end: 5.0, text: 'ここで待っていたんだよ、ずっと。' },
  { start: 6.0, end: 7.0, text: 'あの日からずっと。' },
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

    // 计划请求的告警注入：拦 fetch，给 /api/export/plan 的响应追加 warnings。
    // 直接改 store 里的 plan 会绕过「plan 回来之后前端怎么排」的真实路径。
    const realFetch = window.fetch.bind(window);
    let injectWarnings = null;
    window.fetch = async (input, init) => {
      const resp = await realFetch(input, init);
      const url = typeof input === 'string' ? input : (input && input.url) || '';
      if (injectWarnings && url.includes('/api/export/plan')) {
        try {
          const data = await resp.clone().json();
          if (data && data.plan) {
            data.plan.warnings = [...(data.plan.warnings || []), ...injectWarnings];
            return new Response(JSON.stringify(data), {
              status: resp.status,
              headers: { 'Content-Type': 'application/json' },
            });
          }
        } catch {
          /* 解析不了就放过原响应 */
        }
      }
      return resp;
    };

    const navItem = [...document.querySelectorAll('.sb-item')].find(
      (el) => (el.getAttribute('aria-label') || '').startsWith('导出'),
    );
    navItem?.click();
    await sleep(1500);
    await waitFor(() => document.querySelector('.viewport-stage') && document.querySelector('.stage-status'));
    await sleep(900);

    const vh = () => {
      const el = document.querySelector('.viewport-stage');
      return el ? el.getBoundingClientRect().height : null;
    };
    const stageState = () =>
      document.querySelector('.stage-status')?.getAttribute('data-state') ?? '';
    const modeCard = (label) =>
      [...document.querySelectorAll('.mode-card')].find((el) =>
        (el.textContent || '').includes(label),
      );
    const switchMode = async (label) => {
      modeCard(label)?.click();
      // 等计划回来（空闲态 + 视频区已重排）
      await waitFor(() => stageState() === 'idle');
      await sleep(420);
    };

    let stage = 'modes';
    try {
      const heights = [];
      const samples = [];
      for (const round of [1, 2, 3]) {
        for (const label of ['烧录硬字幕', '软字幕', '仅封装']) {
          await switchMode(label);
          const h = vh();
          heights.push(h);
          samples.push({ round, label, h });
        }
      }
      const modeSpread = Math.max(...heights) - Math.min(...heights);

      stage = 'warnings';
      const warnHeights = [];
      const warnSamples = [];
      for (const count of [0, 1, 3]) {
        injectWarnings = count
          ? Array.from({ length: count }, (_, i) => '提示 ' + (i + 1) + '：测试用告警行')
          : null;
        await switchMode('软字幕');
        await switchMode('仅封装');
        await switchMode('烧录硬字幕');
        const h = vh();
        warnHeights.push(h);
        warnSamples.push({
          count,
          h,
          chip: (document.querySelector('.warn-chip')?.textContent || '').trim(),
        });
      }
      injectWarnings = null;
      const warnSpread = Math.max(...warnHeights) - Math.min(...warnHeights);

      stage = 'export';
      // 真跑一次：copy（仅封装）最快，8s 素材
      await switchMode('仅封装');
      const idleHeight = vh();
      const go = [...document.querySelectorAll('.inspector-foot button')].find((el) =>
        /导出|开始/.test(el.textContent || ''),
      );
      go?.click();
      const doneOk = await waitFor(() => stageState() === 'done', 120000);
      await sleep(500);
      const doneHeight = vh();
      const doneHeadline = (document.querySelector('.stage-status .status-v')?.textContent || '').trim();
      const doneButtons = [...document.querySelectorAll('.stage-status button')].map((el) =>
        (el.textContent || '').trim(),
      );

      // 完成态：打开文件清单，确认「产物是列表不是一行字符串」
      const sheetBtn = [...document.querySelectorAll('.stage-status button')].find((el) =>
        (el.textContent || '').includes('文件清单'),
      );
      sheetBtn?.click();
      await sleep(500);
      const sheetRows = [...document.querySelectorAll('.ui-sheet .row .name')].map((el) =>
        (el.textContent || '').trim(),
      );
      const sheetSub = (document.querySelector('.ui-sheet-sub')?.textContent || '').trim();
      document.querySelector('.ui-sheet-close')?.click();
      await sleep(300);

      stage = 'viewport';
      const trim = document.querySelector('.trim-panel')?.getBoundingClientRect() ?? null;
      const status = document.querySelector('.stage-status')?.getBoundingClientRect() ?? null;
      const viewport = {
        innerHeight: window.innerHeight,
        trimBottom: trim ? Math.round(trim.bottom) : null,
        statusBottom: status ? Math.round(status.bottom) : null,
        statusHeight: status ? Math.round(status.height) : null,
      };

      return JSON.stringify({
        modeSpread,
        samples,
        warnSpread,
        warnSamples,
        idleHeight,
        doneOk: Boolean(doneOk),
        doneHeight,
        doneHeadline,
        doneButtons,
        sheetRows,
        sheetSub,
        viewport,
      });
    } catch (err) {
      return JSON.stringify({ error: String(err), stage });
    }
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  fs.mkdirSync(OUT, { recursive: true });
  if (!fs.existsSync(MEDIA)) {
    execFileSync(
      'ffmpeg',
      ['-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=8',
        '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA],
      { stdio: 'ignore' },
    );
  }
  const seed = path.join(BASE, 'seed.json');
  fs.writeFileSync(seed, JSON.stringify({ mediaPath: MEDIA, cues: CUES }, null, 1), 'utf8');
  return seed;
}

function run(seed, size) {
  const profile = path.join(BASE, `profile-${size}`);
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_NO_WINDOW: '1',
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: size,
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, `data-${size}`),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_SEED: seed,
    KIKUSUB_DEV_EVAL: EVAL,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${SHOT}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 400_000 },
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

let failures = 0;
function check(label, ok, detail) {
  if (ok) {
    console.log(`✅ ${label}`);
    return;
  }
  failures += 1;
  console.log(`❌ ${label}`);
  if (detail !== undefined) console.log('   ', JSON.stringify(detail));
}

const seed = ensureMedia();
const wide = run(seed, '1360x838');
if (process.env.KIKUSUB_VERIFY_DEBUG) console.error(JSON.stringify(wide, null, 2));
if (wide.error) {
  console.error(`❌ 渲染进程在「${wide.stage}」阶段抛错：${wide.error}`);
  process.exit(1);
}

check(
  '切 burn/soft/copy 各 3 次：视频区高度 max−min ≤ 1px',
  wide.modeSpread <= 1,
  { spread: wide.modeSpread, samples: wide.samples },
);
check(
  'plan.warnings 0 / 1 / 3 条：视频区高度 max−min ≤ 1px',
  wide.warnSpread <= 1,
  { spread: wide.warnSpread, samples: wide.warnSamples },
);
check(
  '警告合并成一颗「⚠ N 条提示」按钮，条数 = 基线 + 注入数',
  (() => {
    const num = (chip) => {
      const m = /(\d+)\s*条提示/.exec(chip || '');
      return m ? Number(m[1]) : null;
    };
    const base = num(wide.warnSamples[0]?.chip);
    if (base === null) return false;
    return wide.warnSamples.every((s) => num(s.chip) === base + s.count);
  })(),
  wide.warnSamples,
);
check('真跑一次导出并进入完成态', wide.doneOk === true, { doneOk: wide.doneOk });
check(
  '完成态与空闲态视频区高度一致（≤1px）',
  wide.doneOk && Math.abs(wide.doneHeight - wide.idleHeight) <= 1,
  { idle: wide.idleHeight, done: wide.doneHeight },
);
check(
  '完成态只留一个定位入口（在访达中显示 / 打开输出文件夹）',
  wide.doneButtons.filter((t) => /在访达中显示|打开输出文件夹/.test(t)).length === 1,
  wide.doneButtons,
);
check(
  '完成态标题只数成片（形如「1.4 GB · 805.8s」或「N 个文件 · 共 …」）',
  /个文件 · 共|GB|MB|KB/.test(wide.doneHeadline),
  wide.doneHeadline,
);
check(
  '文件清单弹层列出真实产物（成片 + 字幕各一行）',
  wide.sheetRows.length >= 1 && /个成片/.test(wide.sheetSub),
  { rows: wide.sheetRows, sub: wide.sheetSub },
);

const narrow = run(seed, '1080x680');
if (process.env.KIKUSUB_VERIFY_DEBUG) console.error(JSON.stringify(narrow, null, 2));
check(
  '最小窗 1080×680：裁切台完整在视口内',
  narrow.viewport && narrow.viewport.trimBottom <= narrow.viewport.innerHeight,
  narrow.viewport,
);
check(
  '最小窗 1080×680：任务条完整在视口内且高 64px',
  narrow.viewport &&
    narrow.viewport.statusBottom <= narrow.viewport.innerHeight &&
    narrow.viewport.statusHeight === 64,
  narrow.viewport,
);
check(
  '最小窗下视频区高度仍不随模式变化（≤1px）',
  narrow.modeSpread <= 1,
  { spread: narrow.modeSpread, samples: narrow.samples },
);

console.log(`\n截图：${SHOT}`);
if (failures) {
  console.log(`\n${failures} 项失败`);
  process.exit(1);
}
console.log('\n全部通过。');
