#!/usr/bin/env node
/**
 * 运行期几何防裁切断言（2026-12-10）：所有「贴着触发器展开」的弹层必须
 * **真的 portal 到 body**、**完整落在视口内**、**尺寸未坍缩**。
 *
 * ## 为什么要有这条脚本
 *
 * 真机报障：核对台检查器里的 TTS 朗读弹层向左展开，被 `aside.inspector` 的
 * `overflow: hidden` 切掉左半边——只剩半个下拉框和 `x | 1.2x`、`管理音色`。
 * 根因是弹层挂在一个会被裁切的容器里；`desktop/test/popover-portal-guard.test.cjs`
 * 守住了「源码里不许再手写高 z-index 弹层」，但**静态扫描证明不了 DOM 真的挂对了**：
 * 忘了 `use:portal`、portal 被包进自定义容器、`ready` 之前的首帧量到 0×0，
 * 都会让浮层在真机上漂走或塌成一条线。
 *
 * 所以这里在**真实渲染进程**里量：
 *   1. `parentElement === document.body` —— 真 portal（不是「看起来像」）；
 *   2. `getBoundingClientRect()` 四边都在 `[0, viewport]` 内（含 1px 亚像素容差）；
 *   3. 宽高未坍缩（弹层至少 80×40；被 `display:none` / 祖先裁切到 0 就会露馅）；
 *   4. 向上遍历祖先：**除了 body** 不许有 `overflow: hidden/auto/scroll/clip` 的容器
 *      （`html`/`body` 自己是 `overflow: hidden`，那是窗口边界，不算裁切）；
 *   5. 触发器下方 / 上方的翻转位置合理：弹层与触发器不重叠（除居中模态）。
 *
 * 覆盖：TTS 朗读弹层、译文轨菜单、清理标点、引擎列表、顶栏「⋯」、撤销历史、
 * 右键菜单。所有尺寸都跑一遍最小窗口 1080×680（`main.cjs` 的 `minWidth/minHeight`）
 * 与常规 1360×838。
 *
 * ## 用法
 *
 *   node tools/shots/verify_popover_clip.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_popover_clip.mjs
 *   node tools/shots/verify_popover_clip.mjs --out /tmp/pop-clip      # 另存截图目录
 *
 * 全程走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现。断言失败退出码非 0。
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-popover-clip');

function arg(name, fallback) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : fallback;
}
const OUT = path.resolve(arg('--out', path.join(BASE, 'out')));

/** 最小窗口（`desktop/main/main.cjs` 的 minWidth/minHeight）与常规尺寸各跑一遍。 */
const SIZES = ['1080x680', '1360x838'];
const THEMES = ['light', 'dark'];

const MEDIA = path.join(BASE, 'clip.mp4');

const CUES = [
  { start: 0.5, end: 1.6, text: '深呼吸して、ゆっくり。' },
  { start: 1.9, end: 3.0, text: '吸って、止めて。' },
  { start: 3.3, end: 4.4, text: 'もう一回、やってみよう。' },
  { start: 4.7, end: 5.8, text: 'ここで待っていたんだよ、ずっと。' },
  { start: 6.1, end: 7.2, text: '雨の日だけ、君はここに来る。' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 20000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) { const v = fn(); if (v) return v; await sleep(60); }
      return null;
    };

    /** 会被裁切的 overflow 值。 */
    const CLIPPING = ['hidden', 'auto', 'scroll', 'clip'];

    /** 向上遍历祖先，收集会不会裁掉这个节点的容器（body / html 是窗口边界，跳过）。 */
    const clippingAncestors = (el) => {
      const out = [];
      let n = el.parentElement;
      while (n && n !== document.body && n !== document.documentElement) {
        const cs = getComputedStyle(n);
        const ov = [cs.overflowX, cs.overflowY].filter((v) => CLIPPING.includes(v));
        if (ov.length) {
          out.push({
            sel: n.tagName.toLowerCase() + (typeof n.className === 'string' && n.className.trim()
              ? '.' + n.className.trim().split(/\s+/).slice(0, 2).join('.')
              : ''),
            overflow: ov.join('/'),
          });
        }
        n = n.parentElement;
      }
      return out;
    };

    const measure = (el, label, vp) => {
      const r = el.getBoundingClientRect();
      const rect = {
        left: Math.round(r.left),
        top: Math.round(r.top),
        right: Math.round(r.right),
        bottom: Math.round(r.bottom),
        w: Math.round(r.width),
        h: Math.round(r.height),
      };
      return {
        label,
        rect,
        parentIsBody: el.parentElement === document.body,
        clippingAncestors: clippingAncestors(el),
        // 1px 亚像素容差：夹紧是按整数像素算的，实际渲染可能多半个像素
        inViewport:
          r.left >= -1 && r.top >= -1 && r.right <= vp.w + 1 && r.bottom <= vp.h + 1,
        notCollapsed: r.width >= 80 && r.height >= 40,
        overflow: {
          left: Math.max(0, Math.ceil(-r.left)),
          right: Math.max(0, Math.ceil(r.right - vp.w)),
          top: Math.max(0, Math.ceil(-r.top)),
          bottom: Math.max(0, Math.ceil(r.bottom - vp.h)),
        },
        zIndex: getComputedStyle(el).zIndex,
      };
    };

    const closeOpen = async () => {
      // 再点一次触发器（原语是 toggle）比找 backdrop 稳：backdrop 已经删了。
      document.body.click();
      await sleep(160);
      // Esc 兜底
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      await sleep(200);
    };

    try {
      await waitFor(() => document.querySelector('.sb-item'));
      await waitFor(() => document.querySelector('.wave-wrap'), 30000);
      await sleep(1000);
      const vp = { w: window.innerWidth, h: window.innerHeight };
      const out = { viewport: vp, probes: [] };

      const probe = async (label, triggerSel, panelSel) => {
        const trigger = document.querySelector(triggerSel);
        if (!trigger) {
          out.probes.push({ label, error: 'trigger not found: ' + triggerSel });
          return;
        }
        trigger.click();
        const panel = await waitFor(() => document.querySelector(panelSel), 4000);
        await sleep(260);
        if (!panel) {
          out.probes.push({ label, error: 'panel not opened: ' + panelSel });
          await closeOpen();
          return;
        }
        const item = measure(panel, label, vp);
        // 触发器锚定关系：弹层不该盖住触发器的命中区（居中的模态除外）
        const tb = trigger.getBoundingClientRect();
        const pr = panel.getBoundingClientRect();
        item.trigger = { left: Math.round(tb.left), top: Math.round(tb.top), w: Math.round(tb.width), h: Math.round(tb.height) };
        // 只有「触发器下方或上方真的装得下」时，才要求不重叠。
        // 比整个视口还高的面板（例如带长预览的清理标点）只能贴顶显示，
        // 那种情况保证的是「完整在视口内 + 自己滚」，不是「不盖住触发器」。
        const fitsBelow = vp.h - tb.bottom - 2 * 8 >= pr.height;
        const fitsAbove = tb.top - 2 * 8 >= pr.height;
        item.fitsOneSide = fitsBelow || fitsAbove;
        item.overlapsTrigger =
          item.fitsOneSide &&
          pr.left < tb.right && pr.right > tb.left && pr.top < tb.bottom && pr.bottom > tb.top;
        out.probes.push(item);
        await closeOpen();
      };

      await probe('TTS 朗读弹层', '.tts-slot .tts-more', '.tts-pop');
      await probe('译文轨菜单', '.track-bar .tb-trigger', '.tb-menu');
      await probe('清理菜单', '.review-head .clean-menu-trigger', '.clean-menu');
      await probe('引擎列表', '.ec', '.ec-menu');
      await probe('字幕菜单', '.review-head .sub-menu-trigger', '.sub-menu');

      // 撤销历史：按钮没有稳定的类，用 aria-label 认
      const histBtn = [...document.querySelectorAll('.titlebar button')].find(
        (b) => b.getAttribute('aria-label') === '撤销历史',
      );
      if (histBtn) {
        histBtn.click();
        const panel = await waitFor(() => document.querySelector('.hist-panel'), 4000);
        await sleep(260);
        if (panel) out.probes.push(measure(panel, '撤销历史', vp));
        else out.probes.push({ label: '撤销历史', error: 'panel not opened' });
        await closeOpen();
      } else {
        out.probes.push({ label: '撤销历史', error: 'trigger not found' });
      }

      // 右键菜单（本来就走 portal，作为对照组）
      const row = document.querySelectorAll('.row')[2];
      if (row) {
        row.dispatchEvent(
          new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 420, clientY: 420 }),
        );
        const panel = await waitFor(() => document.querySelector('.ctx-menu'), 4000);
        await sleep(260);
        if (panel) out.probes.push(measure(panel, '右键菜单', vp));
        else out.probes.push({ label: '右键菜单', error: 'panel not opened' });
        await closeOpen();
      }

      out.ready = true;
      return JSON.stringify(out);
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
        '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=8',
        '-f', 'lavfi', '-i', 'sine=frequency=300:duration=8',
        '-shortest', '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast',
        '-c:a', 'aac', '-b:a', '96k', MEDIA,
      ],
      { stdio: 'ignore' },
    );
  }
}

function seedPath(size, theme) {
  const file = path.join(BASE, `seed-${size}-${theme}.json`);
  fs.writeFileSync(
    file,
    JSON.stringify(
      {
        mediaPath: MEDIA,
        cues: CUES,
        // 有译文轨 → 译文轨菜单才会出现（那是本轮迁移的一处）
        translations: {
          lang: 'zh-Hans',
          texts: [
            '深呼吸，慢慢来。',
            '吸气，屏住。',
            '再来一次。',
            '我在这里等你，一直。',
            '只有雨天，你才会来这里。',
          ],
        },
        // 一个克隆音色 → 弹层里出现「截取建音色 / 管理音色」，是最宽的一帧
        tts: { system: ['Kyoko', 'Otoya'], custom: [{ name: '角色 1', duration: 4.7 }], voiceId: 'clone-0' },
      },
      null,
      1,
    ),
    'utf8',
  );
  return file;
}

function run(size, theme) {
  const shot = path.join(OUT, `popover-clip-${size}-${theme}.png`);
  const profile = path.join(BASE, `profile-${size}-${theme}`);
  fs.rmSync(profile, { recursive: true, force: true });
  const seed = seedPath(size, theme);
  const args = ['.', '--no-sandbox', `--user-data-dir=${profile}`, `--screenshot=${shot}`];
  const extra = process.env.KIKUSUB_SHOT_ELECTRON_ARGS;
  if (extra) args.push(...extra.split(' '));

  const evalSrc = EVAL.replace(
    '      await sleep(1000);',
    `      await sleep(1000);\n      try { localStorage.setItem('kikusub.appearance', ${JSON.stringify(theme)}); } catch {}\n      document.documentElement.dataset.theme = ${JSON.stringify(theme)};`,
  );

  // 本机 shell 常带着 ELECTRON_RUN_AS_NODE=1（Node 版 Electron）：不清掉就会退化成纯 Node，
  // 表现为 `Cannot read properties of undefined (reading 'isPackaged')` 秒退。
  const childEnv = { ...process.env };
  delete childEnv.ELECTRON_RUN_AS_NODE;
  delete childEnv.NODE_OPTIONS;
  const stdout = execFileSync('npx', ['electron', ...args], {
    cwd: path.join(ROOT, 'desktop'),
    env: {
      ...childEnv,
      KIKUSUB_WIN_SIZE: size,
      KIKUSUB_DEV_SEED: seed,
      KIKUSUB_SHOT_DELAY: '5600',
      KIKUSUB_DEV_EVAL: evalSrc,
      KIKUSUB_OUTPUT_DIR: path.join(BASE, `outputs-${size}-${theme}`),
      KIKUSUB_DATA_DIR: path.join(BASE, `data-${size}-${theme}`),
      KIKUSUB_ALLOW_MULTIPLE: '1',
    },
    encoding: 'utf8',
    maxBuffer: 32 * 1024 * 1024,
  });
  const line = stdout
    .split('\n')
    .reverse()
    .find((l) => l.startsWith('[eval]'));
  if (!line) throw new Error(`渲染进程没有回传结果（${size}/${theme}）`);
  return { data: JSON.parse(line.replace('[eval] ', '')), shot };
}

let failed = 0;
function fail(message) {
  failed += 1;
  console.log(`❌ ${message}`);
}

ensureMedia();

for (const theme of THEMES) {
  for (const size of SIZES) {
    console.log(`\n[${size} · ${theme}]`);
    let result;
    try {
      result = run(size, theme);
    } catch (err) {
      fail(`${size}/${theme} 运行失败：${err.message}`);
      continue;
    }
    const { data, shot } = result;
    if (data.error) {
      fail(`${size}/${theme} 采集失败：${data.error}`);
      continue;
    }
    const vp = data.viewport;
    console.log(`  视口 ${vp.w}×${vp.h}`);

    for (const probe of data.probes) {
      const name = probe.label;
      if (probe.error) {
        fail(`${name}：${probe.error}`);
        continue;
      }
      const r = probe.rect;
      const tag = `${name} [${r.w}×${r.h} @ ${r.left},${r.top}]`;

      if (!probe.parentIsBody) {
        fail(`${tag} 没有 portal 到 body（parent = ${probe.parentIsBody ? 'body' : '非 body'}）`);
      }
      if (!probe.inViewport) {
        fail(`${tag} 越出视口：左${probe.overflow.left} 右${probe.overflow.right} 上${probe.overflow.top} 下${probe.overflow.bottom}`);
      }
      if (!probe.notCollapsed) {
        fail(`${tag} 尺寸坍缩（至少 80×40）`);
      }
      if (probe.clippingAncestors.length) {
        fail(`${tag} 仍有会裁切它的祖先：${JSON.stringify(probe.clippingAncestors)}`);
      }
      if (probe.overlapsTrigger) {
        fail(`${tag} 盖住了触发器（翻转/间距算错）`);
      }
      if (!/^\d+$/.test(String(probe.zIndex))) {
        fail(`${tag} 没有数值 z-index（实际 ${probe.zIndex}）`);
      }

      if (
        probe.parentIsBody &&
        probe.inViewport &&
        probe.notCollapsed &&
        !probe.clippingAncestors.length &&
        !probe.overlapsTrigger &&
        /^\d+$/.test(String(probe.zIndex))
      ) {
        console.log(`  ✅ ${tag} z=${probe.zIndex}`);
      }
    }
    console.log(`  截图：${shot}`);
  }
}

if (failed) {
  console.error(`\n${failed} 项失败`);
  process.exit(1);
}
console.log('\n全部通过：所有弹层都 portal 到 body、完整落在视口内、尺寸正常。');
