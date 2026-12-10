#!/usr/bin/env node
/**
 * K-2a（P1）无窗口验收：**分段按时间锚定，不随条数漂移**。
 *
 * 清单 §2.2 的两个高频痛点，各有一个可机械判定的验收点：
 *
 * 1. 「默认 150 条框必须敲回车才生效」→ 现在是一个**显式开关**，打开就直接
 *    切好段并落在第 1 段。验收：打开开关后立刻能看到分段胶囊 + 「第 1 / N 段」。
 * 2. 「前面每重排一段，后面的分段就跟着错乱」→ 段边界是绝对时刻。
 *    验收：把第 1 段的条目改少（模拟重排合并）之后，第 2 段的**时间边界**不变。
 *
 * 全程 `--screenshot` 静默路径（AGENTS.md §0.5），不弹窗、不抢焦点。
 *
 * 用法：
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_segment_plan.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-segment-plan');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'segment-plan.mp4');
const SHOT = path.join(BASE, 'segment-plan.png');

/** 300 秒、400 条，每条 0.7 秒。默认每批 150 条 → 应当切成 3 段。 */
const DURATION = 300;
const TOTAL_CUES = 400;
const CUES = Array.from({ length: TOTAL_CUES }, (_, i) => ({
  start: 0.2 + i * 0.74,
  end: 0.2 + i * 0.74 + 0.6,
  text: `第${i + 1}句`,
}));

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 20000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(80);
      }
      return null;
    };
    const text = (el) => (el?.textContent || '').replace(/\s+/g, ' ').trim();
    const sidebar = (label) =>
      [...document.querySelectorAll('.sb-item')].find((el) =>
        (el.getAttribute('aria-label') || '').startsWith(label),
      );

    // 表格是虚拟滚动的，行数不等于字幕条数：用接口确认种子真的落地了。
    const api0 = window.__kikusubDevApi?.api;
    if (!api0) return JSON.stringify({ error: 'devApi 未挂载（seed 需要 devApi: true）' });
    const seeded = await waitFor(async () => {
      const snap = await api0.getCues().catch(() => null);
      return snap && snap.count === NUM_CUES ? snap : null;
    }, 25000);
    if (!seeded) {
      const now = await api0.getCues().catch(() => null);
      return JSON.stringify({ error: '核对台没有落地全部字幕（实际 ' + (now ? now.count : '未知') + '）' });
    }
    if (!(await waitFor(() => document.querySelectorAll('.row').length >= 5))) {
      return JSON.stringify({ error: '核对台表格没有渲染' });
    }

    // 进润色页
    sidebar('锁轴润色')?.click();
    if (!(await waitFor(() => document.querySelector('.aiw-span-head, .wdl-rail, .aiw-root')))) {
      return JSON.stringify({ error: '润色页没打开' });
    }
    await sleep(400);

    const api = api0;

    // 分段控件在参数浮层里：先点开「批次与参数」触发器
    const trigger = document.querySelector('.wdl-params-btn');
    if (!trigger) return JSON.stringify({ error: '找不到参数浮层触发器' });
    if (trigger.getAttribute('aria-expanded') !== 'true') {
      trigger.click();
      await sleep(500);
    }
    // 打开「分批处理」开关（选即生效，不需要敲回车）
    const toggle = [...document.querySelectorAll('label.toggle input[type=checkbox]')].find(Boolean);
    if (!toggle) return JSON.stringify({ error: '找不到「分批处理」开关' });
    const beforeChecked = toggle.checked;
    toggle.click();
    await sleep(400);

    const posText = text(document.querySelector('.seg-bar .pos'));
    const pills = [...document.querySelectorAll('.rail .pill')].map((el) => text(el));
    const firstActive = text(document.querySelector('.rail .pill.active'));
    const clock = text(document.querySelector('.seg-bar .clock'));

    // 记下第 2 段的边界（从胶囊 title 里读，格式「第 2 段 · mm:ss–mm:ss · N 条」）
    // 只取「段号 + 时间边界」，**不比条数**：删掉落在该时间段里的条目，
    // 这一段本来就该少几条；漂移的定义是「时间边界变了」。
    const pillTitle = (idx = 2) => {
      const raw = document.querySelectorAll('.rail .pill')[idx - 1]?.getAttribute('title') || '';
      const m = raw.match(/第 (\d+) 段 · ([^·]+)/);
      return m ? '第 ' + m[1] + ' 段 · ' + m[2].trim() : raw;
    };
    const seg2Before = pillTitle(2);

    // 模拟「重排把前 40 条合成 20 条」：改少第 1 段里的条目数
    const cues = await api.getCues();
    // 模拟「重排第 1 段：150 条合并成 120 条」
    const kept = cues.cues.slice(0, 120).concat(cues.cues.slice(150));
    await api.replaceCues(kept, '验收：模拟重排第 1 段');
    await sleep(900);
    const afterSnap = await api.getCues().catch(() => null);
    const afterRows = afterSnap?.count ?? -1;
    const seg2After = pillTitle(2);
    const posAfter = text(document.querySelector('.seg-bar .pos'));

    return JSON.stringify({
      beforeChecked,
      toggleNow: toggle.checked,
      posText,
      pills,
      firstActive,
      clock,
      seg2Before,
      seg2After,
      afterRows,
      posAfter,
    });
  })()
`;

/** 素材版本戳：改了 DURATION 就必须重建，否则旧素材会让「时间轴 > 片长」，
 *  分段计划按片长截断，表现为「段只覆盖头几十秒」——那是夹具不干净，不是被测代码。 */
const MEDIA_STAMP = path.join(BASE, '.media-stamp');

function ensureMedia(target) {
  fs.mkdirSync(BASE, { recursive: true });
  const want = String(DURATION);
  const have = fs.existsSync(MEDIA_STAMP) ? fs.readFileSync(MEDIA_STAMP, 'utf8').trim() : '';
  if (fs.existsSync(target) && have === want) return;
  fs.rmSync(target, { force: true });
  fs.writeFileSync(MEDIA_STAMP, want, 'utf8');
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', `color=c=0x24303c:s=640x360:d=${DURATION}`,
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', target,
  ]);
}

function main() {
  ensureMedia(MEDIA);
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify({ mediaPath: MEDIA, devApi: true, cues: CUES }),
    'utf8',
  );

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '5000',
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_SEED: seedPath,
    KIKUSUB_DEV_EVAL: EVAL.replaceAll('NUM_CUES', String(TOTAL_CUES)),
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
  console.log('verify_segment_plan:', data);

  if (data.beforeChecked) throw new Error('开关默认不该是打开的');
  if (!data.toggleNow) throw new Error('点了开关但没打开');
  if (!/第 1 \/ \d+ 段/.test(data.posText)) {
    throw new Error(`开关打开后没有落在第 1 段: ${data.posText}`);
  }
  if (data.pills.length < 2) throw new Error(`没有切出多段: ${JSON.stringify(data.pills)}`);
  if (data.firstActive !== '1') throw new Error(`第 1 段不是选中态: ${data.firstActive}`);
  if (!data.clock.includes('条')) throw new Error(`段的时间标签不对: ${data.clock}`);
  if (data.afterRows !== TOTAL_CUES - 30) {
    throw new Error(`模拟重排后条数不对: ${data.afterRows}`);
  }

  // **核心断言**：条数从 120 掉到 100，第 2 段的边界必须一个字都不变
  if (!data.seg2Before || data.seg2Before !== data.seg2After) {
    throw new Error(`第 2 段边界随条数漂移了:\n  前: ${data.seg2Before}\n  后: ${data.seg2After}`);
  }
  if (!/第 1 \/ \d+ 段/.test(data.posAfter)) {
    throw new Error(`重排后当前段号丢了: ${data.posAfter}`);
  }
  console.log('✅ 时间锚定分段：开关即生效、段边界零漂移');
  console.log(`截图：${SHOT}`);
}

main();
