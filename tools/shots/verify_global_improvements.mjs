#!/usr/bin/env node
/**
 * P2/P4 无窗口真实界面验收：Keep-Alive、离线接力卡、异步确认框。
 * 只走 --screenshot 透明窗口路径；不打开任何可见窗口。
 */
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-global-verify');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'global.mp4');
const SHOT = path.join(BASE, 'global.png');
const EVAL = String.raw`
(async () => {
  let stage = 'start';
  try {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const until = async (fn, ms = 15000) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { const hit = fn(); if (hit) return hit; await sleep(80); }
    return null;
  };
  const text = (el) => (el?.textContent || '').replace(/\s+/g, ' ').trim();
  const dev = window.__kikusubDevApi;
  if (!dev?.app || !dev?.setView) return JSON.stringify({ error: 'devApi 未挂载' });
  const nav = (label) => [...document.querySelectorAll('.sb-item')].find((el) =>
    (el.getAttribute('aria-label') || '').startsWith(label));
  const review = await until(() => document.querySelector('.review'));
  if (!review) return JSON.stringify({ error: '核对台未挂载' });
  const video = document.querySelector('video');
  if (!video) return JSON.stringify({ error: '核对台 video 未挂载' });
  video.dataset.keepAliveProbe = 'same-node';
  const scroller = document.querySelector('.table-area');
  if (scroller) scroller.dataset.scrollProbe = 'kept';

  nav('AI 润色')?.click();
  if (!(await until(() => document.querySelector('.ai-polish-page')))) {
    return JSON.stringify({ error: 'AI 润色双模式页未打开' });
  }
  await sleep(300);
  const modes = [...document.querySelectorAll('.ai-polish-page .mode-row .ui-seg-item')].map(text);
  const aiNavCount = [...document.querySelectorAll('.sb-item')].filter((el) =>
    (el.getAttribute('aria-label') || '').startsWith('AI 润色')).length;
  const promptsNav = [...document.querySelectorAll('.sb-item')].some((el) =>
    (el.getAttribute('aria-label') || '').startsWith('提示词库'));
  const polishEl = document.querySelector('.polish');
  const reshapeEl = document.querySelector('.reshape');
  const polishMounted = Boolean(polishEl);
  const reshapeMounted = Boolean(reshapeEl);
  const isShown = (el) => Boolean(el && el.offsetParent !== null && getComputedStyle(el.closest('.mode-body') || el).display !== 'none');
  const r1DefaultPolishVisible = isShown(polishEl);
  const r1DefaultReshapeHidden = !isShown(reshapeEl);

  const reshapeTab = [...document.querySelectorAll('.ai-polish-page .mode-row .ui-seg-item')].find((el) =>
    text(el).includes('重排断句'));
  reshapeTab?.click();
  await sleep(250);
  const r1SwitchedReshapeVisible = isShown(reshapeEl);
  const r1SwitchedPolishHidden = !isShown(polishEl);

  const polishTab = [...document.querySelectorAll('.ai-polish-page .mode-row .ui-seg-item')].find((el) =>
    text(el).includes('仅改文字'));
  polishTab?.click();
  await sleep(200);

  // R-2: 从参数浮层「管理模板…」打开提示词库
  document.querySelector('.polish .wdl-params-btn')?.click();
  const popManageBtn = await until(() =>
    [...document.querySelectorAll('.ui-pop button')].find((el) => text(el).includes('管理模板')));
  popManageBtn?.click();
  const promptsFromPop = Boolean(await until(() =>
    text(document.querySelector('.split-root .master-title')).includes('提示词库') ? true : null));

  // R-2: 从设置页 → Agent 与 AI →「管理提示词模板…」打开提示词库
  nav('AI 润色')?.click();
  await until(() => isShown(document.querySelector('.polish')));
  nav('设置')?.click();
  const aiTabBtn = await until(() =>
    [...document.querySelectorAll('.pref-window .set-nav button')].find((el) => text(el).includes('Agent')));
  aiTabBtn?.click();
  const settingsManageBtn = await until(() =>
    [...document.querySelectorAll('.pref-window button')].find((el) => text(el).includes('管理提示词模板')));
  settingsManageBtn?.click();
  const promptsFromSettings = Boolean(await until(() =>
    !document.querySelector('.pref-window') &&
    text(document.querySelector('.split-root .master-title')).includes('提示词库')
      ? true : null));

  nav('AI 润色')?.click();
  await until(() => isShown(document.querySelector('.polish')));
  const reviewHiddenBeforeLeaving = Boolean(document.querySelector('.view-hidden .review'));

  nav('核对台')?.click();
  await until(() => document.querySelector('.view-hidden .review'));
  const sameVideo = document.querySelector('video') === video;
  const probe = video.dataset.keepAliveProbe;
  const hiddenReview = Boolean(document.querySelector('.view-hidden .review'));

  dev.app.lastSessionOffline = { path: '/Volumes/Offline/movie.mkv', at: Date.now() };
  dev.app.media = null;
  nav('导入')?.click();
  const card = await until(() => document.querySelector('.offline-card'));
  const cardText = card ? text(card) : '';
  const buttons = card ? [...card.querySelectorAll('button')].map(text) : [];

  const tick = () => new Promise((r) => setTimeout(r, 0));
  let settled = false;
  const pending = dev.confirmSheet({ title: '删除测试', message: '确认删除这条测试字幕吗？', confirmLabel: '删除', destructive: true })
    .then((ok) => { settled = ok; return ok; });
  await tick();
  const sheetVisible = Boolean(document.querySelector('.ui-sheet'));
  const sheetText = text(document.querySelector('.ui-sheet'));
  const cancel = [...document.querySelectorAll('.ui-sheet button')].find((el) => text(el) === '取消');
  cancel?.click();
  const result = await Promise.race([pending, sleep(3000).then(() => 'timeout')]);
  const nonBlocking = settled === false;

  return JSON.stringify({
    modes, aiNavCount, promptsNav, polishMounted, reshapeMounted,
    r1DefaultPolishVisible, r1DefaultReshapeHidden,
    r1SwitchedReshapeVisible, r1SwitchedPolishHidden,
    promptsFromPop, promptsFromSettings,
    sameVideo, probe, hiddenReview, reviewHiddenBeforeLeaving,
    cardVisible: Boolean(card), cardText, buttons,
    sheetVisible, sheetText, confirmResult: result, nonBlocking,
    shot: 'global.png',
  });
  } catch (err) {
    return JSON.stringify({ error: String(err?.stack || err), stage });
  }
})()
`;

fs.mkdirSync(BASE, { recursive: true });
fs.rmSync(MEDIA, { force: true });
fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(OUT, { recursive: true });
if (!fs.existsSync(MEDIA)) {
  execFileSync('ffmpeg', ['-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x24303c:s=640x360:d=30', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=30', '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac', '-shortest', MEDIA]);
}
const profile = path.join(BASE, 'profile');
fs.rmSync(profile, { recursive: true, force: true });
fs.mkdirSync(profile, { recursive: true });
const seedPath = path.join(BASE, 'seed.json');
fs.writeFileSync(seedPath, JSON.stringify({
  mediaPath: MEDIA,
  devApi: true,
  cues: Array.from({ length: 12 }, (_, i) => ({ start: i * 2, end: i * 2 + 1.5, text: `第${i + 1}句` })),
}), 'utf8');
const env = {
  ...process.env,
  KIKUSUB_ALLOW_MULTIPLE: '1',
  KIKUSUB_WIN_SIZE: '1360x838',
  KIKUSUB_SHOT_DELAY: '6500',
  KIKUSUB_OUTPUT_DIR: OUT,
  KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
  KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
  KIKUSUB_DEV_SEED: seedPath,
  KIKUSUB_DEV_EVAL: EVAL,
};
delete env.ELECTRON_RUN_AS_NODE;
delete env.NODE_OPTIONS;
const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
let stdout;
try {
  stdout = execFileSync('npx', ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${SHOT}`, ...extra], {
    cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 180_000,
  }).toString();
} catch (err) {
  console.error(String(err.stdout || ''));
  console.error(String(err.stderr || ''));
  throw err;
}
const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
if (!line) throw new Error('渲染进程未回传结果');
const data = JSON.parse(line.slice('[eval] '.length));
if (data.error) throw new Error(data.error);
console.log('verify_global_improvements:', data);

const checks = [
  [data.modes.length === 2 && data.modes.some((v) => v.includes('仅改文字')) && data.modes.some((v) => v.includes('重排断句')), '双模式选项缺失'],
  [data.aiNavCount === 1, 'AI 润色导航不是单入口'],
  [data.promptsNav === false, '提示词库仍占常驻导航'],
  [data.polishMounted && data.reshapeMounted, '双模式没有同时保活'],
  [data.r1DefaultPolishVisible && data.r1DefaultReshapeHidden, 'R-1 回归：默认锁轴模式可见性不对'],
  [data.r1SwitchedReshapeVisible && data.r1SwitchedPolishHidden, 'R-1 回归：切到重排模式可见性不对'],
  [data.promptsFromPop && data.promptsFromSettings, 'R-2 回归：提示词库入口未打通'],
  [data.sameVideo && data.probe === 'same-node' && data.reviewHiddenBeforeLeaving, '核对台切页后被销毁/重建'],
  [data.cardVisible && /上次工程离线/.test(data.cardText) && /重新定位文件/.test(data.cardText), '离线接力卡未接线'],
  [data.buttons.includes('稍后再说'), '离线卡缺少稍后入口'],
  [data.sheetVisible && /确认删除/.test(data.sheetText), '异步确认框未显示'],
  [data.confirmResult === false && data.nonBlocking, '取消没有返回 false'],
];
const failed = checks.filter(([ok]) => !ok).map(([, message]) => message);
if (failed.length) throw new Error(failed.join('；'));
console.log('✅ Keep-Alive / 单入口双模式 / 离线接力 / 非阻塞确认 全部通过');
console.log(`截图：${SHOT}`);
