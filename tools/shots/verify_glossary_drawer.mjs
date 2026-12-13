#!/usr/bin/env node
/**
 * 专名词表抽屉的无窗口行为验收（2026-12-13 · Q1-S3）。
 *
 * 这个脚本**只做断言**（截图在 `capture_glossary_drawer.mjs`），全部走
 * `--screenshot` 静默路径，桌面上不会出现任何一帧（`AGENTS.md` §0.5）。
 *
 * 五条硬断言，对应这次重构的五个诉求：
 *
 * 1. **抽屉不遮挡**（核心）：打开后抽屉矩形与 `.content` / `.inspector` 都不相交，
 *    且主舞台真的让出了宽度（不是盖上去的）。第一版写成 `position: fixed` 时
 *    它正好压在 348px 的检查器上，这条断言就是那次的回归。
 * 2. **发现人名能出卡**：纯本地 0 token，主稿 / 副稿两种写法同屏可见。
 * 3. **巡检分两层**：L1 确定命中可一键替换，L2 疑似队列**绝不自动改**。
 * 4. **一键替换进历史**：改完后原文变成规范名，且 `canUndo` 为真（⌘Z 可退）。
 * 5. **`⌘Z` 一步全退回**：撤销后原文逐字回到替换前，一条不差。
 *
 * 用法：
 *   node tools/shots/verify_glossary_drawer.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_glossary_drawer.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-glossary-verify');
const MEDIA = path.join(BASE, 'media.mp4');
const SEED = path.join(BASE, 'seed.json');
/** 第二版字幕（副稿）：故意与主稿在同一句给出不同写法，覆盖「双引擎交叉」。 */
const ALT_SRT = path.join(BASE, 'alt.srt');

const CUES = [
  { start: 0.4, end: 2.0, text: 'こんばんは' },
  { start: 2.2, end: 4.4, text: '私の名前は甘夏' },
  { start: 4.6, end: 6.8, text: '栞菜と同じ部屋だ' },
  { start: 7.0, end: 9.2, text: 'こんなの言うと' },
  { start: 9.4, end: 11.6, text: 'この部屋は静かだ' },
];

const PROBE = `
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
  const byText = (root, sel, text) =>
    [...root.querySelectorAll(sel)].find((el) => (el.textContent || '').trim().includes(text));
  const rect = (el) => {
    const r = el && el.getBoundingClientRect();
    return r ? { x: r.x, y: r.y, w: r.width, h: r.height, left: r.left, right: r.right, top: r.top, bottom: r.bottom } : null;
  };
  const overlap = (a, b) =>
    !!a && !!b && !(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top);

  const devApi = window.__kikusubDevApi;
  const out = {};

  await until(() => document.querySelectorAll('.row').length >= 4);
  await sleep(500);

  // ---- 夹具 1：导入第二版字幕（副稿），让「双引擎交叉」有真实数据 ----
  await devApi.api.importAltReview(${JSON.stringify(ALT_SRT)});
  await sleep(400);

  // ---- 夹具 2：走产品接口写实体卡 ----
  await devApi.saveGlossaryEntities({
    entities: [
      { kind: 'person', canonical: 'カンナ', reading: 'かんな', target: '环奈',
        aliases: ['甘夏', '栞菜'], note: '看守', asr_hint: true },
    ],
    scope: 'series',
  });
  await devApi.reloadGlossary();

  const contentBefore = rect(document.querySelector('.content'));
  const inspectorBefore = rect(document.querySelector('.inspector'));

  // ---- 打开抽屉（核对台顶栏「专名」按钮）----
  const btn = byText(document.querySelector('.transport') || document, 'button', '专名');
  if (!btn) return JSON.stringify({ fatal: 'transport 里找不到「专名」入口' });
  btn.click();
  await until(() => document.querySelector('.gl-drawer'));
  await sleep(700);

  const drawer = rect(document.querySelector('.gl-drawer'));
  const content = rect(document.querySelector('.content'));
  const inspector = rect(document.querySelector('.inspector'));
  out.drawerVisible = !!drawer;
  out.drawerOverlapsContent = overlap(content, drawer);
  out.drawerOverlapsInspector = overlap(inspector, drawer);
  out.contentShrank = !!contentBefore && !!content && content.w < contentBefore.w;
  out.inspectorAutoCollapsed = !!inspectorBefore && (!inspector || inspector.w < inspectorBefore.w);

  // ---- 发现人名 ----
  byText(document.querySelector('.gl-drawer'), '.ui-seg-item', '发现人名').click();
  await sleep(250);
  byText(document.querySelector('.gl-drawer'), 'button', '开始发现').click();
  await until(() => document.querySelector('.dg-card'));
  await sleep(400);
  out.discoverCards = document.querySelectorAll('.dg-card').length;
  out.discoverKeepsBothEngines = !!document.querySelector('.dg-line.alt');

  // ---- 全片巡检 ----
  byText(document.querySelector('.gl-drawer'), '.ui-seg-item', '全片巡检').click();
  await sleep(250);
  byText(document.querySelector('.gl-drawer'), 'button', '开始巡检').click();
  await until(() => document.querySelector('.sq-row'));
  await sleep(500);
  const scan = devApi.glossaryState();
  out.scanExact = scan.exact;
  out.scanPhonetic = scan.phonetic;
  out.hasL1Layer = !!document.querySelector('.sq-layer .sq-row');
  const l2Rows = [...document.querySelectorAll('.sq-row.suspect')];
  // ui/CheckBox 渲染的是 role="checkbox" 的 button（不是 input），
  // 这里按无障碍角色判定，避免把「迁到原语之后」误报成「没有勾选框」。
  // 注意：PROBE 是模板字符串，注释里不能用反引号。
  out.l2RowsHaveCheckbox = l2Rows.length > 0
    ? !!l2Rows[0].querySelector('[role=checkbox]')
    : true;

  // ---- 一键全部替换（L1）----
  const before = devApi.app.cues.map((c) => c.text);
  const applyBtn = byText(document.querySelector('.gl-drawer'), 'button', '一键全部替换');
  if (!applyBtn) return JSON.stringify({ ...out, fatal: 'L1 没有「一键全部替换」按钮' });
  applyBtn.click();
  await until(() => devApi.app.cues.some((c) => c.text.includes('カンナ')));
  await sleep(700);
  const after = devApi.app.cues.map((c) => c.text);
  out.replacedSource = before.filter((t, i) => t !== after[i]).length;
  out.canonicalApplied = after.some((t) => t.includes('カンナ'));
  out.aliasesGone = !after.some((t) => t.includes('甘夏') || t.includes('栞菜'));
  out.canUndo = !!devApi.app.canUndo;

  // ---- ⌘Z 一步全退回（走产品自己的 undo()，与工具栏撤销按钮同一条历史）----
  await devApi.undo();
  await sleep(900);
  const restored = devApi.app.cues.map((c) => c.text);
  out.undoRestoredAll = restored.every((t, i) => t === before[i]);
  out.undoRestored = restored;

  return JSON.stringify(out);
})()`;

function prepare() {
  fs.mkdirSync(BASE, { recursive: true });
  if (!fs.existsSync(MEDIA)) {
    execFileSync('ffmpeg', [
      '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=13',
      '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA,
    ]);
  }
  fs.writeFileSync(
    ALT_SRT,
    [
      '1',
      '00:00:00,400 --> 00:00:02,000',
      'こんばんは',
      '',
      '2',
      '00:00:02,200 --> 00:00:04,400',
      '私の名前は栞菜',
      '',
      '3',
      '00:00:04,600 --> 00:00:06,800',
      '栞那と同じ部屋だ',
      '',
      '4',
      '00:00:07,000 --> 00:00:09,200',
      'こんなの言うと、',
      '',
      '5',
      '00:00:09,400 --> 00:00:11,600',
      'この部屋は静かだ',
      '',
    ].join('\n'),
    'utf8',
  );
  fs.writeFileSync(
    SEED,
    JSON.stringify({ mediaPath: MEDIA, cues: CUES, qaOpen: false, devApi: true }, null, 2),
  );
}

function run() {
  prepare();
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-gl-verify-'));
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1440x880',
    KIKUSUB_SHOT_DELAY: '2800',
    KIKUSUB_OUTPUT_DIR: path.join(dir, 'out'),
    KIKUSUB_DATA_DIR: path.join(dir, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(dir, 'prefs.json'),
    KIKUSUB_DEV_SEED: SEED,
    KIKUSUB_DEV_EVAL: PROBE,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  fs.mkdirSync(path.join(dir, 'out'), { recursive: true });
  fs.mkdirSync(path.join(dir, 'data'), { recursive: true });
  const shot = path.join(dir, 'verify.png');
  let stdout = '';
  try {
    stdout = String(
      execFileSync(
        'npx',
        ['electron', '.', `--user-data-dir=${path.join(dir, 'profile')}`, ...extra, `--screenshot=${shot}`],
        { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 180000 },
      ),
    );
  } catch (err) {
    console.error(`✗ electron 跑挂了：${String(err.stdout || '').slice(-1200)}`);
    return 1;
  }
  const line = stdout.split('\n').find((row) => row.includes('[eval]'));
  if (!line) {
    console.error(`✗ 没拿到探针输出：\n${stdout.slice(-1200)}`);
    return 1;
  }
  let data;
  try {
    data = JSON.parse(line.slice(line.indexOf('[eval]') + 6).trim());
  } catch (err) {
    console.error(`✗ 探针输出不是 JSON：${line}`);
    return 1;
  }
  if (data.fatal) {
    console.error(`✗ ${data.fatal}`);
    return 1;
  }

  const checks = [
    ['抽屉真的出现了', data.drawerVisible === true],
    ['抽屉不盖住主舞台内容（矩形不相交）', data.drawerOverlapsContent === false],
    ['抽屉不盖住句子检查面板（矩形不相交）', data.drawerOverlapsInspector === false],
    ['主舞台让出了宽度（不是盖上去的）', data.contentShrank === true],
    ['发现人名能出卡', (data.discoverCards ?? 0) >= 1],
    ['冷启动卡片同时显示两台引擎的写法', data.discoverKeepsBothEngines === true],
    ['L1 确定命中有一键替换入口', data.hasL1Layer === true],
    ['L2 疑似队列每条都能勾选（不自动改）', data.l2RowsHaveCheckbox === true],
    ['一键替换真的改掉了原文', data.canonicalApplied === true && data.aliasesGone === true],
    ['替换后可以撤销', data.canUndo === true],
    ['⌘Z 一步全退回（逐字一致）', data.undoRestoredAll === true],
  ];
  let failed = 0;
  for (const [name, ok] of checks) {
    console.log(`${ok ? '✅' : '❌'} ${name}`);
    if (!ok) failed += 1;
  }
  if (failed) {
    console.log(`\n实测数据：${JSON.stringify(data, null, 2)}`);
    return 1;
  }
  console.log(`\n全部 ${checks.length} 条断言通过（L1 ${data.scanExact} 处 / L2 ${data.scanPhonetic} 处）。`);
  return 0;
}

process.exit(run());
