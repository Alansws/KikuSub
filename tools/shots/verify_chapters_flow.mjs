#!/usr/bin/env node
/**
 * Track B · Phase 6（Step 6.3）无窗口章节系统全链路交互与视觉验收脚本：
 *
 * 1. 注入 180s 测试媒体、6 条字幕、部分译文、1 条人耳交接记录，以及故意倒挂的章节
 *    （章节三 40–75s、章节一 80–125s、章节二 130–175s，同时片头 0–40s 为未覆盖空白段）；
 * 2. 在浅色与深色双主题下全程走 `--screenshot` 透明取帧路径（严守无窗口铁律），真 DOM 断言：
 *    - 章节面板展示「编号与时间顺序倒挂」提示条与「未划章空白段 · 补建空白段章节」快捷条；
 *    - 驾驶舱列表正确渲染每章字幕句数、已译/待译状态胶囊、可点「人耳 1」胶囊，且无横向溢出；
 *    - `ChapterTrack` 在宽度充足的色条上常驻显示 `.bar-pill` 章节标题；
 *    - 点击「设为范围」后点击「按时间重排编号」：列表变为 章节一/二/三，切到翻译页
 *      `ClipScopePicker` 同步刷新为 `章节一` 且下拉项显示句数与已译进度；
 *    - 回到核对台按 `⌘Z` 单步撤销：恢复为倒挂前的 章节三/一/二；
 *    - 核对台全局直接按 `I` / `O` 弹出轻量浮动 `ChapterDraftBar`，输入标题并按 `Enter` 直接保存新章；
 * 3. 输出双主题截图路径供 `read_file` 人工/Agent 目视复核。
 */

import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-chapters-flow');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT_LIGHT = path.join(BASE, 'chapters-light.png');
const SHOT_DARK = path.join(BASE, 'chapters-dark.png');

const CUES = [
  { start: 42.0, end: 46.0, text: 'おはようございます' },
  { start: 52.0, end: 56.0, text: 'ヘッドホンでお聴きください' },
  { start: 85.0, end: 90.0, text: 'ここから本編です' },
  { start: 100.0, end: 105.0, text: 'よろしくお願いします' },
  { start: 135.0, end: 140.0, text: '次のシーンへ移ります' },
  { start: 155.0, end: 160.0, text: 'ありがとうございました' },
];

const TRANSLATIONS = {
  lang: 'zh-Hans',
  texts: [
    '早上好',
    '请使用耳机收听',
    '从这里开始正片',
    '',
    '',
    '',
  ],
};

const CHAPTERS = [
  { id: 'ch-head', start: 40.0, end: 75.0, title: '章节三' },
  { id: 'ch-1', start: 80.0, end: 125.0, title: '章节一' },
  { id: 'ch-2', start: 130.0, end: 175.0, title: '章节二' },
];

const HANDOFFS = [
  {
    start: 60.0,
    end: 65.0,
    reason: '静音区检测到画面文字（has_onscreen_text=true）',
    tried_attempts: ['local_vision(has_onscreen_text=true)'],
    raw_dbfs: -38.0,
    vocals_dbfs: -50.0,
  },
];

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) return;
  execFileSync(
    'ffmpeg',
    [
      '-hide_banner',
      '-loglevel',
      'error',
      '-f',
      'lavfi',
      '-i',
      'testsrc=size=320x180:rate=10:duration=180',
      '-f',
      'lavfi',
      '-i',
      'sine=frequency=440:duration=180',
      '-shortest',
      '-c:v',
      'libx264',
      '-pix_fmt',
      'yuv420p',
      '-c:a',
      'aac',
      '-y',
      MEDIA,
    ],
    { stdio: 'ignore' },
  );
}

function buildSeed(theme) {
  const file = path.join(BASE, `seed-${theme}.json`);
  fs.writeFileSync(
    file,
    JSON.stringify({
      mediaPath: MEDIA,
      cues: CUES,
      translations: TRANSLATIONS,
      chapters: CHAPTERS,
      handoffs: HANDOFFS,
    }),
  );
  return file;
}

function makeEval(theme) {
  return String.raw`
    (async () => {
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      document.documentElement.dataset.theme = ${JSON.stringify(theme)};
      await sleep(700);

      // 1. 打开检查器「章节」页签
      const tabBtns = [...document.querySelectorAll('.insp-tabs button')];
      const chTab = tabBtns.find((b) => (b.textContent || '').includes('章节'));
      if (chTab) {
        chTab.click();
        await sleep(450);
      }

      const readTitles = () =>
        [...document.querySelectorAll('.chapters-panel .list .item .t')].map((el) =>
          (el.textContent || '').trim(),
        );

      const initialTitles = readTitles();
      const hasOrderBannerBefore = Boolean(document.querySelector('.chapters-panel .order-banner'));
      const pillsText = [...document.querySelectorAll('.chapters-panel .pill')].map((el) =>
        (el.textContent || '').trim(),
      );
      const trackBarPills = [...document.querySelectorAll('.chapter-track .bar-pill')].map((el) =>
        (el.textContent || '').trim(),
      );

      // 2. 将第一章（当前叫「章节三」）设为处理范围
      const firstScopeBtn = document.querySelector('.chapters-panel .list .item .scope-btn');
      if (firstScopeBtn) {
        firstScopeBtn.click();
        await sleep(300);
      }

      // 3. 点击「按时间重排编号」
      const renumBtn = document.querySelector('.chapters-panel .order-banner button');
      if (renumBtn) {
        renumBtn.click();
        await sleep(500);
      }
      const titlesAfterRenumber = readTitles();
      const hasOrderBannerAfter = Boolean(document.querySelector('.chapters-panel .order-banner'));

      // 4. 切到导出页验证 ClipScopePicker 同步新名并展示进度
      const navBtns = [...document.querySelectorAll('.sidebar button.sb-item')];
      const expBtn = navBtns.find((b) => (b.textContent || '').trim().includes('导出'));
      let scopeSelectSelected = '';
      let scopeOptionTexts = [];
      if (expBtn) {
        expBtn.click();
        await sleep(500);
        // Stage 4C 起导出页范围入口改为 ExportScopePopover：胶囊文本 + title 摘要。
        const bar = document.querySelector('.scope-bar');
        if (bar) {
          const chip = (bar.querySelector('.scope-text')?.textContent || '').trim();
          const main = bar.querySelector('.scope-main');
          const title = (main?.getAttribute('title') || '').trim();
          scopeSelectSelected = (chip + ' ' + title).trim();
          scopeOptionTexts = [chip, title];
        }
      }

      // 5. 切回核对台并测试 ⌘Z 单步撤回重排
      const revBtn = [...document.querySelectorAll('nav button, aside button')].find((b) =>
        (b.textContent || '').trim().includes('核对台'),
      );
      if (revBtn) {
        revBtn.click();
        await sleep(450);
      }
      const chTab2 = [...document.querySelectorAll('.insp-tabs button')].find((b) =>
        (b.textContent || '').includes('章节'),
      );
      if (chTab2) {
        chTab2.click();
        await sleep(300);
      }

      window.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'z', code: 'KeyZ', metaKey: true, bubbles: true }),
      );
      await sleep(800);
      const titlesAfterUndo = readTitles();
      const undoToast = document.querySelector('.toast')?.textContent?.trim() || '';
      const histAfterUndo = document.querySelectorAll('.hist-item, .history-list li').length;

      // 6. 重新重排回有序态，然后测试全局 I/O 自由建章浮条（用空白段快捷按钮或 I/O 键）
      const renumBtn2 = document.querySelector('.chapters-panel .order-banner button');
      if (renumBtn2) {
        renumBtn2.click();
        await sleep(450);
      }

      // 打开章节 ⋯ 菜单点「补建空白段章节」打开两端就绪的自由草稿，验证浮动 ChapterDraftBar 渲染
      document.querySelector('.chapters-panel .chapter-more')?.click();
      await sleep(220);
      const gapBtn = [...document.querySelectorAll('.chapter-menu .cm-item')].find((b) =>
        (b.textContent || '').includes('补建空白段章节'),
      );
      const hasGapStrip = Boolean(gapBtn);
      if (gapBtn) {
        gapBtn.click();
        await sleep(350);
      }
      const hasDraftBarFromGap = Boolean(document.querySelector('.draft-hud-anchor .draft-bar'));

      // 按 Enter 保存空白段新章（自动重排为 章节一，原 1/2/3 顺延为 2/3/4）
      window.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', bubbles: true }),
      );
      await sleep(500);
      const titlesAfterGapSave = readTitles();
      const draftClosedAfterEnter = !document.querySelector('.draft-hud-anchor .draft-bar');

      // 7. 再按一次 I 唤出全局浮动 ChapterDraftBar（供截图同时展示驾驶舱与浮动草稿条）
      const video = document.querySelector('video');
      if (video) {
        video.currentTime = 12;
        video.dispatchEvent(new Event('timeupdate'));
        await sleep(200);
      }
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'i', code: 'KeyI', bubbles: true }));
      await sleep(300);
      const hasDraftBarAfterKeyI = Boolean(document.querySelector('.draft-hud-anchor .draft-bar'));
      const panelEl = document.querySelector('.chapters-panel');
      const overflowX = panelEl ? panelEl.scrollWidth > panelEl.clientWidth + 2 : false;

      return {
        theme: document.documentElement.dataset.theme,
        initialTitles,
        hasOrderBannerBefore,
        hasGapStrip,
        pillsText,
        trackBarPills,
        titlesAfterRenumber,
        hasOrderBannerAfter,
        scopeSelectSelected,
        scopeOptionTexts,
        titlesAfterUndo,
        undoToast,
        histAfterUndo,
        hasDraftBarFromGap,
        titlesAfterGapSave,
        draftClosedAfterEnter,
        hasDraftBarAfterKeyI,
        overflowX,
      };
    })()
  `;
}

function runTheme(theme, shotPath) {
  const dataDir = path.join(BASE, `data-${theme}`);
  const profile = path.join(BASE, `profile-${theme}`);
  fs.rmSync(dataDir, { recursive: true, force: true });
  fs.mkdirSync(dataDir, { recursive: true });
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '2600',
    KIKUSUB_OUTPUT_DIR: path.join(dataDir, 'outputs'),
    KIKUSUB_SETTINGS_PATH: path.join(dataDir, 'settings.json'),
    KIKUSUB_PREFERENCES_PATH: path.join(dataDir, 'preferences.json'),
    KIKUSUB_DEV_SEED: buildSeed(theme),
    KIKUSUB_DEV_EVAL: makeEval(theme),
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  return new Promise((resolve, reject) => {
    const child = spawn(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${shotPath}`,
        ...(process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean)],
      { cwd: path.join(ROOT, 'desktop'), env },
    );
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk) => (stdout += chunk.toString()));
    child.stderr.on('data', (chunk) => (stderr += chunk.toString()));
    const timer = setTimeout(() => {
      child.kill('SIGKILL');
      reject(new Error(`electron ${theme} 超时`));
    }, 120_000);
    child.on('exit', (code) => {
      clearTimeout(timer);
      const line = stdout
        .split('\n')
        .filter((row) => row.startsWith('[eval]'))
        .pop();
      if (!line) {
        reject(new Error(`${theme} 渲染进程无回传 (exit=${code})\n${stderr.slice(-800)}`));
        return;
      }
      resolve(JSON.parse(line.slice('[eval] '.length)));
    });
  });
}

function assertResult(res, shotPath) {
  if (!fs.existsSync(shotPath) || fs.statSync(shotPath).size < 10_000) {
    throw new Error(`截图未生成或异常偏小：${shotPath}`);
  }
  if (JSON.stringify(res.initialTitles) !== JSON.stringify(['章节三', '章节一', '章节二'])) {
    throw new Error(`初始倒挂标题异常：${JSON.stringify(res.initialTitles)}`);
  }
  if (!res.hasOrderBannerBefore) {
    throw new Error('未检测到「编号与时间顺序倒挂」提示条');
  }
  if (!res.hasGapStrip) {
    throw new Error('未检测到「未划章空白段 · 补建空白段章节」快捷条');
  }
  if (!res.pillsText.some((t) => t.includes('2 句')) || !res.pillsText.some((t) => t.includes('已译 2/2'))) {
    throw new Error(`驾驶舱字幕/译文进度胶囊缺失：${JSON.stringify(res.pillsText)}`);
  }
  if (!res.pillsText.some((t) => t.includes('人耳 1'))) {
    throw new Error(`驾驶舱人耳待核胶囊缺失：${JSON.stringify(res.pillsText)}`);
  }
  if (!res.trackBarPills.length) {
    throw new Error(`时间轴 ChapterTrack 未渲染常驻章节标题药丸：${JSON.stringify(res.trackBarPills)}`);
  }
  if (JSON.stringify(res.titlesAfterRenumber) !== JSON.stringify(['章节一', '章节二', '章节三'])) {
    throw new Error(`重排后标题异常：${JSON.stringify(res.titlesAfterRenumber)}`);
  }
  if (res.hasOrderBannerAfter) {
    throw new Error('重排后倒挂提示条未消退');
  }
  if (!res.scopeSelectSelected.includes('章节一') || !res.scopeSelectSelected.includes('2 条')) {
    throw new Error(`ClipScopePicker 未同步重排新名或缺少进度：${res.scopeSelectSelected}`);
  }
  if (JSON.stringify(res.titlesAfterUndo) !== JSON.stringify(['章节三', '章节一', '章节二'])) {
    throw new Error(`⌘Z 单步撤销未恢复原章节名：${JSON.stringify(res.titlesAfterUndo)} toast=${res.undoToast}`);
  }
  if (!res.hasDraftBarFromGap || !res.draftClosedAfterEnter) {
    throw new Error(`空白段草稿条或 Enter 保存异常：${JSON.stringify({ hasDraftBarFromGap: res.hasDraftBarFromGap, draftClosedAfterEnter: res.draftClosedAfterEnter })}`);
  }
  if (JSON.stringify(res.titlesAfterGapSave) !== JSON.stringify(['章节一', '章节二', '章节三', '章节四'])) {
    throw new Error(`补建片头空白段后自动重排异常：${JSON.stringify(res.titlesAfterGapSave)}`);
  }
  if (!res.hasDraftBarAfterKeyI) {
    throw new Error('全局按 I 未弹出浮动 ChapterDraftBar');
  }
  if (res.overflowX) {
    throw new Error('章节面板出现横向溢出');
  }
}

async function main() {
  ensureMedia();
  const light = await runTheme('light', SHOT_LIGHT);
  assertResult(light, SHOT_LIGHT);
  const dark = await runTheme('dark', SHOT_DARK);
  assertResult(dark, SHOT_DARK);
  console.log(
    JSON.stringify(
      {
        ok: true,
        shots: { light: SHOT_LIGHT, dark: SHOT_DARK },
        light,
        dark,
      },
      null,
      2,
    ),
  );
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
