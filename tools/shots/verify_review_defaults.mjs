#!/usr/bin/env node
/**
 * 核对台「打开体验 + 右侧栏不溢出」无窗口回归（2026-11-21，Step 3）。
 *
 * 三件用户报障 / 本轮约定的事，全在真实界面里断言：
 *
 * 1. **长片不再停在「全片 1.0× + 片头黑场」**：没有本机现场快照时，默认聚焦第 1 条
 *    字幕、默认约 50× 视野，并且真的 seek 到第 1 条（画面不再是片头那一帧）。
 * 2. **短片保持全片视图**：几十秒的样片放大反而看不到全貌（`SHORT_FILM_SECONDS`）。
 * 3. **右侧检查器不溢出**：操作行里同时有「试听原声 / 朗读 / 音色 / ⚙」，朗读面板
 *    按需展开；在 1360×838 标准窗口下，从显示模式到 AI 判定这一整块**不用滚动**就能
 *    完整操作，也不会滑到底部「保存 / 导出」条下面。
 * 4. **有译文轨时默认双语**：只在本次启动第一次进核对台时生效一次。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），桌面上不出现。
 *
 * 用法：
 *   node tools/shots/verify_review_defaults.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_review_defaults.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-review-defaults');
const OUT = path.join(BASE, 'out');
const SHOT = path.join(BASE, 'review-defaults.png');

/** 10 分钟「长片」：第 1 条字幕在 28.5s，片头是空的。 */
const LONG_MEDIA = path.join(BASE, 'long.mp4');
const LONG_CUES = [
  { start: 28.5, end: 31.0, text: 'よう、久しぶり。' },
  { start: 31.2, end: 34.0, text: 'お前は変わったな、本当に。' },
  { start: 34.2, end: 37.0, text: 'ここで待っていたんだよ、ずっと。' },
  { start: 120.0, end: 123.0, text: '雨の日だけ、君はここに来る。' },
];
const ZH_TEXTS = ['哟，好久不见。', '你变了呢，真的。', '我一直在这里等着哦。', '只有在雨天，你才会来这里。'];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 8000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(80);
      }
      return null;
    };
    const text = (node) => node?.textContent?.replace(/\s+/g, ' ').trim() ?? '';
    // 2026-12-10：B5 把旧的 .seg 家族整块删了，显示模式的三个分段
    // 现在由 SegmentedControl.svelte 渲染（.ui-seg + aria-label=字幕显示模式）。
    // 这里按无障碍名取，不再依赖样式类名。
    const displaySeg = () => document.querySelector('[aria-label="字幕显示模式"]');
    const picked = () =>
      [...(displaySeg()?.querySelectorAll('button') ?? [])]
        .find((button) => button.classList.contains('on'))?.textContent?.trim() ?? '';

    await waitFor(() => document.querySelector('.row[data-i="0"]'));
    await sleep(600);

    const scroll = document.querySelector('.ins-scroll');
    const base = scroll.getBoundingClientRect().top;
    const box = (selector) => {
      const node = document.querySelector(selector);
      if (!node) return null;
      const rect = node.getBoundingClientRect();
      return {
        top: Math.round(rect.top - base),
        bottom: Math.round(rect.bottom - base),
        left: Math.round(rect.left),
        height: Math.round(rect.height),
      };
    };
    const rowTops = (selector) =>
      [...document.querySelectorAll(selector)].map((node) =>
        Math.round(node.getBoundingClientRect().top),
      );

    const before = {
      zoom: document.querySelector('[data-zoom]')?.dataset.zoom ?? '',
      playTime: text(document.querySelector('.tp-time')),
      selected: text(document.querySelector('.row-sel .c-idx')),
      track: picked(),
      cueTime: Math.round((document.querySelector('video')?.currentTime ?? -1) * 10) / 10,
      // Step 4.2.1：整轨读数与 ⋯ 入口压成一条 24px 状态条（原 .track-meta / .track-links）
      trackBar: box('.track-bar'),
      // 2026-12-10：整轨读数（.tb-status）现在只在 ⋯ 菜单里出现，
      // 状态条本身只剩徽标 + ⋯；判「单行」改成量条高与 ⋯ 的垂直居中。
      trackPill: box('.track-bar .tb-pill'),
      trackMore: box('.tb-trigger'),
      trackBarText: (document.querySelector('.track-bar')?.textContent ?? '')
        .replace(/\s+/g, ' ')
        .trim(),
      scrollH: scroll.scrollHeight,
      clientH: scroll.clientHeight,
      // 操作区：显示模式 → AI 判定。检查器里已经没有保存卡片了
      // （2026-11-24 Phase 1：暂存移到底栏），所以滚动区本身就是判断基准。
      opsBottom: box('.assistant')?.bottom ?? box('.second-opinion')?.bottom ?? null,
      primaryCount: [...document.querySelectorAll('.inspector button.ui-btn-primary')].filter(
        (b) => {
          const r = b.getBoundingClientRect();
          return r.width > 0 && r.height > 0;
        },
      ).length,
      // 2026-12-10：B4 之后检查器只有一条 .cue-actions 高频操作行
      // （旧的 .actions / .actions.edit-row 两行已合并，选择器随之更新）。
      actionTop: rowTops('.cue-actions')[0] ?? null,
      listenTop: rowTops('.listen-orig')[0] ?? null,
      moreTop: rowTops('.tts-more')[0] ?? null,
      actionRowCount: document.querySelectorAll('.cue-actions').length,
      // 2026-12-10：B4 把音色下拉框收进了按需弹层，操作行里只剩 [🔊 ▾]；
      // 弹层本体也从 .tts-panel（手写 absolute）换成了 .tts-pop
      // （PopoverControl，portal 到 body）。这里跟着换选择器。
      ttsPanel: Boolean(document.querySelector('.tts-pop')),
      dockTop: box('.save-dock')?.top ?? null,
    };

    const statusbar = document.querySelector('.statusbar');
    const statusDock = {
      // 2026-11-25（Step 4.2 修口径）：底栏在 Step 3 就回到「只读状态条」了——
      // 暂存 / 恢复进了「文件」菜单（⌘S），底栏只剩一句 .draft-state 读数。
      // 这条断言原来还在找 draft-dock 与暂存按钮，所以从 Step 3 起一直是红的。
      shown: Boolean(statusbar?.querySelector('.draft-state')),
      readOnly: (statusbar?.querySelectorAll('.btn') ?? []).length === 0,
      // 底栏不该把草稿状态藏起来（它不是折叠区）
      label: (statusbar?.querySelector('.draft-state')?.textContent || '').trim(),
    };

    // 展开朗读面板：音色 / 语速 / 截取建音色 / 管理音色都在这里，不常驻占高度。
    // 2026-12-10：面板已迁到 PopoverControl（portal 到 body + 视口夹紧），
    // 选择器跟着从 .tts-panel 换成 .tts-pop，语速档位用 aria-label 找。
    document.querySelector('.tts-more').click();
    await waitFor(() => document.querySelector('.tts-pop'));
    await sleep(240);
    const popEl = document.querySelector('.tts-pop');
    const popRect = popEl?.getBoundingClientRect();
    const panel = {
      open: Boolean(popEl),
      rate: Boolean(document.querySelector('.tts-pop [aria-label="朗读语速"]')),
      chips: [...document.querySelectorAll('.tts-pop-foot button')].map(text),
      // 弹层挂 body 后不再受检查器滚动区限制，改用视口底缘判定
      bottom: popRect ? Math.round(popRect.bottom) : null,
      insideViewport: popRect
        ? popRect.left >= 0 &&
          popRect.top >= 0 &&
          popRect.right <= window.innerWidth &&
          popRect.bottom <= window.innerHeight
        : false,
      insideScroll: scroll.scrollHeight,
    };
    document.querySelector('.tts-more').click();
    await sleep(200);

    // 换页再回来：默认双语只该生效一次，不能被重新翻回双语
    displaySeg()?.querySelectorAll('button')[0]?.click();
    await sleep(240);
    const afterManualSource = picked();
    document.querySelector('.sb-item[data-sb-view="polish"]')?.click();
    await sleep(420);
    document.querySelector('.sb-item[data-sb-view="review"]')?.click();
    await waitFor(() => document.querySelector('.ins-scroll'));
    await sleep(700);
    const afterReturn = {
      track: picked(),
      zoom: document.querySelector('[data-zoom]')?.dataset.zoom ?? '',
      playTime: text(document.querySelector('.tp-time')),
    };

    return JSON.stringify({ before, statusDock, panel, afterManualSource, afterReturn });
  })()
`;

function ffmpeg(args) {
  execFileSync('ffmpeg', ['-y', '-v', 'error', ...args]);
}

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (!fs.existsSync(LONG_MEDIA)) {
    ffmpeg([
      '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=600:r=10',
      '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', '-t', '600', LONG_MEDIA,
    ]);
  }
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify(
      {
        mediaPath: LONG_MEDIA,
        cues: LONG_CUES,
        translations: { lang: 'zh-Hans', texts: ZH_TEXTS },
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
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 240_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-1200));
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
const before = result.before;
const statusDock = result.statusDock;

// ---- 1) 长片默认态：第 1 条字幕 + ~50× 视野，而不是全片 1.0× ----
check('默认缩放在 ~50× 视野（不是全片 1.0×）', before.zoom === '50×', before.zoom);
check('默认选中第 1 条字幕', before.selected === '1', before.selected);
check('播放头定位到第 1 条字幕（不是片头黑场）', before.playTime === '00:00:28.500', before.playTime);
check('视频真的 seek 到第 1 条字幕', Math.abs(before.cueTime - 28.5) < 0.6, before.cueTime);

// ---- 2) 有译文轨时默认双语 ----
check('有译文轨时默认双语', before.track === '双语', before.track);

// ---- 2.1) 译文轨状态条：单行、危险动作不在常驻区 ----
check(
  '译文轨状态条只有一行（徽标与 ⋯ 同一行）',
  Boolean(before.trackBar && before.trackMore) &&
    before.trackBar.height <= 26 &&
    (!before.trackPill ||
      Math.abs(before.trackPill.top + before.trackPill.bottom - before.trackMore.top - before.trackMore.bottom) <= 8),
  { bar: before.trackBar, pill: before.trackPill, more: before.trackMore },
);
check(
  '整轨维护动作收进 ⋯ 菜单：条上不常驻「删除译文」',
  !before.trackBarText.includes('删除译文') && !before.trackBarText.includes('撤销译文'),
  before.trackBarText,
);

// ---- 3) 右侧检查器不溢出 ----
check(
  '操作区（到 AI 判定）在可视高度内，无需滚动',
  before.opsBottom !== null && before.opsBottom <= before.clientH,
  { opsBottom: before.opsBottom, clientH: before.clientH },
);
check('检查器可见 primary 按钮 <= 1', before.primaryCount <= 1, {
  primaryCount: before.primaryCount,
});
check(
  '检查器底部不再有保存卡片（暂存已移到底栏）',
  before.dockTop === null,
  { dockTop: before.dockTop },
);
check(
  '底栏有只读的草稿状态且只在核对屏出现',
  statusDock.shown === true && statusDock.readOnly === true && statusDock.label.length > 0,
  statusDock,
);
// 同一行 = 两个按钮顶边相差不超过 3px（.cue-dock 自身带 8px 顶部内边距）
check(
  '朗读 / ▾ 与「试听原声」在同一行',
  before.listenTop !== null &&
    before.moreTop !== null &&
    Math.abs(before.listenTop - before.moreTop) <= 3,
  {
    actionTop: before.actionTop,
    listenTop: before.listenTop,
    moreTop: before.moreTop,
  },
);
check(
  '高频操作行只有一条（B4 已把两行并成一行）',
  before.actionRowCount === 1,
  { actionRowCount: before.actionRowCount },
);
check('朗读面板默认收起（不常驻占高度）', before.ttsPanel === false);

// ---- 4) 朗读面板按需展开 ----
check('点 ▾ 能展开朗读面板', result.panel.open === true);
check('面板里有语速', result.panel.rate === true);
check(
  '面板里有截取建音色 / 管理音色',
  ['截取建音色', '管理音色'].every((label) =>
    result.panel.chips.some((chip) => chip.includes(label)),
  ),
  result.panel.chips,
);
check(
  '展开的面板也在视口内（portal 后不受检查器裁切）',
  result.panel.insideViewport === true,
  { bottom: result.panel.bottom, viewportH: before.viewportH ?? null },
);

// ---- 5) 双语默认只生效一次 ----
check('手动切回原文后保持原文', result.afterManualSource === '原文', result.afterManualSource);
check('切页回来不把用户选的原文翻回双语', result.afterReturn.track === '原文', result.afterReturn.track);
check('切页回来仍在默认 50× 视野', result.afterReturn.zoom === '50×', result.afterReturn.zoom);

console.log(`\n截图：${SHOT}`);
if (failures.length) {
  console.error(`\n${failures.length} 项失败：${failures.join(' / ')}`);
  process.exit(1);
}
console.log('\n全部通过。');
