#!/usr/bin/env node
/**
 * 检查器「朗读 ▾」弹层的窄栏几何回归（2026-11-26 真机报障 → 2026-12-10 重写）。
 *
 * ## 缘起
 *
 * 2026-11-26：检查器固定 348px（最小窗口也是这个宽度）。有 OmniVoice 克隆音色时
 * 点开 `朗读 ⚙`，面板内容超出检查器右边界被裁：第一行 `音量已…` 被截断，
 * 第二行最右侧按钮只剩半截。当时修的是「面板不能比 348px 宽」。
 *
 * 2026-12-10：B4 把 TTS 按钮挪到操作行第 2 位，弹层改成向左展开，于是被
 * `aside.inspector` 的 `overflow: hidden` + `.ins-scroll` 的 `overflow-y: auto`
 * 切掉了**左半边**——只剩半个下拉框和 `x | 1.2x`、管理音色。
 * 根治手段是迁到 `PopoverControl`（portal 到 body + 视口夹紧），
 * 通用几何断言在 `verify_popover_clip.mjs`；本脚本保留**这一屏的产品级断言**：
 * 弹层里的标题、下拉框、三个速度档、两个底部动作都真的看得见、可点。
 *
 * ## 断言
 *
 * 1. 弹层已展开，且**挂在 body 下**（不是检查器的子树成员）；
 * 2. 弹层四边都在视口内、宽高未坍缩；
 * 3. 检查器 / 滚动区没有因弹层而产生的横向溢出；
 * 4. 标题（音色名）、引擎标签、音色下拉框、`0.8× / 1.0× / 1.2×` 三档、
 *    `截取建音色` / `管理音色` 两个动作全部在弹层矩形内且宽度 > 0；
 * 5. 检查器是 368px（Stage 5 加宽后的窄栏前提）；弹层锚定在「试听 ▾」下方且不跨出检查器列。
 *
 * 用法：
 *   node tools/shots/verify_tts_panel_fit.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_tts_panel_fit.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-tts-fit');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'fit.mp4');
const SHOT = path.join(BASE, 'tts-panel-348.png');
const SIZE = process.env.KIKUSUB_TTS_FIT_SIZE || '1080x680';

const CUES = [
  { start: 0.5, end: 1.5, text: '深呼吸して' },
  { start: 2.0, end: 3.0, text: '吸って' },
  { start: 4.0, end: 5.0, text: 'もう一回' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 20000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(60);
      }
      return null;
    };
    const text = (el) => (el?.textContent || '').replace(/\s+/g, ' ').trim();
    const box = (el) => {
      const r = el.getBoundingClientRect();
      return {
        left: Math.round(r.left),
        right: Math.round(r.right),
        top: Math.round(r.top),
        bottom: Math.round(r.bottom),
        w: Math.round(r.width),
        h: Math.round(r.height),
      };
    };

    try {
      await waitFor(() => document.querySelector('.sb-item'));
      await waitFor(() => document.querySelector('.wave-wrap'), 30000);
      await sleep(900);

      // 点开「朗读 ▾」
      const more = await waitFor(() => document.querySelector('.tts-slot .tts-more'));
      if (!more) return JSON.stringify({ error: '没有找到朗读设置按钮 .tts-more' });
      more.click();
      const panel = await waitFor(() => document.querySelector('.tts-pop'), 4000);
      await sleep(320);
      if (!panel) return JSON.stringify({ error: '弹层没有出现（.tts-pop）' });

      const aside = document.querySelector('.inspector');
      const insScroll = document.querySelector('.ins-scroll');
      const panelBox = box(panel);
      const inspectorBox = box(aside);
      const splitBox = box(document.querySelector('.tts-split') || more);
      const vp = { w: window.innerWidth, h: window.innerHeight };

      // 弹层内该出现的每一块：标题、引擎、下拉框、三档速度、两个底部动作
      const wanted = [
        ['.tts-pop-title', '音色名标题'],
        ['.tts-pop-engine', '引擎标签'],
        ['.tts-select-wrap', '音色下拉框'],
        ['.tts-pop-foot .ui-btn', '底部动作'],
      ];
      const missing = [];
      const outOfPanel = [];
      for (const [sel, label] of wanted) {
        const el = panel.querySelector(sel);
        if (!el) {
          missing.push(label);
          continue;
        }
        const b = box(el);
        if (b.w < 1 || b.h < 1) missing.push(label + '（尺寸 0）');
        else if (b.left < panelBox.left - 1 || b.right > panelBox.right + 1) {
          outOfPanel.push({ label, b });
        }
      }

      const speeds = [...panel.querySelectorAll('[aria-label="朗读语速"] button')].map((b) => ({
        label: text(b),
        w: Math.round(b.getBoundingClientRect().width),
      }));
      const footActions = [...panel.querySelectorAll('.tts-pop-foot button')].map((b) => text(b));

      return JSON.stringify({
        viewport: vp,
        panel: panelBox,
        panelParentIsBody: panel.parentElement === document.body,
        panelInViewport:
          panelBox.left >= 0 &&
          panelBox.top >= 0 &&
          panelBox.right <= vp.w &&
          panelBox.bottom <= vp.h,
        panelInsideInspector:
          panelBox.left >= inspectorBox.left - 1 && panelBox.right <= inspectorBox.right + 1,
        panelBelowTrigger: panelBox.top >= splitBox.bottom - 1,
        inspector: inspectorBox,
        split: splitBox,
        title: text(panel.querySelector('.tts-pop-title')),
        engine: text(panel.querySelector('.tts-pop-engine')),
        asideWidth: Math.round(aside.getBoundingClientRect().width),
        aside: { clientWidth: aside.clientWidth, scrollWidth: aside.scrollWidth },
        scroll: { clientWidth: insScroll.clientWidth, scrollWidth: insScroll.scrollWidth },
        missing,
        outOfPanel,
        speeds,
        footActions,
      });
    } catch (err) {
      return JSON.stringify({ error: String((err && err.message) || err), stack: String(err?.stack || '') });
    }
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  fs.mkdirSync(OUT, { recursive: true });
  if (!fs.existsSync(MEDIA)) {
    execFileSync(
      'ffmpeg',
      [
        '-y', '-v', 'error',
        '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=6',
        '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast',
        MEDIA,
      ],
      { stdio: 'ignore' },
    );
  }
  const seed = path.join(BASE, 'seed.json');
  // 一个克隆音色 + 两个系统音色：最宽的一帧（底部两个动作都在）
  const payload = {
    mediaPath: MEDIA,
    cues: CUES,
    tts: {
      system: ['Kyoko', 'Otoya'],
      custom: [{ name: '角色 1', duration: 4.7 }],
      voiceId: 'clone-0',
    },
  };
  fs.writeFileSync(seed, JSON.stringify(payload, null, 1), 'utf8');
  return seed;
}

function run(seed) {
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  const args = ['.', '--no-sandbox', `--user-data-dir=${profile}`, `--screenshot=${SHOT}`];
  const env = {
    ...process.env,
    KIKUSUB_WIN_SIZE: SIZE,
    KIKUSUB_DEV_SEED: seed,
    KIKUSUB_SHOT_DELAY: '5200',
    KIKUSUB_DEV_EVAL: EVAL,
    KIKUSUB_OUTPUT_DIR: path.join(BASE, 'outputs'),
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_ALLOW_MULTIPLE: '1',
  };

  // 本机 shell 常带着 ELECTRON_RUN_AS_NODE=1（Node 版 Electron）：不清掉就会退化成纯 Node，
  // 表现为 `Cannot read properties of undefined (reading 'isPackaged')` 秒退。
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;
  const extra = process.env.KIKUSUB_SHOT_ELECTRON_ARGS;
  if (extra) args.push(...extra.split(' '));
  const stdout = execFileSync('npx', ['electron', ...args], {
    cwd: path.join(ROOT, 'desktop'),
    env,
    encoding: 'utf8',
    maxBuffer: 32 * 1024 * 1024,
  });
  const line = stdout
    .split('\n')
    .reverse()
    .find((l) => l.startsWith('[eval]'));
  if (!line) throw new Error('渲染进程没有回传结果');
  return JSON.parse(line.replace('[eval] ', ''));
}

let failed = 0;
function check(label, ok, detail) {
  if (ok) {
    console.log(`✅ ${label}`);
  } else {
    failed += 1;
    console.log(`❌ ${label}`);
    if (detail !== undefined) console.log('   ', JSON.stringify(detail));
  }
}

const seed = ensureMedia();
const r = run(seed);
if (r.error) {
  console.error('❌ 采集失败：', r.error);
  console.error(r.stack || '');
  process.exit(1);
}

console.log(`视口 ${r.viewport.w}×${r.viewport.h} · 检查器 ${r.asideWidth}px · 弹层 ${r.panel.w}×${r.panel.h}`);
check('「朗读 ▾」弹层已展开', Boolean(r.panel), r);
check('检查器是 368px（Stage 5 加宽后的窄栏）', r.asideWidth === 368, r.asideWidth);
check('弹层 portal 到 body（不在检查器子树里）', r.panelParentIsBody === true, r.panel);
check('弹层完整落在视口内', r.panelInViewport === true, r.panel);
check('弹层锚定在试听下方且不跨出检查器列', r.panelInsideInspector === true && r.panelBelowTrigger === true, {
  panel: r.panel,
  inspector: r.inspector,
  split: r.split,
});
check('弹层没有坍缩', r.panel.w >= 80 && r.panel.h >= 40, r.panel);
check('标题写的是音色名', r.title.length > 0, r.title);
check('引擎标签可见', r.engine.length > 0, r.engine);
check('三档语速齐全且都有宽度', r.speeds.length === 3 && r.speeds.every((s) => s.w > 8), r.speeds);
check(
  '底部两个动作（截取建音色 / 管理音色）都在',
  r.footActions.length === 2 && r.footActions.every((t) => t.length > 0),
  r.footActions,
);
check('弹层内关键块没有缺失', r.missing.length === 0, r.missing);
check('弹层内关键块没有越出弹层', r.outOfPanel.length === 0, r.outOfPanel);
check('检查器没有横向溢出（aside）', r.aside.scrollWidth <= r.aside.clientWidth, r.aside);
check('检查器滚动区没有横向溢出', r.scroll.scrollWidth <= r.scroll.clientWidth, r.scroll);

console.log(`截图：${SHOT}`);
if (failed) {
  console.error(`\n${failed} 项失败`);
  process.exit(1);
}
console.log('\n全部通过。');
