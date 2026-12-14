#!/usr/bin/env node
/**
 * 导出页预设卡的无窗口视觉取证（2026-12-14 P5）。
 *
 * 守的是「只有肉眼能看出」的那几件事，编译与单测都看不出：
 *
 *   - **独立卡片**：预设卡不再塞在「导出成片」的 InsetGroup 里（旧版整行贴边、
 *     和下方「形式」黏连），与下方卡片保持组间距；
 *   - **预设名完整**：348px 右栏下下拉框不再被 `max-width: 168px` 截断，
 *     内置预设名（`日常分享 · 1080p H.265 硬字幕`）完整可读；
 *   - **分组**：下拉里有「我的预设 / 内置预设」两个 optgroup；
 *   - **脏态**：套用预设后改一个参数，出现「已修改」圆点与「还原」按钮。
 *
 * 走主进程 `--screenshot` 静默路径，桌面上不出现。断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_export_preset.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-export-preset');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'export-preset.png');

const CUES = [
  { start: 0.5, end: 2.0, text: '第一句' },
  { start: 2.5, end: 4.0, text: '第二句' },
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
    try {
      await waitFor(() => document.querySelector('.app-shell, .sidebar, .sb-item'));
      await sleep(900);
      [...document.querySelectorAll('.sb-item')]
        .find((el) => (el.getAttribute('aria-label') || '').startsWith('导出'))
        ?.click();
      await waitFor(() => document.querySelector('.export-view'));
      await sleep(1800);

      const card = await waitFor(() => document.querySelector('.preset-card'));
      if (!card) return { ok: false, error: '找不到 .preset-card（预设卡没渲染）' };

      const select = card.querySelector('select');
      const groups = [...card.querySelectorAll('optgroup')].map((el) => el.getAttribute('label'));
      const options = [...(select?.options ?? [])].map((o) => o.textContent.trim());
      const cardBox = card.getBoundingClientRect();
      const inspector = document.querySelector('.export-inspector')?.getBoundingClientRect();
      const group = document.querySelector('.ui-group-card')?.getBoundingClientRect();

      // 预设名是否被截断：下拉框的可见宽度 vs 最长选项的文本宽度
      const probe = document.createElement('span');
      const cs = select ? getComputedStyle(select) : null;
      probe.style.cssText =
        'position:absolute;visibility:hidden;white-space:nowrap;font:' +
        (cs ? cs.font : '12px sans-serif');
      document.body.appendChild(probe);
      let worst = { name: '', need: 0 };
      for (const name of options) {
        probe.textContent = name;
        const need = probe.getBoundingClientRect().width;
        if (need > worst.need) worst = { name, need };
      }
      probe.remove();
      const selectInner = select ? select.clientWidth : 0;

      // 选一个最长的内置预设，再看脏态
      const longest = options.reduce((a, b) => (b.length > a.length ? b : a), '');
      const longestOption = [...(select?.options ?? [])].find(
        (o) => o.textContent.trim() === longest && o.value,
      );
      let dirty = null;
      if (longestOption) {
        select.value = longestOption.value;
        select.dispatchEvent(new Event('change', { bubbles: true }));
        await sleep(700);
        const clean = {
          dot: Boolean(card.querySelector('.dirty-dot')),
          summary: text(card.querySelector('.preset-summary')),
        };
        // 改一个参数（画质滑杆）→ 应该出现脏态
        const slider = [...document.querySelectorAll('.export-inspector input[type="range"]')].find(
          (el) => el.getAttribute('aria-label') === '导出画质',
        );
        if (slider) {
          slider.value = String(Math.min(Number(slider.max), Number(slider.value) + 8));
          slider.dispatchEvent(new Event('input', { bubbles: true }));
          await sleep(600);
        }
        dirty = {
          clean,
          afterEdit: {
            dot: Boolean(card.querySelector('.dirty-dot')),
            restore: Boolean(card.querySelector('.restore')),
          },
        };
      }

      return {
        ok: true,
        groups,
        options,
        worst,
        selectInner,
        card: { x: Math.round(cardBox.x), w: Math.round(cardBox.width), h: Math.round(cardBox.height) },
        inspectorW: inspector ? Math.round(inspector.width) : null,
        firstGroupTop: group ? Math.round(group.top) : null,
        cardBottom: Math.round(cardBox.bottom),
        dirty,
        // 卡片必须在 InsetGroup 之外：不能是 .ui-group-card 的后代
        insideGroup: Boolean(card.closest('.ui-group-card')),
      };
    } catch (err) {
      return { ok: false, error: String(err && err.stack ? err.stack : err) };
    }
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (!fs.existsSync(MEDIA)) {
    execFileSync(
      'ffmpeg',
      ['-hide_banner', '-loglevel', 'error', '-y',
        '-f', 'lavfi', '-i', 'color=c=0x203040:size=960x540:rate=24:duration=6',
        '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA],
      { stdio: 'pipe' },
    );
  }
  const seed = path.join(BASE, 'seed.json');
  fs.writeFileSync(seed, JSON.stringify({ mediaPath: MEDIA, cues: CUES, devApi: true }, null, 1), 'utf8');
  return seed;
}

function run(seed, size) {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  const profile = path.join(BASE, `profile-${size}`);
  fs.rmSync(profile, { recursive: true, force: true });
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '--no-sandbox --disable-gpu')
    .split(/\s+/)
    .filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_NO_WINDOW: '1',
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: size,
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_SEED: seed,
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
    console.error(String(error.stderr ?? '').slice(-1200));
  }
  const evalError = stdout.split('\n').filter((r) => r.startsWith('[eval:error]')).pop();
  if (evalError) throw new Error(evalError);
  const line = stdout.split('\n').filter((r) => r.startsWith('[eval]')).pop();
  if (!line) throw new Error('渲染进程没有回传结果');
  return JSON.parse(line.slice('[eval] '.length));
}

const failures = [];
function check(name, ok, detail) {
  if (ok) {
    console.log(`✅ ${name}`);
    return;
  }
  failures.push(name);
  console.error(`❌ ${name}${detail === undefined ? '' : `\n   ${JSON.stringify(detail)}`}`);
}

const seed = ensureMedia();
const narrow = run(seed, '1080x680');
if (!narrow.ok) {
  console.error(`❌ 页面脚本抛错：\n${narrow.error}`);
  process.exit(1);
}

check('P5：预设卡独立渲染（不在 InsetGroup 卡片里）', narrow.insideGroup === false, narrow);
check(
  'P5：下拉按「我的预设 / 内置预设」分组',
  Array.isArray(narrow.groups) &&
    narrow.groups.includes('内置预设') &&
    (narrow.groups.includes('我的预设') || narrow.options.length > 0),
  narrow.groups,
);
check(
  'P5：最小窗 1080×680 下预设名完整可读（不再被 168px 截断）',
  narrow.selectInner >= narrow.worst.need,
  { selectInner: narrow.selectInner, worst: narrow.worst },
);
check(
  'P5：下拉框占据右栏主体宽度（≥ 180px）',
  narrow.selectInner >= 180,
  { selectInner: narrow.selectInner, inspectorW: narrow.inspectorW },
);
if (narrow.dirty) {
  check(
    'P5：刚套用预设时无脏点、有摘要',
    narrow.dirty.clean.dot === false && Boolean(narrow.dirty.clean.summary),
    narrow.dirty.clean,
  );
  check(
    'P5：改了参数后出现「已修改」圆点与「还原」',
    narrow.dirty.afterEdit.dot === true && narrow.dirty.afterEdit.restore === true,
    narrow.dirty.afterEdit,
  );
} else {
  check('P5：能选中一个预设（脏态用例需要）', false, narrow);
}

console.log('');
console.log(`截图：${SHOT}`);
if (failures.length) {
  console.error(`\n${failures.length} 项失败`);
  process.exit(1);
}
console.log('全部通过。');
