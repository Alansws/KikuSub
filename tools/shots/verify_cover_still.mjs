#!/usr/bin/env node
/**
 * 纯音频 + 封面图的无窗口取证（2026-12-13 · D1/D2/D3）。
 *
 * 断言（全部靠 DOM 几何，不看截图猜）：
 *   1. 导入页「当前工程」小框真的显示封面图（`<img>` 存在且已解码）；
 *   2. 当前工程卡右键能弹出菜单，且给的是「继续核对 / 前往转写」而不是「打开素材」；
 *   3. 核对台画框比例 = 封面图比例（1:1 / 3:4 / 16:9 三种都验），且 `<img>` 与画框
 *      严丝合缝（零黑边、零裁切）；
 *   4. 导出页舞台渲染封面图层（`img.monitor-poster`）而不是「无法播放」。
 *
 * 封面指针由本脚本**直接写盘**（`monitor/{stem}.{digest}.monitor.json`），
 * 因为 `KIKUSUB_DEV_SEED` 只注入 mediaPath + cues，没有「顺带绑封面」的字段。
 */

import { execFileSync } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-cover-verify');
const OUT = path.join(BASE, 'out');
const AUDIO = path.join(BASE, 'ep01.m4a');

const CUES = [
  { start: 0.2, end: 2.0, text: 'よう、久しぶり。' },
  { start: 2.2, end: 4.0, text: 'ここで待っていたんだよ。' },
];

/** 三种封面比例：1:1（专辑）/ 3:4（广播剧立绘）/ 16:9（横版）。 */
const COVERS = [
  { key: '1x1', w: 900, h: 900 },
  { key: '3x4', w: 900, h: 1200 },
  { key: '16x9', w: 1600, h: 900 },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const until = async (fn, ms = 15000) => {
      const end = Date.now() + ms;
      while (Date.now() < end) {
        const hit = fn();
        if (hit) return hit;
        await sleep(90);
      }
      return null;
    };
    const text = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : null);
    const q = (sel) => document.querySelector(sel);
    const box = (sel) => {
      const el = q(sel);
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
    };
    const decoded = (img) => Boolean(img && img.complete && img.naturalWidth > 0);
    const nav = (label) =>
      [...document.querySelectorAll('.sb-item')].find((el) => text(el)?.includes(label));

    // ---- ① 导入页：当前工程小框显示封面 ----
    nav('导入')?.click();
    if (!(await until(() => q('.active-row')))) {
      return JSON.stringify({ error: '导入页没有落地', title: q('.doc-title')?.textContent });
    }
    const activeImg = await until(() => {
      const img = q('.active-row .ri-img');
      return decoded(img) ? img : null;
    });
    const out = {
      activeCover: decoded(activeImg),
      activeCoverSrc: activeImg?.getAttribute('src')?.includes('/api/media/thumb') ?? false,
      // ---- ② 当前工程右键菜单 ----
      ctxMenu: null,
    };

    const row = q('.active-row');
    row?.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, clientX: 320, clientY: 320 }));
    const menu = await until(() => q('.ctx-menu'));
    if (menu) {
      out.ctxMenu = {
        labels: [...menu.querySelectorAll('.ctx-label')].map((el) => text(el)),
        badge: text(menu.querySelector('.ctx-badge')),
        inViewport: (() => {
          const r = menu.getBoundingClientRect();
          return r.bottom <= window.innerHeight + 1 && r.top >= 0;
        })(),
      };
      document.querySelector('.ctx-backdrop')?.click();
      await sleep(120);
    }

    // ---- ③ 核对台：画框比例 = 封面比例 ----
    nav('核对')?.click();
    if (!(await until(() => q('.stage .frame')))) {
      out.review = { error: '核对台没有落地' };
    } else {
      await until(() => decoded(q('.stage .poster')));
      await sleep(420);
      const frame = box('.stage .frame');
      const poster = box('.stage .poster');
      out.review = { frame, poster, match: Boolean(q('.stage .frame.match')) };
    }

    // ---- ④ 导出页：封面图层 ----
    nav('导出')?.click();
    if (!(await until(() => q('.canvas-box')))) {
      out.exportStage = { error: '导出页没有落地' };
    } else {
      await until(() => decoded(q('.canvas-box .monitor-poster')));
      await sleep(600);
      out.exportStage = {
        poster: decoded(q('.canvas-box .monitor-poster')),
        videoHidden: Boolean(q('.canvas-box video.hidden-by-poster')),
        guide: Boolean(q('.still-guide')),
        stillNote: text(q('.still-note')),
        canvas: box('.canvas-box'),
        captionCount: document.querySelectorAll('.canvas-box .live-caption span').length,
      };
    }
    return JSON.stringify(out);
  })()
`;

function ensureAudio() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(AUDIO)) return;
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=5',
    '-c:a', 'aac', '-b:a', '192k', AUDIO,
  ]);
}

function writeCover({ w, h }) {
  const file = path.join(BASE, `cover-${w}x${h}.png`);
  if (!fs.existsSync(file)) {
    execFileSync('ffmpeg', [
      '-y', '-v', 'error', '-f', 'lavfi',
      '-i', `gradients=s=${w}x${h}:c0=0x1b3a5c:c1=0xE08040:d=1`,
      '-frames:v', '1', file,
    ]);
  }
  return file;
}

function writeMonitorPointer(cover, outDir) {
  const digest = crypto.createHash('sha1').update(fs.realpathSync(AUDIO)).digest('hex').slice(0, 10);
  const dir = path.join(outDir, 'monitor');
  fs.mkdirSync(dir, { recursive: true });
  const pointer = path.join(dir, `ep01.${digest}.monitor.json`);
  fs.writeFileSync(
    pointer,
    JSON.stringify({
      version: 2,
      media_path: fs.realpathSync(AUDIO),
      source: fs.realpathSync(cover),
      visual: 'image',
      fit: 'cover',
      at: Date.now() / 1000,
    }),
    'utf8',
  );
  return pointer;
}

function run(cover) {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  writeMonitorPointer(cover, OUT);
  const seed = path.join(BASE, `seed-${path.basename(cover)}.json`);
  fs.writeFileSync(seed, JSON.stringify({ mediaPath: AUDIO, cues: CUES }, null, 1), 'utf8');
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_NO_WINDOW: '1',
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '3500',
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
      ['electron', '.', `--user-data-dir=${profile}`,
        `--screenshot=${path.join(BASE, 'cover.png')}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 240_000 },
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
let passed = 0;
function check(name, condition, detail) {
  if (condition) {
    passed += 1;
    console.log(`  ✓ ${name}`);
    return;
  }
  const tail = detail ? ` → ${typeof detail === 'string' ? detail : JSON.stringify(detail)}` : '';
  failures.push(`${name}${tail}`);
  console.error(`  ✗ ${name}${tail}`);
}

function main() {
  ensureAudio();
  for (const spec of COVERS) {
    const cover = writeCover(spec);
    const data = run(cover);
    if (data.error) throw new Error(`${spec.key}: ${data.error}`);

    console.log(`\n[封面 ${spec.w}×${spec.h}]`);
    check('导入页当前工程小框显示封面图', data.activeCover === true, data.activeCoverSrc);
    check(
      '当前工程右键菜单给出「继续核对 / 前往转写」',
      Array.isArray(data.ctxMenu?.labels) &&
        data.ctxMenu.labels.includes('继续核对') &&
        data.ctxMenu.labels.includes('前往转写') &&
        !data.ctxMenu.labels.includes('打开素材'),
      data.ctxMenu,
    );
    check('右键菜单带「当前」徽标且不越出窗口', data.ctxMenu?.badge === '当前' && data.ctxMenu?.inViewport === true, data.ctxMenu);
    check(
      '纯音频当前工程菜单里有「选择封面图」',
      Array.isArray(data.ctxMenu?.labels) && data.ctxMenu.labels.includes('选择封面图'),
      data.ctxMenu?.labels,
    );

    const frame = data.review?.frame;
    const poster = data.review?.poster;
    const wantRatio = spec.w / spec.h;
    const gotRatio = frame ? frame.w / frame.h : 0;
    check(
      `核对台画框比例贴合原图（${wantRatio.toFixed(3)}）`,
      Boolean(frame) && Math.abs(gotRatio - wantRatio) < 0.02,
      { frame, gotRatio: Number(gotRatio.toFixed(3)) },
    );
    check(
      '封面图与画框严丝合缝（零黑边、零裁切）',
      Boolean(frame && poster) && Math.abs(frame.w - poster.w) <= 1 && Math.abs(frame.h - poster.h) <= 1,
      { frame, poster },
    );

    check('导出页渲染封面图层（不是黑框报错）', data.exportStage?.poster === true, data.exportStage);
    check('导出页 <video> 透明留底负责出声', data.exportStage?.videoHidden === true, data.exportStage);
    check('导出页显示静态封面模式提示', String(data.exportStage?.stillNote ?? '').includes('静态封面'), data.exportStage?.stillNote);
  }

  if (failures.length) {
    console.error(`\n纯音频封面取证：${failures.length} 项失败`);
    process.exit(1);
  }
  console.log(`\n纯音频封面取证：${passed}/${passed} 通过`);
}

main();
