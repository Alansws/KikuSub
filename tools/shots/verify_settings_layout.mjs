#!/usr/bin/env node
/**
 * 设置四个子页的布局回归：不许挤出内容区、不许文字互相压住（2026-11-24，§3.4.16）。
 *
 * 触发：用户报「设置每个子页显示都异常」。当时的断点是对的（问的是内容栏容器），
 * 但 `.set-row-ctl { flex: 0 0 auto }` 让控件列永不收缩，一条「路径 + 徽标 +
 * 三个按钮」把左侧说明压成 46–160px、9–11 行的竖条；音色克隆卡的三列网格则让
 * 步骤链溢出，压住「打开模型目录」。修法（flex 折行）与设置页是整页还是浮层无关，
 * 所以 2026-11-24 把设置退回整页后这套断言继续适用（§3.4.18）。
 *
 * 这个脚本不比较像素（那样每次字体微调都会红），只断言三条布局不变量：
 *
 * 1. 内容区里没有任何元素的右边界越过 `.set-content` 的右边界；
 * 2. 没有两块可见文字（按钮 / 徽标 / 步骤 / 标题 / 说明 / 输入框）互相压住；
 * 3. 没有可见文字元素 `scrollWidth > clientWidth`（`.set-path` 的省略号是有意的，
 *    它带 title，单独放行）。
 *
 * 四页 × 三种视口条件（1440×900 / 1120×800 / 1000×700）全部要满足。
 * **不含 200% 缩放**（AGENTS.md 红线 14 / desktop-lifecycle §3.7.1）：本应用没有缩放菜单，
 * 200% 的有效视口只有 680×419，布局必然塌——把它写进验收只会稳定地报假红。
 * 折叠区（进阶 / 其余内部路径 / 日志原文）在每个视口里都展开再量，避免只量短状态。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），桌面上不出现。
 *
 * 用法：
 *   node tools/shots/verify_settings_layout.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_settings_layout.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-settings-layout');

/** 四页 × 三档视口。**没有 200% 缩放用例**（见文件头）。 */
const CASES = [
  { name: '1440x900', size: '1440x900' },
  { name: '1120x800', size: '1120x800' },
  { name: '1000x700', size: '1000x700' },
];
const TABS = ['general', 'appearance', 'engines', 'voice', 'ai', 'agent', 'storage', 'env'];

/**
 * 在渲染进程里扫四个页签。每一步滚动 260px 量一次，覆盖整页高度；
 * 只统计「真的画出来」的元素（宽高 > 0），关掉的 details 里没有盒子。
 */
const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const label = (el) => {
      const cls = typeof el.className === 'string' ? el.className.split(' ')[0] : '';
      return el.tagName.toLowerCase() + (cls ? '.' + cls : '');
    };

    // 设置入口（顶栏 [data-settings-toggle]，独立悬空浮动窗口，不切走底层工作区）。
    const initialActiveView = document.querySelector('.sb-item.active')?.getAttribute('aria-label') || '';
    document.querySelector('[data-settings-toggle]')?.click();
    await sleep(2600);
    const prefWin = document.querySelector('.pref-window');
    const content = document.querySelector('.set-content');
    if (!prefWin || !content) return JSON.stringify({ error: '悬空偏好设置窗口没有打开' });
    const winCs = getComputedStyle(prefWin);
    const winBefore = prefWin.getBoundingClientRect();
    const titlebar = prefWin.querySelector('.pref-titlebar');
    if (titlebar) {
      const tbRect = titlebar.getBoundingClientRect();
      const sx = tbRect.left + tbRect.width / 2;
      const sy = tbRect.top + tbRect.height / 2;
      titlebar.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0, clientX: sx, clientY: sy }));
      window.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: sx - 20, clientY: sy - 20 }));
      window.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, clientX: sx - 20, clientY: sy - 20 }));
      await sleep(120);
    }
    const winAfter = prefWin.getBoundingClientRect();
    // 复位回居中（双击标题栏）
    titlebar?.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
    await sleep(150);

    // 滚动容器是偏好设置窗口内的 .settings
    const scroller = document.querySelector('.settings') || content;

    const result = {
      floating: {
        position: winCs.position,
        w: Math.round(winBefore.width),
        h: Math.round(winBefore.height),
        movedX: Math.round(winAfter.left - winBefore.left),
        movedY: Math.round(winAfter.top - winBefore.top),
        keptUnderlyingView: Boolean(document.querySelector('.import-view, .review, .export-view')) || !initialActiveView.includes('设置'),
      },
      contentW: Math.round(content.getBoundingClientRect().width),
      tabs: {},
    };

    for (const id of ${JSON.stringify(TABS)}) {
      document.querySelector('#set-tab-' + id)?.click();
      await sleep(1200);
      // 把折叠区全部展开，最长状态也要量。
      for (const d of content.querySelectorAll('details:not([open])')) {
        d.open = true;
        await sleep(100);
      }
      await sleep(350);

      const broke = [];
      const overlaps = [];
      const clipped = [];
      const maxY = Math.max(0, scroller.scrollHeight - scroller.clientHeight);

      for (let y = 0; y <= maxY; y += 260) {
        scroller.scrollTo(0, y);
        await sleep(150);
        const cr = content.getBoundingClientRect();
        for (const el of content.querySelectorAll('*')) {
          const r = el.getBoundingClientRect();
          if (r.width <= 0 || r.height <= 0) continue;
          // ① 越过内容区右边界
          if (r.right > cr.right + 1) broke.push({ y, el: label(el), over: Math.round(r.right - cr.right) });
          // ③ 可见文字溢出自己的盒子（路径的 ellipsis 放行：它带 title）
          if (el.children.length === 0 && (el.textContent || '').trim() && !el.classList.contains('set-path')) {
            const cs = getComputedStyle(el);
            const ellipsis = cs.textOverflow === 'ellipsis';
            // 日志代码块按设计横向滚动（white-space: pre），不算被盒子截断。
            const scrollX = cs.overflowX === 'auto' || cs.overflowX === 'scroll';
            if (!ellipsis && !scrollX && el.scrollWidth > el.clientWidth + 3 && el.clientWidth > 20) {
              clipped.push({ y, el: label(el), sw: el.scrollWidth, cw: el.clientWidth });
            }
          }
        }
      }

      // ② 两块可见文字互相压住（同一行里的兄弟 / 跨列的卡片内容）
      const nodes = [
        ...content.querySelectorAll(
          '.step, .status-chip, .feature-buttons, .btn, .set-row-title, .set-row-desc, .ai-input, .live, .detail-btn, .nav-item, .legend-item',
        ),
      ];
      for (let i = 0; i < nodes.length; i++) {
        for (let j = i + 1; j < nodes.length; j++) {
          const a = nodes[i];
          const b = nodes[j];
          if (a.contains(b) || b.contains(a)) continue;
          const ra = a.getBoundingClientRect();
          const rb = b.getBoundingClientRect();
          if (ra.width < 4 || rb.width < 4) continue;
          const ox = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
          const oy = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
          if (ox > 3 && oy > 3) {
            overlaps.push({
              a: label(a) + ':' + a.textContent.trim().slice(0, 12),
              b: label(b) + ':' + b.textContent.trim().slice(0, 12),
              ox: Math.round(ox),
              oy: Math.round(oy),
            });
          }
        }
      }

      const uniq = (arr) => {
        const seen = new Set();
        return arr
          .filter((row) => {
            const key = JSON.stringify(row);
            if (seen.has(key)) return false;
            seen.add(key);
            return true;
          })
          .slice(0, 6);
      };
      scroller.scrollTo(0, 0);
      await sleep(150);
      result.tabs[id] = {
        broke: uniq(broke),
        overlaps: uniq(overlaps),
        clipped: uniq(clipped),
      };
    }
    // 交互回归：no-drag 声明 / 真实点击关闭按钮且无「完成」/ 搜索跳转 / Esc 两段关闭 / 点击外部空白可关闭
    const appRegion = winCs.getPropertyValue('-webkit-app-region').trim();
    const footerHasDone = [...prefWin.querySelectorAll('.pref-foot button')].some(
      (b) => (b.textContent || '').trim() === '完成',
    );
    // 侧栏搜索回归：输入「退出」→ 点击命中项 → 验证 #set-pane-general 激活 → Esc 清空搜索 → 再 Esc 关闭
    const searchInput = prefWin.querySelector('.sb-search-input');
    let searchJumpOk = false;
    let escClearedSearch = false;
    let escKeptWindowOpen = false;
    let escClosedWindow = false;
    if (searchInput instanceof HTMLInputElement) {
      searchInput.focus();
      searchInput.value = '退出';
      searchInput.dispatchEvent(new Event('input', { bubbles: true }));
      await sleep(200);
      const hit = prefWin.querySelector('.sb-hit');
      hit?.click();
      await sleep(350);
      searchJumpOk = Boolean(document.querySelector('#set-pane-general'));
      (document.activeElement || document.body).dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }),
      );
      await sleep(150);
      escClearedSearch = searchInput.value === '';
      escKeptWindowOpen = Boolean(document.querySelector('.pref-window'));
      (document.activeElement || document.body).dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }),
      );
      await sleep(200);
      escClosedWindow = !document.querySelector('.pref-window');
    }
    // 重新打开以测关闭按钮与外部点击
    document.querySelector('[data-settings-toggle]')?.click();
    await sleep(500);
    const closeBtn = document.querySelector('.pref-window .pref-close');
    closeBtn?.click();
    await sleep(220);
    const closedByButton = !document.querySelector('.pref-window');
    // 重新打开设置窗（走侧栏设置入口）
    document.querySelector('[data-settings-toggle]')?.click();
    await sleep(900);
    const reopened = Boolean(document.querySelector('.pref-window'));
    // 点击设置窗外部空白区域（由捕获阶段 pointerdown 监听关闭）
    document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0, clientX: 4, clientY: 4 }));
    await sleep(220);
    const closedByOutside = !document.querySelector('.pref-window');
    result.interactions = {
      appRegion,
      footerHasDone,
      searchJumpOk,
      escClearedSearch,
      escKeptWindowOpen,
      escClosedWindow,
      hasCloseBtn: Boolean(closeBtn),
      closedByButton,
      reopened,
      closedByOutside,
    };
    return JSON.stringify(result);
  })()
`;

const failures = [];
function check(name, condition, detail) {
  if (condition) {
    console.log(`✅ ${name}`);
    return;
  }
  failures.push(name);
  console.error(`❌ ${name}${detail === undefined ? '' : `\n   ${JSON.stringify(detail)}`}`);
}

function run(name, { size, shot, evalCode = EVAL }) {
  const dir = path.join(BASE, 'run', name);
  fs.rmSync(dir, { recursive: true, force: true });
  for (const sub of ['data', 'profile', 'out']) fs.mkdirSync(path.join(dir, sub), { recursive: true });
  fs.mkdirSync(path.dirname(shot), { recursive: true });

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: size,
    KIKUSUB_SHOT_DELAY: '3500',
    KIKUSUB_OUTPUT_DIR: path.join(dir, 'out'),
    KIKUSUB_DATA_DIR: path.join(dir, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(dir, 'prefs.json'),
    KIKUSUB_SETTINGS_PATH: path.join(dir, 'settings', 'settings.json'),
    KIKUSUB_DEV_EVAL: evalCode,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${path.join(dir, 'profile')}`, `--screenshot=${shot}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 240_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-1200));
  }
  const evalError = stdout.split('\n').filter((row) => row.startsWith('[eval:error]')).pop();
  if (evalError) throw new Error(`${name}: ${evalError}`);
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error(`${name}: 渲染进程没有回传结果`);
  if (!fs.existsSync(shot)) throw new Error(`${name}: 没有生成截图 ${shot}`);
  return JSON.parse(line.slice('[eval] '.length));
}

console.log('设置四页布局回归（不越界 / 不重叠 / 不挤成竖条）\n');
for (const testCase of CASES) {
  const shot = path.join(BASE, `settings-layout-${testCase.name}.png`);
  const result = run(`layout-${testCase.name}`, { ...testCase, shot });
  if (result.error) throw new Error(`${testCase.name}: ${result.error}`);

  check(
    `${testCase.name} · 偏好设置是 fixed 悬空窗口且不切走底层工作区`,
    result.floating?.position === 'fixed' && result.floating?.keptUnderlyingView === true,
    result.floating,
  );
  check(
    `${testCase.name} · 偏好设置标题栏可自由拖动（dx=${result.floating?.movedX}, dy=${result.floating?.movedY}）`,
    Math.abs((result.floating?.movedX ?? 0) + 20) <= 2 && Math.abs((result.floating?.movedY ?? 0) + 20) <= 2,
    result.floating,
  );

  check(
    `${testCase.name} · 设置窗声明 -webkit-app-region: no-drag`,
    result.interactions?.appRegion === 'no-drag',
    result.interactions,
  );
  check(
    `${testCase.name} · 设置窗 Footer 不再有「完成」按钮`,
    result.interactions?.footerHasDone === false,
    result.interactions,
  );
  check(
    `${testCase.name} · 侧栏搜索「退出」点击直达 #set-pane-general`,
    result.interactions?.searchJumpOk === true,
    result.interactions,
  );
  check(
    `${testCase.name} · Esc 两段关闭（先清搜索词保持开窗，再按才关闭）`,
    result.interactions?.escClearedSearch === true &&
      result.interactions?.escKeptWindowOpen === true &&
      result.interactions?.escClosedWindow === true,
    result.interactions,
  );
  check(
    `${testCase.name} · 真实点击右上角关闭按钮可关闭设置窗`,
    result.interactions?.hasCloseBtn === true && result.interactions?.closedByButton === true,
    result.interactions,
  );
  check(
    `${testCase.name} · 点击设置窗外部空白可关闭设置窗`,
    result.interactions?.reopened === true && result.interactions?.closedByOutside === true,
    result.interactions,
  );

  for (const tab of TABS) {
    const rows = result.tabs[tab];
    if (!rows) {
      check(`${testCase.name} · ${tab} 页有内容`, false);
      continue;
    }
    check(`${testCase.name} · ${tab}：没有元素越过内容区右边界`, rows.broke.length === 0, rows.broke);
    check(`${testCase.name} · ${tab}：没有文字互相压住`, rows.overlaps.length === 0, rows.overlaps);
    check(`${testCase.name} · ${tab}：没有文字被自己的盒子截断`, rows.clipped.length === 0, rows.clipped);
  }
  console.log(`   截图：${shot}\n`);
}

const themeEval = (theme) => String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    document.documentElement.dataset.theme = '${theme}';
    document.querySelector('[data-settings-toggle]')?.click();
    await sleep(1400);
    document.querySelector('#set-tab-appearance')?.click();
    await sleep(600);
    return JSON.stringify({ ok: Boolean(document.querySelector('.pref-window')) });
  })()
`;

const lightShot = path.join(BASE, 'settings-redesign-light.png');
const darkShot = path.join(BASE, 'settings-redesign-dark.png');
const lightRes = run('redesign-light', { size: '1440x900', shot: lightShot, evalCode: themeEval('light') });
const darkRes = run('redesign-dark', { size: '1440x900', shot: darkShot, evalCode: themeEval('dark') });
check('1440x900 · 亮色双栏验收截图生成', lightRes.ok === true && fs.existsSync(lightShot));
check('1440x900 · 暗色双栏验收截图生成', darkRes.ok === true && fs.existsSync(darkShot));
console.log(`亮色验收截图：${lightShot}`);
console.log(`暗色验收截图：${darkShot}\n`);

if (failures.length) {
  console.error(`\n${failures.length} 条失败：`);
  for (const name of failures) console.error(` - ${name}`);
  process.exit(1);
}
console.log('全部通过。');
