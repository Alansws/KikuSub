#!/usr/bin/env node
/**
 * 「改每批条数不再锁死范围」端到端回归（2026-12-11）。
 *
 * 用户当时报障的原话是：素材 A 432 条，把每段条数改成 220 敲回车，页面永久
 * 困在 `1–220`，第 221 条以后再也复制不出来。根因是 `setReshapeBatchSize()`
 * 把「每段切多大」误执行成「把工作范围截断成 1–220」，随后 `canSegment` 变
 * false，分批复选框当场取消勾选且再也勾不上。
 *
 * 这个脚本用 **单源 432 条**（旧代码里单源根本不能分批）走一遍：
 *
 *   1. 进页按 Q3 默认自动分批（432 > 250），批轨存在；
 *   2. 打开「范围与分批」，把每批改成 220 回车 → 立刻变 2 批；
 *   3. 第 2 批的条号必须**覆盖到 432**（不是停在 220）；
 *   4. 关掉分批 → 回到整段一批；再打开 → 仍然 2 批（开关不会勾不上）；
 *   5. 复制第 1 批提示词 → 「粘贴结果」升级为主按钮并写明批号（Q1 不弹遮罩）。
 *
 * 全程走 `--screenshot` 静默路径（透明窗口取帧），桌面上不出现任何窗口。
 *
 * 用法：
 *   node tools/shots/verify_chunk_plan_flow.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_chunk_plan_flow.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-chunk-plan-verify');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(os.tmpdir(), 'kikusub-ai-workbench-shots', 'media.mp4');

/** 页面内工具：只读 DOM，不改业务状态。 */
const HELPERS = String.raw`
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const root = () => document.querySelector('.reshape');
  const pills = () => [...document.querySelectorAll('.reshape .rail-pill')];
  /** 每批的条数（从 title 里抠出「· 218 条」）。 */
  const counts = () =>
    pills().map((b) => {
      const m = /·\s*(\d+)\s*条/.exec(b.getAttribute('title') || '');
      return m ? Number(m[1]) : 0;
    });
  /** 各批条数之和（= 必须覆盖整个 Scope）。 */
  const total = () => counts().reduce((n, v) => n + v, 0);
  const btn = (label, scope = document) =>
    [...scope.querySelectorAll('button')].find((b) => b.textContent.trim() === label);
  const byText = (part, scope = document) =>
    [...scope.querySelectorAll('button')].find((b) => b.textContent.includes(part));
  const nav = (label) =>
    [...document.querySelectorAll('.sb-item')].find((el) =>
      (el.getAttribute('aria-label') || '').startsWith(label));
  const openReshape = async () => {
    nav('AI 润色')?.click();
    await sleep(400);
    [...document.querySelectorAll('.ai-polish-page .aiw-lane-wrap .ui-seg-item')]
      .find((el) => el.textContent.includes('重排断句'))
      ?.click();
    await sleep(1400);
  };
  /** 打开「范围与分批」浮层。 */
  const openScope = async () => {
    document.querySelector('.reshape .wdl-scope-btn')?.click();
    await sleep(350);
    return document.querySelector('.ui-pop');
  };
  const closePop = async () => {
    if (document.querySelector('.ui-pop')) {
      document.querySelector('.reshape .wdl-scope-btn')?.click();
      await sleep(200);
    }
  };
  /** 在浮层里把「每批约 N 条」改成 size 并回车。 */
  const setSize = async (size) => {
    const pop = await openScope();
    if (!pop) return false;
    const input = pop.querySelector('.scp-input');
    if (!input) return false;
    input.value = String(size);
    input.dispatchEvent(new Event('input', { bubbles: true }));
    await sleep(120);
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    await sleep(600);
    return true;
  };
  function makeSrt(count) {
    // 用 fromCharCode 拼换行：这段源码会被嵌进 String.raw 模板里再求值，
    // 直接写转义序列会在两层模板之间被吃掉，导致 SRT 变成一个巨型块。
    const NL = String.fromCharCode(10);
    const tc = (v) => {
      const h = Math.floor(v / 3600);
      const m = Math.floor((v % 3600) / 60);
      const sec = (v % 60).toFixed(3).padStart(6, '0').replace('.', ',');
      return String(h).padStart(2, '0') + ':' + String(m).padStart(2, '0') + ':' + sec;
    };
    const rows = [];
    let t = 0;
    for (let i = 1; i <= count; i += 1) {
      rows.push(String(i), tc(t) + ' --> ' + tc(t + 0.8), '润色后的第' + i + '句', '');
      t += 1.4;
    }
    return rows.join(NL);
  }
  const polishState = () => {
    const rootEl = document.querySelector('.polish');
    return {
      pills: [...document.querySelectorAll('.polish .rail-pill')].map((b) => ({
        title: b.getAttribute('title') || '',
        done: b.classList.contains('done'),
        active: b.classList.contains('active'),
      })),
      err: document.querySelector('.polish .aiw-banner.err, .polish .wdl-status .err')?.textContent
        .replace(/\s+/g, ' ').trim() || '',
      hasProposal: Boolean(document.querySelector('.polish .aiw-applybar')),
    };
  };
  const snapshot = () => ({
    pills: pills().length,
    counts: counts(),
    total: total(),
    summary: document.querySelector('.reshape .wdl-scope-btn')?.textContent.replace(/\s+/g, ' ').trim() || '',
    pasteLabel: byText('粘贴', root())?.textContent.replace(/\s+/g, ' ').trim() || '',
    sheetOpen: Boolean(document.querySelector('.ui-sheet')),
  });
`;

const FLOW = `(async () => {
  ${HELPERS}
  await sleep(1400);
  await openReshape();
  const out = {};
  out.enter = snapshot();

  // 1) 改每批 220：必须变成 2 批，且合计覆盖 432
  out.sizeOk = await setSize(220);
  out.afterSize = snapshot();
  await closePop();

  // 2) 关掉分批 → 1 批；再打开 → 仍是 2 批（复选框不会勾不上）
  const pop = await openScope();
  const toggle = pop?.querySelector('.ui-toggle');
  toggle?.click();
  await sleep(500);
  out.afterOff = snapshot();
  document.querySelector('.reshape .wdl-scope-btn')?.click();
  await sleep(250);
  const pop2 = await openScope();
  pop2?.querySelector('.ui-toggle')?.click();
  await sleep(500);
  out.afterOn = snapshot();
  await closePop();

  // 3) 复制第 1 批：不弹遮罩，粘贴按钮升级并写明批号（Q1）
  byText('复制提示词', root())?.click();
  await sleep(1200);
  out.afterCopy = snapshot();

  // 4) 只改文字页：粘 220 行 → 应用 → 打勾并自动切到第 2 批（Q4）
  [...document.querySelectorAll('.ai-polish-page .aiw-lane-wrap .ui-seg-item')]
    .find((el) => el.textContent.includes('只改文字'))?.click();
  await sleep(1600);
  out.polishEnter = polishState();
  byText('复制提示词', document.querySelector('.polish'))?.click();
  await sleep(1000);
  byText('粘贴', document.querySelector('.polish'))?.click();
  await sleep(500);
  const box = document.querySelector('.ui-sheet .paste-box');
  // 润色是严格 1:1：按第 1 批的真实条数造稿，而不是硬编码
  const firstCount = (() => {
    const m = /·\s*(\d+)\s*条/.exec(out.polishEnter.pills[0]?.title || '');
    return m ? Number(m[1]) : 150;
  })();
  out.polishBatchCount = firstCount;
  if (box) {
    box.value = makeSrt(firstCount);
    box.dispatchEvent(new Event('input', { bubbles: true }));
    await sleep(300);
    byText('解析', document.querySelector('.ui-sheet'))?.click();
    await sleep(1800);
  }
  out.polishParsed = polishState();
  const applyBtn = document.querySelector('.polish .aiw-applybar .ui-btn-primary')
    || byText('应用到核对台', document.querySelector('.polish'));
  applyBtn?.click();
  await sleep(2500);
  out.polishApplied = polishState();
  return JSON.stringify(out);
})()`;

function ensureFixture() {
  fs.mkdirSync(OUT, { recursive: true });
  if (!fs.existsSync(MEDIA)) {
    fs.mkdirSync(path.dirname(MEDIA), { recursive: true });
    execFileSync(
      'ffmpeg',
      ['-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=20',
        '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA],
      { stdio: 'pipe' },
    );
  }
  // 单源 432 条：旧代码里单源**根本不能分批**，这正是要守住的那条。
  const cues = [];
  for (let i = 0; i < 432; i += 1) {
    const start = i * 1.4;
    cues.push({ start, end: start + 1.0, text: `Whisper 第${i + 1}句。` });
  }
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(seedPath, JSON.stringify({ mediaPath: MEDIA, cues }, null, 2));
  return seedPath;
}

function run() {
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '2500',
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_SEED: ensureFixture(),
    KIKUSUB_DEV_EVAL: FLOW,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`,
        `--screenshot=${path.join(BASE, 'chunk-plan.png')}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 180_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-800));
  }
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error('渲染进程没有回传结果');
  return JSON.parse(line.slice('[eval] '.length));
}

const failures = [];
function check(name, condition, detail) {
  if (condition) console.log(`  ✓ ${name}`);
  else {
    failures.push(`${name}${detail ? ` → ${detail}` : ''}`);
    console.error(`  ✗ ${name}${detail ? ` → ${detail}` : ''}`);
  }
}

console.log('\n[chunk-plan]');
const data = run();

check('进页按 Q3 默认自动分批（单源 432 条 > 250）', data.enter.pills >= 2, JSON.stringify(data.enter));
check('进页各批合计覆盖 432 条', data.enter.total === 432, `${data.enter.total}`);
check('改成每批 220 条成功', data.sizeOk === true);
check('改 220 后正好 2 批', data.afterSize.pills === 2, JSON.stringify(data.afterSize.counts));
check('改 220 后合计仍覆盖 432（绝不截断成 1–220）', data.afterSize.total === 432, `${data.afterSize.total}`);
check(
  '第 2 批不是空批',
  (data.afterSize.counts[1] ?? 0) > 100,
  JSON.stringify(data.afterSize.counts),
);
check('关掉分批后只剩 1 批', data.afterOff.pills <= 1, JSON.stringify(data.afterOff));
check('再打开分批仍然是 2 批（开关不会勾不上）', data.afterOn.pills === 2, JSON.stringify(data.afterOn));
check('复制提示词后不自动弹粘贴遮罩（Q1）', data.afterCopy.sheetOpen === false);
check(
  '复制后「粘贴结果」写明批号（Q1 主按钮升级）',
  data.afterCopy.pasteLabel.includes('第 1 批'),
  data.afterCopy.pasteLabel,
);

check('润色页进页也按 Q3 自动分批（432 条 > 250）', data.polishEnter.pills.length >= 2, JSON.stringify(data.polishEnter.pills.length));
check(
  `润色页粘回第 1 批 ${data.polishBatchCount} 行后解析出待应用建议`,
  data.polishParsed.hasProposal === true,
  JSON.stringify(data.polishParsed),
);
check(
  '应用第 1 批后打勾（Q4 逐批闭环）',
  data.polishApplied.pills[0]?.done === true,
  JSON.stringify(data.polishApplied.pills),
);
check(
  '应用第 1 批后自动切到第 2 批',
  data.polishApplied.pills[1]?.active === true,
  JSON.stringify(data.polishApplied.pills.map((p) => p.active)),
);
check('应用后没有假失效红条', !data.polishApplied.err, data.polishApplied.err);

console.log('');
if (failures.length) {
  console.error(`${failures.length} 项断言失败`);
  process.exit(1);
}
console.log('全部通过');
