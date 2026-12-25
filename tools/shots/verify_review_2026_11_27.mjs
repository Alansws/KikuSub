#!/usr/bin/env node
/**
 * 2026-11-27 四项体验 + 两项新功能的无窗口回归。
 *
 * 覆盖：
 *   1. 时间轴体检（CPS / 闪轴 / 死轴 / 碰撞 / 极短间隙）在「质检待核」面板里的开关、
 *      计数、定位与一键贴齐（一步 ⌘Z）；
 *   2. 校对断点：⌘B 标记 / 推进、表格行蓝铅笔线、波形刻度小记号、⇧⌘B 跳回、
 *      ⌘Z 退到上一处、导入页「最近打开」上的续接摘要；
 *   3. 中文标点清理：句首省略号 / 句尾破折号 / 句中逗号 → 双全角空格，⌘Z 一步撤回；
 *   4. 「监看代理」胶囊在 Finder 里定位当前文件（桥被替换成记录器，不真的开 Finder）、
 *      解除「不许选原片」后的自选监看与回到自动选择；
 *   5. 波形 ⌘ 多选右键的「合并」（不再需要回表格重选）；
 *   6. 波形拖动的相邻防碰撞（左右端 / 整体平移，拖动中与落盘时间一致）。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），桌面上不出现。
 * 用法：
 *   node tools/shots/verify_review_2026_11_27.mjs
 *   node tools/shots/verify_review_2026_11_27.mjs --theme dark
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const THEME_ARG = (() => {
  const index = process.argv.indexOf('--theme');
  return index >= 0 ? String(process.argv[index + 1] || 'light') : '';
})();
const SUFFIX = THEME_ARG ? `-${THEME_ARG}` : '';
const BASE = path.join(os.tmpdir(), 'kikusub-review-2026-11-27');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const MONITOR = path.join(BASE, 'monitor.mp4');
const SHOT = path.join(BASE, `review-features${SUFFIX}.png`);

const DURATION = 15;

/** 6 条字幕，刻意做出 5 类问题；同时给拖动测试留出干净的邻居。 */
const CUES = [
  { start: 0.5, end: 0.9, text: '吸って' }, // 闪轴 0.4s
  { start: 1.2, end: 2.6, text: 'もう一回お願いします本当にありがとう' }, // 16 字 / 1.4s = 11.4 cps（> 日文 10）
  { start: 3.0, end: 4.0, text: '字幕' }, // 与下一条差 40ms
  { start: 4.04, end: 5.4, text: '次の字幕' },
  { start: 5.6, end: 13.0, text: 'ずっと出たまま' }, // 死轴 7.4s
  { start: 12.8, end: 14.8, text: '重なる後' }, // 与前一条重叠 200ms
];

const TRANSLATIONS = [
  '吸进去',
  '来，乖乖把手指含进嘴里',
  '…就让你慢下来',
  '回来——',
  '一直挂着',
  '重叠的后一句',
];

const EVAL = String.raw`
  (async () => {
    THEME_PREFIX
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 12000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(60);
      }
      return null;
    };
    const rows = () => [...document.querySelectorAll('.row')];
    const rowAt = (i) => document.querySelector('.row[data-i="' + i + '"]');
    const rowTimes = () =>
      rows().map((row) => ({
        i: row.dataset.i,
        start: row.querySelectorAll('.c-t')[0]?.textContent.trim() ?? '',
        end: row.querySelectorAll('.c-t')[1]?.textContent.trim() ?? '',
        text: row.querySelector('.c-text')?.textContent.trim() ?? '',
        sub: row.querySelector('.line.sub')?.textContent.trim() ?? '',
        bookmark: row.classList.contains('bookmark'),
        selected: row.classList.contains('row-sel'),
      }));
    const toastText = () => document.querySelector('.toast')?.textContent.trim() ?? '';
    const timeText = () => document.querySelector('.tp-time')?.textContent.trim() ?? '';
    const timeValue = () => {
      const parts = timeText().split(':').map(Number);
      return parts.length === 3 ? parts[0] * 3600 + parts[1] * 60 + parts[2] : 0;
    };
    const press = async (key, opts = {}) => {
      const target = document.activeElement ?? window;
      target.dispatchEvent(
        new KeyboardEvent('keydown', {
          key,
          code: opts.code ?? '',
          metaKey: Boolean(opts.meta),
          shiftKey: Boolean(opts.shift),
          bubbles: true,
          cancelable: true,
        }),
      );
      await sleep(opts.wait ?? 220);
    };
    const undo = async () => {
      await press('z', { meta: true, code: 'KeyZ' });
      await sleep(420);
    };
    const wave = () => document.querySelector('.wave-wrap');
    const rect = () => wave().getBoundingClientRect();
    const xOf = (t) => rect().left + (t / DURATION) * rect().width;
    const seek = async (t) => {
      const base = { bubbles: true, clientY: rect().top + 40, pointerId: 3, button: 0, pointerType: 'mouse' };
      wave().dispatchEvent(new PointerEvent('pointerdown', { ...base, clientX: xOf(t) }));
      wave().dispatchEvent(new PointerEvent('pointerup', { ...base, clientX: xOf(t) }));
      await sleep(240);
    };
    const laneBase = () => ({
      bubbles: true,
      clientY: rect().bottom - 10,
      pointerId: 5,
      button: 0,
      pointerType: 'mouse',
    });
    const metaClickLane = async (t) => {
      const base = laneBase();
      wave().dispatchEvent(
        new PointerEvent('pointerdown', { ...base, clientX: xOf(t), metaKey: true }),
      );
      wave().dispatchEvent(
        new PointerEvent('pointerup', { ...base, clientX: xOf(t), metaKey: true }),
      );
      await sleep(180);
    };
    /** 拖某个端点 / 整块；返回拖动中读数与松手后的读数（用于「画面 == 落盘」）。 */
    const drag = async (edge, fromT, toT) => {
      const base = laneBase();
      // 端点命中区 6px：离边缘 4px 落点，既在抓手里，又不会碰到邻块 ±1px 的容差
      const startX = edge === 'l' ? xOf(fromT) + 4 : edge === 'r' ? xOf(fromT) - 4 : xOf(fromT);
      const endX = xOf(toT);
      wave().dispatchEvent(new PointerEvent('pointerdown', { ...base, clientX: startX }));
      await sleep(80);
      wave().dispatchEvent(new PointerEvent('pointermove', { ...base, clientX: endX }));
      await sleep(120);
      const during = rowTimes();
      const cursor = wave().style.cursor;
      const tip = document.querySelector('.cue-tip')?.textContent ?? '';
      wave().dispatchEvent(new PointerEvent('pointerup', { ...base, clientX: endX }));
      await sleep(700);
      return { during, after: rowTimes(), cursor, tip };
    };
    const contextAt = async (t) => {
      wave().dispatchEvent(
        new MouseEvent('contextmenu', {
          bubbles: true,
          cancelable: true,
          clientX: xOf(t),
          clientY: rect().bottom - 10,
        }),
      );
      await sleep(240);
    };
    const menuTexts = () =>
      [...document.querySelectorAll('.ctx-menu .ctx-item')].map((n) => n.textContent.trim());
    const clickMenuText = async (substr) => {
      const item = [...document.querySelectorAll('.ctx-menu .ctx-item')].find((n) =>
        n.textContent.includes(substr),
      );
      item?.click();
      await sleep(700);
      return Boolean(item);
    };

    await waitFor(() => rows().length === 6 && document.querySelector('video'));
    await sleep(500);
    // 全片视图：后面的像素 ↔ 时间换算都按 0..DURATION 算
    [...document.querySelectorAll('.mini-text')].find((n) => n.textContent.trim() === '全景')?.click();
    await sleep(300);

    // ---------- 0. 桥替换：Finder 定位改成记录器（不真的开 Finder） ----------
    let bridgeStub = false;
    const revealCalls = [];
    const bridgeDesc = Object.getOwnPropertyDescriptor(window, 'kikusub');
    try {
      const original = window.kikusub;
      const proxy = { ...original };
      proxy.pickMedia = async () => MONITOR_PATH;
      proxy.revealInFinder = async (target) => {
        revealCalls.push(target);
      };
      Object.defineProperty(window, 'kikusub', { configurable: true, value: proxy });
      bridgeStub =
        window.kikusub.revealInFinder !== original.revealInFinder &&
        window.kikusub.pickMedia !== original.pickMedia;
    } catch (err) {
      bridgeStub = false;
    }

    // ---------- 1. 时间轴体检 ----------
    await press('K', { code: 'KeyK', meta: true, shift: true });
    await waitFor(() => document.querySelector('.source-tabs'));
    const sourceTabs = [...document.querySelectorAll('.source-tabs button')];
    sourceTabs[1]?.click();
    await sleep(400);
    const tqaCount = document.querySelectorAll('.tqa .item').length;
    const filters = [...document.querySelectorAll('.tqa .filters button')].map((n) => n.textContent.trim());
    const kindTexts = [...document.querySelectorAll('.tqa .item .kind')].map((n) => n.textContent.trim());
    const detailTexts = [...document.querySelectorAll('.tqa .item .detail')].map((n) => n.textContent.trim());

    // 只看「碰撞间隙」→ 点第一条定位
    [...document.querySelectorAll('.tqa .filters button')].find((n) => n.textContent.includes('碰撞'))?.click();
    await sleep(200);
    const onlyCollide = [...document.querySelectorAll('.tqa .item .kind')].map((n) => n.textContent.trim());
    document.querySelector('.tqa .item .main')?.click();
    await sleep(400);
    const locatedRow = rowTimes().findIndex((row) => row.selected);

    // 回到全部，先测试「一键对齐全部」同时消除间隙与碰撞，再 ⌘Z 撤回
    [...document.querySelectorAll('.tqa .filters button')].find((n) => n.textContent.includes('全部'))?.click();
    await sleep(200);
    const batchAlignBtn = [...document.querySelectorAll('.tqa .batch-bar button')].find((n) =>
      n.textContent.includes('一键对齐全部'),
    );
    batchAlignBtn?.click();
    await sleep(800);
    const afterBatchAlign = rowTimes();
    const afterBatchCollideCount = [...document.querySelectorAll('.tqa .item .kind')].filter((n) =>
      /碰|隙/.test(n.textContent || ''),
    ).length;
    await undo();
    const afterBatchUndo = rowTimes();

    const gapItem = [...document.querySelectorAll('.tqa .item')].find((n) =>
      n.textContent.includes('间隙过短'),
    );
    gapItem?.querySelector('button.act')?.click();
    await sleep(800);
    const afterGapFix = rowTimes();
    await undo();
    const afterGapUndo = rowTimes();

    // ---------- 2. 校对断点 ----------
    rowAt(1)?.click();
    await sleep(200);
    await press('b', { code: 'KeyB', meta: true });
    await sleep(600);
    const chip = document.querySelector('.bk-chip .bk-label')?.textContent.trim() ?? '';
    const bookmarkRows = rowTimes().filter((row) => row.bookmark).map((row) => row.i);
    const rulerTick = Boolean(document.querySelector('.bk-tick'));
    await seek(12.5);
    const beforeJump = timeValue();
    await press('B', { code: 'KeyB', meta: true, shift: true });
    await sleep(500);
    const afterJump = timeValue();
    // 再按一次 ⌘B：断点已经在这一句 → 推进到下一句
    await press('b', { code: 'KeyB', meta: true });
    await sleep(600);
    const chipAdvanced = document.querySelector('.bk-chip .bk-label')?.textContent.trim() ?? '';
    await undo();
    await sleep(400);
    const chipAfterUndo = document.querySelector('.bk-chip .bk-label')?.textContent.trim() ?? '';

    // 导入页「最近打开」上的续接摘要（读 localStorage 摘要）；
    // 点同一行重新打开 = 走一遍真实的「关掉软件再打开这部片」，断点应从边车恢复。
    document.querySelector('.sb-item[data-sb-view="import"]')?.click();
    await sleep(700);
    const resumeHint = document.querySelector('.recent .recent-resume')?.textContent.replace(/\s+/g, ' ').trim() ?? '';
    document.querySelector('.recent .recent-main')?.click();
    await waitFor(() => rows().length === 6 && document.querySelector('.bk-chip'));
    await sleep(500);
    const backInReview = rows().length;
    const chipAfterReopen = document.querySelector('.bk-chip .bk-label')?.textContent.trim() ?? '';

    // ---------- 3. 中文标点清理 ----------
    await press('L', { code: 'KeyL', meta: true, shift: true });
    await waitFor(() => document.querySelector('.pp-foot'));
    const trackButtons = [...document.querySelectorAll('.pp-seg')][0]?.querySelectorAll('button') ?? [];
    [...trackButtons].find((n) => n.textContent.trim() === '译文')?.click();
    await sleep(300);
    const punctPreview = document.querySelector('.pp-preview')?.textContent ?? '';
    document.querySelector('.pp-foot .btn.primary')?.click();
    await sleep(900);
    const afterPunct = rowTimes();
    await undo();
    await sleep(600);
    const afterPunctUndo = rowTimes();

    // ---------- 4. 监看文件：自选 / Finder / 回到自动 ----------
    document.querySelector('.more')?.click();
    await sleep(200);
    const monitorMenu = [...document.querySelectorAll('.more-menu .menu-item')].map((n) =>
      n.textContent.trim(),
    );
    let monitorLabel = document.querySelector('.proxy-state')?.textContent.trim() ?? '';
    let monitorTitle = document.querySelector('.proxy-state')?.getAttribute('title') ?? '';
    /** 点顶栏胶囊是否触发过访达定位（新契约：必须是 0，只读徽标不许有隐藏点击）。 */
    let capsuleRevealed = -1;
    let monitorMenu2 = [];
    let monitorLabel2 = '';
    const revealed = [];
    // 桥是 contextBridge 暴露的只读对象：换不掉就**绝不点**导入（会弹原生文件框，
    // 违反无窗口铁律）。这条链路的产品行为由 Python 接口测试守着。
    if (bridgeStub) {
      // 2026-12-12（问题三 B）：⋯ 菜单的四项收敛成一项「监看画面」，
      // 选文件 / 在访达中显示 / 回到自动监看都搬进了 MonitorSourcePanel（ModalSheet）。
      document.querySelector('.more')?.click();
      await sleep(200);
      [...document.querySelectorAll('.more-menu .menu-item')]
        .find((n) => n.textContent.includes('监看画面'))
        ?.click();
      await sleep(400);
      const sheetOpt = (text) =>
        [...document.querySelectorAll('.ui-sheet .ms-opt')].find((n) =>
          n.textContent.includes(text),
        );
      sheetOpt('自选视频')?.click();
      await sleep(1500);
      monitorLabel = document.querySelector('.proxy-state')?.textContent.trim() ?? '';
      monitorTitle = document.querySelector('.proxy-state')?.getAttribute('title') ?? '';
      // 面板还开着：先关掉再走后面的菜单动作（Esc 由 ModalSheet 自己吃）。
      document.querySelector('.ui-sheet-close')?.click();
      await sleep(250);
      // 2026-12（§1.2 方案 A）：顶栏 .proxy-state 已改成**纯只读 Badge**，
      // 「在访达中显示」搬到监看画面面板里。这里改为点面板按钮 —— 顺带守住
      // 「胶囊不再有隐藏点击」这条新契约（见下方 check）。
      capsuleRevealed = (() => {
        document.querySelector('.proxy-state')?.click();
        return revealCalls.length;
      })();
      document.querySelector('.more')?.click();
      await sleep(200);
      [...document.querySelectorAll('.more-menu .menu-item')]
        .find((n) => n.textContent.includes('监看画面'))
        ?.click();
      await sleep(400);
      [
        ...document.querySelectorAll('.ui-sheet .ms-actions button, .ui-sheet .ms-actions .ui-btn'),
      ]
        .find((n) => n.textContent.includes('在访达中显示'))
        ?.click();
      await sleep(400);
      revealed.push(...revealCalls);
      monitorMenu2 = [...document.querySelectorAll('.ui-sheet .ms-opt')].map((n) =>
        n.textContent.trim(),
      );
      [
        ...document.querySelectorAll('.ui-sheet .ms-actions button, .ui-sheet .ms-actions .ui-btn'),
      ]
        .find((n) => n.textContent.includes('回到自动监看'))
        ?.click();
      await sleep(1500);
      monitorLabel2 = document.querySelector('.proxy-state')?.textContent.trim() ?? '';
      document.querySelector('.ui-sheet-close')?.click();
      await sleep(250);
    } else {
      // 关掉还开着的「⋯」菜单，避免挡住后面的右键菜单。
      // 2026-12-10：菜单迁到 PopoverControl 之后透明 backdrop 已经删掉，
      // 关法是再点一次触发器（toggle）或按 Esc。
      document.querySelector('.more')?.click();
      await sleep(150);
    }

    // ---------- 5. 波形 ⌘ 多选右键合并 ----------
    // ⌘ 多选的基准是「当前句」：先点一行，保证两次 ⌘ 点得到连续的 3 条。
    rowAt(2)?.click();
    await sleep(250);
    await metaClickLane(3.5);
    await metaClickLane(4.6);
    await contextAt(3.5);
    const mergeMenu = menuTexts();
    const merged = await clickMenuText('合并');
    const afterMerge = rowTimes();
    await undo();
    await sleep(600);
    const afterMergeUndo = rowTimes();

    // ---------- 6. 拖动相邻防碰撞 ----------
    // 播放头 8px 抓取区优先于字幕块边缘（红线 6）：先把播放头挪到不挡手的位置。
    await seek(9.5);
    // cue 3（index 2）：右端拖到 4.6，应被 cue 4 的入点 4.04 挡住
    const dragRight = await drag('r', 4.0, 4.6);
    await sleep(400);
    // 左端拖到 2.0，应被 cue 2 的 out 点 2.6 挡住
    const dragLeft = await drag('l', 3.0, 2.0);
    await sleep(400);
    // cue 1（0.5–0.9）整体右移到 1.0：被 cue 2 的入点 1.2 挡住 → 0.8–1.2
    const dragMove = await drag('move', 0.7, 1.0);
    await sleep(400);
    await undo();
    await sleep(500);
    await undo();
    await sleep(500);
    await undo();
    await sleep(500);
    const afterDragUndo = rowTimes();

    // 截图前把译文再清一次（上面验过 ⌘Z 撤回），让「双全角空格」留在画面里。
    await press('L', { code: 'KeyL', meta: true, shift: true });
    await waitFor(() => document.querySelector('.pp-foot'));
    const trackButtons2 = [...document.querySelectorAll('.pp-seg')][0]?.querySelectorAll('button') ?? [];
    [...trackButtons2].find((n) => n.textContent.trim() === '译文')?.click();
    await sleep(250);
    document.querySelector('.pp-foot .btn.primary')?.click();
    await sleep(900);
    // 选中断点那一行：表格会滚过去，截图能看到蓝铅笔进度线 + 宽空格译文。
    rowAt(1)?.click();
    await sleep(400);
    // 注：不再把播放头挪走——那会把表格滚到播放头那一行，断点行反而出画。
    // 播放头正好压在断点上时旗标会盖住刻度小记号（两者同一位置，本就不需要两份）。
    // 切去导入页时停靠的质检面板会被关掉（属于核对屏），这里重新打开。
    await press('K', { code: 'KeyK', meta: true, shift: true });
    await waitFor(() => document.querySelector('.source-tabs'));
    const sourceTabs2 = [...document.querySelectorAll('.source-tabs button')];
    sourceTabs2[1]?.click();
    await sleep(600);
    const finalMark = rowTimes().filter((row) => row.bookmark).map((row) => row.i);
    const finalSub = rowTimes().find((row) => row.i === '1')?.sub ?? '';

    return JSON.stringify({
      theme: document.documentElement.dataset.theme || 'light',
      bridgeStub,
      bridgeDesc: bridgeDesc ? { configurable: bridgeDesc.configurable, writable: bridgeDesc.writable } : null,
      tqaCount, 
      filters,
      kindTexts,
      detailTexts,
      onlyCollide,
      locatedRow,
      afterBatchAlign,
      afterBatchCollideCount,
      afterBatchUndo,
      afterGapFix,
      afterGapUndo,
      chip,
      bookmarkRows,
      rulerTick,
      beforeJump,
      afterJump,
      chipAdvanced,
      chipAfterUndo,
      resumeHint,
      backInReview,
      chipAfterReopen,
      punctPreview,
      afterPunct,
      afterPunctUndo,
      monitorMenu,
      monitorLabel,
      monitorTitle,
      capsuleRevealed,
      revealed,
      monitorMenu2,
      monitorLabel2,
      mergeMenu,
      merged,
      afterMerge,
      afterMergeUndo,
      dragRight,
      dragLeft,
      dragMove,
      afterDragUndo,
      finalMark,
      finalSub,
      toast: toastText(),
      shotPath: SHOT_PATH,
    });
  })()
`
  .replace('THEME_PREFIX', THEME_ARG
    ? `document.documentElement.dataset.theme='${THEME_ARG}';localStorage.setItem('kikusub.appearance','${THEME_ARG}');`
    : '')
  .replaceAll('DURATION', String(DURATION))
  .replaceAll('MONITOR_PATH', JSON.stringify(MONITOR))
  .replaceAll('SHOT_PATH', JSON.stringify(SHOT));

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  const build = (target) => {
    if (fs.existsSync(target)) fs.rmSync(target);
    execFileSync('ffmpeg', [
      '-y',
      '-v',
      'error',
      '-f',
      'lavfi',
      '-i',
      `color=c=0x223344:s=640x360:d=${DURATION}:r=24`,
      '-f',
      'lavfi',
      '-i',
      `sine=frequency=440:duration=${DURATION}`,
      '-pix_fmt',
      'yuv420p',
      '-c:v',
      'libx264',
      '-preset',
      'ultrafast',
      '-c:a',
      'aac',
      '-shortest',
      target,
    ]);
  };
  build(MEDIA);
  build(MONITOR);
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify(
      {
        mediaPath: MEDIA,
        cues: CUES,
        translations: { lang: 'zh-Hans', texts: TRANSLATIONS },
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
  fs.rmSync(SHOT, { force: true });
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
    KIKUSUB_DATA_DIR: path.join(BASE, `data${SUFFIX}`),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, `prefs${SUFFIX}.json`),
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
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 240_000 },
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
const fmt = (rows, i) => rows?.find((row) => String(row.i) === String(i)) ?? {};

// 1. 时间轴体检
check('时间轴体检：5 条问题（7.5 cps 句不再被旧 4 CPS 误报）', result.tqaCount === 5, result.tqaCount);
check(
  '时间轴体检：筛选组齐全（全部 / 阅读速度 / 长短 / 碰撞间隙）',
  result.filters.length === 4 && result.filters[3].includes('碰撞间隙'),
  result.filters,
);
check(
  '时间轴体检：五类问题都出现在列表里（闪轴 + CPS 可同时命中一句）',
  ['阅读速度超标', '闪轴', '死轴', '时间轴碰撞', '间隙过短'].every((kind) =>
    result.kindTexts.some((text) => text.includes(kind)),
  ),
  result.kindTexts,
);
check(
  '时间轴体检：CPS 详情带具体数值与语种上限（日文 10）',
  result.detailTexts.some((text) => /字\/秒 · 日文上限 10/.test(text)),
  result.detailTexts,
);
check(
  '时间轴体检：只看「碰撞间隙」时剩两条',
  result.onlyCollide.length === 2 &&
    result.onlyCollide.every((text) => /碰|隙/.test(text)),
  result.onlyCollide,
);
check('时间轴体检：点条目定位到第 4 句（gap 的后一句）', result.locatedRow === 3, result.locatedRow);
check(
  '一键对齐全部：一次消除所有碰撞与极短间隙',
  result.afterBatchCollideCount === 0 && fmt(result.afterBatchAlign, 2).end === '00:04.040',
  { remaining: result.afterBatchCollideCount, row2: fmt(result.afterBatchAlign, 2) },
);
check(
  '⌘Z 撤销一键对齐全部：时间轴回到初始',
  fmt(result.afterBatchUndo, 2).end === '00:04.000',
  fmt(result.afterBatchUndo, 2),
);
check(
  '一键贴齐：cue 3 的 out 点延到 4.040（0ms 间隙）',
  fmt(result.afterGapFix, 2).end === '00:04.040',
  fmt(result.afterGapFix, 2),
);
check('⌘Z 撤销贴齐：cue 3 的 out 点回到 4.000', fmt(result.afterGapUndo, 2).end === '00:04.000', fmt(result.afterGapUndo, 2));

// 2. 校对断点
check('⌘B 出现进度徽章（第 2 句 · 00:01.200）', result.chip === '第 2 句 · 00:01.200', result.chip);
check('断点行有蓝铅笔线（只有一行）', String(result.bookmarkRows.join(',')) === '1', result.bookmarkRows);
check('波形刻度出现断点小记号', result.rulerTick === true);
check('⇧⌘B 从 12.5s 跳回断点 1.2s', Math.abs(result.afterJump - 1.2) < 0.05, {
  before: result.beforeJump,
  after: result.afterJump,
});
check('再按 ⌘B 推进到第 3 句', result.chipAdvanced === '第 3 句 · 00:03.000', result.chipAdvanced);
check('⌘Z 退回上一个水位线（第 2 句）', result.chipAfterUndo === '第 2 句 · 00:01.200', result.chipAfterUndo);
check(
  '导入页「最近打开」显示独立断点胶囊',
  result.resumeHint.includes('第 2 句') && result.resumeHint.includes('00:01'),
  result.resumeHint,
);
check('重新打开同一部片仍有 6 条字幕', result.backInReview === 6, result.backInReview);
check(
  '断点跨「重开影片」从边车恢复（仍指向第 2 句）',
  result.chipAfterReopen === '第 2 句 · 00:01.200',
  result.chipAfterReopen,
);

// 3. 标点清理
check(
  '译文预览能看见宽空格替换（两个全角前的逗号被标红）',
  (result.punctPreview || '').includes('乖乖'),
  result.punctPreview?.slice(0, 160),
);
check(
  '句中逗号换成两个全角空格（渲染层文本里真的有两个 \\u3000）',
  fmt(result.afterPunct, 1).sub.includes('\u3000\u3000') &&
    !fmt(result.afterPunct, 1).sub.includes('，'),
  fmt(result.afterPunct, 1).sub,
);
check('句首省略号被清掉', !fmt(result.afterPunct, 2).sub.startsWith('…'), fmt(result.afterPunct, 2).sub);
check('句尾破折号被清掉', !fmt(result.afterPunct, 3).sub.endsWith('——'), fmt(result.afterPunct, 3).sub);
check(
  '⌘Z 一步撤回译文',
  fmt(result.afterPunctUndo, 1).sub.includes('，') &&
    fmt(result.afterPunctUndo, 2).sub.startsWith('…'),
  [fmt(result.afterPunctUndo, 1).sub, fmt(result.afterPunctUndo, 2).sub],
);

// 4. 监看文件
check(
  '「⋯」菜单只剩一个「监看画面」入口（代理三件套已收敛进面板）',
  result.monitorMenu.some((text) => text.includes('监看画面')) &&
    !result.monitorMenu.some((text) => text.includes('导入代理')) &&
    !result.monitorMenu.some((text) => text.includes('在访达中显示')),
  result.monitorMenu,
);
check(
  '胶囊 title 指向当前核对台正在播放的文件（原片时是原片）',
  result.monitorTitle.includes('media.mp4'),
  result.monitorTitle,
);
if (result.bridgeStub) {
  check(
    '选原片 / 自选文件后胶囊显示来源名「自选视频」',
    result.monitorLabel.includes('自选视频'),
    result.monitorLabel,
  );
  check(
    '胶囊 title 换成自选监看文件名',
    result.monitorTitle.includes('monitor.mp4'),
    result.monitorTitle,
  );
  check(
    '⋯ 菜单「在访达中显示」能定位当前监看文件（桥被替换成记录器）',
    result.revealed.some((p) => p.endsWith('monitor.mp4')),
    result.revealed,
  );
  check(
    '顶栏监看胶囊是只读徽标：点它不触发访达定位（隐藏点击已消除）',
    result.capsuleRevealed === 0,
    result.capsuleRevealed,
  );
  check(
    '清除选择后回到自动监看（原始画面）',
    result.monitorLabel2.includes('原始画面'),
    { menu: result.monitorMenu2, label: result.monitorLabel2 },
  );
} else {
  console.log('ℹ️  contextBridge 只读：跳过「自选监看 / Finder 定位」的真人点击（Python 接口测试覆盖）。');
}

// 5. 波形右键合并
check(
  '波形 ⌘ 多选后右键菜单出现「合并这 N 句字幕」',
  result.mergeMenu.some((text) => text.includes('合并这') && /\d/.test(text)),
  result.mergeMenu,
);
check('点「合并」真的合并了（条数减少）', result.merged && result.afterMerge.length < 6, {
  merged: result.merged,
  rows: result.afterMerge.length,
});
check('⌘Z 一次回到 6 条', result.afterMergeUndo.length === 6, result.afterMergeUndo.length);

// 6. 拖动防碰撞
check(
  '拖右缘被后一条入点挡住：4.000 → 4.040（不是 4.600）',
  fmt(result.dragRight.after, 2).end === '00:04.040',
  { after: fmt(result.dragRight.after, 2), cursor: result.dragRight.cursor, tip: result.dragRight.tip, during: result.dragRight.during.map((r) => [r.i, r.start, r.end]) },
);
check(
  '拖左缘被前一条出点挡住：3.000 → 2.600（不是 2.000）',
  fmt(result.dragLeft.after, 2).start === '00:02.600',
  fmt(result.dragLeft.after, 2),
);
check(
  '整体平移被下一条挡住：0.500–0.900 → 0.800–1.200',
  fmt(result.dragMove.after, 0).start === '00:00.800' &&
    fmt(result.dragMove.after, 0).end === '00:01.200',
  fmt(result.dragMove.after, 0),
);
check(
  '拖动中的实时读数与落盘一致（右缘）',
  fmt(result.dragRight.during, 2).end === fmt(result.dragRight.after, 2).end,
  { during: fmt(result.dragRight.during, 2).end, after: fmt(result.dragRight.after, 2).end },
);
check(
  '拖动中的实时读数与落盘一致（整体平移）',
  fmt(result.dragMove.during, 0).start === fmt(result.dragMove.after, 0).start,
  { during: fmt(result.dragMove.during, 0).start, after: fmt(result.dragMove.after, 0).start },
);
check(
  '三次 ⌘Z 后时间轴回到初始',
  fmt(result.afterDragUndo, 0).start === '00:00.500' &&
    fmt(result.afterDragUndo, 2).end === '00:04.000',
  [fmt(result.afterDragUndo, 0), fmt(result.afterDragUndo, 2)],
);

check(
  '截图状态：断点行可见，且译文里保留双全角空格',
  String(result.finalMark.join(',')) === '1' && result.finalSub.includes('\u3000\u3000'),
  { mark: result.finalMark, sub: result.finalSub, rows: result.afterMerge?.length },
);

console.log(`\n主题：${result.theme} · 截图：${SHOT}`);
if (failures.length) {
  console.error(`\n${failures.length} 项失败：${failures.join(' / ')}`);
  process.exit(1);
}
