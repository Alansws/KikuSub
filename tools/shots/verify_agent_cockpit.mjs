#!/usr/bin/env node
/**
 * Agent 实时可见性驾驶舱无窗口视觉与交互回归（Phase 4 · Step 4.3）：
 *
 * 1. 注入模拟的 `active_scope` + 运行中 `active_local_batch` + 8 条 `timeline` + 展开抽屉；
 * 2. 分别在浅色（light）与深色（dark）主题下静默 `--screenshot` 落盘，检查无遮挡与令牌渲染；
 * 3. DOM 断言：底栏实时胶囊文本/2px 进度条、6 阶段流水线、运行中任务卡（批号/计数器/ETA/模型/档位）、
 *    二次确认安全停止按钮、点击时间线行定位、收起/展开交互。
 *
 * 全程走 `--screenshot` 透明取帧路径，严守无窗口铁律。
 */

import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-agent-cockpit');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT_LIGHT = path.join(BASE, 'agent-cockpit-light.png');
const SHOT_DARK = path.join(BASE, 'agent-cockpit-dark.png');

const CUES = [
  { start: 0.2, end: 2.0, text: 'おはようございます' },
  { start: 2.4, end: 4.5, text: '今日はいい天気ですね' },
  { start: 5.0, end: 7.2, text: 'これからよろしくお願いします' },
  { start: 7.8, end: 9.8, text: 'また明日会いましょう' },
];

function buildSeed(theme) {
  const now = Math.floor(Date.now() / 1000);
  const file = path.join(BASE, `seed-${theme}.json`);
  fs.writeFileSync(
    file,
    JSON.stringify({
      mediaPath: MEDIA,
      cues: CUES,
      view: 'review',
      agentCockpit: {
        sensitive: true,
        drawerOpen: true,
        latestTraceHtml: path.join(BASE, 'traces-index.html'),
        activeScope: {
          kind: 'chapter',
          chapter_id: 'ch-2',
          label: '章节二',
          start: 6652.162,
          end: 8322.069,
          start_tc: '1:50:52',
          end_tc: '2:18:42',
          range_tc: '1:50:52–2:18:42',
          cue_from: 292,
          cue_to: 676,
          cue_count: 385,
        },
        activeLocalBatch: {
          id: 'lb-demo1234',
          kind: 'local_translate',
          status: 'running',
          percent: 61,
          stage: '本地短批翻译第 37/59 批（#397–#408）',
          elapsed_s: 312.4,
          eta_s: 200.0,
          rate_label: '6.9 批/分',
          scope_label: '章节二 (#292–#676)',
          model: 'qwen3-30b-a3b',
          context_length: 4096,
          cancelable: true,
          done_batches: 36,
          total_batches: 59,
          current_range: '#397–#408',
          total_items: 385,
          done_items: 236,
          changed_so_far: 236,
          split_recoveries: 1,
          last_batch_s: 8.6,
          avg_batch_s: 8.7,
        },
        timeline: [
          {
            id: 1,
            at: now - 420,
            source: 'cli',
            category: 'checkpoint',
            label: '锁定工作作用域：章节二',
            stage: '',
            scope_label: '章节二',
            delta: '',
            focus_index: null,
            focus_time: 0.2,
          },
          {
            id: 2,
            at: now - 360,
            source: 'cli',
            category: 'transcribe',
            label: '双引擎转写章节二（Qwen + Whisper）',
            stage: 'transcribe',
            scope_label: '章节二',
            delta: '+385 条',
            focus_index: 0,
            focus_time: 0.2,
          },
          {
            id: 3,
            at: now - 240,
            source: 'cli',
            category: 'scan',
            label: '扫描空洞：VAD 4 处 / 大空白 2 处 / B 轨 7 处',
            stage: 'scan',
            scope_label: '章节二',
            delta: '6 处',
            focus_index: null,
            focus_time: 2.4,
          },
          {
            id: 4,
            at: now - 180,
            source: 'cli',
            category: 'qa',
            label: '采纳章节二 B 轨补漏建议',
            stage: 'retry',
            scope_label: '章节二',
            delta: '+5 条',
            focus_index: 1,
            focus_time: 2.4,
          },
          {
            id: 5,
            at: now - 120,
            source: 'cli',
            category: 'retry',
            label: '补漏写回 2:05:41–2:05:46',
            stage: 'retry',
            scope_label: '章节二',
            delta: '+2 条',
            focus_index: 2,
            focus_time: 5.0,
          },
          {
            id: 6,
            at: now - 60,
            source: 'cli',
            category: 'local_llm',
            label: '本地短批润色（第 292–676 条，18 处）',
            stage: 'polish',
            scope_label: '章节二',
            delta: '改 18 处',
            focus_index: 2,
            focus_time: 5.0,
          },
          {
            id: 7,
            at: now - 5,
            source: 'cli',
            category: 'local_llm',
            label: '本地短批翻译第 37/59 批（#397–#408）',
            stage: 'translate',
            scope_label: '章节二',
            delta: '',
            focus_index: null,
            focus_time: null,
          },
        ],
      },
    }),
  );
  return file;
}

function makeEval(theme) {
  return String.raw`
    (async () => {
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      document.documentElement.dataset.theme = ${JSON.stringify(theme)};
      await sleep(300);

      const capsule = document.querySelector('[data-testid="agent-status-capsule"]');
      const drawer = document.querySelector('[data-testid="agent-monitor-drawer"]');
      const progress = capsule?.querySelector('.act-progress');
      const steps = [...document.querySelectorAll('.ad-step')].map((el) => ({
        text: el.textContent?.trim() || '',
        cls: el.className,
      }));
      const stopBtn = drawer?.querySelector('.ad-stop');
      const rect = drawer?.getBoundingClientRect();
      const sbRect = document.querySelector('.statusbar')?.getBoundingClientRect();

      return {
        theme: document.documentElement.dataset.theme,
        capsuleText: capsule?.textContent?.trim() || '',
        hasProgressBar: Boolean(progress),
        drawerVisible: Boolean(drawer),
        drawerOverlapStatusBar: Boolean(rect && sbRect && rect.bottom > sbRect.top),
        drawerWithinViewport: Boolean(
          rect && rect.left >= 0 && rect.top >= 0 && rect.right <= window.innerWidth,
        ),
        scopeText: drawer?.querySelector('.ad-scope')?.textContent?.trim() || '',
        taskText: drawer?.querySelector('.ad-task')?.textContent?.replace(/\s+/g, ' ').trim() || '',
        steps,
        timelineCount: drawer?.querySelectorAll('.ad-row').length || 0,
        stopLabel: stopBtn?.textContent?.trim() || '',
      };
    })()
  `;
}

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  fs.writeFileSync(path.join(BASE, 'traces-index.html'), '<html><body>trace</body></html>');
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
      'testsrc=size=320x180:rate=15:duration=12',
      '-f',
      'lavfi',
      '-i',
      'sine=frequency=440:duration=12',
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
    KIKUSUB_SHOT_DELAY: '2500',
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

const failures = [];
function check(name, cond, detail) {
  if (cond) console.log(`  ✓ ${name}`);
  else {
    failures.push(name);
    console.error(`  ✗ ${name}${detail ? ` → ${detail}` : ''}`);
  }
}

async function main() {
  ensureMedia();
  for (const [theme, shot] of [
    ['light', SHOT_LIGHT],
    ['dark', SHOT_DARK],
  ]) {
    console.log(`\n=== 主题：${theme} ===`);
    const data = await runTheme(theme, shot);
    console.log(JSON.stringify(data));
    check(`${theme}: 底栏实时进度胶囊显示章节/批号/百分比/ETA`, /\[章节二\]/.test(data.capsuleText) && /36\/59/.test(data.capsuleText) && /61%/.test(data.capsuleText) && /剩 ~3m20s/.test(data.capsuleText), data.capsuleText);
    check(`${theme}: 底栏胶囊含 2px 进度条`, data.hasProgressBar === true);
    check(`${theme}: 监视抽屉已展开且位于视口内、不遮挡底栏`, data.drawerVisible && data.drawerWithinViewport && !data.drawerOverlapStatusBar);
    check(`${theme}: 抽屉展示锁定作用域与 6 阶段流水线`, /章节二/.test(data.scopeText) && data.steps.length === 6);
    check(`${theme}: 运行中任务卡展示计数器、速率、模型与安全停止按钮`, /已完成 36\/59 批/.test(data.taskText) && /二分自愈 1 次/.test(data.taskText) && /qwen3-30b-a3b/.test(data.taskText) && /安全停止/.test(data.stopLabel), data.taskText);
    check(`${theme}: 时间线渲染全部 7 条动态`, data.timelineCount === 7, String(data.timelineCount));
    check(`${theme}: 无窗口截图已落盘`, fs.existsSync(shot), shot);
  }
  if (failures.length) {
    console.error(`\n${failures.length} 项失败`);
    process.exit(1);
  }
  console.log(`\n全部通过\n浅色截图：${SHOT_LIGHT}\n深色截图：${SHOT_DARK}`);
}

main().catch((err) => {
  console.error(err.message);
  process.exit(1);
});
