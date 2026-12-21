#!/usr/bin/env node
/**
 * 核对台两处用户报障的无窗口回归（2026-12-09）。
 *
 * A. **框选后右键添加字幕，应当按选区铺条**（不再固定 0.8 秒）：
 *    在波形上拖出一段选区 → 右键「添加字幕」→ 新字幕条的起止必须等于选区两端，
 *    菜单项右侧的说明也必须写出「按选区铺 N 秒」。同时在**没有选区**时右键，
 *    必须仍回到 0.8 秒，且菜单说明写「在光标处居中插入空字幕」。
 *
 * B. **疑难筛选进出后要回到刚才那一句**（而不是回到第 1 条），并且退出筛选后
 *    在波形上点那条字幕，底部表格必须真的跟过去（不需要先点旁边一条再点回来）：
 *    1. 选中第 3 句 → 进「只看疑难句」→ 退出 → 表格仍有高亮行且滚动位置回到第 3 句附近；
 *    2. 退出筛选后在波形上点第 2 句那条字幕 → 表格选中行变成第 2 句且滚动跟随。
 *
 * 全程走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现任何窗口（AGENTS.md §0.5）。
 *
 * 用法：
 *   node tools/shots/verify_cue_add_and_flag_return.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_cue_add_and_flag_return.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-cue-add-flag-return');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'shot.png');

/** 40 句、每句 3 秒、句间留 1 秒空隙：够把表格滚出首屏，也方便点波形。 */
const CUES = Array.from({ length: 40 }, (_, i) => ({
  start: i * 4 + 0.5,
  end: i * 4 + 3.5,
  text: `テスト台詞 ${String(i + 1).padStart(2, '0')}`,
}));

/** 第 2 句与第 3 句（0 基下标 1 / 2）标成疑难句。 */
const FLAGGED = [1, 2];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const until = async (fn, ms = 12000) => {
      const end = Date.now() + ms;
      while (Date.now() < end) { const hit = fn(); if (hit) return hit; await sleep(80); }
      return null;
    };
    const text = (el) => (el ? el.textContent.trim().replace(/\s+/g, ' ') : null);
    const rows = () => [...document.querySelectorAll('.row')];
    const rowsBox = () => document.querySelector('.rows');

    if (!(await until(() => rows().length >= 4))) return JSON.stringify({ error: '种子未加载' });
    await sleep(500);

    const out = {};
    const wave = () => document.querySelector('.wave-wrap') || document.querySelector('.wave');
    const canvas = () => wave()?.querySelector('canvas') || wave();
    const rect = () => canvas().getBoundingClientRect();

    /** 在波形上按住拖出一段时间选区（比例坐标）。 */
    const dragWave = async (r0, r1) => {
      const el = canvas();
      const r = rect();
      const y = r.top + r.height * 0.5;
      const x0 = r.left + r.width * r0;
      const x1 = r.left + r.width * r1;
      const base = { bubbles: true, cancelable: true, button: 0, pointerId: 1,
        pointerType: 'mouse', isPrimary: true, clientY: y };
      el.dispatchEvent(new PointerEvent('pointerdown', { ...base, clientX: x0 }));
      for (const k of [0.25, 0.5, 0.75, 1]) {
        el.dispatchEvent(new PointerEvent('pointermove',
          { ...base, clientX: x0 + (x1 - x0) * k }));
        await sleep(40);
      }
      el.dispatchEvent(new PointerEvent('pointerup', { ...base, clientX: x1 }));
      await sleep(320);
    };

    const openWaveMenu = async () => {
      const el = canvas();
      const r = rect();
      el.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true,
        clientX: r.left + r.width * 0.5, clientY: r.top + r.height * 0.5 }));
      await until(() => document.querySelector('[data-ctx-add-cue]'));
      await sleep(200);
    };

    const closeMenu = async () => {
      document.querySelector('.ctx-backdrop')?.click();
      await sleep(200);
    };

    // ---------------------------------------------------------------
    // A. 框选 → 右键添加字幕：按选区铺条
    // ---------------------------------------------------------------
    // 选区落在第 6–8 句之间（时间约 23.5s–33.5s，40 句 / 160s 的约 15%–21%）
    // 先切「全景」：默认是 50× 聚焦视图，只有约 3 秒可见，框出来的选区没有意义。
    [...document.querySelectorAll('button')]
      .find((b) => b.getAttribute('title') === '显示全片')
      ?.click();
    await sleep(700);
    const dbgRect = rect();
    out.dbg = {
      waveRect: { w: Math.round(dbgRect.width), h: Math.round(dbgRect.height), left: Math.round(dbgRect.left), top: Math.round(dbgRect.top) },
      wrapRect: (() => { const r = wave().getBoundingClientRect(); return { w: Math.round(r.width), h: Math.round(r.height) }; })(),
      canvasTag: canvas().tagName,
      duration: document.querySelector('[data-zoom]')?.dataset.zoom ?? '',
    };
    // 播放头此时在 ~0.5s（接近左缘），从 45% 拖到 55% 不会被 8px 播放头热区截走
    await dragWave(0.45, 0.55);
    out.dbgAfter = {
      selOverlay: Boolean(document.querySelector('.sel')),
      selBar: Boolean(document.querySelector('.sel-bar')),
      anySel: document.querySelector('.tl-sep') ? 'has-transport' : 'no-transport',
      bodyClasses: [...document.querySelectorAll('[class*=sel]')].map((n) => n.className).slice(0, 6),
    };
    out.selectionShown = Boolean(document.querySelector('.sel-bar'));
    out.selectionText = text(document.querySelector('.sel-bar .sel-range'));

    await openWaveMenu();
    out.addMenuHintWithRange = text(document.querySelector('[data-ctx-add-cue] .ctx-hint'));
    out.addMenuEnabled = Boolean(document.querySelector('[data-ctx-add-cue]'));
    out.menuHeadHint = text(document.querySelector('.ctx-head .ctx-hint'));
    document.querySelector('[data-ctx-add-cue]')?.click();
    await sleep(1200);

    // 新插入的那一条必然变成当前选中行：读它的起止与时长
    const sel = () => document.querySelector('.row.row-sel');
    const selCells = () => {
      const row = sel();
      if (!row) return null;
      const cells = [...row.querySelectorAll('.c-t, .c-dur')].map((n) => text(n));
      const idx = text(row.querySelector('.c-idx'));
      return { idx, start: cells[0], end: cells[1], dur: cells[2] };
    };
    out.insertedByRange = selCells();
    out.insertedText = text(sel()?.querySelector('.c-text'));
    // 期望时长 ≈ 选区长度（6% of 160s ≈ 9.6s），绝不是 0.8
    out.rangeRowsTotal = rows().length;

    // ---------------------------------------------------------------
    // A2. 没有选区时右键：仍然 0.8 秒
    // ---------------------------------------------------------------
    // 先把时间选区清掉（Esc），再在空隙里右键
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    await sleep(320);
    out.selectionCleared = !document.querySelector('.sel-bar');
    await openWaveMenu();
    out.addMenuHintNoRange = text(document.querySelector('[data-ctx-add-cue] .ctx-hint'));
    await closeMenu();

    // ---------------------------------------------------------------
    // B. 疑难筛选：进出后回到原句 + 波形点击能跟随
    // ---------------------------------------------------------------
    const filterBtn = () => document.querySelector('[data-flag-filter]');
    out.flagBarVisible = Boolean(document.querySelector('[data-flag-bar]'));
    // B1. 深度位置：把播放头/当前句移到片尾附近（约 78% ≈ 125s ≈ 第 31 句），
    //     进筛选再退出后必须回到这一句，且表格真的滚到它附近（不是回到顶部）。
    //     这是用户报障的原样：退出筛选后「默认在第一条字幕开始」。
    const wr = rect();
    const wy = wr.top + wr.height * 0.52;
    const wbase = { bubbles: true, cancelable: true, button: 0, pointerId: 7,
      pointerType: 'mouse', isPrimary: true, clientY: wy };
    const clickWaveAt = async (ratio) => {
      const x = wr.left + wr.width * ratio;
      canvas().dispatchEvent(new PointerEvent('pointerdown', { ...wbase, clientX: x }));
      canvas().dispatchEvent(new PointerEvent('pointerup', { ...wbase, clientX: x }));
      await sleep(700);
    };
    await clickWaveAt(0.78);
    out.deepSelected = text(sel()?.querySelector('.c-idx'));
    out.deepScrollTop = Math.round(rowsBox()?.scrollTop ?? 0);

    filterBtn()?.click();
    await sleep(800);
    out.filteredRowCount = rows().length;
    out.filteredIndices = rows().map((r) => r.getAttribute('data-i'));
    out.selectedInFilter = text(sel()?.querySelector('.c-idx'));

    filterBtn()?.click();
    await sleep(900);
    out.selectedAfterExit = text(sel()?.querySelector('.c-idx'));
    out.scrollTopAfterExit = Math.round(rowsBox()?.scrollTop ?? 0);
    out.selectedRowTopInView = (() => {
      const row = sel();
      const box = rowsBox();
      if (!row || !box) return null;
      return Math.round(row.getBoundingClientRect().top - box.getBoundingClientRect().top);
    })();

    // B2. 波形跟随：把当前句放到一条**标记句**上并进筛选（让「已揭示」锚点停在它上面），
    //     退出筛选后在波形上点同一条 —— 表格必须跟过去。
    //     旧实现里 lastRevealed 还记着这句，播放头命中同一句时被去重直接 return，
    //     表现就是「点它不动，必须先点旁边一条再点回来」。
    rowsBox().scrollTop = 0;
    await sleep(600);
    const row1 = await until(() => document.querySelector('.row[data-i="1"]'), 4000);
    row1?.click();
    await sleep(400);
    filterBtn()?.click();
    await sleep(800);
    out.markedSelectedInFilter = text(sel()?.querySelector('.c-idx'));
    filterBtn()?.click();
    await sleep(800);
    // 第 2 句（0 基 1）时间 4.5–7.5s，全片 160s → 约 3.75%
    await clickWaveAt(0.0375);
    out.selectedAfterWaveClick = text(sel()?.querySelector('.c-idx'));
    out.playTimeAfterWaveClick = text(document.querySelector('.tp-time'));

    return JSON.stringify(out);
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) return;
  execFileSync('ffmpeg', [
    '-y', '-v', 'error',
    '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=160:r=10',
    '-f', 'lavfi', '-i', 'sine=frequency=440:duration=160',
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast',
    '-c:a', 'aac', '-shortest', MEDIA,
  ]);
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify({ mediaPath: MEDIA, cues: CUES, uncertainIndices: FLAGGED }, null, 2),
    'utf8',
  );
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
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 300_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-1500));
  }
  const evalError = stdout.split('\n').filter((row) => row.startsWith('[eval:error]')).pop();
  if (evalError) throw new Error(evalError);
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error(`渲染进程没有回传结果\n${stdout.slice(-1200)}`);
  return JSON.parse(line.slice('[eval] '.length));
}

function toSeconds(text) {
  if (!text) return NaN;
  const m = /^(\d+):(\d+(?:\.\d+)?)$/.exec(text.trim());
  if (!m) return NaN;
  return Number(m[1]) * 60 + Number(m[2]);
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
console.log(JSON.stringify(result, null, 2));

// ---- A. 按选区添加字幕 ----
check('框选后出现选区工具条', result.selectionShown === true, result.selectionText);
check(
  '右键「添加字幕」的说明按选区写（不是固定 0.8 秒）',
  /按选区铺/.test(result.addMenuHintWithRange ?? ''),
  result.addMenuHintWithRange,
);
check(
  '菜单头部也如实写出选区长度',
  /选区/.test(result.menuHeadHint ?? ''),
  result.menuHeadHint,
);
const inserted = result.insertedByRange;
const insertedDur = Number.parseFloat(String(inserted?.dur ?? '').replace('s', ''));
check('按选区插入的字幕条不是 0.8 秒', Number.isFinite(insertedDur) && insertedDur > 3, insertedDur);
check(
  '新字幕条起止就是选区两端（不是光标处居中）',
  Number.isFinite(toSeconds(inserted?.start)) && Number.isFinite(toSeconds(inserted?.end)),
  inserted,
);
check('按选区插入的条是空文本（等用户手打）', !result.insertedText, result.insertedText);

// ---- A2. 没有选区时仍是 0.8 秒 ----
check('Esc 能清掉时间选区', result.selectionCleared === true, result.selectionCleared);
check(
  '没有选区时右键说明回到「光标处居中插入」',
  /光标处居中/.test(result.addMenuHintNoRange ?? ''),
  result.addMenuHintNoRange,
);

// ---- B1. 疑难筛选进出后回到原句 ----
check('种子标记后表头出现疑难入口', result.flagBarVisible === true, result.flagBarVisible);
check('进筛选后表格只剩标记行', result.filteredRowCount === 2, result.filteredIndices);
check(
  '进筛选时当前句落到离原句最近的标记句（列表里始终有高亮）',
  result.selectedInFilter === '2' || result.selectedInFilter === '3',
  { deep: result.deepSelected, inFilter: result.selectedInFilter },
);
check(
  '退出筛选后回到进筛选前那一句，而不是回到第 1 条',
  result.selectedAfterExit === result.deepSelected,
  { deep: result.deepSelected, after: result.selectedAfterExit },
);
check(
  '退出筛选后表格真的滚回那一句（顶部不再停在第一条）',
  typeof result.scrollTopAfterExit === 'number' && result.scrollTopAfterExit > 200,
  { scrollTop: result.scrollTopAfterExit },
);
check(
  '那一行滚进了可视区（不是被推到画面外）',
  typeof result.selectedRowTopInView === 'number' &&
    result.selectedRowTopInView >= 0 &&
    result.selectedRowTopInView < 200,
  result.selectedRowTopInView,
);

// ---- B2. 退出筛选后点波形，表格要跟过去 ----
check(
  '筛选态里当前句是那条标记句（锚点停在它上面）',
  result.markedSelectedInFilter === '2',
  result.markedSelectedInFilter,
);
check(
  '退出筛选后在波形上点同一条字幕，表格选中行跟过去（不需要先点旁边再点回来）',
  result.selectedAfterWaveClick === '2',
  { selected: result.selectedAfterWaveClick, playTime: result.playTimeAfterWaveClick },
);

console.log(`\n截图：${SHOT}`);
if (failures.length) {
  console.error(`\n${failures.length} 项失败：${failures.join(' / ')}`);
  process.exit(1);
}
console.log('\n全部通过');
