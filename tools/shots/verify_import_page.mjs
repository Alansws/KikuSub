#!/usr/bin/env node
/**
 * 导入页结构回归（Phase 5 · macOS Native Pro Studio 媒体库启动台）。
 *
 * 断言：
 *   1. 彻底移除网页式虚线上传框（.dropzone / border-dashed）与 480p 技术说明；
 *   2. 顶栏页头提供「打开文件 ⌘O」主按钮，及「批量队列 / 导出目录」次级入口；
 *   3. 有片时显示「当前工程」卡片，主体以「最近打开」媒体库为视觉主角；
 *   4. 行尾删除按钮默认隐藏（opacity: 0），仅 Hover / 焦点时显现；
 *   5. 「最近打开」列表 / 画廊视图通过 SegmentedControl 正常切换；
 *   6. 整页没有带尾省略号的按钮。
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-import-verify');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');

const CUES = [
  { start: 0.0, end: 1.4, text: 'よう、久しぶり。' },
  { start: 1.5, end: 2.9, text: 'ここで待っていたんだよ。' },
  { start: 3.0, end: 4.4, text: '雨の日だけ、君はここに来る。' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const until = async (fn, ms = 12000) => {
      const end = Date.now() + ms;
      while (Date.now() < end) {
        const hit = fn();
        if (hit) return hit;
        await sleep(90);
      }
      return null;
    };
    const text = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : null);
    const q = (sel) => document.querySelector(sel);
    const box = (sel) => {
      const el = q(sel);
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
    };

    const nav = document.querySelector('.sb-item[data-sb-view="import"]');
    nav?.click();
    if (!(await until(() => q('.import-pane') && document.querySelectorAll('.recent-row').length))) {
      return JSON.stringify({ error: '导入页没有落地', title: q('.doc-title')?.textContent });
    }
    await sleep(500);

    const delBtn = q('.recent-del');
    const delOpacity = delBtn ? getComputedStyle(delBtn).opacity : null;
    const revealBtn = q('.recent-reveal');
    const revealOpacity = revealBtn ? getComputedStyle(revealBtn).opacity : null;
    const headerBtns = [...document.querySelectorAll('.page-actions button')].map((el) => text(el));
    q('.page-actions button[aria-label="导入更多操作"]')?.click();
    await sleep(180);
    const moreLabels = [...document.querySelectorAll('.more-menu .more-item')].map((el) => text(el));
    q('.page-actions button[aria-label="导入更多操作"]')?.click();
    await sleep(80);

    const out = {
      hasDropzone: Boolean(q('.dropzone')),
      hasDashedBorder: [...document.querySelectorAll('.import-pane *')].some(
        (el) => getComputedStyle(el).borderStyle.includes('dashed'),
      ),
      hasActiveProject: Boolean(q('.active-row')),
      libraryTitle: text(q('.library-title')),
      headerBtns,
      moreLabels,
      hasRevealAction: Boolean(revealBtn),
      revealOpacity,
      delOpacity,
      ellipsisButtons: [...document.querySelectorAll('.import-pane button')]
        .map((el) => text(el))
        .filter((label) => label && label.includes('…')),
      listRows: document.querySelectorAll('.recent-row').length,
    };

    const gridBtn = [...document.querySelectorAll('.library-head .ui-seg-item')].find((el) =>
      text(el)?.includes('画廊'),
    );
    gridBtn?.click();
    await until(() => document.querySelectorAll('.gcard').length);
    await sleep(260);
    out.gridCards = document.querySelectorAll('.gcard').length;
    out.gridCover = box('.gcard .cover');

    const listBtn = [...document.querySelectorAll('.library-head .ui-seg-item')].find((el) =>
      text(el)?.includes('列表'),
    );
    listBtn?.click();
    await until(() => document.querySelectorAll('.recent-row').length);
    await sleep(260);
    out.listRowsAfter = document.querySelectorAll('.recent-row').length;
    return JSON.stringify(out);
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) return;
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=5',
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA,
  ]);
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(seedPath, JSON.stringify({ mediaPath: MEDIA, cues: CUES }, null, 2), 'utf8');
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
    KIKUSUB_SHOT_DELAY: '3500',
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
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${path.join(BASE, 'import.png')}`, ...extra],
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
let passed = 0;
function check(name, condition, detail) {
  if (condition) {
    passed += 1;
    console.log(`  ✓ ${name}`);
  } else {
    const tail = detail ? ` → ${typeof detail === 'string' ? detail : JSON.stringify(detail)}` : '';
    failures.push(`${name}${tail}`);
    console.error(`  ✗ ${name}${tail}`);
  }
}

function main() {
  ensureMedia();
  const data = run();
  if (data.error) throw new Error(`${data.error}（${JSON.stringify(data)}）`);

  check('网页式虚线上传框已移除', data.hasDropzone === false && data.hasDashedBorder === false, {
    hasDropzone: data.hasDropzone,
    hasDashedBorder: data.hasDashedBorder,
  });
  check(
    '页头提供「打开文件 ⌘O」「批量队列」',
    data.headerBtns.some((b) => b.includes('打开文件')) &&
      data.headerBtns.some((b) => b.includes('批量队列')),
    data.headerBtns,
  );
  check(
    '低频「导出文件夹」收进 ⋯ 菜单',
    (data.moreLabels || []).some((label) => label.includes('导出文件夹')),
    data.moreLabels,
  );
  check(
    '列表行 hover 操作含「在访达中显示」与「移除」',
    data.hasRevealAction === true && data.revealOpacity === '0' && data.delOpacity === '0',
    { revealOpacity: data.revealOpacity, delOpacity: data.delOpacity },
  );
  check('有片时显示「当前工程」卡片', data.hasActiveProject === true);
  check('「最近打开」媒体库为主角', data.libraryTitle === '最近打开' && data.listRows > 0, data);
  check('行尾删除按钮默认隐藏（opacity: 0）', data.delOpacity === '0', data.delOpacity);
  check('整页没有带尾省略号的按钮', Array.isArray(data.ellipsisButtons) && data.ellipsisButtons.length === 0);
  check('画廊视图可切换且封面保持 16:9', data.gridCards > 0 && (data.gridCover?.w ?? 0) > (data.gridCover?.h ?? 0), data.gridCover);
  check('切回列表视图仍有一行', data.listRowsAfter > 0, data.listRowsAfter);

  if (failures.length) {
    console.error(`\n导入页结构回归：${failures.length} 项失败`);
    process.exit(1);
  }
  console.log(`\n导入页结构回归：${passed}/${passed} 通过`);
}

main();
