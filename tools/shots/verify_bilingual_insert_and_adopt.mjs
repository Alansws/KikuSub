#!/usr/bin/env node
/**
 * 「双语下加空字幕 / 急救采纳不再踢回原文」的无窗口回归（2026-12-11）。
 *
 * ## 报障原文
 *
 *   「双语模式下添加新空字幕 → 急救生成候选 → 点采纳后直接调到原文模式」
 *   「右键添加字幕也会直接跳回原文模式，无法保持双语模式」
 *
 * ## 根因（两条，都要守住）
 *
 * 1. `lib/cueInsert.svelte.ts` 的 `insertCueAt()` 里有一句无条件 `setTrackMode('source')`。
 *    它不只改一次视觉：`setTrackMode()` 会同时写 `localStorage['kikusub.track']` 与
 *    按媒体路径的 `kikusub.mediaTrackPrefs`，于是**这部片从此都以原文打开**。
 *    用户看到的「采纳后跳到原文」其实在插入那一刻就已经发生（采纳本身不改模式）。
 * 2. `lib/audioRescue.svelte.ts` 的 `adoptCandidate()` 采纳后只 `refreshCues()`，
 *    没有 `loadTranslations()`——服务端 `apply-range` 会 `remap_track()` 重排译文轨，
 *    回包 `_snapshot()` 却不含译文，于是**双语列整体错位一条**，直到下一次任何
 *    触发 `loadTranslations()` 的操作。失败形态很隐蔽：不是报错，是「译文串行」。
 *
 * ## 断言（用户手点的那几步）
 *
 *   1. 点「双语」段控 → 该片偏好写进 `mediaTrackPrefs.track === 'both'`；
 *   2. 空隙里右键「添加字幕」→ 段控**仍是**双语；
 *   3. 新行被选中、译文格是「待译」、`document.activeElement` 是原文 textarea；
 *   4. 偏好（全局与按片）都**没有**被写成 `source`（否则下次打开还是原文）；
 *   5. `window.__kikusubDevRescue()` → 采纳 → 段控仍是双语；
 *   6. 采纳区间**之外**那几条的译文逐字不变（证明译文轨真的 remap 并刷新了）；
 *   7. `⌘Z` 一步退回：条数与每一条的原文 / 译文都回到采纳前。
 *
 * 全程走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现任何窗口（AGENTS.md §0.5）。
 *
 * 用法：
 *   node tools/shots/verify_bilingual_insert_and_adopt.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_bilingual_insert_and_adopt.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-bilingual-insert');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'shot.png');

const DURATION = 12;

/**
 * 6 条字幕，空隙留 1.2 秒左右：
 *   1. 0.0–1.2 │ 2. 2.4–3.8 │ 3. 4.0–5.4 │ 4. 6.8–8.0 │ 5. 9.2–10.4 │ 6. 10.6–11.8
 * 新空字幕插在 5.4–6.8 这段空隙里（右键点 6.1 秒 → 5.7–6.5），**不在**急救区间内。
 */
const CUES = [
  { start: 0.0, end: 1.2, text: 'はじめまして。' },
  { start: 2.4, end: 3.8, text: '今日はいい天気だね。' },
  { start: 4.0, end: 5.4, text: 'どこへ行くの?' },
  { start: 6.8, end: 8.0, text: '駅まで歩くよ。' },
  { start: 9.2, end: 10.4, text: '気をつけてね。' },
  { start: 10.6, end: 11.8, text: 'またね。' },
];

/** 逐条填满的译文：任何一条被 remap 弄错位都会立刻在断言里露出来。 */
const ZH = ['初次见面。', '今天天气真好。', '要去哪里？', '走到车站去。', '小心点。', '再见。'];

/** 急救区间 1.9–5.5 覆盖第 2、3 条（2.4–3.8 / 4.0–5.4），合并成一条。 */
const RESCUE_RANGE = { start: 1.9, end: 5.5 };
const RESCUE_TEXT = '今日はいい天気だね。どこへ行くの?';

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

    /** 表格快照：每行的原文与译文（译文空 = 「待译」） */
    const snapshot = () =>
      rows().map((row) => ({
        src: text(row.querySelector('.line:not(.sub)')),
        sub: text(row.querySelector('.line.sub')),
      }));

    /** 顶部段控当前选中项（原文 / 译文 / 双语） */
    const segMode = () =>
      document
        .querySelector('.display-row .ui-seg-item[aria-selected="true"] .ui-seg-label')
        ?.textContent.trim() ?? null;

    const segPick = (label) =>
      [...document.querySelectorAll('.display-row .ui-seg-item')].find(
        (el) => el.textContent.trim() === label,
      );

    /** 按媒体路径的显示模式偏好（缺省 = 双语，见 lib/mediaTrackPrefs.ts） */
    const trackPrefs = () => {
      try {
        const raw = JSON.parse(localStorage.getItem('kikusub.mediaTrackPrefs') || '{}');
        const hit = Object.entries(raw).find(([key]) => key.endsWith('media.mp4'));
        return hit ? hit[1].track : null;
      } catch {
        return 'parse-error';
      }
    };
    const globalTrack = () => localStorage.getItem('kikusub.track');

    if (!(await until(() => rows().length === 6 && document.querySelector('.wave-wrap')))) {
      return JSON.stringify({ error: '种子未加载', rows: rows().length });
    }
    await sleep(700);

    // 全景：默认是聚焦视图，只在全片上算坐标才稳定
    [...document.querySelectorAll('button')]
      .find((b) => (b.getAttribute('title') || '') === '显示全片')
      ?.click();
    await sleep(800);

    const out = {};
    const wave = () => document.querySelector('.wave-wrap');
    const canvas = () => wave()?.querySelector('canvas') || wave();
    const at = (t) => {
      const r = canvas().getBoundingClientRect();
      return { x: r.left + (t / ${DURATION}) * r.width, y: r.top + 40 };
    };

    // ---- 0) 先切「双语」（产品里这叫「有译文轨默认双语」，这里显式走一次用户路径）
    segPick('双语')?.click();
    await sleep(500);
    out.modeAfterPick = segMode();
    out.prefAfterPick = trackPrefs();

    // ---- 1) 空隙里右键 → 添加字幕：段控必须原地不动
    const p = at(6.1);
    canvas().dispatchEvent(
      new MouseEvent('contextmenu', {
        bubbles: true, cancelable: true, clientX: p.x, clientY: p.y,
      }),
    );
    await until(() => document.querySelector('[data-ctx-add-cue]'));
    await sleep(200);
    out.addHint = text(document.querySelector('[data-ctx-add-cue] .ctx-hint'));
    document.querySelector('[data-ctx-add-cue]')?.click();
    await sleep(1400);

    out.rowsAfterInsert = rows().length;
    out.modeAfterInsert = segMode();
    out.prefAfterInsert = trackPrefs();
    out.globalAfterInsert = globalTrack();
    const newRow = document.querySelector('.row.row-sel');
    out.newRowSrc = text(newRow?.querySelector('.line:not(.sub)'));
    out.newRowSub = text(newRow?.querySelector('.line.sub'));
    out.newRowStart = text(newRow?.querySelector('.c-t'));
    out.focusIsSource = (() => {
      const el = document.activeElement;
      return Boolean(
        el && el.tagName === 'TEXTAREA' && el.classList.contains('cue-text') &&
        !el.classList.contains('sub'),
      );
    })();
    out.inspectorValues = {
      source: document.querySelector('.cue-card textarea:not(.sub)')?.value ?? null,
      target: document.querySelector('.cue-card textarea.sub')?.value ?? null,
    };

    // 给这条新句打上原文再继续：空文本的条会被服务端的 _unique_sorted_cues()
    // 在**任何** replace-range 里顺手丢掉（它过滤 not text 的行），那是另一个
    // 待定问题（见 docs/backlog.md），不该混进「模式保持」这条断言里。
    const setVal = (el, value) => {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
      setter.call(el, value);
      el.dispatchEvent(new Event('input', { bubbles: true }));
    };
    const srcEl = document.querySelector('.cue-card textarea:not(.sub)');
    if (srcEl) {
      setVal(srcEl, 'ちょっと待って。');
      await sleep(200);
      document.querySelector('.dirty-bar .commit')?.click();
      await sleep(900);
    }
    out.newRowSrcAfterCommit = text(
      document.querySelector('.row.row-sel')?.querySelector('.line:not(.sub)'),
    );
    out.rowsAfterCommit = rows().length;

    // 插入后、采纳前的完整快照（⌘Z 之后要逐步比回来）
    const beforeAdopt = snapshot();
    out.beforeAdopt = beforeAdopt;

    // ---- 2) 急救采纳：区间内两条合并成一条，段控与偏好都不许动
    window.__kikusubDevRescue?.();
    await until(() => document.querySelector('.rescue-foot .hud-primary'), 6000);
    await sleep(400);
    out.rescueOpen = Boolean(document.querySelector('[data-rescue-bar]'));
    const adopt = document.querySelector('.rescue-foot .hud-primary');
    out.adoptEnabled = Boolean(adopt) && !adopt.disabled;
    adopt?.click();
    await sleep(1800);
    out.rescueClosed = !document.querySelector('[data-rescue-bar]');
    out.rowsAfterAdopt = rows().length;
    out.modeAfterAdopt = segMode();
    out.prefAfterAdopt = trackPrefs();
    out.afterAdopt = snapshot();

    // ---- 3) ⌘Z 一步退回：条数与每条原文 / 译文都回到采纳前
    document.body.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'z', code: 'KeyZ', metaKey: true, bubbles: true, cancelable: true }),
    );
    await sleep(1400);
    out.rowsAfterUndo = rows().length;
    out.afterUndo = snapshot();

    return JSON.stringify(out);
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) return;
  execFileSync('ffmpeg', [
    '-y', '-v', 'error',
    '-f', 'lavfi', '-i', `color=c=0x223344:s=640x360:d=${DURATION}:r=10`,
    // 没有音频流时波形接口直接 400，日志里全是 ffmpeg 噪音
    '-f', 'lavfi', '-i', `sine=frequency=220:sample_rate=16000:duration=${DURATION}`,
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast',
    '-c:a', 'aac', '-shortest', MEDIA,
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
        rescue: {
          range: RESCUE_RANGE,
          elapsed: 2.4,
          channels: 2,
          baseline: { text: '今日はいい天気だね。どこへ行くの?', audio_url: '' },
          candidates: [
            {
              id: 'L',
              label: '左声道',
              recipe: '左声道',
              text: RESCUE_TEXT,
              cues: [{ start: RESCUE_RANGE.start, end: RESCUE_RANGE.end, text: RESCUE_TEXT }],
              quality: {},
              audio_url: '',
            },
          ],
          // 关着：脚本自己在「插入之后再打开」，与真人操作顺序一致
          open: false,
        },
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

if (result.error) {
  console.error(`\n${result.error}`);
  process.exit(1);
}

// ---- 0) 双语基线 ----
check('点「双语」后段控选中双语', result.modeAfterPick === '双语', result.modeAfterPick);
check(
  '双语偏好写进该片的 mediaTrackPrefs',
  result.prefAfterPick === 'both',
  result.prefAfterPick,
);

// ---- 1) 添加空字幕：模式不许动 ----
check('插入 + 打上原文之后仍是 7 条', result.beforeAdopt.length === 7, result.beforeAdopt.length);
check(
  '新句原文已经落盘（空文本会被 replace-range 过滤掉，先打字）',
  result.newRowSrcAfterCommit === 'ちょっと待って。',
  result.newRowSrcAfterCommit,
);
check(
  '右键「添加字幕」的说明是「在光标处居中插入空字幕」',
  String(result.addHint ?? '').includes('光标处居中'),
  result.addHint,
);
check('插入后是 7 条', result.rowsAfterInsert === 7, result.rowsAfterInsert);
check(
  '插入空字幕后段控仍是「双语」（不再被踢回原文）',
  result.modeAfterInsert === '双语',
  result.modeAfterInsert,
);
check(
  '插入后该片偏好仍是 both（没被写死成原文）',
  result.prefAfterInsert === 'both',
  result.prefAfterInsert,
);
check(
  '插入后全局偏好也不是 source',
  result.globalAfterInsert !== 'source',
  result.globalAfterInsert,
);
check('新行原文是空的（等用户手打）', !result.newRowSrc, result.newRowSrc);
check('新行译文格显示「待译」', result.newRowSub === '待译', result.newRowSub);
check(
  '插入后焦点在原文输入框（双语下 editNonce 本就在原文框）',
  result.focusIsSource === true,
  result.inspectorValues,
);
check(
  '检查器左右两栏都露出来了（双语）',
  result.inspectorValues.source !== null && result.inspectorValues.target !== null,
  result.inspectorValues,
);

// ---- 2) 急救采纳：interval 内合并，模式与区间外译文都不许动 ----
check('急救候选条已打开', result.rescueOpen === true, result.rescueOpen);
check('采纳按钮可点', result.adoptEnabled === true, result.adoptEnabled);
check('采纳后候选条自动关闭', result.rescueClosed === true, result.rescueClosed);
check(
  '采纳后是 6 条（区间内 2 条合并成 1 条；插入那条在区间外，必须留下）',
  result.rowsAfterAdopt === 6,
  {
  before: result.rowsAfterInsert,
  after: result.rowsAfterAdopt,
});
check(
  '采纳后段控仍是「双语」（报障的第二次跳轨）',
  result.modeAfterAdopt === '双语',
  result.modeAfterAdopt,
);
check(
  '采纳后该片偏好仍是 both',
  result.prefAfterAdopt === 'both',
  result.prefAfterAdopt,
);

// 区间外的条：原文 → 期望译文（逐字比对，错位一条就会露馅）
const OUTSIDE = [
  ['はじめまして。', '初次见面。'],
  ['駅まで歩くよ。', '走到车站去。'],
  ['気をつけてね。', '小心点。'],
  ['またね。', '再见。'],
];
const subOf = (snap, src) => snap.find((row) => row.src === src)?.sub ?? null;
for (const [src, sub] of OUTSIDE) {
  check(
    `采纳后区间外「${src}」译文逐字不变（${sub}）`,
    subOf(result.afterAdopt, src) === sub,
    { want: sub, got: subOf(result.afterAdopt, src) },
  );
}
check(
  '插入的那条（区间外）采纳后仍在',
  subOf(result.afterAdopt, 'ちょっと待って。') !== null,
  result.afterAdopt.map((row) => row.src),
);
check(
  '采纳区间里那一条换成了候选文本',
  result.afterAdopt.some((row) => row.src === RESCUE_TEXT),
  result.afterAdopt.map((row) => row.src),
);

// ---- 3) ⌘Z 一步退回 ----
check('⌘Z 后回到 7 条', result.rowsAfterUndo === 7, result.rowsAfterUndo);
check(
  '⌘Z 后每条原文与译文都与采纳前一致（一步退回）',
  JSON.stringify(result.afterUndo) === JSON.stringify(result.beforeAdopt),
  { before: result.beforeAdopt, after: result.afterUndo },
);

console.log(`\n截图：${SHOT}`);
if (failures.length) {
  console.error(`\n${failures.length} 项失败：${failures.join(' / ')}`);
  process.exit(1);
}
console.log('\n全部通过');
