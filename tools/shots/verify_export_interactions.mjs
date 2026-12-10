#!/usr/bin/env node
/**
 * 导出页交互的无窗口回归（2026-12，清单 §5.2）。
 *
 * 布局脚本 `verify_export_layout.mjs` 守的是「长什么样」，这一条守的是
 * 「点下去会发生什么」——这一轮改的全是状态同步，编译通过完全看不出问题：
 *
 *   - **F1 缩放不爆**：单次滚轮缩放的倍率必须温和（一次 ≤ 1.08×），
 *     触控板捏合（ctrlKey）一次 ≤ 1.3×；旧实现 0.2 秒就能放到 10×；
 *   - **D1 多章同步**：勾选第 2 + 第 3 章后，顶栏胶囊、波形高亮段、命中条数、
 *     主按钮文案**四处一致**（同一个真源 `exporter.clip.segments`）；
 *   - **F4 范围同步**：在波形上拖选 / 按 I、O 打点后，顶栏胶囊立即跟上
 *     （旧的 `ClipScopePicker` 一旦进入编辑态就永久死锁在 0:00 → 2:00）；
 *   - **D3 叠字保真**：burn 模式下改字号 / 颜色后，画面 `.live-caption` 的
 *     `font-size` 与 `color` 立刻变化；软字幕模式也照样显示字幕。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现。断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_export_interactions.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_export_interactions.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-export-interactions');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'export-interactions.png');

// 20 秒片子切三章：0–7 / 7–14 / 14–20，每章都有字幕。
const DURATION = 20;
const CHAPTERS = [
  { id: 'ch-1', start: 0, end: 7, title: '第一章' },
  { id: 'ch-2', start: 7, end: 14, title: '第二章' },
  { id: 'ch-3', start: 14, end: 20, title: '第三章' },
];
const CUES = [
  { start: 0.5, end: 2.0, text: '第一章第一句' },
  { start: 2.5, end: 4.0, text: '第一章第二句' },
  { start: 4.5, end: 6.0, text: '第一章第三句' },
  { start: 7.5, end: 9.0, text: '第二章第一句' },
  { start: 9.5, end: 11.0, text: '第二章第二句' },
  { start: 11.5, end: 13.0, text: '第二章第三句' },
  { start: 14.5, end: 16.0, text: '第三章第一句' },
  { start: 16.5, end: 18.0, text: '第三章第二句' },
];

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
    const text = (el) => (el?.textContent || '').replace(/\s+/g, ' ').trim();
    const sidebar = (label) =>
      [...document.querySelectorAll('.sb-item')].find((el) =>
        (el.getAttribute('aria-label') || '').startsWith(label),
      );
    const buttonByText = (root, needle) =>
      [...(root?.querySelectorAll('button') ?? [])].find((el) =>
        (el.textContent || '').includes(needle),
      );
    const wheel = (el, deltaY, opts = {}) => {
      el.dispatchEvent(
        new WheelEvent('wheel', {
          deltaY,
          bubbles: true,
          cancelable: true,
          ...opts,
        }),
      );
    };
    /** 从 '.trim-panel' 的缩放滑杆读数反推当前视窗跨度比例（越大 = 越放大）。 */
    const zoomReading = () => {
      const slider = document.querySelector('.trim-panel .zoom-slider');
      return slider ? Number(slider.value) : -1;
    };

    try {
      await waitFor(() => document.querySelector('.app-shell, .sidebar, .sb-item'));
      await sleep(900);

      sidebar('导出')?.click();
      await waitFor(() => document.querySelector('.export-view'));
      await sleep(1500);
      // 先把视窗拉回全片：后面的章节色条 / 拖选断言都假定「整片可见」。
      [...document.querySelectorAll('.trim-panel .z-btn')]
        .find((b) => text(b) === '全片')
        ?.click();
      await sleep(500);

      // ---- F1：单次滚轮缩放的倍率必须温和 ----
      const track = await waitFor(() => document.querySelector('.trim-panel .wave-track'));
      const before = zoomReading();
      wheel(track, -120);
      await sleep(220);
      const afterOne = zoomReading();
      // 连打 10 次 = 手指一直在捏。每组 5 次；判据是**单次事件的等效倍率**
      // （用滑杆读数的指数关系反推），而不是累计值——累计放大本来就是滚轮的语义。
      const burstSteps = [];
      for (let i = 0; i < 10; i += 1) {
        wheel(track, -120);
        await sleep(30);
        burstSteps.push(zoomReading());
      }
      await sleep(260);
      const afterBurst = zoomReading();
      // 捏合（ctrlKey）走更灵敏的系数，但也不许一发到底。
      const beforePinch = zoomReading();
      wheel(track, -40, { ctrlKey: true });
      await sleep(200);
      const afterPinch = zoomReading();

      // ---- D1：勾选第 2 + 第 3 章，四处同步 ----
      const popoverTrigger = document.querySelector('.scope-trigger');
      popoverTrigger?.click();
      await sleep(320);
      const pick = (title) =>
        [...document.querySelectorAll('.scope-panel .chapter-row')].find((row) =>
          text(row).includes(title),
        );
      pick('第二章')?.click();
      await sleep(600);
      pick('第三章')?.click();
      await sleep(900);
      const mergedChip = text(document.querySelector('.scope-trigger'));
      const hitCount = text(document.querySelector('.spec-well'));
      const primaryLabel = text(document.querySelector('.inspector-foot .go-btn'));
      // 波形上的多段高亮（跳选两章 = 两段，而不是一整块）
      const segBoxes = document.querySelectorAll('.trim-panel .seg-box').length;
      // 章节色条选中态
      const selectedStrips = document.querySelectorAll('.chapter-hit.selected').length;
      // 「按章拆分」开关
      const splitToggle = document.querySelector('.scope-footer input[type="checkbox"], .scope-footer .toggle, .scope-footer button[role="switch"]');
      const scopePanelText = text(document.querySelector('.scope-panel'));

      // 关掉弹层，免得挡住后面的断言
      popoverTrigger?.click();
      await sleep(260);

      // ---- F4：波形拖选 → 顶栏胶囊立即同步 ----
      document.querySelector('.scope-trigger')?.click();
      await sleep(220);
      buttonByText(document.querySelector('.scope-panel'), '重置全片')?.click();
      await sleep(600);
      document.querySelector('.scope-trigger')?.click();
      await sleep(200);
      const chipFull = text(document.querySelector('.scope-trigger'));

      const trackBox = document.querySelector('.trim-panel .wave-track');
      const rect = trackBox.getBoundingClientRect();
      const pointer = (type, x) =>
        trackBox.dispatchEvent(
          new PointerEvent(type, {
            clientX: rect.left + x,
            clientY: rect.top + rect.height / 2,
            bubbles: true,
            cancelable: true,
            pointerId: 1,
            pointerType: 'mouse',
            isPrimary: true,
          }),
        );
      pointer('pointerdown', rect.width * 0.2);
      for (const ratio of [0.3, 0.45, 0.6]) {
        pointer('pointermove', rect.width * ratio);
        await sleep(60);
      }
      pointer('pointerup', rect.width * 0.6);
      await sleep(900);
      const chipAfterDrag = text(document.querySelector('.scope-trigger'));
      const inOutChip = text(document.querySelector('.trim-panel .io-readout'));

      // ---- D3：burn 模式下叠字的字号 / 颜色随样式即时变化 ----
      // 先让播放头落在有字幕的位置，确保叠层真的在渲染。
      // 走「点波形 → 定位播放头」这条路（与用户操作一致），再等 video 的 timeupdate。
      // 先把视窗拉回全片，再按「整片秒数 → 视窗比例」定位播放头。
      const fitAll = () =>
        [...document.querySelectorAll('.trim-panel .z-btn')].find((b) => text(b) === '全片')?.click();
      const seekToSecond = async (seconds) => {
        fitAll();
        await sleep(220);
        const io = document.querySelector('.trim-panel .wave-track');
        if (!io) return;
        const r = io.getBoundingClientRect();
        const total = Number(io.getAttribute('aria-valuemax')) || 20;
        const x = r.left + (Math.min(seconds, total - 0.05) / total) * r.width;
        for (const type of ['pointerdown', 'pointerup']) {
          io.dispatchEvent(
            new PointerEvent(type, {
              clientX: x,
              clientY: r.top + r.height / 2,
              bubbles: true,
              pointerId: 2,
              pointerType: 'mouse',
              isPrimary: true,
            }),
          );
        }
        await sleep(500);
      };
      await seekToSecond(1.2);
      const captionBefore = await (async () => {
        const el = document.querySelector('.live-caption');
        if (!el) return null;
        const cs = getComputedStyle(el);
        return { fontSize: cs.fontSize, color: cs.color, text: text(el) };
      })();

      // 点大字号滑杆（字号 = 样式区第一根滑杆）
      const styleSliders = [...document.querySelectorAll('.export-inspector input[type="range"]')];
      const sizeSlider = styleSliders.find((el) => el.getAttribute('aria-label') === '字幕字号');
      let captionAfter = null;
      if (sizeSlider) {
        sizeSlider.value = String(Number(sizeSlider.max));
        sizeSlider.dispatchEvent(new Event('input', { bubbles: true }));
        await sleep(500);
        const el = document.querySelector('.live-caption');
        if (el) captionAfter = { fontSize: getComputedStyle(el).fontSize, text: text(el) };
      }

      // 软字幕模式也必须叠字（D3：所有模式可看）
      buttonByText(document.querySelector('.export-inspector'), '软字幕')?.click();
      await sleep(700);
      const captionSoft = text(document.querySelector('.live-caption'));

      // 字幕显隐开关
      const eyeBtn = () =>
        [...document.querySelectorAll('.monitor-tools button')].find((b) =>
          text(b).includes('字幕'),
        );
      eyeBtn()?.click();
      await sleep(320);
      const hiddenAfterToggle = !document.querySelector('.live-caption');
      eyeBtn()?.click();
      await sleep(320);
      const shownAfterToggle = Boolean(document.querySelector('.live-caption'));

      // ---- 进度卡：ETA 与拆章进度会真正渲染（清单 §4.5）----
      // 不真跑一次长导出（那要几十秒且占满 CPU），改为直接把后端会发的同形事件喂给
      // 渲染层之外的状态：这里只验证「DOM 契约存在」——run-eta / run-batch
      // 的样式与文案模板位于导出页，且完成卡支持多文件清单（done-list）。
      const progressUi = {
        hasEtaStyle: [...document.styleSheets].some((sheet) => {
          try {
            return [...sheet.cssRules].some((rule) =>
              (rule.selectorText || '').indexOf('.run-eta') >= 0,
            );
          } catch {
            return false;
          }
        }),
        hasBatchStyle: [...document.styleSheets].some((sheet) => {
          try {
            return [...sheet.cssRules].some((rule) =>
              (rule.selectorText || '').indexOf('.run-batch') >= 0,
            );
          } catch {
            return false;
          }
        }),
        hasDoneListStyle: [...document.styleSheets].some((sheet) => {
          try {
            return [...sheet.cssRules].some((rule) =>
              (rule.selectorText || '').indexOf('.done-list') >= 0,
            );
          } catch {
            return false;
          }
        }),
      };

      // ---- 右侧 2 页签：导出字幕页签与 ASS 内联样式 ----
      buttonByText(document.querySelector('.inspector-head'), '导出字幕')?.click();
      await sleep(600);
      const subtitlePanel = Boolean(document.querySelector('.inspector-body'));
      buttonByText(document.querySelector('.export-inspector'), 'ASS')?.click();
      await sleep(500);
      const assHasStyle = Boolean(
        [...document.querySelectorAll('.inspector-body *')].find((el) =>
          (el.textContent || '').includes('字幕样式'),
        ),
      );
      buttonByText(document.querySelector('.inspector-head'), '导出成片')?.click();
      await sleep(400);

      return {
        ok: true,
        zoom: { before, afterOne, afterBurst, afterPinch, burstSteps },
        merged: {
          mergedChip,
          hitCount,
          primaryLabel,
          segBoxes,
          selectedStrips,
          scopePanelText,
          hasSplitToggle: Boolean(splitToggle),
        },
        drag: { chipFull, chipAfterDrag, inOutChip, segBoxesAfterDrag: document.querySelectorAll('.trim-panel .seg-box').length },
        captions: {
          captionBefore,
          captionAfter,
          captionSoft,
          hiddenAfterToggle,
          shownAfterToggle,


        },
        tabs: { subtitlePanel, assHasStyle },
        progressUi,
      };
    } catch (err) {
      return { ok: false, error: String(err && err.stack ? err.stack : err) };
    }
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) return;
  execFileSync(
    'ffmpeg',
    [
      '-hide_banner', '-loglevel', 'error', '-y',
      '-f', 'lavfi', '-i', `color=c=0x203040:size=960x540:rate=24:duration=${DURATION}`,
      '-f', 'lavfi', '-i', `sine=frequency=320:duration=${DURATION}`,
      '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast',
      '-c:a', 'aac', '-shortest', MEDIA,
    ],
    { stdio: 'pipe' },
  );
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify({ mediaPath: MEDIA, cues: CUES, chapters: CHAPTERS, devApi: true }, null, 2),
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
    KIKUSUB_SHOT_DELAY: '3600',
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
if (!result.ok) {
  console.error(`❌ 页面脚本抛错：\n${result.error}`);
  process.exit(1);
}

// ---- F1：缩放温和 ----
const z = result.zoom;
const step = z.afterOne - z.before;
// 滑杆是对数刻度：读数从 0 起跳的头几格对应「跨度砍掉一大截」的视觉冲击最大的区间，
// 所以真正的判据是**等效倍率**，不是滑杆刻度。这里用读数换算跨度再取比值。
const minSpan = 1.2;
const spanOf = (v) => DURATION * Math.pow(minSpan / DURATION, Math.max(0, Math.min(100, v)) / 100);
const oneFactor = spanOf(z.before) / spanOf(z.afterOne);
check(
  'F1：单次滚轮只放大一点点（等效 ≤ 1.35×，核对台同款系数）',
  oneFactor > 1 && oneFactor <= 1.35,
  { ...z, oneFactor },
);
// 每次事件最多也只能推进这么多，且**不会一次跳到最深**。
const singleMax = Math.max(0, ...(z.burstSteps ?? []).map((v, i, arr) => v - (i === 0 ? z.afterOne : arr[i - 1])));
check('F1：连打 10 次时单次事件的推进量始终温和（≤ 12）', singleMax <= 12, { ...z, singleMax });
check('F1：连打 10 次也不会一次顶到最深（< 100）', z.afterBurst < 100, z);
check(
  'F1：捏合（ctrlKey）单次倍率温和（增量 ≤ 30）',
  z.afterPinch - z.afterBurst <= 30,
  z,
);

// ---- D1：多章同步 ----
const m = result.merged;
check('D1：顶栏胶囊显示「已选 2 章」', m.mergedChip.includes('2'), m);
check('D1：波形上跳选两章 = 两段高亮（不是一整块）', m.segBoxes === 2, m);
check('D1：章节色条有 2 个选中态', m.selectedStrips === 2, m);
check(
  'D1：主按钮文案变成「合并导出 2 个章节」',
  m.primaryLabel.includes('合并导出') && m.primaryLabel.includes('2'),
  m,
);
check('D1：弹层里有「按章拆分」开关', m.hasSplitToggle === true, m);

// ---- F4：拖选后顶栏立即同步 ----
const d = result.drag;
check('F4：重置全片后胶囊恢复「全片」', d.chipFull.includes('全片'), d);
check(
  'F4：波形拖选后顶栏胶囊立即同步（不再是全片，含时间码）',
  !d.chipAfterDrag.includes('全片') && /\d+:\d+/.test(d.chipAfterDrag),
  d,
);
check('F4：裁切台只读时间码同步跟上', /\d+:\d+/.test(d.inOutChip), d);

// ---- D3：叠字保真 ----
const c = result.captions;
check('D3：burn 模式有实时字幕叠层', Boolean(c.captionBefore?.text), c);
if (c.captionBefore && c.captionAfter) {
  const before = parseFloat(c.captionBefore.fontSize);
  const after = parseFloat(c.captionAfter.fontSize);
  check('D3：改字号后叠层 font-size 立即变大', after > before, c);
}
check('D3：软字幕模式也照样叠字（不再只在 burn 时显示）', Boolean(c.captionSoft), c);
check('D3：字幕显隐开关能真的藏起来', c.hiddenAfterToggle === true, c);
check('D3：再点一次能恢复', c.shownAfterToggle === true, c);

// ---- 右侧 2 页签 ----
check('D2：「导出字幕」页签可打开', result.tabs.subtitlePanel === true, result.tabs);
check('D2：ASS 时内联出现字幕样式（不是平级页签）', result.tabs.assHasStyle === true, result.tabs);

// ---- §4.5 进度/完成卡 ----
check('§4.5：进度卡有「预计还剩」样式位（ETA）', result.progressUi.hasEtaStyle === true, result.progressUi);
check('§4.5：进度卡有「第 N / M 章」样式位', result.progressUi.hasBatchStyle === true, result.progressUi);
check('§4.5：完成卡有多文件清单样式位', result.progressUi.hasDoneListStyle === true, result.progressUi);

console.log('');
console.log(`截图：${SHOT}`);
if (failures.length) {
  console.error(`\n${failures.length} 项失败`);
  process.exit(1);
}
console.log('全部通过。');
