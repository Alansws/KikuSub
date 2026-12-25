#!/usr/bin/env node
/**
 * `⌥Q` 往返切换 + 快捷键面板 端到端静默回归（2026-12-11 · Wave 3）。
 *
 * 覆盖 Wave 3 最容易「静默坏掉」的四条链路：
 *
 *   1. **字符劫持**：在风格校准的输入框里按 `⌥Q`（macOS 上 `e.key === 'œ'`），
 *      输入框里不能出现 `œ`，并且必须真的切回核对台；
 *   2. **焦点泄露**：切页后旧视图是 `display:none` 而不是销毁，焦点若滞留在隐藏
 *      的 textarea 上，回到核对台后 `Space / Q / E / W / ↑↓` 会全线失灵——这里
 *      断言「按 Space 视频真的开始播」；
 *   3. **再按一次回原页**：`⌥Q` 只互换最近两页，不会一路后退；
 *   4. **弹窗不穿透**：`StyleCaptureSheet` 打开时按 `Space` / `⌥Q` 不能改到背景
 *      核对台（旧实现只有 `shortcuts.open` 一个拦截点）。
 *
 * 同时用 `⌘⇧E` 打开确认条，顺带锁住「一键记入风格校准」的接线。
 *
 * 结尾把面板打开到「全部」分组：主进程在 eval 之后 420ms 才 `capturePage`，
 * 所以落盘的 PNG 就是面板本身——Light / Dark 各一张，供 `read_image` 人工审阅。
 *
 * 全程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），桌面上不出现窗口。
 *
 * 用法：
 *   node tools/shots/verify_shortcuts_and_mru.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_shortcuts_and_mru.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-shortcuts-verify-'));
const OUT = path.join(BASE, 'shots');
const MEDIA = path.join(BASE, 'media.mp4');
const SEED = path.join(BASE, 'seed.json');

const CUES = [
  { start: 0.4, end: 1.6, text: '我慢汁出ちゃってるなの？' },
  { start: 1.8, end: 3.2, text: 'すっごい立ってるわ' },
  { start: 3.4, end: 5.0, text: '焦らされて怒ってるでしょ' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const until = async (fn, ms = 12000) => {
      const end = Date.now() + ms;
      while (Date.now() < end) {
        const hit = fn();
        if (hit) return hit;
        await sleep(80);
      }
      return null;
    };
    const setInput = (el, value) => {
      if (!el) return false;
      const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, value);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    // 真实键盘事件的 target 是焦点元素：发到 window 会绕过「输入框让位」规则。
    const press = async (key, opts = {}) => {
      const target = document.activeElement ?? window;
      target.dispatchEvent(new KeyboardEvent('keydown', {
        key,
        code: opts.code ?? '',
        metaKey: Boolean(opts.meta),
        ctrlKey: Boolean(opts.ctrl),
        altKey: Boolean(opts.alt),
        shiftKey: Boolean(opts.shift),
        bubbles: true,
        cancelable: true,
      }));
      await sleep(opts.wait ?? 240);
    };
    const sidebar = (label) => {
      if (label === '风格校准' || label === '译文风格') {
        const btn = document.querySelector('.sb-item[data-sb-view="style"]');
        if (btn) {
          btn.click();
          const styleTab = [...document.querySelectorAll('.rh-tab')].find((el) =>
            (el.textContent || '').includes('译文风格'),
          );
          if (styleTab) return styleTab;
        }
        return btn;
      }
      return [...document.querySelectorAll('.sb-item')].find((el) =>
        (el.getAttribute('aria-label') || '').startsWith(label),
      );
    };
    const video = () => document.querySelector('video');
    const out = {};

    const dev = await until(() => window.__kikusubDevApi, 25000);
    if (!dev) return JSON.stringify({ error: 'devApi 没有挂载' });
    const view = () => dev.app.view;

    // ---- 起始：种子导入后落在核对台
    await until(() => document.querySelectorAll('.row').length >= 3, 20000);
    out.startView = view();

    // ---- ① 核对台 → 风格校准（这一步把 review 记成「上一页」）
    sidebar('风格校准')?.click();
    if (!(await until(() => document.querySelector('[data-sty-page]'), 8000))) {
      return JSON.stringify({ ...out, error: '风格校准页面没有渲染' });
    }
    out.afterStyleClick = view();

    // ---- ② 在风格校准输入框里打字，焦点留在框内（⌥Q 的主要用法）
    // 录入卡默认折叠：先点开「记一条对比」入口再取输入框。
    document.querySelector('[data-sty-quick-toggle]')?.click();
    await sleep(200);
    const jp = document.querySelector('[data-sty-quick-jp]');
    jp?.focus();
    setInput(jp, 'どうぞ召し上がれ');
    await sleep(150);
    out.focusedBefore = document.activeElement === jp;
    out.typedValue = jp?.value ?? '';

    // ---- ③ ⌥Q：macOS 上 e.key 是 'œ'，只有 e.code 靠得住
    await press('œ', { code: 'KeyQ', alt: true, wait: 500 });
    out.afterToggle = view();
    out.inputHasGlyph = String(jp?.value ?? '').includes('œ');
    out.blurred = document.activeElement !== jp;
    out.activeTag = document.activeElement?.tagName ?? '';
    out.toast = document.querySelector('.toast')?.textContent.trim() ?? '';

    // ---- ④ 回到核对台后 Space 仍然可用（焦点泄露回归）
    out.pausedBeforeSpace = video()?.paused ?? null;
    await press(' ', { code: 'Space', wait: 700 });
    out.pausedAfterSpace = video()?.paused ?? null;
    await press(' ', { code: 'Space', wait: 400 });

    // ---- ⑤ 再按一次 ⌥Q：回到风格校准（严格互换，不退到更早的页）
    await press('œ', { code: 'KeyQ', alt: true, wait: 500 });
    out.backToStyle = view();

    // ---- ⑥ 同页自指：再按 ⌘0 不能把「上一页」覆盖成风格校准
    await press('0', { code: 'Digit0', meta: true, wait: 300 });
    out.sameViewAfterMod0 = view();
    await press('œ', { code: 'KeyQ', alt: true, wait: 500 });
    out.afterSamePageToggle = view();

    // ---- ⑦ 弹窗不穿透：核对台 + ⌘⇧E 打开「记入风格校准」
    sidebar('核对台')?.click();
    await until(() => document.querySelectorAll('.row').length >= 3, 8000);
    await sleep(500);
    document.querySelectorAll('.row')[1]?.click();
    await sleep(500);
    await press('E', { code: 'KeyE', meta: true, shift: true, wait: 600 });
    out.captureSheetOpened = Boolean(
      await until(() => document.querySelector('[data-sty-capture-bad]'), 6000),
    );
    const viewBeforeModal = view();
    // 焦点先交还 body：Space 会激活焦点按钮，那不是这里要测的东西。
    document.activeElement?.blur?.();
    out.pausedBeforeModalSpace = video()?.paused ?? null;
    await press(' ', { code: 'Space', wait: 500 });
    out.pausedAfterModalSpace = video()?.paused ?? null;
    await press('œ', { code: 'KeyQ', alt: true, wait: 400 });
    out.viewAfterModalToggle = view();
    out.viewUnchangedByModal = viewBeforeModal === view();
    out.sheetStillOpen = Boolean(document.querySelector('[data-sty-capture-bad]'));

    // 收掉确认条（Esc 由弹窗外壳处理）
    await press('Escape', { code: 'Escape', wait: 400 });
    out.sheetClosedByEsc = !document.querySelector('[data-sty-capture-bad]');

    // ---- ⑧ 快捷键面板：⌘K 打开，搜索 / 分组 / 键帽都要在
    await press('k', { code: 'KeyK', meta: true, wait: 600 });
    const panel = await until(() => document.querySelector('[data-sc-panel]'), 8000);
    out.panelOpen = Boolean(panel);
    out.railItems = [...document.querySelectorAll('.sc-rail-item')].map(
      (el) => (el.textContent || '').trim().split(/\s+/)[0],
    );
    out.rowCount = document.querySelectorAll('[data-sc-row]').length;
    out.toggleLastKeys = [...document.querySelectorAll('[data-sc-row="view.toggleLast"] .sc-key')].map(
      (el) => el.textContent.trim(),
    );
    out.styleRowKeys = [...document.querySelectorAll('[data-sc-row="view.style"] .sc-key')].map(
      (el) => el.textContent.trim(),
    );
    out.hasFixedSection = Boolean(
      document.querySelector('[data-sc-group="系统固定（菜单 / 系统占用）"]'),
    );
    out.hasExportSection = Boolean(
      document.querySelector('[data-sc-group="导出页专用（仅导出页生效）"]'),
    );

    // 搜索：按符号过滤
    const search = document.querySelector('[data-sc-search]');
    setInput(search, '⌥Q');
    await sleep(400);
    out.searchRows = [...document.querySelectorAll('[data-sc-row]')].map((el) => el.dataset.scRow);

    // 搜索：按中文功能名过滤
    setInput(search, '往返');
    await sleep(400);
    out.searchByName = [...document.querySelectorAll('[data-sc-row]')].map((el) => el.dataset.scRow);

    // 分组导航：点「播放与走带」只剩这一组
    setInput(search, '');
    await sleep(300);
    document.querySelector('[data-sc-group-nav="播放与走带"]')?.click();
    await sleep(400);
    out.groupSections = [...document.querySelectorAll('[data-sc-group]')].map(
      (el) => el.dataset.scGroup,
    );

    // 回到「全部」并清掉筛选，作为截图状态
    document.querySelectorAll('.sc-rail-item')[0]?.click();
    await sleep(400);
    out.finalRows = document.querySelectorAll('[data-sc-row]').length;
    out.panelOpenForShot = Boolean(document.querySelector('[data-sc-panel]'));

    return JSON.stringify(out);
  })()
`;

function prepare() {
  fs.mkdirSync(path.join(BASE, 'data'), { recursive: true });
  fs.mkdirSync(path.join(BASE, 'out'), { recursive: true });
  fs.mkdirSync(OUT, { recursive: true });
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=320x180:d=6',
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA,
  ]);
  fs.writeFileSync(SEED, JSON.stringify({ mediaPath: MEDIA, cues: CUES, devApi: true }, null, 2));
}

function run(theme) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), `kikusub-sc-${theme}-`));
  const shot = path.join(OUT, `shortcuts-panel-${theme}.png`);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1440x880',
    KIKUSUB_SHOT_DELAY: '2600',
    KIKUSUB_OUTPUT_DIR: path.join(dir, 'out'),
    KIKUSUB_DATA_DIR: path.join(dir, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(dir, 'prefs.json'),
    KIKUSUB_LEXICON_PATH: path.join(dir, 'lexicon.json'),
    KIKUSUB_STYLE_MEMORY_PATH: path.join(dir, 'translation_style.json'),
    KIKUSUB_DEV_SEED: SEED,
    KIKUSUB_DEV_EVAL:
      theme === 'dark'
        ? `document.documentElement.dataset.theme='dark';localStorage.setItem('kikusub.appearance','dark');\n${EVAL}`
        : EVAL,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;
  fs.mkdirSync(path.join(dir, 'out'), { recursive: true });
  fs.mkdirSync(path.join(dir, 'data'), { recursive: true });
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const log = path.join(BASE, `electron-${theme}.log`);
  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${path.join(dir, 'profile')}`, ...extra, `--screenshot=${shot}`],
      { cwd: path.join(ROOT, 'desktop'), env, encoding: 'utf8', timeout: 180000 },
    );
  } catch (err) {
    stdout = `${err.stdout || ''}\n${err.stderr || ''}`;
  }
  fs.writeFileSync(log, stdout);
  const line = stdout.split('\n').reverse().find((entry) => entry.includes('[eval]'));
  if (!line) {
    console.error(`没有拿到 [eval] 结果（${theme}），见 ${log}`);
    return null;
  }
  const payload = JSON.parse(line.slice(line.indexOf('[eval]') + 6).trim());
  return { payload, shot };
}

prepare();

const results = {};
for (const theme of ['light', 'dark']) {
  const result = run(theme);
  if (!result) process.exit(1);
  results[theme] = result;
  console.log(`payload(${theme})=` + JSON.stringify(result.payload));
}

const payload = results.light.payload;
if (payload.error) {
  console.error('❌ ' + payload.error, payload);
  process.exit(1);
}

const failures = [];
const expect = (cond, label, actual) => {
  if (!cond) failures.push(`${label}（实际：${JSON.stringify(actual)}）`);
};

// ① 起点与切页
expect(payload.startView === 'review', '种子导入后落在核对台', payload.startView);
expect(payload.afterStyleClick === 'style', '点侧栏进入风格校准', payload.afterStyleClick);

// ② 输入框里按 ⌥Q
expect(payload.focusedBefore === true, '打字时焦点在风格校准输入框里', payload.focusedBefore);
expect(payload.afterToggle === 'review', '⌥Q 切回核对台', payload.afterToggle);
expect(payload.inputHasGlyph === false, '输入框没有落入 œ（preventDefault 生效）', payload.inputHasGlyph);
expect(payload.typedValue === 'どうぞ召し上がれ', '输入内容仍在（没有被 œ 覆盖）', payload.typedValue);
expect(payload.blurred === true, '切页后焦点已交还（不在隐藏输入框上）', payload.activeTag);

// ③ 焦点泄露回归：Space 必须真的开始播放
expect(payload.pausedBeforeSpace === true, '切回核对台时处于暂停', payload.pausedBeforeSpace);
expect(payload.pausedAfterSpace === false, '核对台 Space 仍可播放', payload.pausedAfterSpace);

// ④ 再按一次回原页；同页自指不覆写
expect(payload.backToStyle === 'style', '再按 ⌥Q 回到风格校准', payload.backToStyle);
expect(payload.sameViewAfterMod0 === 'style', '同页按 ⌘0 不切页', payload.sameViewAfterMod0);
expect(payload.afterSamePageToggle === 'review', '同页自指后 ⌥Q 仍回核对台', payload.afterSamePageToggle);

// ⑤ 一键收录 + 弹窗不穿透
expect(payload.captureSheetOpened === true, '⌘⇧E 打开「记入风格校准」', payload.captureSheetOpened);
expect(payload.pausedAfterModalSpace === true, '弹窗期间 Space 不穿透（没有开始播放）', payload.pausedAfterModalSpace);
expect(payload.viewUnchangedByModal === true, '弹窗期间 ⌥Q 不切页', payload.viewAfterModalToggle);
expect(payload.sheetStillOpen === true, '弹窗仍开着', payload.sheetStillOpen);
expect(payload.sheetClosedByEsc === true, 'Esc 可关闭弹窗', payload.sheetClosedByEsc);

// ⑥ 面板结构
expect(payload.panelOpen === true, '⌘K 打开快捷键面板', payload.panelOpen);
expect(
  Array.isArray(payload.railItems) && payload.railItems.length === 7,
  '左栏 = 全部 + 5 组 + 只读键',
  payload.railItems,
);
expect(payload.rowCount >= 60, '面板列出全部动作与只读键', payload.rowCount);
expect(
  JSON.stringify(payload.toggleLastKeys) === JSON.stringify(['⌥', 'Q']),
  '⌥Q 渲染成两枚物理键帽',
  payload.toggleLastKeys,
);
expect(
  JSON.stringify(payload.styleRowKeys) === JSON.stringify(['⌘', '0']),
  '⌘0 渲染成两枚物理键帽',
  payload.styleRowKeys,
);
expect(payload.hasFixedSection === true, '有「系统固定」只读分组', payload.hasFixedSection);
expect(payload.hasExportSection === true, '有「导出页专用」只读分组', payload.hasExportSection);

// ⑦ 搜索与分组
expect(
  Array.isArray(payload.searchRows) && payload.searchRows.includes('view.toggleLast'),
  '按 ⌥Q 搜到往返切换',
  payload.searchRows,
);
expect(
  Array.isArray(payload.searchByName) &&
    payload.searchByName.length === 1 &&
    payload.searchByName[0] === 'view.toggleLast',
  '按中文「往返」只剩一条',
  payload.searchByName,
);
expect(
  Array.isArray(payload.groupSections) &&
    payload.groupSections.length === 1 &&
    payload.groupSections[0] === '播放与走带',
  '分组导航只显示所选分组',
  payload.groupSections,
);
expect(payload.panelOpenForShot === true, '截图时面板仍打开', payload.panelOpenForShot);

// 双主题都要出图
for (const theme of ['light', 'dark']) {
  const shot = results[theme].shot;
  expect(fs.existsSync(shot), `${theme} 面板截图已落盘`, shot);
}

if (failures.length) {
  console.error('❌ ⌥Q / 快捷键面板回归失败：');
  for (const failure of failures) console.error('  · ' + failure);
  console.error('截图：' + OUT);
  process.exit(1);
}
console.log('✅ ⌥Q 往返 + 快捷键面板回归全部通过');
console.log('   截图：' + OUT);
console.log('   结果：' + JSON.stringify(payload, null, 2));
