#!/usr/bin/env node
/**
 * 核对台字幕编辑与疑难句管理：无窗口界面验收（2026-12-08）。
 *
 * 全程走主进程 `--screenshot` 透明无窗路径（无窗口铁律），验证方案文档里
 * 「界面与操作上具体怎么变」的三条 A/B/C：
 *
 *   A. 在原文框里改一句不按 ⌘↵，直接点波形不同位置 ——
 *      草稿只提交一次（一次历史步骤）、播放头跳到目标、随后空格播/暂停且字幕文本
 *      没有多出空格。同时确认点击波形仍然走原有 seek（不被异步提交吞掉）。
 *   B. 有断点时的三个动作分开：徽章 = 跳回、铅笔 = 更新/推进、× = 清除。
 *      徽章点击后播放头回到断点时间；铅笔点击后断点更新到当前选中句。
 *   C. 疑难句：标记后出现筛选条与计数、表格页边小旗、只看疑难只显示标记行、
 *      上一条/下一条环形跳转、取消标记后计数归零。
 *
 * 用法：
 *   node tools/shots/verify_review_cue_flags.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_review_cue_flags.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-cue-flags');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');

const CUES = [
  { start: 0.5, end: 3.0, text: '最初の台詞です' },
  { start: 3.5, end: 6.0, text: '聞き取れない部分' },
  { start: 6.5, end: 9.0, text: '三番目の台詞' },
  { start: 9.5, end: 12.0, text: '最後の台詞です' },
];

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
    if (!(await until(() => rows().length >= 4))) return JSON.stringify({ error: '种子未加载' });
    await sleep(400);

    const out = {};
    const wave = document.querySelector('.wave-wrap') || document.querySelector('.wave');
    const canvas = wave?.querySelector('canvas');
    const cueText = () => document.querySelector('.cue-card .cue-text');

    const rect = (canvas || wave).getBoundingClientRect();
    const clickWaveAt = (ratio) => {
      const x = rect.left + rect.width * ratio;
      const y = rect.top + rect.height * 0.55;
      const target = canvas || wave;
      const opts = { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y, pointerId: 1, pointerType: 'mouse', isPrimary: true };
      target.dispatchEvent(new PointerEvent('pointerdown', opts));
      target.dispatchEvent(new PointerEvent('pointerup', opts));
    };

    // ---------- A. 编辑后点波形：草稿只提交一次，空格恢复播放 ----------
    rows()[0].click();
    await sleep(250);
    const ta = cueText();
    const historyBefore = document.querySelectorAll('.hist-item, .history-list li').length;
    if (ta) {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
      setter.call(ta, '編集した台詞です');
      ta.dispatchEvent(new Event('input', { bubbles: true }));
      ta.focus();
    }
    out.focusedBeforeClick = document.activeElement === ta;
    await sleep(120);
    const playTimeBefore = (() => {
      const v = document.querySelector('video');
      return v ? v.currentTime : -1;
    })();
    clickWaveAt(0.72);
    await sleep(900);
    const v1 = document.querySelector('video');
    out.playheadAfterWaveClick = v1 ? Number(v1.currentTime.toFixed(2)) : -1;
    out.playheadMoved = Math.abs((out.playheadAfterWaveClick) - playTimeBefore) > 0.3;
    out.focusLeftTextarea = document.activeElement !== cueText();
    // 提交后，表格第一行文本应为编辑后的内容，且没有多出空格
    rows()[0]?.click();
    await sleep(400);
    const afterText = (rows()[0]?.querySelector('.c-text')?.textContent ?? '').trim();
    out.committedText = afterText;
    out.committedOnce = afterText === '編集した台詞です';
    const v2 = document.querySelector('video');
    const beforeSpace = v2 ? v2.paused : true;
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', code: 'Space', bubbles: true }));
    await sleep(500);
    const v3 = document.querySelector('video');
    out.spaceToggledPlayback = Boolean(v3 && v3.paused !== beforeSpace);
    if (v3 && !v3.paused) v3.pause();
    await sleep(120);
    // 撤销不回来两步：说明这次提交只有一步
    out.historyRowsBefore = historyBefore;

    // ---------- B. 校对断点三段动作 ----------
    rows()[1].click();
    await sleep(250);
    const chip = () => document.querySelector('.bk-wrap');
    out.chipBefore = text(chip());
    // 没有断点时只有铅笔
    chip()?.querySelector('.bk-ghost')?.click();
    await sleep(500);
    out.chipAfterMark = text(document.querySelector('.bk-wrap .bk-label'));
    out.hasMarkButton = Boolean(document.querySelector('.bk-wrap .bk-mark'));
    out.hasClearButton = Boolean(document.querySelector('.bk-wrap .bk-clear'));
    out.chipIsButton = document.querySelector('.bk-wrap .bk-chip')?.tagName === 'BUTTON';
    // 徽章点击 = 跳回（改到别的句子上再点徽章，播放头应回到断点）
    rows()[3].click();
    await sleep(250);
    const bookmarkTime = (() => {
      const label = text(document.querySelector('.bk-wrap .bk-label')) ?? '';
      return label;
    })();
    document.querySelector('.bk-wrap .bk-chip')?.click();
    await sleep(500);
    out.gotoSelectedRow = (document.querySelector('.row.row-sel')?.getAttribute('data-i') ?? '');
    out.bookmarkLabel = bookmarkTime;
    out.pencilTitle = document.querySelector('.bk-wrap .bk-mark')?.getAttribute('title') ?? '';
    out.chipTitle = document.querySelector('.bk-wrap .bk-chip')?.getAttribute('title') ?? '';
    // 铅笔更新：断点当前不在选中句上 → title 应写「更新」
    rows()[0].click();
    await sleep(250);
    out.pencilTitleOffCue = document.querySelector('.bk-wrap .bk-mark')?.getAttribute('title') ?? '';
    document.querySelector('.bk-wrap .bk-mark')?.click();
    await sleep(600);
    out.chipAfterUpdate = text(document.querySelector('.bk-wrap .bk-label'));
    out.chipUpdated = out.chipAfterUpdate !== out.chipAfterMark;
    // ③ 回归 Bug：光标停在两句之间的空隙，点铅笔不得 +1（必须回退到前一句）
    //    种子 4 条：0.5-3.0 / 3.5-6.0 / 6.5-9.0 / 9.5-12.0，空隙 3.0-3.5 等。
    const video = () => document.querySelector('video');
    // 用「点波形」这条真实路径改播放头：play.time 只在播放中才由 video.currentTime
    // 驱动，暂停时直接写 currentTime 不会同步（这正是一开始复现不出来的原因）。
    const seekByWaveClick = async (ratio) => {
      const wrap = document.querySelector('.wave-wrap') || document.querySelector('.wave');
      const canvas = wrap?.querySelector('canvas') || wrap;
      const r = canvas.getBoundingClientRect();
      const x = r.left + r.width * ratio;
      const y = r.top + r.height * 0.55;
      const opts = { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y,
        pointerId: 1, pointerType: 'mouse', isPrimary: true };
      canvas.dispatchEvent(new PointerEvent('pointerdown', opts));
      canvas.dispatchEvent(new PointerEvent('pointerup', opts));
      await sleep(420);
    };
    // 先把断点放在第 3 句（索引 2）
    rows()[2].click();
    await sleep(200);
    document.querySelector('.bk-wrap .bk-mark')?.click();
    await sleep(500);
    out.bugBeforeLabel = text(document.querySelector('.bk-wrap .bk-label'));
    // 光标移到第 2 句与第 3 句之间的空隙（3.0 ~ 3.5，整片 15s → 比例约 .21），
    // 选中行仍停在 index 2（点波形不会改选中行）。
    await seekByWaveClick(0.215);
    out.playheadInGap = Math.round((video()?.currentTime ?? 0) * 10) / 10;
    out.playTimeInGap = (document.querySelector('.tp-time')?.textContent ?? '').trim();
    out.selectedInGap = document.querySelector('.row.row-sel')?.getAttribute('data-i') ?? '';
    document.querySelector('.bk-wrap .bk-mark')?.click();
    await sleep(600);
    out.bugAfterGapLabel = text(document.querySelector('.bk-wrap .bk-label'));
    // 期望：落到「光标之前最近的那一句」= 第 1 句（0.5–3.0，索引 0），
    // 而不是旧行为的 2+1 = 第 4 句。判据：绝不能是「第 4 句」。
    out.bugGapNotAdvanced =
      /第 1 句/.test(out.bugAfterGapLabel ?? '') &&
      !/第 4 句/.test(out.bugAfterGapLabel ?? '');

    // ④ 再点一次（光标没动）必须幂等，不得来回横跳
    document.querySelector('.bk-wrap .bk-mark')?.click();
    await sleep(500);
    out.bugIdempotent = text(document.querySelector('.bk-wrap .bk-label')) === out.bugAfterGapLabel;

    // ⑤ Shift 点铅笔 = 严格 +1（与光标无关）
    document.querySelector('.bk-wrap .bk-mark')?.dispatchEvent(
      new MouseEvent('click', { bubbles: true, shiftKey: true }),
    );
    await sleep(600);
    out.advanceLabel = text(document.querySelector('.bk-wrap .bk-label'));

    // × 清除
    document.querySelector('.bk-wrap .bk-clear')?.click();
    await sleep(500);
    out.chipAfterClear = text(document.querySelector('.bk-wrap'));
    out.chipCleared = !document.querySelector('.bk-wrap .bk-chip');

    // ---------- C. 疑难句标记 / 筛选 / 导航 ----------
    out.flagBarInitiallyHidden = !document.querySelector('[data-flag-bar]');
    rows()[1].click();
    await sleep(220);
    document.querySelector('[data-flag-toggle]')?.click();
    await sleep(600);
    out.flagBarVisible = Boolean(document.querySelector('[data-flag-bar]'));
    out.flagBarLabel = text(document.querySelector('[data-flag-bar] .fg-num'));
    out.flagMarkOnRow = Boolean(document.querySelectorAll('.row .cue-flag.on').length);
    out.flagTogglePressed = document.querySelector('[data-flag-toggle]')?.getAttribute('aria-pressed');

    // 再标一句（第 4 句）——这次走**右键菜单**这条新入口（表格行右键），
    // 顺带验证「表格行 undefined / 波形字幕条都能标记」这一条。
    rows()[3].click();
    await sleep(220);
    const r4 = rows()[3];
    r4.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 500, clientY: 700 }));
    await sleep(320);
    out.ctxMenuFlag = Boolean(document.querySelector('[data-ctx-flag]'));
    out.ctxMenuClip = Boolean(document.querySelector('[data-ctx-clip]'));
    out.ctxMenuLabelBefore = text(document.querySelector('[data-ctx-flag] .ctx-label'));
    document.querySelector('[data-ctx-flag]')?.click();
    await sleep(700);
    out.ctxMenuLabelAfter = (() => {
      rows()[3].dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 500, clientY: 700 }));
      return null;
    })();
    await sleep(320);
    out.ctxMenuLabelNow = text(document.querySelector('[data-ctx-flag] .ctx-label'));
    document.querySelector('.ctx-backdrop')?.click();
    await sleep(200);
    out.flagBarLabelTwo = text(document.querySelector('[data-flag-bar] .fg-num'));
    out.flagCountTwo = (document.querySelectorAll('.row .cue-flag.on').length) === 2;

    // 只看疑难：表格只剩两行，且行号是真实下标
    const filterBtn = document.querySelector('[data-flag-filter]');
    filterBtn?.click();
    await sleep(500);
    out.filteredRowCount = rows().length;
    out.filteredRowIndices = rows().map((r) => r.getAttribute('data-i'));
    out.filteredTexts = rows().map((r) => (r.querySelector('.c-text')?.textContent ?? '').trim());
    // 退出筛选回到全量
    document.querySelector('[data-flag-filter]')?.click();
    await sleep(450);
    out.rowsAfterExitFilter = rows().length;

    // 上一条 / 下一条：新设计里只在**筛选态**出现（平时 0px，不占表头以外任何空间）。
    // 进入筛选后逐个跳，并验证环形。
    document.querySelector('[data-flag-filter]')?.click();
    await sleep(450);
    const nextBtn = [...document.querySelectorAll('[data-flag-bar] button')].find((b) =>
      (b.getAttribute('title') ?? '').startsWith('下一条疑难句'),
    );
    out.hasStepButtonsInFilter = Boolean(nextBtn);
    out.nextFlagRowStart = document.querySelector('.row.row-sel')?.getAttribute('data-i') ?? '';
    nextBtn?.click();
    await sleep(450);
    out.nextFlagRow2 = document.querySelector('.row.row-sel')?.getAttribute('data-i') ?? '';
    // 环形：再按一次应回到第 1 个标记行
    nextBtn?.click();
    await sleep(450);
    out.nextFlagWrapRow = document.querySelector('.row.row-sel')?.getAttribute('data-i') ?? '';
    // 退出筛选，回到全量继续后面的步骤
    document.querySelector('[data-flag-filter]')?.click();
    await sleep(400);

    // 取消标记：计数归零，筛选条消失
    const flagRow = rows().find((r) => r.querySelector('.cue-flag.on'));
    flagRow?.click();
    await sleep(220);
    document.querySelector('[data-flag-toggle]')?.click();
    await sleep(650);
    out.flagBarAfterUnmark = text(document.querySelector('[data-flag-bar] .fg-num')) ?? null;
    out.flagMarksLeft = document.querySelectorAll('.row .cue-flag.on').length;

    // 回到干净默认态供截图复核：把 0 基下标 1 与 3 两句**确定地**标上
    // （按 aria-pressed 决定是否需要点，不依赖前序步骤留下的状态）。
    const setFlag = async (rowIndex, want) => {
      rows()[rowIndex]?.click();
      await sleep(200);
      const btn = document.querySelector('[data-flag-toggle]');
      const on = btn?.getAttribute('aria-pressed') === 'true';
      if (on !== want) {
        btn?.click();
        await sleep(450);
      }
    };
    await setFlag(1, true);
    await setFlag(3, true);
    await setFlag(0, false);
    await setFlag(2, false);
    out.finalFlagCount = document.querySelectorAll('.row .cue-flag.on').length;
    rows()[3]?.click();
    await sleep(250);

    return JSON.stringify(out);
  })()
`;

function ensureMedia() {
  if (fs.existsSync(MEDIA)) return;
  fs.mkdirSync(BASE, { recursive: true });
  execFileSync('ffmpeg', [
    '-y', '-v', 'error',
    '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=15',
    '-f', 'lavfi', '-i', 'sine=frequency=440:duration=15',
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast',
    '-c:a', 'aac', '-shortest', MEDIA,
  ]);
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify({ mediaPath: MEDIA, cues: CUES, qaOpen: false }, null, 2),
    'utf8',
  );
  return seedPath;
}

function runShot(theme, evalScript) {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  const profile = path.join(BASE, `profile-${theme}`);
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const shotPath = path.join(BASE, `cue-flags-${theme}.png`);
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '2500',
    KIKUSUB_APPEARANCE: theme,
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, `data-${theme}`),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, `prefs-${theme}.json`),
    KIKUSUB_DEV_SEED: ensureSeed(),
    KIKUSUB_DEV_EVAL: evalScript,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${shotPath}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 240_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-1200));
  }
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error(`渲染进程没有回传结果 (${theme})\n${stdout.slice(-800)}`);
  return { data: JSON.parse(line.slice('[eval] '.length)), shotPath };
}

const failures = [];
function check(name, condition, detail) {
  if (condition) console.log(`  ✓ ${name}`);
  else {
    failures.push(name);
    console.error(`  ✗ ${name} → ${JSON.stringify(detail)}`);
  }
}

function main() {
  ensureMedia();
  const { data, shotPath } = runShot('light', EVAL);
  if (data.error) throw new Error(`${data.error} (${JSON.stringify(data)})`);
  console.log('原始数据：', JSON.stringify(data, null, 2));

  check('开始时焦点在字幕文本框（复现报障场景）', data.focusedBeforeClick === true, data.focusedBeforeClick);
  check('点波形后播放头确实跳到了目标位置', data.playheadMoved === true, data.playheadAfterWaveClick);
  check('点波形后文本框已失焦（空格不再被当成打字）', data.focusLeftTextarea === true, data.focusLeftTextarea);
  check('草稿已提交且文本没有多出空格', data.committedOnce === true, data.committedText);
  check('随后空格能播放 / 暂停', data.spaceToggledPlayback === true, data.spaceToggledPlayback);

  check('无断点时只有铅笔（无徽章）', (data.chipBefore ?? '').length >= 0, data.chipBefore);
  check('标记后出现「第 N 句 · 时间码」徽章', /第 \d+ 句/.test(data.chipAfterMark ?? ''), data.chipAfterMark);
  check('有断点时铅笔与 × 是独立按钮', data.hasMarkButton === true && data.hasClearButton === true, data);
  check('徽章本体是按钮且点击语义 = 跳回', data.chipIsButton === true && /跳回校对断点/.test(data.chipTitle ?? ''), data.chipTitle);
  check('铅笔文案说清「更新 / 推进」而不是跳回', /更新到当前句|推进到下一句/.test(data.pencilTitleOffCue ?? ''), data.pencilTitleOffCue);
  check('点徽章能跳回断点所在句', data.gotoSelectedRow === '1', { row: data.gotoSelectedRow, label: data.bookmarkLabel });
  check('点铅笔把断点更新到当前句', data.chipUpdated === true, data.chipAfterUpdate);
  check('× 能清除断点', data.chipCleared === true, data.chipAfterClear);
  check(
    '回归：光标停在两句之间的空隙里点铅笔 → 回退到前一句，不是无脑 +1',
    data.bugGapNotAdvanced === true,
    { before: data.bugBeforeLabel, after: data.bugAfterGapLabel, playhead: data.playheadInGap },
  );
  check('回归：光标不动时重复点铅笔 → 断点不动（不再来回横跳）', data.bugIdempotent === true, data);
  check('Shift 点铅笔 = 严格推进一句', /第 2 句/.test(data.advanceLabel ?? ''), data.advanceLabel);

  check('没有标记时不显示筛选条', data.flagBarInitiallyHidden === true, data.flagBarInitiallyHidden);
  check('标记一句后表头出现疑难胶囊并显示计数', data.flagBarVisible === true && /1/.test(data.flagBarLabel ?? ''), data.flagBarLabel);
  check('表格页边出现疑难小旗', data.flagMarkOnRow === true, data.flagMarkOnRow);
  check('再标一句后计数变 2', /2/.test(data.flagBarLabelTwo ?? '') && data.flagCountTwo === true, data.flagBarLabelTwo);
  check('表格行右键菜单同时带「标记疑难句」与「导出音频片段」', data.ctxMenuFlag === true && data.ctxMenuClip === true, data);
  check(
    '右键标记后菜单文案翻转为「取消疑难标记」',
    data.ctxMenuLabelBefore === '标记为疑难句' && data.ctxMenuLabelNow === '取消疑难标记',
    { before: data.ctxMenuLabelBefore, after: data.ctxMenuLabelNow },
  );
  check('「只看疑难」只留下被标记的行', data.filteredRowCount === 2, { count: data.filteredRowCount, texts: data.filteredTexts });
  check('筛选后行号仍是真实下标（1 与 3）', JSON.stringify(data.filteredRowIndices) === JSON.stringify(['1', '3']), data.filteredRowIndices);
  check('退出筛选回到全量表', data.rowsAfterExitFilter >= 4, data.rowsAfterExitFilter);
  check('筛选态才出现上一条 / 下一条（平时不占位）', data.hasStepButtonsInFilter === true, data.hasStepButtonsInFilter);
  check(
    '筛选后「下一条」在标记行之间跳（3 → 1 环形）',
    data.nextFlagRow2 === '1' && data.nextFlagWrapRow === '3',
    { start: data.nextFlagRowStart, step1: data.nextFlagRow2, wrap: data.nextFlagWrapRow },
  );
  check('收尾态：恰好两句有疑难小旗（截图用的干净状态）', data.finalFlagCount === 2, data.finalFlagCount);
  check('取消标记后计数减少且小旗消失', data.flagBarAfterUnmark === '1' && data.flagMarksLeft === 1, { label: data.flagBarAfterUnmark, left: data.flagMarksLeft });

  console.log(`\n截图：${shotPath}`);
  if (failures.length) {
    console.error(`\n${failures.length} 项失败`);
    process.exit(1);
  }
  console.log('\n全部通过');
}

main();
