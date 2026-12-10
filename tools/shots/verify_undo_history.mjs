#!/usr/bin/env node
/**
 * 「撤销 / 重做历史」面板端到端回归（2026-12-11）——真实界面里的静默断言。
 *
 * ## 为什么有这个脚本
 *
 * 2026-12-11 用户报障：CLI Agent 转录完整片，右侧「Agent 托管动态」记了 80 条，
 * 但顶栏历史面板写着「还没有可回溯的操作 · 全部操作 0/50」。服务端其实有 37 步
 * （`GET /api/cues/history` 直接查得到）。
 *
 * 根因是 `74402de` 把面板迁到 `PopoverControl` 时写成了单向 `open={cueHistory.open}`
 * + 触发器用原语内部的 `toggle`：点击只翻转原语自己的局部 open，store 的
 * `cueHistory.open` 恒为 false，于是 `loadCueHistory()` 从未被调用，面板永远空态。
 *
 * 静态守卫（`desktop/test/popover-open-binding.test.cjs`）管「不许再写单向 open」；
 * 这个脚本管「点了以后真的会拉数据、列表真的渲染出来」——两条都要。
 *
 * 断言（就是用户手点的那几步）：
 *   1. 点顶栏「撤销历史」按钮，面板出现；
 *   2. 打开时**确实发出了** GET /api/cues/history（回归的核心判据）；
 *   3. 列表至少 2 行，计数不是 0/50；
 *   4. 点「起始状态」→ 发 POST /api/cues/history/jump，核对表跟着回到空表；
 *   5. 再点最新一步 → 字幕回来；
 *   6. 点面板外 → 关掉。
 *
 * 走主进程自带的 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现，跑完自己退出。断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_undo_history.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_undo_history.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-history-verify');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');

/** 种子字幕：12 条，够撑出「替换全部字幕（12 条）」这一步。 */
const CUES = [
  { start: 0.0, end: 1.6, text: 'あの、ちょっといい?' },
  { start: 1.7, end: 3.2, text: 'うん、なに?' },
  { start: 3.3, end: 4.8, text: 'これ、見てほしいんだけど' },
  { start: 4.9, end: 6.4, text: 'え、なにこれ' },
  { start: 6.5, end: 8.0, text: 'すごいでしょ' },
  { start: 8.1, end: 9.6, text: 'どこで買ったの?' },
  { start: 9.7, end: 11.2, text: '駅前のお店' },
  { start: 11.3, end: 12.8, text: 'へえ、知らなかった' },
  { start: 12.9, end: 14.4, text: '今度一緒に行こうよ' },
  { start: 14.5, end: 16.0, text: 'いいね、行きたい' },
  { start: 16.1, end: 17.6, text: 'じゃあ週末に' },
  { start: 17.7, end: 19.2, text: 'うん、楽しみにしてる' },
];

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
    const text = (el) => (el ? el.textContent.trim() : null);
    const rows = () => [...document.querySelectorAll('.row')];
    const panel = () => document.querySelector('.hist-panel');
    const items = () => [...(panel()?.querySelectorAll('.hist-item') ?? [])];
    const counter = () => text(panel()?.querySelector('.hist-sub'));
    const histBtn = () =>
      [...document.querySelectorAll('button')].find(
        (b) => (b.getAttribute('aria-label') ?? '') === '撤销历史',
      );
    const currentItem = () =>
      [...(panel()?.querySelectorAll('.hist-item.current') ?? [])][0] ?? null;

    // 记录历史接口的真实调用（回归判据就是「打开面板有没有发这条 GET」）
    window.__histCalls = [];
    if (!window.__histPatched) {
      window.__histPatched = true;
      const origFetch = window.fetch;
      window.fetch = function (input, init) {
        const url = typeof input === 'string' ? input : (input && input.url) || '';
        if (url.includes('/api/cues/history')) {
          window.__histCalls.push({
            url,
            method: (init && init.method) || 'GET',
            at: Date.now(),
          });
        }
        return origFetch.apply(this, arguments);
      };
    }

    const out = {};
    if (!(await until(() => rows().length >= ${CUES.length}))) {
      return JSON.stringify({ error: '种子没有落地', rows: rows().length });
    }
    await sleep(400);
    out.seedRows = rows().length;
    out.seedLines = [0, 1].map((i) => text(rows()[i]?.querySelector('.c-text > .line:not(.sub)')));

    // ---- 1. 点顶栏按钮（这是回归里坏掉的那条路径：以前它只翻转原语的局部 open）
    const before = window.__histCalls.length;
    histBtn()?.click();
    out.panelOpened = Boolean(await until(() => panel() && items().length));
    await sleep(500);

    out.getOnOpen = window.__histCalls.slice(before).some((c) => c.method === 'GET');
    out.counter = counter();
    out.items = items().map((el) => ({
      label: text(el.querySelector('.hist-label')),
      time: text(el.querySelector('.hist-time')),
      current: el.classList.contains('current'),
      undone: el.classList.contains('undone'),
    }));
    out.openedWhileStoreOpen = Boolean(panel());

    // ---- 4. 点最早的一步（起始状态：空表）
    const oldest = items()[items().length - 1];
    out.oldestLabel = text(oldest?.querySelector('.hist-label'));
    oldest?.click();
    await until(() => rows().length === 0, 8000);
    await sleep(500);
    out.afterJumpRows = rows().length;
    out.jumpPosted = window.__histCalls.some((c) => c.method === 'POST');
    out.currentAfterJump = text(currentItem()?.querySelector('.hist-label'));

    // ---- 5. 点最新一步（种子的「替换全部字幕」）：字幕回来
    const newest = items()[0];
    newest?.click();
    await until(() => rows().length >= ${CUES.length}, 8000);
    await sleep(500);
    out.afterRestoreRows = rows().length;
    out.currentAfterRestore = text(currentItem()?.querySelector('.hist-label'));
    out.lineAfterRestore = text(rows()[0]?.querySelector('.c-text > .line:not(.sub)'));

    // ---- 6. 点面板外：关掉
    document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
    await sleep(400);
    out.closed = !panel();

    // 收尾停在面板打开态：截图本身就是取证（列表 + 计数 + 当前行高亮）。
    histBtn()?.click();
    await sleep(600);
    out.finalPanel = Boolean(panel() && items().length);
    out.calls = window.__histCalls;
    return JSON.stringify(out);
  })()
`;

function ensureMedia() {
  if (fs.existsSync(MEDIA)) return;
  fs.mkdirSync(BASE, { recursive: true });
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x2a3340:s=640x360:d=20',
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA,
  ]);
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify({ mediaPath: MEDIA, cues: CUES, qaOpen: false }, null, 2),
    'utf8',
  );
  return seedPath;
}

function run() {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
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
    KIKUSUB_DEV_SEED: ensureSeed(),
    KIKUSUB_DEV_EVAL:
      `document.documentElement.dataset.theme='light';` +
      `localStorage.setItem('kikusub.appearance','light');` +
      EVAL,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  const shot = path.join(BASE, 'undo-history.png');
  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${shot}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 240_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-900));
  }
  if (process.env.KIKUSUB_VERIFY_DEBUG) console.error(stdout.slice(-4000));
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error('渲染进程没有回传结果');
  return { data: JSON.parse(line.slice('[eval] '.length)), shot };
}

const failures = [];
function check(name, condition, detail) {
  if (condition) console.log(`  ✓ ${name}`);
  else {
    const tail = detail === undefined ? '' : ` → ${JSON.stringify(detail)}`;
    failures.push(`${name}${tail}`);
    console.error(`  ✗ ${name}${tail}`);
  }
}
const has = (value, part) => String(value ?? '').includes(part);

function main() {
  ensureMedia();
  const { data, shot } = run();
  if (data.error) throw new Error(`${data.error}（${JSON.stringify(data)}）`);
  if (process.env.KIKUSUB_VERIFY_DEBUG) console.error(JSON.stringify(data, null, 2));

  console.log('\n[撤销历史面板]');
  check('点顶栏「撤销历史」按钮，面板打开且列表非空', data.panelOpened === true, data.items?.length);
  check('打开时确实发出了 GET /api/cues/history', data.getOnOpen === true, data.calls);
  check('计数不是 0/50', has(data.counter, '/50') && !has(data.counter, '0/50'), data.counter);
  check('列表至少 2 行（起始状态 + 种子那一步）', (data.items?.length ?? 0) >= 2, data.items?.length);
  check(
    '最新一步是「替换全部字幕」且标成当前',
    has(data.items?.[0]?.label, '替换全部字幕') && data.items?.[0]?.current === true,
    data.items?.[0],
  );
  check('最早一步是「起始状态」', has(data.oldestLabel, '起始状态'), data.oldestLabel);

  check('点最早一步后核对表回到空表', data.afterJumpRows === 0, data.afterJumpRows);
  check('跳转发出了 POST /api/cues/history/jump', data.jumpPosted === true);
  check('跳转后当前行是「起始状态」', has(data.currentAfterJump, '起始状态'), data.currentAfterJump);

  check('再点最新一步后字幕回来', data.afterRestoreRows === CUES.length, data.afterRestoreRows);
  check(
    '字幕文本与种子一致',
    data.lineAfterRestore === CUES[0].text,
    data.lineAfterRestore,
  );

  check('点面板外能关掉', data.closed === true);
  check('收尾面板仍能打开（截图取证态）', data.finalPanel === true);

  console.log(`\n截图：${shot}`);
  if (failures.length) {
    console.error(`\n${failures.length} 项断言失败：`);
    for (const item of failures) console.error(`  - ${item}`);
    process.exitCode = 1;
  } else {
    console.log('全部断言通过。');
  }
}

main();
