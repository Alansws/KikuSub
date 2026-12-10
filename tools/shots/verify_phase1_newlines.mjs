#!/usr/bin/env node
/**
 * Phase 1（字幕单条硬换行四道防线）无窗口界面验收脚本。
 *
 * 断言真实渲染链路：
 *   1. 清理标点浮层：检测到 3 条含换行（其中 1 条 >7s 提示卡），默认不勾选合并；
 *   2. 勾选「合并为单行」后自动出现「跳过 >7s 提示卡（1）」且默认勾选：
 *      预览仅命中 2 条口语（双轨共 4 条），`↵` 被标红；
 *   3. 应用后双轨 2 条口语合为单行、>7s 视觉卡保持多行、零 stale，一次 ⌘Z 同步撤回；
 *   4. 重排页打开粘贴弹窗，「折叠句内换行」复选框默认勾选，粘贴含换行的 SRT 后
 *      口语单条自动合为单行，>7s 提示卡保持原换行。
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-phase1-newlines');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');

const CUES = [
  { start: 0.14, end: 10.39, text: '作品タイトル\nバイノーラル録音' },
  { start: 11.0, end: 14.0, text: '脳みそが気持ちいいこと\n求め出してる' },
  { start: 14.5, end: 17.0, text: 'Thank you\nまたね' },
  { start: 17.5, end: 19.0, text: 'そのまま単行' },
];

const ZH = [
  '作品标题\n双声道录音',
  '我要让你\n变得更舒服哦',
  'Thank you\n回见',
  '正常单行',
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const until = async (fn, ms = 10000) => {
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
    const srcLine = (i) => text(rows()[i]?.querySelector('.c-text > .line:not(.sub)'));
    const subLine = (i) => text(rows()[i]?.querySelector('.c-text > .line.sub'));
    const stats = () => [...document.querySelectorAll('.pp-stat')].map((row) => text(row));
    const previews = () =>
      [...document.querySelectorAll('.pp-line')].map((line) => ({
        before: text(line.querySelector('.pp-old')),
        after: text(line.querySelector('.pp-new')),
        hit: [...line.querySelectorAll('.pp-old .del')].map((s) => s.textContent).join(''),
      }));

    if (!(await until(() => rows().length >= 4 && document.querySelector('.line.sub')))) {
      return JSON.stringify({ error: '种子未加载', rows: rows().length });
    }
    await sleep(300);

    document.querySelector('[data-punct-trigger]').click();
    await sleep(250);

    const out = {};
    out.badgeBefore = text(document.querySelector('.pp-badge'));
    const flattenBox = () => document.querySelector('.pp-check-row input[type="checkbox"]');
    out.flattenInitial = Boolean(flattenBox()?.checked);

    // 勾选「合并为单行」
    flattenBox().click();
    await sleep(250);
    const boxes = [...document.querySelectorAll('.pp-check-row input[type="checkbox"]')];
    out.skipLongVisible = boxes.length === 2;
    out.skipLongChecked = Boolean(boxes[1]?.checked);
    out.skipLongText = text(document.querySelector('.pp-chk-sub'));
    out.statsChecked = stats();
    out.previewsChecked = previews();

    // 应用清理
    document.querySelector('.pp-foot button.ui-btn-primary, .pp-foot button.primary').click();
    await until(() => (text(document.querySelector('.toast')) ?? '').includes('已清理'));
    await sleep(700);
    out.afterApply = {
      src0: srcLine(0),
      src1: srcLine(1),
      src2: srcLine(2),
      sub0: subLine(0),
      sub1: subLine(1),
      sub2: subLine(2),
      staleRows: document.querySelectorAll('.row .line.sub.stale').length,
    };

    // 一步撤回
    const undo = [...document.querySelectorAll('button')].find((b) =>
      (b.getAttribute('title') ?? '').startsWith('撤回：'),
    );
    undo?.click();
    await sleep(800);
    out.afterUndo = {
      src1: srcLine(1),
      sub1: subLine(1),
    };

    // 重排页粘贴弹窗：检查「折叠句内换行」默认勾选且解析时自动合行
    const navReshape = [...document.querySelectorAll('.nav button, nav button, aside button')].find(
      (b) => (b.textContent ?? '').includes('重排润色'),
    );
    navReshape?.click();
    await sleep(400);
    const pasteBtn = [...document.querySelectorAll('button')].find((b) =>
      (b.textContent ?? '').trim() === '粘贴结果',
    );
    pasteBtn?.click();
    await sleep(300);
    const sheetChecks = [...document.querySelectorAll('.paste-foot-left input[type="checkbox"]')];
    out.reshapeFlattenVisible = sheetChecks.length >= 1;
    out.reshapeFlattenDefault = Boolean(sheetChecks[0]?.checked);
    const box = document.querySelector('.paste-box');
    const setVal = (el, val) => {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
      setter.call(el, val);
      el.dispatchEvent(new Event('input', { bubbles: true }));
    };
    if (box) {
      const nl = String.fromCharCode(10);
      setVal(
        box,
        [
          '1',
          '00:00:00,140 --> 00:00:10,390',
          '作品タイトル',
          'バイノーラル録音',
          '',
          '2',
          '00:00:11,000 --> 00:00:14,000',
          '脳みそが気持ちいいこと',
          '求め出してる',
        ].join(nl),
      );
      await sleep(150);
      const parseBtn = [...document.querySelectorAll('.paste-foot-actions button')].find((b) =>
        (b.textContent ?? '').includes('解析'),
      );
      parseBtn?.click();
      await until(
        () => document.body.textContent.includes('脳みそが気持ちいいこと求め出してる'),
        6000,
      );
      out.reshapeParsedBody = document.body.textContent.includes('脳みそが気持ちいいこと求め出してる');
      out.reshapeToast = text(document.querySelector('.toast'));
    }

    // 回到核对台并展开清理标点浮层（勾选态）供截图取证
    const navReview = [...document.querySelectorAll('.nav button, nav button, aside button')].find(
      (b) => (b.textContent ?? '').includes('核对台'),
    );
    navReview?.click();
    await sleep(400);
    document.querySelector('[data-punct-trigger]')?.click();
    await sleep(400);
    return JSON.stringify(out);
  })()
`;

function ensureMedia() {
  if (fs.existsSync(MEDIA)) return;
  fs.mkdirSync(BASE, { recursive: true });
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=20',
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA,
  ]);
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify(
      {
        mediaPath: MEDIA,
        cues: CUES,
        translations: { lang: 'zh-Hans', texts: ZH },
        qaOpen: false,
      },
      null,
      2,
    ),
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
    KIKUSUB_DEV_EVAL: EVAL,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      [
        'electron',
        '.',
        `--user-data-dir=${profile}`,
        `--screenshot=${path.join(BASE, 'phase1-newlines.png')}`,
        ...extra,
      ],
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
    failures.push(`${name}${detail ? ` → ${JSON.stringify(detail)}` : ''}`);
    console.error(`  ✗ ${name}${detail ? ` → ${JSON.stringify(detail)}` : ''}`);
  }
}

function main() {
  ensureMedia();
  const data = run();
  if (data.error) throw new Error(`${data.error} (${JSON.stringify(data)})`);

  check('浮层徽标检测到 3 条含换行字幕', data.badgeBefore === '3', data.badgeBefore);
  check('合并为单行默认关闭', data.flattenInitial === false);
  check('勾选后出现「跳过 >7s 提示卡（1）」且默认勾选', data.skipLongVisible && data.skipLongChecked && (data.skipLongText ?? '').includes('（1）'), data);
  check('原文统计：2 条会改且含「换行 2 处」', (data.statsChecked?.[0] ?? '').includes('2 条原文') && (data.statsChecked?.[0] ?? '').includes('换行 2 处'), data.statsChecked);
  check('译文统计：2 条会改且含「换行 2 处」', (data.statsChecked?.[1] ?? '').includes('2 条译文') && (data.statsChecked?.[1] ?? '').includes('换行 2 处'), data.statsChecked);
  check('预览将句内换行标红为 ↵', (data.previewsChecked ?? []).some((p) => p.hit.includes('↵')), data.previewsChecked);
  check('应用后口语双轨合为单行，>7s 提示卡保持原样，且零 stale',
    data.afterApply?.src1 === '脳みそが気持ちいいこと求め出してる' &&
    data.afterApply?.src2 === 'Thank you またね' &&
    data.afterApply?.sub1 === '我要让你变得更舒服哦' &&
    data.afterApply?.sub2 === 'Thank you 回见' &&
    (data.afterApply?.src0 ?? '').includes(' / ') &&
    (data.afterApply?.sub0 ?? '').includes(' / ') &&
    data.afterApply?.staleRows === 0,
    data.afterApply,
  );
  check('一次撤回两轨一起回到含换行原态',
    (data.afterUndo?.src1 ?? '').includes(' / ') && (data.afterUndo?.sub1 ?? '').includes(' / '),
    data.afterUndo,
  );
  check('重排粘贴弹窗「折叠句内换行」默认勾选', data.reshapeFlattenVisible && data.reshapeFlattenDefault, data);
  check('重排粘贴解析自动折叠口语为单行并给出提示', data.reshapeParsedBody === true && (data.reshapeToast ?? '').includes('已合为单行 1 条'), data);

  const shot = path.join(BASE, 'phase1-newlines.png');
  if (fs.existsSync(shot)) console.log(`\n截图：${shot}`);
  if (failures.length) {
    console.error(`\n${failures.length} 项失败`);
    process.exit(1);
  }
  console.log('\n全部通过');
}

main();
