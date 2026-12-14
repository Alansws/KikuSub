#!/usr/bin/env node
/**
 * 导入页音频项目缩略图的无窗口取证（2026-12-14 P7）。
 *
 * 守的是用户现场报的那个症状：**同专辑多轨音频里，只有 TRACK1 有封面，
 * TRACK2..5 在「最近打开」里永远是空白波形占位框**。三层根因各验一条：
 *
 *   1. `recent-status` 对每条路径都报 `is_audio` / `has_cover` / `cover_path`
 *      （旧实现前端硬编码 `isAudioOnly: false`，右键连「设置封面图」都不给）；
 *   2. 列表视图与画廊视图里，每条音频的 `<img>` 都真的解码成功
 *      （`complete && naturalWidth > 0`，不是「有 img 标签但加载失败」）；
 *   3. 右键菜单里有「选择封面图」与「应用此封面到同目录音频」。
 *
 * 做法：封面指针由脚本**直接写盘**（与 `verify_cover_still.mjs` 同一手法，
 * 因为 `KIKUSUB_DEV_SEED` 没有「顺带绑封面」的字段）；端点本身由
 * `tests/test_media_cover.py` 覆盖。跑两次 Electron：第一次把三条轨道写进
 * localStorage 的「最近打开」，第二次才做断言（两次共用同一个 user-data-dir）。
 *
 * 用法：
 *   node tools/shots/verify_recent_cover.mjs
 */

import { execFileSync } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-recent-cover');
const ALBUM = path.join(BASE, 'RJ01737618 RJ01737619_7z', 'WAV');
const OUT = path.join(BASE, 'out');
const PROFILE = path.join(BASE, 'profile');
const SHOT = path.join(BASE, 'recent-cover.png');

const CUES = [
  { start: 0.2, end: 2.0, text: 'よう、久しぶり。' },
  { start: 2.2, end: 4.0, text: 'ここで待っていたんだよ。' },
];

const TRACKS = [1, 2, 3, 4, 5].map((i) => path.join(ALBUM, `TRACK${i}.wav`));

function writeWav(file, seconds = 1.0) {
  const rate = 8000;
  const frames = Math.floor(rate * seconds);
  const data = Buffer.alloc(frames * 2);
  const header = Buffer.concat([
    Buffer.from('RIFF'),
    u32(36 + data.length),
    Buffer.from('WAVEfmt '),
    u32(16), u16(1), u16(1), u32(rate), u32(rate * 2), u16(2), u16(16),
    Buffer.from('data'),
    u32(data.length),
  ]);
  fs.writeFileSync(file, Buffer.concat([header, data]));
}

function u32(n) {
  const b = Buffer.alloc(4);
  b.writeUInt32LE(n);
  return b;
}
function u16(n) {
  const b = Buffer.alloc(2);
  b.writeUInt16LE(n);
  return b;
}

function ensureAlbum() {
  fs.mkdirSync(ALBUM, { recursive: true });
  fs.mkdirSync(OUT, { recursive: true });
  for (const track of TRACKS) if (!fs.existsSync(track)) writeWav(track);
  const cover = path.join(BASE, 'cover.png');
  if (!fs.existsSync(cover)) {
    execFileSync(
      'ffmpeg',
      ['-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x2a5d8f:s=900x900:d=1',
        '-frames:v', '1', cover],
      { stdio: 'pipe' },
    );
  }
  return cover;
}

/** 与后端 `core/proxy.monitor_path` 同口径：`{stem}.{digest}.monitor.json`。 */
function writePointer(track, cover) {
  const digest = crypto.createHash('sha1').update(fs.realpathSync(track)).digest('hex').slice(0, 10);
  const dir = path.join(OUT, 'monitor');
  fs.mkdirSync(dir, { recursive: true });
  const stem = path.basename(track).replace(/\.[^.]+$/, '');
  fs.writeFileSync(
    path.join(dir, `${stem}.${digest}.monitor.json`),
    JSON.stringify(
      {
        version: 2,
        media_path: fs.realpathSync(track),
        source: fs.realpathSync(cover),
        visual: 'image',
        fit: 'cover',
        at: Date.now() / 1000,
      },
      null,
      2,
    ),
    'utf8',
  );
}

const RECENTS_EVAL = String.raw`
  (() => {
    const now = Date.now();
    const list = window.__seedTracks.map((p, i) => ({
      path: p,
      name: p.split('/').pop(),
      size: 16000,
      duration: 1,
      at: now - i * 60000,
    }));
    localStorage.setItem('kikusub.recent', JSON.stringify(list));
    return JSON.stringify({ ok: true, count: list.length });
  })()
`;

const CHECK_EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const until = async (fn, ms = 20000) => {
      const end = Date.now() + ms;
      while (Date.now() < end) {
        const hit = fn();
        if (hit) return hit;
        await sleep(90);
      }
      return null;
    };
    const text = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
    const decoded = (img) => Boolean(img && img.complete && img.naturalWidth > 0);
    const q = (sel) => document.querySelector(sel);
    const qa = (sel) => [...document.querySelectorAll(sel)];
    try {
      await until(() => q('.sb-item'));
      await sleep(900);
      [...qa('.sb-item')].find((el) => (el.getAttribute('aria-label') || '').startsWith('导入'))?.click();
      await until(() => q('.import-pane'));
      await sleep(1600);

      // 列表视图：每一行的缩略图必须真的解码
      const rows = qa('.recent-card .recent-main');
      const listThumbs = rows.map((row) => {
        const img = row.querySelector('img');
        return {
          name: text(row.querySelector('.recent-name, .rname, .name')) || '',
          hasImg: Boolean(img),
          decoded: decoded(img),
          src: img ? img.getAttribute('src') : '',
        };
      });
      await until(() => listThumbs.length >= 4);

      // 画廊视图
      const galleryBtn = qa('.seg-item, button').find((el) => text(el) === '画廊');
      galleryBtn?.click();
      await sleep(900);
      const cards = qa('.gcard-main');
      const gridThumbs = cards.map((card) => {
        const img = card.querySelector('img');
        return { hasImg: Boolean(img), decoded: decoded(img) };
      });

      // 右键一条最近音频：菜单里要有设置封面 + 应用到同目录
      let menu = null;
      const target = cards[0] || rows[0];
      if (target) {
        const box = target.getBoundingClientRect();
        target.dispatchEvent(
          new MouseEvent('contextmenu', {
            clientX: box.left + 20,
            clientY: box.top + 20,
            bubbles: true,
            cancelable: true,
          }),
        );
        await sleep(400);
        const items = qa('.ctx-item, .ctx-menu button, .ctx-menu .ctx-row').map(text);
        menu = { items, hasSetCover: items.some((t) => t.includes('选择封面图')),
          hasSiblings: items.some((t) => t.includes('同目录')) };
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      }

      return {
        ok: true,
        listCount: listThumbs.length,
        listThumbs,
        gridCount: gridThumbs.length,
        gridThumbs,
        menu,
        // 页面里不该出现「loading=lazy」的缩略图（Keep-Alive 下会永不加载）
        lazyThumbs: qa('.import-pane img[loading="lazy"]').length,
      };
    } catch (err) {
      return { ok: false, error: String(err && err.stack ? err.stack : err) };
    }
  })()
`;

function run(evalCode, seedPath, extraEnv = {}) {
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '--no-sandbox --disable-gpu')
    .split(/\s+/)
    .filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_NO_WINDOW: '1',
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1280x820',
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_SEED: seedPath,
    KIKUSUB_DEV_EVAL: evalCode,
    ...extraEnv,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;
  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${PROFILE}`, `--screenshot=${SHOT}`, ...extra],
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

const cover = ensureAlbum();
// 五条轨道全部绑上同一张封面（这正是「关联同目录」之后的状态）
for (const track of TRACKS) writePointer(track, cover);
// `/tmp` 在 macOS 上是 `/private/tmp` 的符号链接：应用里的 `media.path` 是解析后的
// 真实路径，种进 localStorage 的也必须是同一串，否则「剔除当前工程」比不中。
const RESOLVED = TRACKS.map((p) => fs.realpathSync(p));

fs.rmSync(PROFILE, { recursive: true, force: true });
fs.mkdirSync(PROFILE, { recursive: true });

const seed = path.join(BASE, 'seed.json');
fs.writeFileSync(seed, JSON.stringify({ mediaPath: TRACKS[0], cues: CUES }, null, 1), 'utf8');
// 上一趟可能留下了旧的「最近打开」：清掉再种，避免重复累积。

// 第一趟：把五条轨道写进「最近打开」
const seeded = run(
  `(() => { window.__seedTracks = ${JSON.stringify(RESOLVED)}; return ${RECENTS_EVAL.trim()}; })()`,
  seed,
);
if (!seeded.ok) {
  console.error(`❌ 写「最近打开」失败：${JSON.stringify(seeded)}`);
  process.exit(1);
}

// 第二趟：断言
const result = run(CHECK_EVAL, seed);
if (!result.ok) {
  console.error(`❌ 页面脚本抛错：\n${result.error}`);
  process.exit(1);
}

check('P7：最近打开里有 4 条（当前工程被剔除后剩 TRACK2..5）', result.listCount === 4, {
  listCount: result.listCount,
});
check(
  'P7：列表视图里每条音频的缩略图都解码成功（不是空白占位框）',
  result.listThumbs.length > 0 && result.listThumbs.every((t) => t.hasImg && t.decoded),
  result.listThumbs,
);
check(
  'P7：画廊视图里每张卡片也都解码成功',
  result.gridThumbs.length > 0 && result.gridThumbs.every((t) => t.hasImg && t.decoded),
  result.gridThumbs,
);
check('P7：页面里没有 loading="lazy" 的缩略图（Keep-Alive 下会永不加载）', result.lazyThumbs === 0, {
  lazyThumbs: result.lazyThumbs,
});
check('P7：最近音频项右键有「选择封面图」', result.menu?.hasSetCover === true, result.menu);
check('P7：最近音频项右键有「应用此封面到同目录音频」', result.menu?.hasSiblings === true, result.menu);

console.log('');
console.log(`截图：${SHOT}`);
if (failures.length) {
  console.error(`\n${failures.length} 项失败`);
  process.exit(1);
}
console.log('全部通过。');
