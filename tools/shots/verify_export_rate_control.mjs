#!/usr/bin/env node
/**
 * 导出码控两态（画质优先 / 码率优先）的无窗口回归（2026-12）。
 *
 * `verify_export_layout.mjs` 守「长什么样」，`verify_export_interactions.mjs` 守
 * 「点下去会发生什么」，这一条守**这一轮新加的两个旋钮真的通电了**：
 *
 *   - **码控切换**：画质优先 ↔ 码率优先切过去，控件跟着换（滑杆 ↔ 码率输入框），
 *     不是只换一句文案；
 *   - **画质真的进规划**：拖到 90 之后，任务条从 `CQ 38` 变成 `CQ 90`，
 *     原生刻度从 `CRF 21.5` 变成 `CRF 16.5`（说明请求打到了后端）；
 *   - **体积试算**：点「试算」会真编样片并回填 `≈ x MB（±20%）`；
 *   - **平均码率**：填 8000 后任务条变 `8.0 Mbps`、预计体积跟着算出来；
 *   - **字幕配色在首层**：两个 `input[type=color]` 不展开「详细样式」也可见
 *     （用户报障过「找不到设置字体颜色的地方」，就是因为它曾被藏在折叠里）。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），桌面不出现。
 *
 * 用法：
 *   node tools/shots/verify_export_rate_control.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_export_rate_control.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-export-rate-control');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'export-rate-control.png');
const DURATION = 20;

const CUES = [
  { start: 0.5, end: 2.0, text: '第一句字幕' },
  { start: 2.5, end: 4.0, text: '第二句字幕' },
  { start: 5.0, end: 7.0, text: '第三句字幕' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 30000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(80);
      }
      return null;
    };
    const text = (el) => (el?.textContent || '').replace(/\s+/g, ' ').trim();
    const rowByLabel = (label) =>
      [...document.querySelectorAll('.inspector-body .ui-row')].find(
        (row) => text(row.querySelector('.ui-row-label')) === label,
      );
    const rowValue = (label) => text(rowByLabel(label)?.querySelector('.ui-row-right'));
    const buttonByText = (root, needle) =>
      [...(root?.querySelectorAll('button') ?? [])].find((el) => (el.textContent || '').includes(needle));
    try {
      await waitFor(() => document.querySelector('.sb-item'));
      await sleep(900);
      [...document.querySelectorAll('.sb-item')]
        .find((el) => (el.getAttribute('aria-label') || '').startsWith('导出'))
        ?.click();
      await waitFor(() => document.querySelector('.export-view'));
      await sleep(2400);

      const result = {};

      // ---- 1. 画质优先默认态 ----
      const rateRow = rowByLabel('码控');
      const rateSelect = rateRow?.querySelector('select');
      result.rateOptions = rateSelect
        ? [...rateSelect.options].map((o) => text(o))
        : [];
      result.rateValue = rateSelect?.value ?? null;
      const tierRow = rowByLabel('档位');
      const tierSelect = tierRow?.querySelector('select');
      result.tierOptions = tierSelect
        ? [...tierSelect.options].map((o) => text(o))
        : [];
      result.tierValue = tierSelect?.value ?? null;
      result.slider = document.querySelector('.inspector-body .slider')?.value ?? null;
      const nativeEl = document.querySelector('.inspector-body .meta-pill');
      result.native = text(nativeEl) + ' ' + (nativeEl ? nativeEl.getAttribute('title') || '' : '');
      result.specQuality = text(document.querySelector('.stage-status'));

      // ---- 2. 字幕配色在「样式」子页签直接可见 ----
      const subtab = (label) =>
        [...document.querySelectorAll('.exp-subtab')].find((b) => text(b).startsWith(label));
      subtab('样式')?.click();
      await sleep(220);
      const colors = [...document.querySelectorAll('.inspector-body input[type="color"]')];
      result.colorCount = colors.length;
      result.colorVisible = colors.filter((el) => el.getBoundingClientRect().height > 0).length;
      subtab('常规')?.click();
      await sleep(220);

      // ---- 3. 拖画质到 90，档位显示「自定义（CQ 90）」，任务条与等效刻度都要跟上 ----
      const slider = document.querySelector('.inspector-body .slider');
      slider.value = '90';
      slider.dispatchEvent(new Event('input', { bubbles: true }));
      await sleep(1200);
      result.sliderAfter = document.querySelector('.inspector-body .slider')?.value ?? null;
      const tierAfter = rowByLabel('档位')?.querySelector('select');
      result.tierAfterValue = tierAfter?.value ?? null;
      result.tierAfterLabel = tierAfter ? text(tierAfter.options[tierAfter.selectedIndex]) : '';
      const nativeAfterEl = document.querySelector('.inspector-body .meta-pill');
      result.nativeAfter = text(nativeAfterEl) + ' ' + (nativeAfterEl ? nativeAfterEl.getAttribute('title') || '' : '');
      result.specAfter = text(document.querySelector('.stage-status'));

      // ---- 4. 试算体积（画质优先下唯一诚实的体积口径）----
      buttonByText(document.querySelector('.inspector-body'), '试算')?.click();
      result.estimateRow =
        (await waitFor(() => {
          const value = rowValue('体积');
          return value.includes('≈') ? value : null;
        }, 40000)) || rowValue('体积');

      // ---- 5. 切码率优先 → 填 8000 → 规格卡变 Mbps ----
      const rcSelect = rowByLabel('码控')?.querySelector('select');
      if (rcSelect) {
        rcSelect.value = 'bitrate';
        rcSelect.dispatchEvent(new Event('change', { bubbles: true }));
      }
      await sleep(700);
      const input = document.querySelector('.inspector-body .bitrate');
      result.bitrateInput = Boolean(input);
      if (input) {
        input.value = '8000';
        input.dispatchEvent(new Event('change', { bubbles: true }));
        await sleep(1200);
        result.bitrateValue = input.value;
        result.bitrateEstimate = rowValue('预计体积');
        result.specBitrate = text(document.querySelector('.stage-status'));
      }

      // ---- 6. 切回画质优先，状态是连续的（不是重置）----
      const rcBack = rowByLabel('码控')?.querySelector('select');
      if (rcBack) {
        rcBack.value = 'quality';
        rcBack.dispatchEvent(new Event('change', { bubbles: true }));
      }
      await sleep(700);
      const backEl = document.querySelector('.inspector-body .meta-pill');
      result.backToQuality = text(backEl) + ' ' + (backEl ? backEl.getAttribute('title') || '' : '');
      return { ok: true, ...result };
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
      '-f', 'lavfi', '-i', `testsrc2=size=960x540:rate=24:duration=${DURATION}`,
      '-f', 'lavfi', '-i', `sine=frequency=320:duration=${DURATION}`,
      '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast',
      '-c:a', 'aac', '-shortest', MEDIA,
    ],
    { stdio: 'pipe' },
  );
}

function run() {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  fs.rmSync(SHOT, { force: true });
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify({ mediaPath: MEDIA, cues: CUES, chapters: [], devApi: true }),
    'utf8',
  );

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '9000',
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_SEED: seedPath,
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
  } else {
    console.log(`❌ ${name}${detail ? ` → ${detail}` : ''}`);
    failures.push(name);
  }
}

ensureMedia();
const res = run();
if (!res.ok) {
  console.error(res.error);
  process.exit(1);
}

check('码控下拉有「画质优先 / 码率优先」两个选项', res.rateOptions.some((o) => /画质优先/.test(o)) && res.rateOptions.some((o) => /码率优先/.test(o)), res.rateOptions.join(' / '));
check('档位下拉包含 5 个感知档位', res.tierOptions.length === 5, res.tierOptions.join(' / '));
check('默认画质 = 38（标准均衡）', res.slider === '38', res.slider);
check('真实引擎 / 原生刻度胶囊照实显示', /软编/.test(res.native) && /CRF 21\.5/.test(res.native), res.native);
check('任务条说 CQ 而不是编一个码率', /CQ 38/.test(res.specQuality), res.specQuality);
check('两个色块不展开折叠也可见', res.colorVisible >= 2, `count=${res.colorCount} visible=${res.colorVisible}`);
check('拖到 90 后滑杆读数跟上', res.sliderAfter === '90', res.sliderAfter);
check('拖到 90 后档位下拉显示「自定义（CQ 90）」', res.tierAfterValue === 'custom' && /CQ 90/.test(res.tierAfterLabel), `${res.tierAfterValue} / ${res.tierAfterLabel}`);
check('拖到 90 后原生刻度变成 CRF 16.5', /CRF 16\.5/.test(res.nativeAfter), res.nativeAfter);
check('拖到 90 后任务条变 CQ 90', /CQ 90/.test(res.specAfter), res.specAfter);
check('试算体积回填了 ≈ 数值', /≈ .*(MB|GB)/.test(res.estimateRow), res.estimateRow);
check('码率优先有输入框', res.bitrateInput === true, String(res.bitrateInput));
check('填 8000 后任务条变 8.0 Mbps', /8\.0 Mbps/.test(res.specBitrate || ''), res.specBitrate);
check('填 8000 后预计体积有值', /≈ .*(MB|GB)/.test(res.bitrateEstimate || ''), res.bitrateEstimate);
check('切回画质优先时画质值不丢', /CRF 16\.5/.test(res.backToQuality), res.backToQuality);

console.log(`\n截图：${SHOT}`);
if (failures.length) {
  console.error(`\n${failures.length} 项未通过：${failures.join('、')}`);
  process.exit(1);
}
console.log('全部通过。');
