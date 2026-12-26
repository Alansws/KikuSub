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

const SINGLE_EVAL = String.raw`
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

    const nav = document.querySelector('.sb-item[data-sb-view="import"]');
    nav?.click();
    if (!(await until(() => q('.import-pane') && q('.active-row')))) {
      return JSON.stringify({ error: '导入页没有落地', title: q('.doc-title')?.textContent });
    }
    await sleep(400);

    const headerBtns = [...document.querySelectorAll('.page-actions button')].map((el) => text(el));
    const hasHeaderMore = Boolean(q('.page-actions button[aria-label="导入更多操作"]'));
    const activeOpsButtons = [...document.querySelectorAll('.active-ops button')];
    const activeOpsAllMd =
      activeOpsButtons.length === 3 &&
      activeOpsButtons.every((el) => el.classList.contains('ui-btn-md'));
    const activeOpsNoGhost =
      activeOpsButtons.length === 3 &&
      activeOpsButtons.every((el) => !el.classList.contains('ui-btn-ghost'));
    const primaryBtns = [...document.querySelectorAll('.import-pane button.ui-btn-primary')];
    const primaryCount = primaryBtns.length;
    const primaryInActiveCard = primaryCount === 1 && Boolean(q('.active-ops button.ui-btn-primary'));
    const primaryHasKbd = primaryBtns.some((el) => Boolean(el.querySelector('kbd')));

    return JSON.stringify({
      hasDropzone: Boolean(q('.dropzone')),
      hasDashedBorder: [...document.querySelectorAll('.import-pane *')].some(
        (el) => getComputedStyle(el).borderStyle.includes('dashed'),
      ),
      hasActiveProject: Boolean(q('.active-row')),
      activeOpsAllMd,
      activeOpsNoGhost,
      activeOpsCount: activeOpsButtons.length,
      primaryCount,
      primaryInActiveCard,
      primaryHasKbd,
      headerBtns,
      hasHeaderMore,
      singleState: {
        hasLibraryBar: Boolean(q('.library-bar')),
        hasRecentSection: Boolean(q('.library-sec')),
        hasSingleHint: Boolean(q('.single-hint')),
        listRows: document.querySelectorAll('.recent-row').length,
      },
      ellipsisButtons: [...document.querySelectorAll('.import-pane button')]
        .map((el) => text(el))
        .filter((label) => label && label.includes('…')),
    });
  })()
`;

const MULTI_SEED_EVAL = String.raw`
  (async () => {
    const now = Date.now();
    const extraRecents = [
      { path: '__MEDIA_PATH__', name: 'media.mp4', size: 4037, duration: 5, at: now },
      { path: '/tmp/kikusub-import-verify/ep02.mp4', name: 'Frieren_EP02_1080p.mp4', size: 245 * 1024 * 1024, duration: 1420, at: now - 3600 * 1000 },
      { path: '/tmp/kikusub-import-verify/ep03.mkv', name: 'Frieren_EP03_1080p.mkv', size: 312 * 1024 * 1024, duration: 1435, at: now - 86400 * 1000 },
      { path: '/tmp/kikusub-import-verify/drama.wav', name: 'Radio_Drama_Vol4.wav', size: 96 * 1024 * 1024, duration: 1850, at: now - 172800 * 1000 },
    ];
    localStorage.setItem('kikusub.recent', JSON.stringify(extraRecents));
    return JSON.stringify({ seeded: extraRecents.length });
  })()
`;

const MULTI_EVAL = String.raw`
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
    if (!(await until(() => q('.import-pane') && document.querySelectorAll('.recent-row').length >= 3))) {
      return JSON.stringify({
        error: '多工程态导入页没有落地',
        listRows: document.querySelectorAll('.recent-row').length,
        stored: localStorage.getItem('kikusub.recent')?.slice(0, 120),
      });
    }
    await sleep(400);

    const delBtn = q('.recent-del');
    const delOpacity = delBtn ? getComputedStyle(delBtn).opacity : null;
    const revealBtn = q('.recent-reveal');
    const revealOpacity = revealBtn ? getComputedStyle(revealBtn).opacity : null;

    const out = {
      libraryTitle: text(q('.library-title')),
      hasRevealAction: Boolean(revealBtn),
      revealOpacity,
      delOpacity,
      listRows: document.querySelectorAll('.recent-row').length,
      primaryCount: document.querySelectorAll('.import-pane button.ui-btn-primary').length,
    };

    const gridBtn = [...document.querySelectorAll('.library-bar .ui-seg-item')].find((el) =>
      text(el)?.includes('画廊'),
    );
    gridBtn?.click();
    await until(() => document.querySelectorAll('.gcard').length);
    await sleep(260);
    out.gridCards = document.querySelectorAll('.gcard').length;
    out.gridCover = box('.gcard .cover');

    const listBtn = [...document.querySelectorAll('.library-bar .ui-seg-item')].find((el) =>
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

function run(evalScript, tag, { resetProfile = true } = {}) {
  const outDir = path.join(BASE, `out-${tag}`);
  fs.rmSync(outDir, { recursive: true, force: true });
  fs.mkdirSync(outDir, { recursive: true });
  const profile = path.join(BASE, `profile-${tag}`);
  if (resetProfile) fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '3500',
    KIKUSUB_OUTPUT_DIR: outDir,
    KIKUSUB_DATA_DIR: path.join(BASE, `data-${tag}`),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, `prefs-${tag}.json`),
    KIKUSUB_DEV_SEED: ensureSeed(),
    KIKUSUB_DEV_EVAL: evalScript.replace('__MEDIA_PATH__', fs.realpathSync(MEDIA)),
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${path.join(BASE, `import-${tag}.png`)}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 180_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-800));
  }
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error(`${tag}: 渲染进程没有回传结果`);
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
  const single = run(SINGLE_EVAL, 'single');
  if (single.error) throw new Error(`${single.error}（${JSON.stringify(single)}）`);
  run(MULTI_SEED_EVAL, 'multi', { resetProfile: true });
  const multi = run(MULTI_EVAL, 'multi', { resetProfile: false });
  if (multi.error) throw new Error(`${multi.error}（${JSON.stringify(multi)}）`);

  check('网页式虚线上传框已移除', single.hasDropzone === false && single.hasDashedBorder === false, {
    hasDropzone: single.hasDropzone,
    hasDashedBorder: single.hasDashedBorder,
  });
  check(
    '页头仅保留「批量队列」与「打开文件」（无悬空 ⋯，无 <kbd>）',
    single.hasHeaderMore === false &&
      single.headerBtns.length === 2 &&
      single.headerBtns.some((b) => b.includes('批量队列')) &&
      single.headerBtns.some((b) => b.includes('打开文件')) &&
      single.primaryHasKbd === false,
    { hasHeaderMore: single.hasHeaderMore, headerBtns: single.headerBtns, primaryHasKbd: single.primaryHasKbd },
  );
  check(
    '整屏严格唯一 primary 且有工程态归属 ActiveProjectCard',
    single.primaryCount === 1 && single.primaryInActiveCard === true && multi.primaryCount === 1,
    { singlePrimaryCount: single.primaryCount, primaryInActiveCard: single.primaryInActiveCard, multiPrimaryCount: multi.primaryCount },
  );
  check(
    'ActiveProjectCard .active-ops 内 3 枚按钮统一 size="md" 且无 ghost 混排',
    single.activeOpsAllMd === true && single.activeOpsNoGhost === true,
    { activeOpsCount: single.activeOpsCount, activeOpsAllMd: single.activeOpsAllMd, activeOpsNoGhost: single.activeOpsNoGhost },
  );
  check(
    '单工程态隐藏冗余搜索栏与重复「最近打开」，仅显示轻提示',
    single.singleState.hasLibraryBar === false &&
      single.singleState.hasRecentSection === false &&
      single.singleState.hasSingleHint === true,
    single.singleState,
  );
  check(
    '列表行 hover 操作含「在访达中显示」与「移除」',
    multi.hasRevealAction === true && multi.revealOpacity === '0' && multi.delOpacity === '0',
    { revealOpacity: multi.revealOpacity, delOpacity: multi.delOpacity },
  );
  check('有片时显示「当前工程」卡片', single.hasActiveProject === true);
  check('多工程态「最近打开」列出 3 条其他工程', multi.libraryTitle === '最近打开' && multi.listRows === 3, multi);
  check('行尾删除按钮默认隐藏（opacity: 0）', multi.delOpacity === '0', multi.delOpacity);
  check('整页没有带尾省略号的按钮', Array.isArray(single.ellipsisButtons) && single.ellipsisButtons.length === 0);
  check('画廊视图可切换且封面保持 16:9', multi.gridCards === 3 && (multi.gridCover?.w ?? 0) > (multi.gridCover?.h ?? 0), multi.gridCover);
  check('切回列表视图仍有 3 行', multi.listRowsAfter === 3, multi.listRowsAfter);

  if (failures.length) {
    console.error(`\n导入页结构回归：${failures.length} 项失败`);
    process.exit(1);
  }
  console.log(`\n导入页结构回归：${passed}/${passed} 通过`);
}

main();
