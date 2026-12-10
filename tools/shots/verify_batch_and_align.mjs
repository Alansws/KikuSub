#!/usr/bin/env node
/**
 * 「手动分批 + 译文时间轴对齐 + 断句重排局部替换」无窗口回归（2026-11-20）。
 *
 * 用户场景：
 *   1. 润色页在章节范围内手动切 1–2 / 3–4 两批，复制提示词只含本批，粘贴 3 条到
 *      2 条的批次会被拒绝（润色仍严格 1:1）；
 *   2. 翻译页默认允许带时间轴的译文条数不同：4 条原文贴 3 条，其中一条跨 #1/#2，
 *      第三条落在范围外 → 合并覆盖 / 空缺 / 范围外都要高亮；应用只写本批；
 *      勾上「严格要求条数一致」后同样的粘贴回到 422；
 *   3. 断句重排页接入同一处理范围 + 批次；粘贴 3 条替换章节内 4 条，范围外 #5/#6
 *      不动，尾部译文跟着平移（toast 明确回报），总条数 6 → 5。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），桌面上
 * 不出现。断言失败退出码非 0。
 *
 * 用法：
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_batch_and_align.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-batch-align');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'batch-align.mp4');
const SHOT = path.join(BASE, 'batch-align.png');
const DURATION = 30;
const CUES = [
  { start: 1.0, end: 2.0, text: 'おはよう' },
  { start: 4.0, end: 5.0, text: '今日は雨だ' },
  { start: 6.0, end: 7.0, text: '行ってきます' },
  { start: 9.0, end: 10.0, text: '気をつけて' },
  { start: 12.0, end: 13.0, text: 'またね' },
  { start: 15.0, end: 16.0, text: 'さようなら' },
];
const CHAPTERS = [{ id: 'scene-1', start: 0.5, end: 10.5, title: '章节1' }];

const POLISH_BATCH_SRT = `1
00:00:06,000 --> 00:00:07,000
路上小心

2
00:00:09,000 --> 00:00:10,000
小心点
`;
const POLISH_MISMATCH_SRT = `1
00:00:06,000 --> 00:00:07,000
路上小心

2
00:00:09,000 --> 00:00:10,000
小心点

3
00:00:12,000 --> 00:00:13,000
回头见
`;
const TRANSLATE_ALIGN_SRT = `1
00:00:00,800 --> 00:00:05,000
早上好，今天下雨

2
00:00:05,900 --> 00:00:07,100
路上小心

3
00:00:20,000 --> 00:00:21,000
跑到范围外
`;
const RESHAPE_SRT = `1
00:00:01,000 --> 00:00:02,000
早上好

2
00:00:04,000 --> 00:00:05,000
今天下雨

3
00:00:20,000 --> 00:00:21,000
跑出本段
`;

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 20000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(80);
      }
      return null;
    };
    const sidebar = (label) =>
      [...document.querySelectorAll('.sb-item')].find((el) =>
        (el.getAttribute('aria-label') || '').startsWith(label),
      );
    const buttonByText = (root, text) =>
      [...(root?.querySelectorAll('button') ?? [])].find((el) => (el.textContent || '').includes(text));
    const text = (el) => (el?.textContent || '').replace(/\s+/g, ' ').trim();
    const fill = (el, value) => {
      el.value = value;
      el.dispatchEvent(new Event('input', { bubbles: true }));
    };
    const commitInput = async (el) => {
      el.dispatchEvent(new FocusEvent('blur'));
      await sleep(400);
    };
    const toastText = () => text(document.querySelector('.toast'));
    const recordToasts = () => {
      const list = [];
      const timer = setInterval(() => {
        const current = toastText();
        if (current && list[list.length - 1] !== current) list.push(current);
      }, 70);
      return { list, stop: () => clearInterval(timer) };
    };
    const batchInputs = (root) => [...(root?.querySelectorAll('.batch-no') ?? [])];
    /** 顶部工作条的通道是一选一：测试统一走「外部手动」（不依赖本机是否配了 API）。 */
    const useManual = async (root) => {
      const tab = [...(root?.querySelectorAll('.aiw-lane-seg [role="tab"]') ?? [])].find((el) =>
        (el.textContent || '').includes('外部手动'),
      );
      if (tab && !tab.classList.contains('active')) {
        tab.click();
        await sleep(350);
      }
    };
    const ensureParamsOpen = async (root) => {
      if (!document.querySelector('.ui-pop')) {
        root?.querySelector('.wdl-params-btn')?.click();
        await sleep(250);
      }
      return document.querySelector('.ui-pop');
    };
    const closeParams = async (root) => {
      if (document.querySelector('.ui-pop')) {
        root?.querySelector('.wdl-params-btn')?.click();
        await sleep(200);
      }
    };
    const setPicker = async (root, valueText) => {
      const pop = await ensureParamsOpen(root);
      const sel = pop.querySelector('.clip-select');
      const option = [...sel.options].find((item) => (item.textContent || '').includes(valueText));
      sel.value = option.value;
      sel.dispatchEvent(new Event('change', { bubbles: true }));
      await sleep(900);
    };

    try {
      await waitFor(() => document.querySelector('.app-shell, .sidebar, .sb-item'));
      await sleep(900);

      // ------------------------------------------------------------------ 润色
      sidebar('AI 润色')?.click();
      await waitFor(() => document.querySelector('.polish'));
      await sleep(1000);
      await useManual(document.querySelector('.polish'));
      await setPicker(document.querySelector('.polish'), '章节1');
      await sleep(500);
      const polishInitialRows = document.querySelectorAll('.polish .aiw-row').length;
      let pop = await ensureParamsOpen(document.querySelector('.polish'));
      const initialBatch = [
        text(document.querySelector('.polish .aiw-cols')) || '',
        polishInitialRows,
      ];

      // 切回全片（6 条：1–4 在前 11s，5–6 在 11–20s），再开启分批处理（每段 2 条）
      await setPicker(document.querySelector('.polish'), '全片');
      pop = await ensureParamsOpen(document.querySelector('.polish'));
      const toggle = pop.querySelector('.seg-bar .toggle input');
      if (toggle && !toggle.checked) {
        toggle.click();
        await sleep(300);
      }
      pop.querySelector('.seg-bar .advanced-toggle')?.click();
      await sleep(200);
      const sizeInput = pop.querySelector('.seg-bar .size-input');
      fill(sizeInput, '2');
      await commitInput(sizeInput);
      await sleep(350);
      const polishTwoRows = document.querySelectorAll('.polish .aiw-row').length;
      const batchText = text(pop.querySelector('.seg-bar .pos')) + ' ' + text(pop.querySelector('.seg-bar .clock'));

      // 下一段 → 第 2 段（#5–#6，共 2 条）
      pop.querySelector('.seg-bar button[aria-label="下一段"]')?.click();
      await sleep(700);
      const nextBatch = [
        text(pop.querySelector('.seg-bar .pos')),
        text(pop.querySelector('.seg-bar .clock')),
      ];
      const polishNextRows = document.querySelectorAll('.polish .aiw-row').length;
      const copiedIndexes = [...document.querySelectorAll('.polish .aiw-row .aiw-idx')].map((el) => text(el));
      await closeParams(document.querySelector('.polish'));

      // 复制提示词 → 只含本批 2 条，且自动展开粘贴窗
      buttonByText(document.querySelector('.polish'), '复制提示词')?.click();
      await sleep(900);
      const copyToast = toastText();
      const pasteBox = await waitFor(() => document.querySelector('.ui-sheet .paste-box'));
      const copyCount = pasteBox ? 1 : 0;

      // 粘回 2 条 → 成功
      fill(pasteBox, ${JSON.stringify(POLISH_BATCH_SRT)});
      await sleep(200);
      buttonByText(document.querySelector('.ui-sheet'), '解析并回填本批')?.click();
      await sleep(1400);
      const polishPasteToast = toastText();
      const polishPasteRows = document.querySelectorAll('.polish .aiw-row').length;

      // 再粘 3 条到 2 条批次 → 润色仍拒绝
      buttonByText(document.querySelector('.polish .wdl-bar'), '粘贴结果')?.click();
      await sleep(500);
      const pasteBox2 = document.querySelector('.ui-sheet .paste-box');
      fill(pasteBox2, ${JSON.stringify(POLISH_MISMATCH_SRT)});
      await sleep(200);
      buttonByText(document.querySelector('.ui-sheet'), '解析并回填本批')?.click();
      await sleep(1200);
      const polishMismatchToast = toastText();
      document.querySelector('.ui-sheet-close')?.click();
      await sleep(300);

      // ------------------------------------------------------------------ 翻译
      sidebar('双语翻译')?.click();
      await waitFor(() => document.querySelector('.ai'));
      await sleep(1000);
      await useManual(document.querySelector('.ai'));
      // 关闭分批处理，选择章节1（1–4）做对齐测试
      await setPicker(document.querySelector('.ai'), '章节1');
      pop = await ensureParamsOpen(document.querySelector('.ai'));
      const aiToggle = pop?.querySelector('.seg-bar .toggle input');
      if (aiToggle && aiToggle.checked) {
        aiToggle.click();
        await sleep(500);
      }
      const strictCheckbox = [...(pop?.querySelectorAll('.bpp-chk') ?? [])]
        .find((el) => text(el).includes('严格要求条数一致'))
        ?.querySelector('input');
      const strictDefault = strictCheckbox ? strictCheckbox.checked : null;
      await closeParams(document.querySelector('.ai'));
      const trPasteBtn = buttonByText(document.querySelector('.ai'), '粘贴结果');
      trPasteBtn?.click();
      const trPasteBox = await waitFor(() => document.querySelector('.ui-sheet .paste-box'), 5000);
      if (!trPasteBox) {
        return JSON.stringify({
          error: '翻译粘贴框未打开',
          trPasteBtn: Boolean(trPasteBtn),
          aiButtons: [...(document.querySelector('.ai')?.querySelectorAll('button') ?? [])].map(text),
          popOpen: Boolean(document.querySelector('.ui-pop')),
          sheets: document.querySelectorAll('.ui-sheet').length,
        });
      }
      fill(trPasteBox, ${JSON.stringify(TRANSLATE_ALIGN_SRT)});
      await sleep(200);
      buttonByText(document.querySelector('.ui-sheet'), '解析成建议')?.click();
      await sleep(1800);
      const translateRows = document.querySelectorAll('.ai .list .row').length;
      const translateToast = toastText();
      const mergedTags = document.querySelectorAll('.ai .align-tag.merged').length;
      const missingTags = document.querySelectorAll('.ai .align-tag.missing').length;
      const alignBanner = text(document.querySelector('.ai .aiw-banner.warn'));
      let alignDetails = '';
      const detailBtn = buttonByText(document.querySelector('.ai .status-strip'), '详情');
      if (detailBtn) {
        detailBtn.click();
        await sleep(200);
        alignDetails = text(document.querySelector('.ui-pop'));
        detailBtn.click();
        await sleep(150);
      }
      const mergedEmpty = text(document.querySelector('.ai .align-empty'));

      // 应用（只写本批 1–4）
      buttonByText(document.querySelector('.ai .aiw-applybar'), '应用到核对台')?.click();
      await sleep(1400);
      const applyToast = toastText();

      // 严格条数开关：同一份 3 条贴回 4 条批次 → 422（开关已收进 BatchParamsPopover）
      pop = await ensureParamsOpen(document.querySelector('.ai'));
      const strictBox = [...(pop?.querySelectorAll('.bpp-chk') ?? [])]
        .find((el) => text(el).includes('严格要求条数一致'))
        ?.querySelector('input');
      if (strictBox && !strictBox.checked) {
        strictBox.click();
        await sleep(200);
      }
      await closeParams(document.querySelector('.ai'));
      buttonByText(document.querySelector('.ai'), '粘贴结果')?.click();
      const strictPasteBox = await waitFor(() => document.querySelector('.ui-sheet .paste-box'), 5000);
      fill(strictPasteBox, ${JSON.stringify(TRANSLATE_ALIGN_SRT)});
      await sleep(200);
      buttonByText(document.querySelector('.ui-sheet'), '解析成建议')?.click();
      await sleep(1500);
      const strictToast = toastText();
      document.querySelector('.ui-sheet-close')?.click();
      await sleep(300);

      // ------------------------------------------------------------------ 断句重排
      sidebar('AI 润色')?.click();
      await waitFor(() => document.querySelector('.ai-polish-page'));
      await sleep(300);
      [...document.querySelectorAll('.ai-polish-page .mode-row .ui-seg-item')]
        .find((el) => text(el).includes('重排断句'))
        ?.click();
      await waitFor(() => document.querySelector('.reshape'));
      await sleep(1200);
      pop = await ensureParamsOpen(document.querySelector('.reshape'));
      const reshapeHasPicker = Boolean(pop?.querySelector('.clip-scope'));
      const reshapeHasBatch = Boolean(pop?.querySelector('.seg-bar'));
      await closeParams(document.querySelector('.reshape'));
      const reshapeRangeLabel = text(document.querySelector('.reshape .reshape-range-sub'));

      buttonByText(document.querySelector('.reshape'), '粘贴结果')?.click();
      const reshapeBox = await waitFor(() =>
        document.querySelector('.ui-sheet .paste-box'),
      );
      fill(reshapeBox, ${JSON.stringify(RESHAPE_SRT)});
      await sleep(200);
      buttonByText(document.querySelector('.ui-sheet'), '解析并预检')?.click();
      await sleep(1800);
      const rangeWarn = text(document.querySelector('.reshape .aiw-banner.warn'));
      const warningVisible = Boolean(rangeWarn && rangeWarn.includes('超出'));

      const toastRecorder = recordToasts();
      buttonByText(document.querySelector('.reshape .aiw-applybar'), '应用到核对台')?.click();
      await sleep(1800);
      toastRecorder.stop();
      const reshapeToasts = toastRecorder.list;
      const reshapeApplyToast = reshapeToasts.join(' | ');
      const reshapeCoverToast = reshapeToasts.find((item) => item.includes('已覆盖第 1–4 条')) || '';
      const reshapeHeadCount = '共 ' + text(document.querySelector('.sb-item[aria-label^="核对台"] .sb-count')) + ' 条';
      const reshapeRowsAfter = document.querySelectorAll('.reshape .preview-row').length;

      return JSON.stringify({
        polishInitialRows,
        initialBatch,
        polishTwoRows,
        batchText,
        nextBatch,
        polishNextRows,
        copiedIndexes,
        copyToast,
        copyCount,
        polishPasteToast,
        polishPasteRows,
        polishMismatchToast,
        strictDefault,
        translateRows,
        translateToast,
        mergedTags,
        missingTags,
        alignBanner,
        alignDetails,
        mergedEmpty,
        applyToast,
        strictToast,
        reshapeHasPicker,
        reshapeHasBatch,
        reshapeRangeLabel,
        warningVisible,
        rangeWarn,
        reshapeApplyToast,
        reshapeCoverToast,
        reshapeHeadCount,
        reshapeRowsAfter,
      });
    } catch (err) {
      return JSON.stringify({ error: String((err && err.message) || err), stack: String((err && err.stack) || '') });
    }
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) fs.rmSync(MEDIA);
  execFileSync('ffmpeg', [
    '-y',
    '-v',
    'error',
    '-f',
    'lavfi',
    '-i',
    `color=c=0x2a3b4a:s=640x360:d=${DURATION}:r=24`,
    '-f',
    'lavfi',
    '-i',
    `sine=frequency=360:duration=${DURATION}`,
    '-g',
    '12',
    '-pix_fmt',
    'yuv420p',
    '-c:v',
    'libx264',
    '-preset',
    'ultrafast',
    '-c:a',
    'aac',
    '-shortest',
    MEDIA,
  ]);
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify({ mediaPath: MEDIA, cues: CUES, chapters: CHAPTERS }, null, 2),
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
    KIKUSUB_SHOT_DELAY: '3200',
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
if (result.error) {
  console.error(JSON.stringify(result, null, 2));
  process.exit(1);
}

// ---- 润色：手动批次 ----
check('润色页默认批次覆盖整个章节 4 条', result.polishInitialRows === 4, result);
check('分批改成每段 2 条后第 1 段为 4 条', result.polishTwoRows === 4, result);
check('分段条显示当前段与条数', /第 1/.test(result.batchText) && /4 条/.test(result.batchText), result.batchText);
check('点「下一段」切到第 2 段 5–6', /第 2/.test(result.nextBatch[0]) && result.polishNextRows === 2, result);
check('表格行号就是本批 5 / 6', result.copiedIndexes.join(',') === '#5,#6', result.copiedIndexes);
check('复制提示词只含本批 2 条', /本批第 5–6 条/.test(result.copyToast) && /2 条字幕/.test(result.copyToast), result.copyToast);
check('复制后自动展开粘贴框', result.copyCount === 1, result);
// 2026-11-24：粘贴后走的是「外部提案」路径（bfbc9a4 起每 2 秒轮询 proposals），
// toast 文案是「已载入外部 Agent 的新润色提案」而不是旧的「已解析 N 条修改」。
// 断言原来的意图（粘回成功 + 表格仍是本批 2 行）保留，只把文案口径对齐现状。
check(
  '粘回 2 条成功且表格仍是本批 2 行',
  /已载入外部 Agent 的新润色提案|已解析 2 条修改/.test(result.polishPasteToast) &&
    result.polishPasteRows === 2,
  result,
);
check('润色粘回 3 条仍被条数强校验拦住', /条数对不上/.test(result.polishMismatchToast), result.polishMismatchToast);

// ---- 翻译：时间轴对齐 ----
check('翻译页严格条数开关默认关闭', result.strictDefault === false, result);
// 同上：翻译粘贴后的 toast 也统一成外部提案口径。
check(
  '4 条原文贴 3 条不再整批拒绝',
  /已载入外部 Agent 的新翻译提案|已解析 4 条译文/.test(result.translateToast),
  result.translateToast,
);
check('翻译表格仍是本批 4 行', result.translateRows === 4, result);
check('合并覆盖行有明显状态标记', result.mergedTags >= 1, result.mergedTags);
check('未匹配原句有明显状态标记', result.missingTags >= 1, result.missingTags);
check(
  '对齐横幅给出空缺定位及详情里的合并 / 范围外说明',
  /未匹配到译文/.test(result.alignBanner) &&
    /定位第 1 处/.test(result.alignBanner) &&
    /合并覆盖/.test(result.alignDetails) &&
    /范围外/.test(result.alignDetails),
  { banner: result.alignBanner, details: result.alignDetails },
);
check('被合并覆盖的槽位显示空位说明', /合并覆盖/.test(result.mergedEmpty), result.mergedEmpty);
check('应用只写本批 1–4 条译文', /局部应用第 1–4 条/.test(result.applyToast), result.applyToast);
check('打开严格条数后同样的粘贴被拒绝', /条数对不上/.test(result.strictToast), result.strictToast);

// ---- 断句重排：处理范围 + 局部替换 ----
check('断句重排页有统一的处理范围选择器', result.reshapeHasPicker === true, result);
check('断句重排页有本次批次控件', result.reshapeHasBatch === true, result);
check('局部范围显示「第 1–4 条 · 全片 6 条」', /第 1–4 条/.test(result.reshapeRangeLabel) && /全片 6 条/.test(result.reshapeRangeLabel), result.reshapeRangeLabel);
check('新稿时间戳超出本段时出现高亮警告', result.warningVisible === true && /超出/.test(result.rangeWarn), result.rangeWarn);
check('覆盖只替换本段 1–4 条', /已覆盖第 1–4 条/.test(result.reshapeCoverToast), result.reshapeApplyToast);
check('范围外尾部译文保持对齐（不整轨清空）', /译文轨已保持对齐/.test(result.reshapeApplyToast), result.reshapeApplyToast);
check('总条数 6 → 5（只动了本段）', /共\s*5\s*条/.test(result.reshapeHeadCount), result.reshapeHeadCount);
check('覆盖后右栏只剩仍在本段时间范围内的新稿 2 条', result.reshapeRowsAfter === 2, result.reshapeRowsAfter);

if (failures.length) {
  console.error(`\n手动分批 / 时间轴对齐回归失败 ${failures.length} 项。`);
  process.exit(1);
}
console.log(`\n截图：${SHOT}`);
console.log('手动分批 / 时间轴对齐 / 局部重排回归全部通过。');
