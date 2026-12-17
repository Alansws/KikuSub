#!/usr/bin/env node
/**
 * 个人词库 P1–P3 新界面回归（2026-12-15）：详情抽屉多例句、多选批量条、
 * 词族发现与撤销、沉浸复习台翻面保词条 / 1 回流 / Z 撤回。全程无窗口。
 *
 * 用法：node tools/shots/verify_lexicon_redesign.mjs
 */
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-lx-redesign-'));
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'redesign.png');
const SEED = path.join(BASE, 'seed.json');
const LEXICON = path.join(BASE, 'lexicon.json');

const CUES = [
  { start: 0.4, end: 1.6, text: 'まだまだ' },
  { start: 1.8, end: 3.2, text: 'もう我慢できない' },
  { start: 3.4, end: 5.0, text: '耳元で囁く' },
];
const CARDS = [
  {
    id: 'lex_mada', term: 'まだ', romaji: 'mada', meaning: '还；尚未',
    tags: ['高频语块'], examples: [
      { jp: 'まだまだ', zh: '还早着呢', source: 'DEMO-001 00:00:01' },
      { jp: 'まだ我慢できる', zh: '还能忍着', source: 'DEMO-002 00:00:02' },
    ],
    note: '叠词まだまだ表示强调', encounters: 3, mastery: 1, next_review_at: 1,
    created_at: 1796900000, updated_at: 1796900000,
  },
  {
    id: 'lex_madamada', term: 'まだまだ', romaji: 'madamada', meaning: '还早着呢',
    tags: [], examples: [{ jp: 'まだまだ', zh: '还早着呢', source: 'DEMO-001 00:00:01' }],
    note: '', encounters: 1, mastery: 0, created_at: 1796890000, updated_at: 1796890000,
  },
  {
    id: 'lex_gaman', term: '我慢できない', romaji: 'gaman dekinai', meaning: '忍不住',
    tags: ['语法句式'], examples: [{ jp: 'もう我慢できない', zh: '已经忍不住了', source: 'DEMO-002 00:00:02' }],
    note: '', encounters: 2, mastery: 0, created_at: 1796880000, updated_at: 1796880000,
  },
  {
    id: 'lex_mou', term: 'もう我慢できない', romaji: 'mou gaman dekinai', meaning: '已经忍不住了',
    tags: [], examples: [{ jp: 'もう我慢できない', zh: '已经忍不住了', source: 'DEMO-002 00:00:02' }],
    note: '', encounters: 1, mastery: 0, created_at: 1796870000, updated_at: 1796870000,
  },
  {
    id: 'lex_mimi', term: '耳元で', romaji: 'mimimoto de', meaning: '在耳边',
    tags: ['高频语块'], examples: [{ jp: '耳元で囁く', zh: '在耳边低语', source: 'DEMO-003 00:00:03' }],
    note: '', encounters: 2, mastery: 0, created_at: 1796860000, updated_at: 1796860000,
  },
  {
    id: 'lex_mimid', term: '耳元で囁く', romaji: 'mimimoto de sasayaku', meaning: '在耳边低语',
    tags: [], examples: [], note: '', encounters: 1, mastery: 0,
    created_at: 1796850000, updated_at: 1796850000,
  },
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
    const click = (el) => el && el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
    const key = (k, extra = {}) => window.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true, ...extra }));
    const sidebar = (label) => [...document.querySelectorAll('.sb-item')].find((el) => (el.getAttribute('aria-label') || '').startsWith(label));
    const auditOverflow = (rootSel) => {
      const root = document.querySelector(rootSel);
      if (!root) return ['missing:' + rootSel];
      const rRect = root.getBoundingClientRect();
      const hits = [];
      for (const el of root.querySelectorAll('.ui-seg, .ui-seg-item, .lx-field, .lx-label-row, button, input')) {
        const style = getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden') continue;
        const rect = el.getBoundingClientRect();
        if (rect.width === 0 || rect.height === 0) continue;
        const canScrollX = style.overflowX === 'auto' || style.overflowX === 'scroll';
        const ellipsis = style.textOverflow === 'ellipsis';
        if (!canScrollX && !ellipsis && el.scrollWidth > el.clientWidth + 2) {
          hits.push('scrollOverflow:' + el.className + ':' + (el.textContent || '').trim().slice(0, 20) + '(' + el.scrollWidth + '>' + el.clientWidth + ')');
        }
        if (rect.right > rRect.right + 2) {
          hits.push('rightClip:' + el.className + ':' + (el.textContent || '').trim().slice(0, 20) + '(' + Math.round(rect.right) + '>' + Math.round(rRect.right) + ')');
        }
      }
      return hits;
    };
    const out = { errors: [] };
    window.addEventListener('error', (e) => out.errors.push(String(e.message || e)));
    window.addEventListener('unhandledrejection', (e) => out.errors.push(String(e.reason)));

    // 收录弹窗：有媒体时出现「顺手保存本句原声切片」，保存后详情抽屉出现「播放原片原声」
    await until(() => document.querySelectorAll('.row').length >= 1, 10000);
    const firstRow = document.querySelectorAll('.row')[0];
    firstRow?.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 520, clientY: 360 }));
    await sleep(300);
    [...document.querySelectorAll('.ctx-menu .ctx-item')].find((el) => (el.textContent || '').includes('收入个人词库'))?.click();
    await until(() => document.querySelector('.ui-sheet [data-lex-term]'), 4000);
    document.querySelector('.lx-fold-toggle')?.click();
    await sleep(250);
    out.captureAudioVisible = Boolean(document.querySelector('[data-lex-capture-audio]'));
    const termInput = document.querySelector('.ui-sheet [data-lex-term]');
    if (termInput) {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      // 重词收录态溢出检查：填入已有词条「まだ」触发 3 档 SegmentedControl
      setter.call(termInput, 'まだ');
      termInput.dispatchEvent(new Event('input', { bubbles: true }));
      await until(() => document.querySelector('.ui-sheet .ui-seg'), 4000);
      await sleep(150);
      out.dupCaptureOverflow = auditOverflow('.ui-sheet');

      setter.call(termInput, 'テスト音声');
      termInput.dispatchEvent(new Event('input', { bubbles: true }));
    }
    click(document.querySelector('[data-lex-save]'));
    await until(() => !document.querySelector('.ui-sheet [data-lex-term]'), 8000);
    await sleep(400);

    // ⌘⇧Y 速查 → 点击词条编辑互斥检查
    key('y', { metaKey: true, shiftKey: true });
    await until(() => document.querySelector('.lookup .hit'), 6000);
    click(document.querySelector('.lookup .hit'));
    await until(() => document.querySelector('.ui-sheet [data-lex-term]'), 4000);
    await sleep(150);
    out.lookupClosedOnEdit = !document.querySelector('.lookup') && !document.querySelector('.lookup-scrim');
    out.editOpenedFromLookup = Boolean(document.querySelector('.ui-sheet [data-lex-term]'));
    out.editSheetOverflow = auditOverflow('.ui-sheet');
    key('Escape');
    await until(() => !document.querySelector('.ui-sheet [data-lex-term]'), 4000);
    await sleep(250);

    if (!(await until(() => sidebar('个人词库'), 20000))) return JSON.stringify({ error: '没有侧栏入口' });
    click(sidebar('个人词库'));
    await until(() => document.querySelectorAll('[data-lex-card]').length >= 7, 10000);
    out.initialCards = document.querySelectorAll('[data-lex-card]').length;
    const audioCard = [...document.querySelectorAll('[data-lex-card]')].find((el) => (el.textContent || '').includes('テスト音声'));
    click(audioCard?.querySelector('.term'));
    await until(() => document.querySelector('[data-lex-drawer]'), 4000);
    out.capturedHasOriginalAudio = Boolean(document.querySelector('[data-lex-drawer] button[aria-label="播放原片原声"]'));

    // 详情抽屉：打开「まだ」看到完整两条例句
    const mada = document.querySelector('[data-lex-card="lex_mada"]');
    click(mada?.querySelector('.term'));
    await until(() => document.querySelector('[data-lex-drawer]'), 4000);
    out.drawerOpen = Boolean(document.querySelector('[data-lex-drawer]'));
    out.drawerExamples = document.querySelectorAll('[data-lex-example-row]').length;
    const toolbar = document.querySelector('[data-lex-page] .controls');
    out.toolbarHeightWithDrawer = toolbar ? Math.round(toolbar.getBoundingClientRect().height) : 0;

    // 编辑弹窗：保留完整 2 条例句列表
    click(document.querySelector('[data-lex-card="lex_mada"] button[title="编辑词条"]'));
    await until(() => document.querySelector('[data-lex-term]'), 4000);
    out.editExampleRows = document.querySelectorAll('[data-lex-edit-examples] [data-lex-example-row], [data-lex-edit-examples] .lx-example-row').length;
    const meaningInput = document.querySelector('[data-lex-meaning]');
    if (meaningInput) {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      setter.call(meaningInput, '还；尚未（已改）');
      meaningInput.dispatchEvent(new Event('input', { bubbles: true }));
    }
    click(document.querySelector('[data-lex-save]'));
    await until(() => !document.querySelector('[data-lex-term]'), 6000);
    await sleep(500);
    click(document.querySelector('[data-lex-card="lex_mada"] .term'));
    await sleep(400);
    out.afterEditDrawerExamples = document.querySelectorAll('[data-lex-example-row]').length;
    out.afterEditMeaning = text(document.querySelector('[data-lex-card="lex_mada"] .meaning'));

    // 多选批量条
    click(document.querySelector('[data-lex-select-mode]'));
    await sleep(200);
    click(document.querySelector('[data-lex-card="lex_mada"] [role="checkbox"], [data-lex-card="lex_mada"] input[type="checkbox"]'));
    await until(() => document.querySelector('[data-lex-bulk-bar]'), 3000);
    out.bulkBar = Boolean(document.querySelector('[data-lex-bulk-bar]'));
    click(document.querySelector('[data-lex-select-mode]'));
    await sleep(200);

    // 词族工作区 + 采纳建族 + ⌘Z 撤销
    const familySeg = [...document.querySelectorAll('[data-lex-page] .ui-seg-item')].find((el) => (el.querySelector('.ui-seg-label')?.textContent || el.textContent || '').trim() === '词族');
    click(familySeg);
    await until(() => document.querySelector('[data-lex-family-board]'), 4000);
    click(document.querySelector('[data-lex-discover-toggle]'));
    await until(() => document.querySelectorAll('[data-lex-family-suggestion]').length > 0, 8000);
    out.suggestions = document.querySelectorAll('[data-lex-family-suggestion]').length;
    const adoptBtn = [...document.querySelectorAll('[data-lex-family-suggestion] button')].find((el) => (el.textContent || '').includes('采纳建族') || (el.textContent || '').includes('合并重复'));
    out.adoptLabel = adoptBtn ? (adoptBtn.textContent || '').trim() : null;
    click(adoptBtn);
    await sleep(1400);
    out.familyCardsAfter = document.querySelectorAll('[data-lex-family-root]').length;
    out.toastAfterAdopt = (document.querySelector('.toast')?.textContent || '').trim();
    await until(() => document.querySelectorAll('[data-lex-family-root]').length > 0, 8000);
    out.familyRoots = document.querySelectorAll('[data-lex-family-root]').length;
    key('z', { metaKey: true });
    await sleep(800);
    out.afterUndoRoots = document.querySelectorAll('[data-lex-family-root]').length;

    // 复习台：打开 → 翻面不丢词条 → 1 回流 → Z 撤回
    const segs = [...document.querySelectorAll('[data-lex-page] .ui-seg-item')];
    const reviewSeg = segs.find((el) => (el.querySelector('.ui-seg-label')?.textContent || '').trim() === '复习');
    click(reviewSeg);
    await sleep(1000);
    out.reviewStageDom = Boolean(document.querySelector('[data-lex-review-stage]'));
    out.reviewSegLabel = reviewSeg ? (reviewSeg.textContent || '').trim() : null;
    await until(() => document.querySelector('[data-lex-flash]'), 8000);
    out.reviewOpen = Boolean(document.querySelector('[data-lex-flash]'));
    const beforeTerm = text(document.querySelector('[data-lex-flash] .term-text'));
    const flip = document.querySelector('[data-lex-flash-flip]');
    click(flip);
    await sleep(300);
    out.afterFlipHasTerm = Boolean(document.querySelector('[data-lex-flash] .term-text'));
    out.reviewHasExamples = document.querySelectorAll('[data-lex-flash] .answer-example').length;
    out.gradeButtons = document.querySelectorAll('[data-lex-flash] [data-lex-grade]').length;
    const orderBefore = document.querySelectorAll('[data-lex-flash] .term-text').length;
    click(document.querySelector('[data-lex-flash] [data-lex-grade="1"]'));
    await sleep(800);
    out.afterGrade1 = Boolean(document.querySelector('[data-lex-flash]'));
    key('z');
    await sleep(800);
    out.afterUndo = Boolean(document.querySelector('[data-lex-flash]'));
    out.beforeTerm = beforeTerm;

    // 导出弹窗：交互 HTML 主题与进度回流入口存在
    click(document.querySelector('[data-lex-more]'));
    await until(() => document.querySelector('[data-lex-export]'), 2000);
    click(document.querySelector('[data-lex-export]'));
    await until(() => document.querySelector('[data-lex-export-sheet]'), 4000);
    out.exportSheetOpen = Boolean(document.querySelector('[data-lex-export-sheet]'));
    out.exportHtmlOpts = Boolean(document.querySelector('[data-lex-export-html-opts]'));
    out.exportSyncRow = Boolean(document.querySelector('[data-lex-sync-row]'));

    return JSON.stringify(out);
  })()
`;

function prepare() {
  fs.mkdirSync(path.join(BASE, 'data'), { recursive: true });
  fs.mkdirSync(OUT, { recursive: true });
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=320x180:d=6',
    '-f', 'lavfi', '-i', 'sine=frequency=440:duration=6',
    '-shortest', '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac', MEDIA,
  ]);
  fs.writeFileSync(LEXICON, JSON.stringify({ version: 1, cards: CARDS, fillers: { extra: [], muted: [] } }, null, 2));
  fs.writeFileSync(SEED, JSON.stringify({ mediaPath: MEDIA, cues: CUES, devApi: true }));
}

function main() {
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
    KIKUSUB_LEXICON_AUDIO_DIR: path.join(BASE, 'lexicon_audio'),
    KIKUSUB_DEV_SEED: SEED,
    KIKUSUB_DEV_EVAL: EVAL,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '--no-sandbox --disable-gpu').split(/\s+/).filter(Boolean);
  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', '--user-data-dir=' + path.join(BASE, 'profile'), ...extra, '--screenshot=' + SHOT],
      { cwd: path.join(ROOT, 'desktop'), env, encoding: 'utf8', timeout: 150000 },
    );
  } catch (err) {
    stdout = `${err.stdout || ''}\n${err.stderr || ''}`;
  }
  fs.writeFileSync(path.join(BASE, 'electron.log'), stdout);
  const line = stdout.split('\n').reverse().find((entry) => entry.includes('[eval]'));
  if (!line) {
    console.error('没有拿到 [eval] 结果，见 ' + path.join(BASE, 'electron.log'));
    process.exit(1);
  }
  const payload = JSON.parse(line.slice(line.indexOf('[eval]') + 6).trim());
  if (payload.error) {
    console.error('❌ ' + payload.error);
    process.exit(1);
  }
  const failures = [];
  const expect = (cond, label, actual) => { if (!cond) failures.push(`${label}（实际：${JSON.stringify(actual)}）`); };
  expect(payload.captureAudioVisible, '收录弹窗出现原声切片开关', payload.captureAudioVisible);
  expect(Array.isArray(payload.dupCaptureOverflow) && payload.dupCaptureOverflow.length === 0, '重词收录弹窗无文字或边界溢出', payload.dupCaptureOverflow);
  expect(payload.lookupClosedOnEdit === true, '⌘⇧Y 速查点击词条后速查浮层与遮罩关闭', payload.lookupClosedOnEdit);
  expect(payload.editOpenedFromLookup === true, '⌘⇧Y 速查点击词条后编辑弹窗打开', payload.editOpenedFromLookup);
  expect(Array.isArray(payload.editSheetOverflow) && payload.editSheetOverflow.length === 0, '速查跳转编辑弹窗无几何溢出', payload.editSheetOverflow);
  expect(payload.capturedHasOriginalAudio, '收录后抽屉显示播放原片原声', payload.capturedHasOriginalAudio);
  expect(payload.drawerOpen, '详情抽屉打开', payload.drawerOpen);
  expect(payload.drawerExamples === 2, '抽屉展示完整 2 条例句', payload.drawerExamples);
  expect(payload.toolbarHeightWithDrawer > 0 && payload.toolbarHeightWithDrawer <= 36, '开抽屉时工具条仍单行', payload.toolbarHeightWithDrawer);
  expect(payload.editExampleRows === 2, '编辑弹窗展示完整 2 条例句', payload.editExampleRows);
  expect(payload.afterEditDrawerExamples === 2, '编辑保存后仍保留 2 条例句', payload.afterEditDrawerExamples);
  expect(String(payload.afterEditMeaning || '').includes('已改'), '编辑释义已落盘', payload.afterEditMeaning);
  expect(payload.bulkBar, '多选批量条出现', payload.bulkBar);
  expect(payload.suggestions > 0, '词族建议有发现', payload.suggestions);
  expect(payload.familyRoots > 0, '采纳建族后出现词族容器', payload.familyRoots);
  expect(payload.afterUndoRoots === 0, '⌘Z 撤销建族', payload.afterUndoRoots);
  expect(payload.reviewOpen, '复习台打开', payload.reviewOpen);
  expect(payload.afterFlipHasTerm, '翻面后词条仍在', payload.afterFlipHasTerm);
  expect(payload.gradeButtons === 4, '4 档评分按钮', payload.gradeButtons);
  expect(payload.afterGrade1, '1 回流后仍有当前卡', payload.afterGrade1);
  expect(payload.afterUndo, 'Z 撤回后仍有当前卡', payload.afterUndo);
  expect(payload.exportSheetOpen, '导出弹窗打开', payload.exportSheetOpen);
  expect(payload.exportHtmlOpts, '导出弹窗展示 HTML 主题与原声选项', payload.exportHtmlOpts);
  expect(payload.exportSyncRow, '导出弹窗展示离线进度回流入口', payload.exportSyncRow);
  expect(payload.errors.length === 0, '页面无运行时错误', payload.errors);
  if (failures.length) {
    console.error('❌ 词库新界面回归失败：\n  · ' + failures.join('\n  · '));
    console.error('截图：' + SHOT);
    process.exit(1);
  }
  console.log('✅ 词库新界面回归通过');
  console.log('   ' + JSON.stringify(payload));
}

main();
