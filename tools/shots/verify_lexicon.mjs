#!/usr/bin/env node
/**
 * 「个人词库」端到端回归（2026-12-11 极简重构版）——真实界面里的静默断言。
 *
 * 覆盖用户会走的整条闭环：
 *
 *   1. 侧栏一级入口「个人词库」（⌘9）→ 独立页面、统计条、6 张种子卡；
 *   2. 顶部内联速记：带汉字的词条 150ms 后出罗马音 → 回车存 → 统计 +1；
 *   3. 卡片原地改释义（单击 → 输入 → 回车）真的落盘；
 *   4. 背诵遮罩「遮中文」遮住释义、单击揭晓；
 *   5. 紧凑列表模式行数正确；
 *   6. 搜索 `koufun` 只命中「興奮」；
 *   7. 「+ 新建」弹窗只剩三栏（没有分类 / 假名 / 错写），保存成功；
 *   8. 核对台右键「收入个人词库」→ 弹窗带当前句 → 保存后大页面能看到；
 *   9. `⌘⇧Y` 速查浮层能弹出并显示词条。
 *
 * 走主进程自带的 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现，跑完自己退出。断言失败退出码非 0（§0.5：全程无窗口）。
 *
 * 用法：
 *   node tools/shots/verify_lexicon.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_lexicon.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-lexicon-verify-'));
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'lexicon.png');
const SEED = path.join(BASE, 'seed.json');
const LEXICON = path.join(BASE, 'lexicon.json');

const CUES = [
  { start: 0.4, end: 1.6, text: '耳元で囁いて' },
  { start: 1.8, end: 3.2, text: 'もう一回言って' },
  { start: 3.4, end: 5.0, text: '気持ちよくしてあげる' },
];
const LEXICON_SEED = JSON.parse(
  fs.readFileSync(path.join(ROOT, 'tools', 'shots', 'lexicon-seed.json'), 'utf8'),
);
const EXPECT = {
  total: LEXICON_SEED.cards.length,
  quickTerm: '新しい言葉',
  quickMeaning: '新的词',
  inlineMeaning: '练习用',
  searchHit: '興奮',
  newTerm: '金玉',
  reviewBuiltTerm: '',
};

function ffmpeg(args) {
  execFileSync('ffmpeg', args, { stdio: 'ignore' });
}

function prepare() {
  fs.mkdirSync(path.join(BASE, 'data'), { recursive: true });
  fs.mkdirSync(path.join(BASE, 'out'), { recursive: true });
  fs.mkdirSync(OUT, { recursive: true });
  ffmpeg([
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=320x180:d=6',
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA,
  ]);
  fs.writeFileSync(LEXICON, JSON.stringify(LEXICON_SEED, null, 2));
  fs.writeFileSync(
    SEED,
    JSON.stringify({
      mediaPath: MEDIA,
      cues: CUES,
      devApi: true,
    }),
  );
}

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
    const api = window.__kikusubDevApi;
    const setInput = (el, value) => {
      if (!el) return false;
      const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, value);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    const enter = (el) =>
      el?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    const click = (el) => el?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    // 4E：视图切换是图标分段（title 区分），遮罩收进菜单弹层。
    const viewSeg = (titlePart) =>
      [...document.querySelectorAll('[data-lex-page] .controls .view-seg .ui-seg-item')].find(
        (el) => (el.getAttribute('title') || '').includes(titlePart),
      );
    const setMask = async (value) => {
      click(document.querySelector('[data-lex-mask-trigger]'));
      await sleep(220);
      click(document.querySelector('[data-lex-mask-option="' + value + '"]'));
      await sleep(280);
    };
    const texts = (sel) => [...document.querySelectorAll(sel)].map((el) => text(el));
    const toast = () => text(document.querySelector('.toast'));
    const sidebar = (label) =>
      [...document.querySelectorAll('.sb-item')].find((el) =>
        (el.getAttribute('aria-label') || '').startsWith(label),
      );

    const out = {};
    if (!(await until(() => sidebar('个人词库'), 20000))) {
      return JSON.stringify({ error: '侧栏没有「个人词库」入口' });
    }
    click(sidebar('个人词库'));
    if (!(await until(() => document.querySelector('[data-lex-page]'), 8000))) {
      return JSON.stringify({ error: '个人词库页面没有渲染' });
    }
    await until(() => document.querySelectorAll('[data-lex-card]').length >= ${EXPECT.total}, 8000);
    out.initialCards = document.querySelectorAll('[data-lex-card]').length;
    out.statLine = text(document.querySelector('.stats'));
    // 4E：工具条单行（不换行）+ 筛选弹层含筛选/排序/影片/标签
    const controls = document.querySelector('[data-lex-page] .controls');
    out.toolbarHeight = Math.round(controls.getBoundingClientRect().height);
    click(document.querySelector('[data-lex-filter-trigger]'));
    await sleep(280);
    out.filterPanel = Boolean(document.querySelector('[data-lex-filter-panel]'));
    out.filterRows = document.querySelectorAll('[data-lex-filter-panel] .fp-row').length;
    document.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
    await sleep(220);

    // ---- ① 顶部内联速记：默认折叠 → 展开 → 带汉字 → 服务端罗马音 → Enter 存
    click(document.querySelector('[data-lex-quick-toggle]'));
    const quickTerm = await until(() => document.querySelector('[data-lex-quick-term]'), 3000);
    setInput(quickTerm, ${JSON.stringify(EXPECT.quickTerm)});
    await sleep(900);
    out.quickRomaji = document.querySelector('[data-lex-quick-romaji]')?.value ?? '';
    setInput(document.querySelector('[data-lex-quick-meaning]'), ${JSON.stringify(EXPECT.quickMeaning)});
    enter(quickMeaning());
    await until(
      () => document.querySelectorAll('[data-lex-card]').length === ${EXPECT.total + 1},
      8000,
    );
    out.afterQuickAdd = document.querySelectorAll('[data-lex-card]').length;
    out.quickCleared = !(document.querySelector('[data-lex-quick-term]')?.value ?? '').trim();
    out.quickToast = toast();
    function quickMeaning() {
      return document.querySelector('[data-lex-quick-meaning]');
    }

    // ---- ② 原地改释义（拿一张空释义的种子卡）
    const emptyCard = [...document.querySelectorAll('[data-lex-card]')].find(
      (el) => text(el.querySelector('.meaning')) === '点击补充释义',
    );
    out.foundEmptyCard = Boolean(emptyCard);
    click(emptyCard?.querySelector('.meaning'));
    const inline = await until(() => document.querySelector('[data-lex-inline]'), 4000);
    out.inlineOpened = Boolean(inline);
    setInput(inline, ${JSON.stringify(EXPECT.inlineMeaning)});
    enter(inline);
    await sleep(700);
    out.inlineSaved = Boolean(
      [...document.querySelectorAll('[data-lex-card] .meaning')].some(
        (el) => text(el) === ${JSON.stringify(EXPECT.inlineMeaning)},
      ),
    );

    // ---- ③ 背诵遮罩
    await setMask('meaning');
    out.maskedCount = (texts('[data-lex-card] .meaning')).filter(
      (value) => value === '遮罩中 · 点击揭晓',
    ).length;
    const anyMasked = [...document.querySelectorAll('[data-lex-card] .meaning')].find(
      (el) => text(el) === '遮罩中 · 点击揭晓',
    );
    const maskedCard = anyMasked?.closest('[data-lex-card]');
    click(anyMasked);
    await sleep(220);
    out.maskRevealsOnClick =
      Boolean(maskedCard) && text(maskedCard.querySelector('.meaning')) !== '遮罩中 · 点击揭晓';
    await setMask('off');

    // ---- ④ 紧凑列表
    click(viewSeg('紧凑列表'));
    await sleep(300);
    out.listRows = document.querySelectorAll('[data-lex-row]').length;
    click(viewSeg('卡片网格'));
    await sleep(250);

    // ---- ⑤ 搜索（罗马音；空格/连字符不敏感是后端口径，这里只验前端接线）
    const searchInput = document.querySelector('.search input');
    setInput(searchInput, 'koufun');
    await sleep(900);
    out.searchCards = texts('[data-lex-card] .term');
    setInput(searchInput, '');
    await sleep(700);

    // ---- ⑥ 「+ 新建」弹窗：只剩三栏
    click(document.querySelector('[data-lex-new]'));
    const termInput = await until(() => document.querySelector('[data-lex-term]'), 4000);
    out.sheetOpened = Boolean(termInput);
    out.sheetHasKindSegments = Boolean(
      [...document.querySelectorAll('.ui-sheet .ui-seg-item')].some((el) =>
        ['错听', '语块', '专名'].includes((el.textContent ?? '').trim()),
      ),
    );
    out.sheetHasReadingField = Boolean(document.querySelector('.ui-sheet [data-lx-reading]'));
    setInput(termInput, ${JSON.stringify(EXPECT.newTerm)});
    await sleep(700);
    out.sheetRomaji = document.querySelector('[data-lex-romaji]')?.value ?? '';
    click(document.querySelector('[data-lex-save]'));
    await until(() => !document.querySelector('[data-lex-term]'), 6000);
    await sleep(500);
    out.afterNewSave = document.querySelectorAll('[data-lex-card]').length;

    // ---- ⑦ 核对台右键收录
    click(sidebar('核对台'));
    await until(() => document.querySelectorAll('.row').length >= ${CUES.length}, 8000);
    await sleep(500);
    const row = document.querySelectorAll('.row')[0];
    row?.dispatchEvent(
      new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 520, clientY: 380 }),
    );
    await sleep(300);
    const menuItem = [...document.querySelectorAll('.ctx-menu .ctx-item')].find((el) =>
      (el.textContent ?? '').includes('收入个人词库'),
    );
    out.reviewMenuFound = Boolean(menuItem);
    click(menuItem);
    const quote = await until(() => document.querySelector('[data-lex-quote]'), 4000);
    out.captureQuote = text(quote);
    out.captureTermPrefill = document.querySelector('[data-lex-term]')?.value ?? '';
    ${EXPECT.reviewBuiltTerm}
    click(document.querySelector('[data-lex-save]'));
    await until(() => !document.querySelector('[data-lex-term]'), 6000);
    await sleep(400);
    click(sidebar('个人词库'));
    await sleep(700);
    out.afterReviewCapture = document.querySelectorAll('[data-lex-card]').length;

    // ---- ⑧ ⌘⇧Y 速查浮层
    window.dispatchEvent(
      new KeyboardEvent('keydown', {
        key: 'Y',
        code: 'KeyY',
        shiftKey: true,
        metaKey: true,
        bubbles: true,
        cancelable: true,
      }),
    );
    const pop = await until(() => document.querySelector('.lookup'), 5000);
    out.lookupOpened = Boolean(pop);
    if (pop) {
      await sleep(500);
      out.lookupItems = [...pop.querySelectorAll('.hit')].length;
    }
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    await sleep(200);
    out.lookupClosed = !document.querySelector('.lookup');

    return JSON.stringify(out);
  })()
`;

function run() {
  prepare();
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1440x880',
    KIKUSUB_SHOT_DELAY: '2600',
    KIKUSUB_OUTPUT_DIR: path.join(BASE, 'out'),
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_LEXICON_PATH: LEXICON,
    KIKUSUB_DEV_SEED: SEED,
    KIKUSUB_DEV_EVAL: EVAL,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const log = path.join(BASE, 'electron.log');
  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', '--user-data-dir=' + path.join(BASE, 'profile'), ...extra, '--screenshot=' + SHOT],
      { cwd: path.join(ROOT, 'desktop'), env, encoding: 'utf8', timeout: 120000 },
    );
  } catch (err) {
    stdout = `${err.stdout || ''}\n${err.stderr || ''}`;
  }
  fs.writeFileSync(log, stdout);
  const line = stdout
    .split('\n')
    .reverse()
    .find((entry) => entry.includes('[eval]'));
  if (!line) {
    console.error('没有拿到 [eval] 结果，见 ' + log);
    process.exit(1);
  }
  const payload = JSON.parse(line.slice(line.indexOf('[eval]') + 6).trim());
  if (payload.error) {
    console.error('❌ ' + payload.error, payload);
    process.exit(1);
  }

  const failures = [];
  const expect = (cond, label, actual) => {
    if (!cond) failures.push(`${label}（实际：${JSON.stringify(actual)}）`);
  };
  expect(payload.initialCards === EXPECT.total, '种子卡片数量', payload.initialCards);
  expect(String(payload.statLine || '').includes(`${EXPECT.total} 条`), '统计条', payload.statLine);
  expect(payload.toolbarHeight > 0 && payload.toolbarHeight <= 36, '工具条单行不换行', payload.toolbarHeight);
  expect(payload.filterPanel, '筛选弹层可打开', payload.filterPanel);
  expect(payload.filterRows >= 2, '筛选弹层含筛选/排序等分组', payload.filterRows);
  expect(Boolean(payload.quickRomaji), '内联速记自动罗马音', payload.quickRomaji);
  expect(
    payload.quickRomaji && payload.quickRomaji !== EXPECT.quickTerm,
    '罗马音不是原文照抄',
    payload.quickRomaji,
  );
  expect(payload.afterQuickAdd === EXPECT.total + 1, '速记后卡片 +1', payload.afterQuickAdd);
  expect(payload.quickCleared, '速记后输入框清空', payload.quickCleared);
  expect(payload.inlineOpened, '原地改释义打开输入框', payload.inlineOpened);
  expect(payload.inlineSaved, '原地改释义落盘', payload.inlineSaved);
  expect(payload.maskedCount > 0, '遮释义真的遮住释义', payload.maskedCount);
  expect(payload.maskRevealsOnClick, '单击揭晓遮罩', payload.maskRevealsOnClick);
  expect(payload.listRows === EXPECT.total + 1, '列表模式行数', payload.listRows);
  expect(
    Array.isArray(payload.searchCards) && payload.searchCards.length === 1,
    '搜索 koufun 只命中一条',
    payload.searchCards,
  );
  expect(
    (payload.searchCards || []).includes(EXPECT.searchHit),
    '搜索命中「興奮」',
    payload.searchCards,
  );
  expect(payload.sheetOpened, '新建弹窗打开', payload.sheetOpened);
  expect(!payload.sheetHasKindSegments, '弹窗不再有分类分段', payload.sheetHasKindSegments);
  expect(!payload.sheetHasReadingField, '弹窗不再有假名输入', payload.sheetHasReadingField);
  expect(Boolean(payload.sheetRomaji), '汉字词条补出罗马音', payload.sheetRomaji);
  expect(payload.afterNewSave === EXPECT.total + 2, '新建后卡片 +1', payload.afterNewSave);
  expect(payload.reviewMenuFound, '核对台右键有「收入个人词库」', payload.reviewMenuFound);
  expect(
    payload.captureQuote === CUES[0].text,
    '收录弹窗带当前句原文',
    payload.captureQuote,
  );
  expect(payload.afterReviewCapture === EXPECT.total + 3, '核对台收录后卡片 +1', payload.afterReviewCapture);
  expect(payload.lookupOpened, '⌘⇧Y 速查浮层打开', payload.lookupOpened);
  expect(payload.lookupItems > 0, '速查浮层有词条', payload.lookupItems);
  expect(payload.lookupClosed, 'Esc 关闭速查浮层', payload.lookupClosed);

  if (failures.length) {
    console.error('❌ 个人词库回归失败：');
    for (const failure of failures) console.error('  · ' + failure);
    console.error('截图：' + SHOT);
    process.exit(1);
  }
  console.log('✅ 个人词库回归全部通过');
  console.log('   截图：' + SHOT);
  console.log('   结果：' + JSON.stringify(payload, null, 2));
}

run();
