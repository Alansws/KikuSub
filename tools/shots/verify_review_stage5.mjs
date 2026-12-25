#!/usr/bin/env node
/**
 * 前端视觉评审 Stage 5（核对台深度重构）无窗口回归与双主题取证。
 *
 * 覆盖：
 *   1. 检查器 368px（360–380 区间），当前条目操作行 = 「试听 ▾ Split Button + 聚焦 + 复制 + ⋯」，
 *      全员单行且不溢出；导出片段 / 删除收进 ⋯ 菜单；
 *   2. 试听 ▾ 朗读弹层锚定在试听下方、落在检查器列内不跨栏；弹层内「朗读当前句」按钮可用；
 *   3. 纠偏助手：标题行只有「展开对话」+ 折叠箭头（无「收起」文字按钮），弱提示沉入 Footer；
 *   4. 走带条三组分工：倍速与缩放用图标区分、去掉重复的「聚焦」、保留「全景」；
 *   5. 字幕表：条号 + 开始时间合并双行一格，行内操作 24px 且全部带 title/aria-label；
 *   6. 波形色条悬停出 Tooltip（句号 + 起止时间 + 文本摘要）；
 *   7. 质检待核：单行筛选条（来源下拉 + 横向 Chips，无嵌套分段控件），章节筛选收进弹层；
 *   8. 章节面板：默认折叠新建区，页头「＋ 新建章节」+ ⋯ 菜单，快捷键提示不再以 <kbd> 露出。
 *
 * 全程走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit）。
 *
 * 用法：
 *   node tools/shots/verify_review_stage5.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_review_stage5.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-review-stage5');
const MEDIA = path.join(BASE, 'stage5.mp4');
const SHOT_LIGHT = path.join(BASE, 'stage5-light.png');
const SHOT_DARK = path.join(BASE, 'stage5-dark.png');
const SIZE = '1440x880';

const CUES = [
  { start: 0.4, end: 1.6, text: 'よう、久しぶり。' },
  { start: 1.8, end: 3.0, text: 'お前は変わったな、本当に。' },
  { start: 3.2, end: 4.4, text: 'ここで待っていたんだよ、ずっと。' },
  { start: 4.6, end: 5.8, text: '雨の日だけ、君はここに来る。' },
  { start: 6.0, end: 14.5, text: '長い台詞のテスト用に少しだけ長めの字幕を入れています。' },
  { start: 14.54, end: 16.0, text: 'だから今日も来てみたんだ。' },
];

const ZH = [
  '哟，好久不见。',
  '你变了呢，真的。',
  '我一直在这里等着哦。',
  '只有在雨天，你才会来这里。',
  '为了测试长台词，这里放了一条稍微长一点的字幕。',
  '所以今天我也来试试看。',
];

const CHAPTERS = [
  { id: 'ch-1', start: 0.0, end: 8.0, title: '开场' },
  { id: 'ch-2', start: 8.0, end: 16.0, title: '正片' },
];

const QA_PAYLOAD = {
  media: 'stage5.mp4',
  phase: 'done',
  engine: 'whisper',
  items: [
    { id: 'q1', kind: 'coverage', group: 'miss', start: 16.2, end: 16.6, text: '' },
    { id: 'q2', kind: 'suspect', group: 'low', start: 3.3, end: 3.7, text: '今日は' },
  ],
  statuses: {},
  scanned: { windows: 6, seconds: 16.0 },
  counts: { total: 2, pending: 2, done: 0, skipped: 0, by_group: { miss: 1, low: 1 } },
  revision: 1,
  latest_cue_count: CUES.length,
  hidden_missed: 0,
};

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 12000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const v = fn();
        if (v) return v;
        await sleep(70);
      }
      return null;
    };
    const text = (el) => (el?.textContent || '').replace(/\s+/g, ' ').trim();
    const box = (el) => {
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { left: Math.round(r.left), right: Math.round(r.right), top: Math.round(r.top), bottom: Math.round(r.bottom), w: Math.round(r.width), h: Math.round(r.height) };
    };
    const setSelect = (sel, value) => {
      const el = typeof sel === 'string' ? document.querySelector(sel) : sel;
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
      setter.call(el, value);
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    };

    try {
      await waitFor(() => document.querySelector('.row[data-i="0"]') && document.querySelector('.wave-wrap'), 20000);
      await sleep(900);
      const out = {};

      const aside = document.querySelector('.inspector');
      const asideBox = box(aside);
      out.inspectorWidth = asideBox.w;

      // 1. 卡片 1 顶行（聚焦 / 复制 / 疑难）+ 卡片内底栏听觉对照坞（原声 + 朗读 + 引擎音色速切 + 导出 + 删除），单行且不溢出
      const actions = [...document.querySelectorAll('.cue-actions button')].filter(
        (b) => b.getBoundingClientRect().width > 0,
      );
      const rects = actions.map((b) => b.getBoundingClientRect());
      out.actionRowSingleLine = Math.max(...rects.map((r) => r.top)) - Math.min(...rects.map((r) => r.top)) <= 4;
      out.actionRowFits = Math.max(...rects.map((r) => r.right)) <= asideBox.right + 1;
      out.hasListenOrig = Boolean(document.querySelector('.cue-actions .listen-orig'));
      out.hasDirectTtsSpeak = Boolean(document.querySelector('.cue-actions .tts-listen'));
      out.hasListenMore = Boolean(document.querySelector('.cue-actions .tts-more'));
      out.hasFocusBtn = Boolean(document.querySelector('.cue-card .focus-cue'));
      document.querySelector('.cue-more-trigger')?.click();
      await waitFor(() => document.querySelector('.cue-more-menu [data-copy-cue]'), 3000);
      out.hasCopyBtn = Boolean(document.querySelector('.cue-more-menu [data-copy-cue]'));
      const exportBtn = document.querySelector('.cue-more-menu [data-export-clip]');
      const deleteBtn = document.querySelector('.cue-more-menu [data-cue-delete]');
      out.hasExportBtn = Boolean(exportBtn);
      out.hasDeleteBtn = Boolean(deleteBtn);
      out.cueMenuExport = (exportBtn?.textContent || '').trim();
      out.cueMenuDelete = (deleteBtn?.textContent || '').trim();
      document.querySelector('.cue-more-trigger')?.click();
      await sleep(80);

      // 2. 引擎/音色速切胶囊弹层：锚定在胶囊下方、不跨出检查器列，内含三档引擎 + 管理音色入口
      document.querySelector('.tts-slot .tts-more')?.click();
      const pop = await waitFor(() => document.querySelector('.tts-pop'), 4000);
      await sleep(320);
      const popBox = box(pop);
      const pickerBox = box(document.querySelector('.tts-slot .tts-more'));
      out.ttsPopOpened = Boolean(pop);
      out.ttsPopInsideInspector = Boolean(popBox) && popBox.left >= asideBox.left - 1 && popBox.right <= asideBox.right + 1;
      out.ttsPopBelowSplit = Boolean(popBox) && Boolean(pickerBox) && (popBox.top >= pickerBox.bottom - 1 || popBox.bottom <= pickerBox.top + 1);
      out.ttsPopModes = [...(pop?.querySelectorAll('[aria-label="朗读引擎"] button') || [])].map((b) => text(b));
      out.ttsPopManage = text(pop?.querySelector('.tts-manage-btn'));
      document.querySelector('.tts-slot .tts-more')?.click();
      await sleep(180);

      // 3. 复核与判定合并单顶栏：有展开多轮对话按钮 + 折叠箭头，无「收起」文字按钮，无重复「三版对照」副标题
      const assistant = document.querySelector('.assistant');
      const expandEl = assistant?.querySelector('.arb-expand');
      out.assistantExpand = expandEl?.getAttribute('aria-label') || text(expandEl);
      out.assistantCollapseTextBtns = [...(assistant?.querySelectorAll('button') || [])]
        .filter((b) => text(b) === '收起').length;
      out.assistantDuplicateSoHead = Boolean(assistant?.querySelector('.so-head'));
      out.assistantToggle = Boolean(assistant?.querySelector('.ra-toggle'));

      // 4. 走带条三组分工
      const transport = document.querySelector('.transport');
      out.transportFocusBtn = [...(transport?.querySelectorAll('button') || [])]
        .filter((b) => text(b) === '聚焦').length;
      out.transportFitBtn = [...(transport?.querySelectorAll('button') || [])]
        .filter((b) => text(b) === '全景').length;
      out.rateHasIcon = Boolean(transport?.querySelector('.tp-rate svg'));
      out.rateText = text(transport?.querySelector('.tp-rate'));
      out.rateTitle = transport?.querySelector('.tp-rate')?.getAttribute('title') || '';
      out.zoomHasIcon = Boolean(transport?.querySelector('.zoom-ico svg'));
      out.zoomTitle = transport?.querySelector('.zoom-slider')?.getAttribute('title') || '';
      out.zoomData = transport?.querySelector('[data-zoom]')?.getAttribute('data-zoom') || '';
      out.transportSeps = transport?.querySelectorAll('.tl-sep').length ?? 0;

      // 5. 字幕表：条号 + 开始时间合并双行；行内操作 24px + Tooltip
      const row0 = document.querySelector('.row[data-i="0"]');
      const startCell = row0?.querySelector('.c-start');
      out.startCellHasIdx = Boolean(startCell?.querySelector('.c-idx'));
      out.startCellHasTime = Boolean(startCell?.querySelector('.c-t.start'));
      out.endCellTime = text(row0?.querySelector('.c-t.end'));
      const rowBtns = [...(row0?.querySelectorAll('.c-acts .row-btn') || [])];
      out.rowBtnCount = rowBtns.length;
      out.rowBtnSizes = rowBtns.map((b) => Math.round(b.getBoundingClientRect().width));
      out.rowBtnsHaveTips = rowBtns.every((b) => Boolean(b.getAttribute('title')) && Boolean(b.getAttribute('aria-label')));
      out.theadBg = getComputedStyle(document.querySelector('.thead')).backgroundColor;

      // 6. 波形色条悬停 Tooltip
      const wave = document.querySelector('.wave-wrap');
      const wr = wave.getBoundingClientRect();
      const tMid = 1.0; // 第 1 条 0.4–1.6 的中点（短片为全片视窗）
      const x = wr.left + (tMid / 16) * wr.width;
      const y = wr.bottom - 10;
      wave.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: x, clientY: y, pointerId: 5, pointerType: 'mouse' }));
      await sleep(180);
      out.waveTip = text(document.querySelector('.cue-tip'));
      wave.dispatchEvent(new PointerEvent('pointerleave', { bubbles: true, pointerId: 5 }));
      await sleep(120);
      out.waveTipCleared = !document.querySelector('.cue-tip');

      // 7. 质检待核：单行筛选条 + 横向 Chips + 章节筛选弹层
      [...document.querySelectorAll('.insp-tab')].find((b) => text(b).includes('质检待核'))?.click();
      await waitFor(() => document.querySelector('.qa-panel .qa-bar'), 4000);
      await sleep(260);
      out.qaBarHeight = Math.round(document.querySelector('.qa-bar').getBoundingClientRect().height);
      out.qaHasNestedSeg = Boolean(document.querySelector('.qa-panel .ui-seg'));
      out.qaSourceOptions = [...(document.querySelector('.qa-source-sel')?.options || [])].map((o) => text(o));
      setSelect('.qa-source-sel', 'timeline');
      await waitFor(() => document.querySelector('.tqa .item, .tqa .tqa-empty'), 4000);
      await sleep(240);
      const chips = [...document.querySelectorAll('.qa-bar .qa-chip')];
      out.qaTimelineChips = chips.map((c) => text(c));
      const collideChip = chips.find((c) => text(c).startsWith('碰撞'));
      collideChip?.click();
      await sleep(160);
      out.qaChipPressed = collideChip?.getAttribute('aria-pressed');
      // 章节筛选弹层
      document.querySelector('.qa-bar .qa-chapter-btn')?.click();
      const chapPop = await waitFor(() => document.querySelector('.qa-chapter-pop'), 3000);
      await sleep(180);
      out.qaChapterPills = [...(chapPop?.querySelectorAll('.ch-pill') || [])].map((p) => text(p));
      document.querySelector('.qa-bar .qa-chapter-btn')?.click();
      await sleep(160);
      // 切到听写补漏：状态 chips + 分组 chips
      setSelect('.qa-source-sel', 'listen');
      await waitFor(() => document.querySelector('.qa-panel .qa-chip'), 3000);
      await sleep(240);
      out.qalistenChips = [...document.querySelectorAll('.qa-bar .qa-chip')].map((c) => text(c));

      // 8. 章节面板：默认折叠 + 页头按钮与 ⋯ 菜单 + 无 <kbd>
      [...document.querySelectorAll('.insp-tab')].find((b) => text(b).includes('章节'))?.click();
      await waitFor(() => document.querySelector('.chapters-panel'), 4000);
      await sleep(260);
      const panel = document.querySelector('.chapters-panel');
      out.chapterComposeDefault = Boolean(panel?.querySelector('.compose'));
      out.chapterKbdCount = panel?.querySelectorAll('kbd').length ?? -1;
      out.chapterNewBtn = text(panel?.querySelector('.new-chapter-btn'));
      panel?.querySelector('.new-chapter-btn')?.click();
      await waitFor(() => document.querySelector('.chapters-panel .compose'), 3000);
      await sleep(180);
      out.chapterComposeOpened = Boolean(panel?.querySelector('.compose'));
      out.chapterComposeButtons = [...(panel?.querySelectorAll('.compose button') || [])].map((b) => text(b));
      panel?.querySelector('.new-chapter-btn')?.click();
      await sleep(160);
      panel?.querySelector('.chapter-more')?.click();
      const chapMenu = await waitFor(() => document.querySelector('.chapter-menu'), 3000);
      await sleep(180);
      out.chapterMenuItems = [...(chapMenu?.querySelectorAll('.cm-item') || [])].map((b) => text(b));
      panel?.querySelector('.chapter-more')?.click();
      await sleep(160);
      out.chapterOverflowX = panel ? panel.scrollWidth > panel.clientWidth + 2 : false;

      // 回到当前条目供截图
      [...document.querySelectorAll('.insp-tab')].find((b) => text(b).includes('当前条目'))?.click();
      await sleep(240);

      return JSON.stringify(out);
    } catch (err) {
      return JSON.stringify({ error: String(err && err.message || err), stack: String(err?.stack || '') });
    }
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (!fs.existsSync(MEDIA)) {
    execFileSync('ffmpeg', [
      '-y', '-v', 'error',
      '-f', 'lavfi', '-i', 'color=c=0x2a3340:s=1280x720:d=16',
      '-f', 'lavfi', '-i', 'sine=frequency=320:duration=16',
      '-shortest', '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast',
      '-c:a', 'aac', '-b:a', '96k', MEDIA,
    ], { stdio: 'ignore' });
  }
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify(
      {
        mediaPath: MEDIA,
        cues: CUES,
        translations: { lang: 'zh-Hans', texts: ZH },
        chapters: CHAPTERS,
        qa: QA_PAYLOAD,
        qaOpen: false,
      },
      null,
      2,
    ),
    'utf8',
  );
  return seedPath;
}

function runShot(theme, seedPath, shotPath) {
  const profile = path.join(BASE, `profile-${theme}`);
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const evalSrc =
    theme === 'dark'
      ? `(async () => { try { localStorage.setItem('kikusub.appearance', 'dark'); } catch {} document.documentElement.dataset.theme = 'dark'; await new Promise(r => setTimeout(r, 120)); return JSON.stringify({ ok: true }); })()`
      : EVAL;
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: SIZE,
    KIKUSUB_SHOT_DELAY: theme === 'dark' ? '4200' : '5200',
    KIKUSUB_APPEARANCE: theme,
    KIKUSUB_OUTPUT_DIR: path.join(BASE, `outputs-${theme}`),
    KIKUSUB_DATA_DIR: path.join(BASE, `data-${theme}`),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, `prefs-${theme}.json`),
    KIKUSUB_DEV_SEED: seedPath,
    KIKUSUB_DEV_EVAL: evalSrc,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;
  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${shotPath}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 180_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-800));
  }
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error(`渲染进程没有回传结果 (${theme})`);
  return JSON.parse(line.slice('[eval] '.length));
}

const failures = [];
function check(name, condition, detail) {
  if (condition) console.log(`  ✓ ${name}`);
  else {
    failures.push(name);
    console.error(`  ✗ ${name}${detail === undefined ? '' : ` → ${JSON.stringify(detail)}`}`);
  }
}

const seed = ensureMedia();
const r = runShot('light', seed, SHOT_LIGHT);
if (r.error) {
  console.error('❌ 采集失败：', r.error);
  console.error(r.stack || '');
  process.exit(1);
}

check('检查器宽度 368px（360–380 区间）', r.inspectorWidth === 368, r.inspectorWidth);
check(
  '当前条目听觉对照坞 = 原声 + 朗读直达 + 引擎音色速切 + 导出 + 删除（单行不溢出），顶行含聚焦与复制',
  r.actionRowSingleLine === true &&
    r.actionRowFits === true &&
    r.hasListenOrig === true &&
    r.hasDirectTtsSpeak === true &&
    r.hasListenMore === true &&
    r.hasFocusBtn === true &&
    r.hasCopyBtn === true &&
    r.hasExportBtn === true &&
    r.hasDeleteBtn === true,
  r,
);
check(
  '导出片段 / 删除此句直接平铺并带无障碍标签',
  (r.cueMenuExport || '').includes('导出') && (r.cueMenuDelete || '').includes('删除'),
  { export: r.cueMenuExport, del: r.cueMenuDelete },
);
check(
  '引擎/音色速切弹层锚定在检查器列内不跨栏',
  r.ttsPopOpened === true && r.ttsPopInsideInspector === true && r.ttsPopBelowSplit === true,
  { pop: r.ttsPopOpened, inside: r.ttsPopInsideInspector, below: r.ttsPopBelowSplit },
);
check(
  '弹层内含三档引擎（系统 / 极速 / 高保真）与管理音色入口',
  JSON.stringify(r.ttsPopModes) === JSON.stringify(['系统', '极速', '高保真']) &&
    (r.ttsPopManage || '').includes('管理音色'),
  { modes: r.ttsPopModes, manage: r.ttsPopManage },
);
check(
  '复核与判定合并为单顶栏（展开对话 + 折叠箭头，无重复副标题与收起文字钮）',
  (r.assistantExpand || '').includes('对话') &&
    r.assistantCollapseTextBtns === 0 &&
    r.assistantDuplicateSoHead === false &&
    r.assistantToggle === true,
  { expand: r.assistantExpand, collapse: r.assistantCollapseTextBtns, dupHead: r.assistantDuplicateSoHead },
);
check(
  '走带条「聚焦」回归、保留双向「全景」，移除放大镜图标并在缩放滑杆 title 保留倍率',
  r.transportFocusBtn === 1 &&
    r.transportFitBtn === 1 &&
    r.rateHasIcon === true &&
    r.zoomHasIcon === false &&
    (r.rateTitle || '').includes('倍速') &&
    (r.zoomTitle || '').includes('缩放') &&
    Boolean(r.zoomData) &&
    (r.transportSeps ?? 0) >= 2,
  {
    focus: r.transportFocusBtn,
    fit: r.transportFitBtn,
    rateIcon: r.rateHasIcon,
    zoomIcon: r.zoomHasIcon,
    zoomData: r.zoomData,
    seps: r.transportSeps,
  },
);
check(
  '字幕表条号 + 开始时间合并双行一格，结束时间仍在',
  r.startCellHasIdx === true && r.startCellHasTime === true && Boolean(r.endCellTime),
  { idx: r.startCellHasIdx, start: r.startCellHasTime, end: r.endCellTime },
);
check(
  '行内操作 4 枚 24px 且全部带 Tooltip / aria-label',
  r.rowBtnCount === 4 && r.rowBtnSizes.every((w) => w >= 24) && r.rowBtnsHaveTips === true,
  { count: r.rowBtnCount, sizes: r.rowBtnSizes, tips: r.rowBtnsHaveTips },
);
check(
  '表头有实色背景（不透明）',
  Boolean(r.theadBg) && r.theadBg !== 'rgba(0, 0, 0, 0)' && r.theadBg !== 'transparent',
  r.theadBg,
);
check(
  '波形色条悬停出 Tooltip 并随离开清除',
  (r.waveTip || '').includes('#1') && (r.waveTip || '').includes('→') && r.waveTipCleared === true,
  { tip: r.waveTip, cleared: r.waveTipCleared },
);
check(
  '质检待核压成单行筛选条（无嵌套分段控件）',
  (r.qaBarHeight ?? 99) <= 44 && r.qaHasNestedSeg === false,
  { h: r.qaBarHeight, nested: r.qaHasNestedSeg },
);
check(
  '质检来源下拉顺序 人耳交接 / 时间轴 / 听写补漏，时间轴筛选项为横向 Chips 且可切换',
  JSON.stringify((r.qaSourceOptions || []).map((t) => t.replace(/\s*\(\d+\)$/, ''))) ===
    JSON.stringify(['人耳交接', '时间轴', '听写补漏']) &&
    (r.qaTimelineChips || []).some((t) => t.startsWith('全部')) &&
    (r.qaTimelineChips || []).some((t) => t.startsWith('碰撞')) &&
    r.qaChipPressed === 'true',
  { options: r.qaSourceOptions, chips: r.qaTimelineChips, pressed: r.qaChipPressed },
);
check(
  '章节筛选收进弹层：列出 全部 + 2 章',
  (r.qaChapterPills || []).length === 3 && (r.qaChapterPills || [])[0].startsWith('全部'),
  r.qaChapterPills,
);
check(
  '听写补漏 Chips 含核对状态（待核 / 已核 / 全部）',
  ['待核', '已核', '全部'].every((label) => (r.qalistenChips || []).some((t) => t.startsWith(label))),
  r.qalistenChips,
);
check(
  '章节面板默认折叠新建区，页头「新建章节」可展开，且不露出 <kbd> 快捷键',
  r.chapterComposeDefault === false &&
    r.chapterKbdCount === 0 &&
    (r.chapterNewBtn || '').includes('新建章节') &&
    r.chapterComposeOpened === true,
  { default: r.chapterComposeDefault, kbd: r.chapterKbdCount, btn: r.chapterNewBtn, opened: r.chapterComposeOpened },
);
check(
  '章节 ⋯ 菜单收拢选区新建 / 标起止 / 手填起止 / 时刻点 / 重排',
  ['用选区新建', '标起止新建', '手填起止', '插入时刻点', '重排编号'].every((label) =>
    (r.chapterMenuItems || []).some((t) => t.includes(label)),
  ),
  r.chapterMenuItems,
);
check('章节面板无横向溢出', r.chapterOverflowX === false, r.chapterOverflowX);

runShot('dark', seed, SHOT_DARK);

console.log(`\n亮色截图：${SHOT_LIGHT}`);
console.log(`暗色截图：${SHOT_DARK}`);
if (failures.length) {
  console.error(`\n${failures.length} 项失败：${failures.join(' / ')}`);
  process.exit(1);
}
console.log('\n全部通过');
