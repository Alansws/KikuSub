#!/usr/bin/env node
/**
 * 「监看画面」无窗口回归（问题三 B · C4 §4.7）。
 *
 * 覆盖四件事：
 *   1. 标题栏 `⋯` 菜单只剩**一个**「监看画面」入口（压制代理 / 导入代理 / 回到自动监看 /
 *      在访达中显示 四项已收敛）；
 *   2. 面板用 `ModalSheet` 打开，标题、当前来源、来源单选都在；
 *   3. 预置「封面图」指针（v2：`visual=image` + `fit=cover`）时：顶栏胶囊说「封面图」、
 *      面板里封面图选中、[适应|铺满] 开关读回 cover、「回到自动监看」可见；
 *   4. 点「回到自动监看」→ 胶囊回到「原始画面」，封面图不再是选中态。
 *
 * 指针文件由本脚本**在启动前**直接写进 `outputs/monitor/`（v2 指针就是产品契约，
 * 见 `core/proxy.py::read_monitor_meta`），因此不需要点原生文件框——无窗口铁律下
 * 弹原生框是不允许的。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit）。
 * 断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_monitor_source.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_monitor_source.mjs
 */

import { execFileSync } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-monitor-source');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const COVER = path.join(BASE, 'cover.png');
const SHOT = path.join(BASE, 'monitor-panel.png');

const CUES = [
  { start: 0.5, end: 1.5, text: '深呼吸して' },
  { start: 2.0, end: 3.0, text: '吸って' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 8000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const val = fn();
        if (val) return val;
        await sleep(80);
      }
      return null;
    };
    const badge = () => document.querySelector('.proxy-state')?.textContent.trim() ?? '';
    const menuItems = () =>
      [...document.querySelectorAll('.more-menu .menu-item')].map((n) => n.textContent.trim());
    const opts = () =>
      [...document.querySelectorAll('.ui-sheet .ms-opt')].map((n) => ({
        text: n.textContent.replace(/\s+/g, ' ').trim(),
        on: n.classList.contains('on'),
      }));
    const actions = () =>
      [...document.querySelectorAll('.ui-sheet .ms-actions button')].map((n) =>
        n.textContent.trim(),
      );

    await waitFor(() => document.querySelector('video') && document.querySelector('.row'));
    await sleep(800);

    const out = {};
    out.badgeInitial = badge();

    // 1) ⋯ 菜单：只剩一个「监看画面」
    document.querySelector('.more')?.click();
    await sleep(250);
    out.menu = menuItems();
    [...document.querySelectorAll('.more-menu .menu-item')]
      .find((n) => n.textContent.includes('监看画面'))
      ?.click();
    await sleep(450);

    // 2) 面板
    out.panelOpen = Boolean(document.querySelector('.ui-sheet'));
    out.panelTitle = document.querySelector('.ui-sheet-title')?.textContent.trim() ?? '';
    out.panelNow = document.querySelector('.ui-sheet .ms-now')?.textContent.trim() ?? '';
    out.opts = opts();
    out.actions = actions();
    out.fitValue = (() => {
      const active = document.querySelector('.ui-sheet .ms-fit-row [aria-selected="true"]');
      return active?.textContent.trim() ?? '';
    })();
    out.posterVisible = Boolean(document.querySelector('.stage .poster'));
    out.captionAbovePoster = (() => {
      const poster = document.querySelector('.stage .poster');
      const caption = document.querySelector('.stage .caption');
      if (!poster || !caption) return null;
      const z = (el) => Number(getComputedStyle(el).zIndex || 0);
      return z(caption) > z(poster);
    })();

    // 3) 回到自动监看
    [...document.querySelectorAll('.ui-sheet .ms-actions button')]
      .find((n) => n.textContent.includes('回到自动监看'))
      ?.click();
    await sleep(1800);
    out.badgeAfterClear = badge();
    out.optsAfterClear = opts();
    out.posterGoneAfterClear = !document.querySelector('.stage .poster');

    document.querySelector('.ui-sheet-close')?.click();
    await sleep(250);
    out.panelClosed = !document.querySelector('.ui-sheet');
    return JSON.stringify(out);
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) fs.rmSync(MEDIA);
  execFileSync('ffmpeg', [
    '-y', '-v', 'error',
    '-f', 'lavfi', '-i', 'color=c=0x334455:s=640x360:d=6:r=24',
    '-f', 'lavfi', '-i', 'sine=frequency=440:duration=6',
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast',
    '-c:a', 'aac', '-shortest', MEDIA,
  ]);
}

/** 1×1 的纯色 PNG：服务端不解码校验，够 <img> 用即可。 */
function ensureCover() {
  fs.writeFileSync(
    COVER,
    Buffer.from(
      '89504e470d0a1a0a0000000d494844520000000100000001080600000' +
        '01f15c4890000000a49444154789c6360000002000100ffff03000006' +
        '000557bfabd40000000049454e44ae426082',
      'hex',
    ),
  );
  return COVER;
}

/**
 * 预置「封面图」指针（v2）。
 *
 * 路径口径与 `core/proxy.py::monitor_path()` 完全一致：
 * `{stem}.{sha1(realpath)[:10]}.monitor.json`，放在 `<output>/monitor/`。
 */
function ensureMonitorPointer() {
  const monitorDir = path.join(OUT, 'monitor');
  fs.mkdirSync(monitorDir, { recursive: true });
  const real = fs.realpathSync(MEDIA);
  const digest = crypto.createHash('sha1').update(real).digest('hex').slice(0, 10);
  const marker = path.join(monitorDir, `${path.basename(MEDIA, path.extname(MEDIA))}.${digest}.monitor.json`);
  fs.writeFileSync(
    marker,
    JSON.stringify(
      {
        version: 2,
        media_path: real,
        source: fs.realpathSync(COVER),
        visual: 'image',
        fit: 'cover',
        at: Math.floor(Date.now() / 1000),
      },
      null,
      2,
    ),
    'utf8',
  );
  return marker;
}

function run() {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  // 必须**在**清空 OUT 之后再写指针：否则刚写好的 monitor/*.json 会被上面这行删掉，
  // 面板就退化成「原始画面」（实测踩过）。
  ensureMonitorPointer();
  fs.rmSync(SHOT, { force: true });
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(seedPath, JSON.stringify({ mediaPath: MEDIA, cues: CUES }, null, 2), 'utf8');

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '3000',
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
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 180_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-1200));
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
ensureCover();
const result = run();

check('启动时顶栏胶囊说「封面图」', result.badgeInitial.includes('封面图'), result.badgeInitial);
check(
  '⋯ 菜单只剩一个「监看画面」入口',
  result.menu.some((t) => t.includes('监看画面')) &&
    !result.menu.some((t) => t.includes('导入代理')) &&
    !result.menu.some((t) => t.includes('在访达中显示')) &&
    !result.menu.some((t) => t.includes('回到自动监看')),
  result.menu,
);
check('面板用 ModalSheet 打开且标题正确', result.panelOpen && result.panelTitle === '监看画面', {
  open: result.panelOpen,
  title: result.panelTitle,
});
check('面板显示「当前：封面图」', result.panelNow.includes('封面图'), result.panelNow);
check(
  '来源五态里出现自动 / 自选视频 / 封面图',
  ['自动', '自选视频', '封面图'].every((word) => result.opts.some((o) => o.text.includes(word))),
  result.opts,
);
check(
  '封面图处于选中态',
  result.opts.some((o) => o.text.includes('封面图') && o.on),
  result.opts,
);
check('[适应|铺满] 读回 cover（铺满）', result.fitValue === '铺满', result.fitValue);
check('「回到自动监看」可见', result.actions.some((t) => t.includes('回到自动监看')), result.actions);
check('封面图真的盖在画面上（.poster 存在）', result.posterVisible === true);
check('字幕层压在封面图之上（z-index 红线）', result.captionAbovePoster === true);
check(
  '回到自动监看后胶囊变「原始画面」',
  result.badgeAfterClear.includes('原始画面'),
  result.badgeAfterClear,
);
check(
  '清除后封面图不再是选中态、画面层也撤掉',
  result.optsAfterClear.every((o) => !(o.text.includes('封面图') && o.on)) &&
    result.posterGoneAfterClear === true,
  result.optsAfterClear,
);
check('面板能关掉', result.panelClosed === true);

if (failures.length) {
  console.error(`\n❌ ${failures.length} 项失败：${failures.join(' / ')}`);
  process.exit(1);
}
console.log(`\n✅ 全部通过（截图：${SHOT}）`);
