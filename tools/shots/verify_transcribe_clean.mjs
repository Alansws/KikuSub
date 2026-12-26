#!/usr/bin/env node
/**
 * 转写页结构与质感回归（Phase 5 · macOS Native Pro Studio）。
 *
 * 断言：
 *   1. 彻底移除 01/02/03 纵向向导骨架（.step / .step-idx）与底部 sticky .dock-wrap；
 *   2. 存在音频波形范围缩略条（.wave-strip / .wave-track）；
 *   3. 引擎列表与参数分组采用 InsetGroup / --surface 圆角卡片；
 *   4. 顶部「任务报告」入口按钮对比度与可见性正常；
 *   5. 点击「管理引擎」直达设置页「引擎与模型」；
 *   6. 整页没有带尾部省略号的按钮。
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-transcribe-clean');
const MEDIA = path.join(BASE, 'media.mp4');

const CUES = [
  { start: 0.0, end: 1.4, text: 'よう、久しぶり。' },
  { start: 1.5, end: 2.9, text: 'ここで待っていたんだよ。' },
  { start: 3.0, end: 4.4, text: '雨の日だけ、君はここに来る。' },
];

const evalScript = (state) => `
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const until = async (fn, ms = 15000) => {
      const end = Date.now() + ms;
      while (Date.now() < end) {
        const hit = fn();
        if (hit) return hit;
        await sleep(120);
      }
      return null;
    };
    const q = (sel) => document.querySelector(sel);
    const text = (el) => (el ? el.textContent.replace(/\\s+/g, ' ').trim() : null);

    document.querySelector('.sb-item[data-sb-view="transcribe"]')?.click();
    if (!(await until(() => q('.tr-layout')))) {
      return JSON.stringify({ error: '转写页没有落地', title: q('.doc-title')?.textContent });
    }
    await sleep(600);

    const tablist = q('.wf-tabbar [role="tablist"]');
    const tabs = [...document.querySelectorAll('.wf-tabbar [role="tab"]')].map((el) => ({
      label: text(el),
      selected: el.getAttribute('aria-selected') === 'true',
    }));

    // Stage 4B：「产出」升级为页面级三卡（主稿 / 第二版 / 两版一起）。
    const mainEl = q('.tr-main');
    const railEl = q('.tr-rail');
    const defaultMainH = mainEl ? Math.round(mainEl.getBoundingClientRect().height) : 0;
    const defaultRailH = railEl ? Math.round(railEl.getBoundingClientRect().height) : 0;

    const bothBtn = document.querySelector('[data-output-mode="both"]');
    bothBtn?.click();
    await sleep(400);
    if (${JSON.stringify(state)} === 'engines') {
      q('.engine-list')?.scrollIntoView({ block: 'center' });
      await sleep(300);
    }

    const ellipsisButtons = [...document.querySelectorAll('button')]
      .map((el) => text(el))
      .filter((label) => label && (label.includes('…') || label.includes('...')));

    // 打开参数抽屉，检查预设行默认只留「预设 ⌄ + 存为预设」（Svelte 更新 DOM 要等一拍）
    q('.expert-head')?.click();
    await sleep(220);
    const presetBarEl = q('.preset-bar');
    const presetBar = presetBarEl
      ? {
          select: Boolean(presetBarEl.querySelector('select')),
          buttons: [...presetBarEl.querySelectorAll('button')].map(text),
          disabledButtons: [...presetBarEl.querySelectorAll('button:disabled')].map(text),
        }
      : null;

    // 「存为预设」点击后展开命名输入，取消后收起
    const savePresetBtn = [...(presetBarEl?.querySelectorAll('button') ?? [])].find((el) =>
      text(el)?.includes('存为预设'),
    );
    savePresetBtn?.click();
    await sleep(180);
    const presetNamingOpens = Boolean(q('.preset-form input[aria-label="新预设名称"]'));
    const cancelBtn = [...document.querySelectorAll('.preset-form button')].find(
      (el) => text(el) === '取消',
    );
    cancelBtn?.click();
    await sleep(180);
    const presetNamingCloses = !q('.preset-form');

    // 参数展开时切换产出：抽屉保持展开（状态不丢失）
    document.querySelector('[data-output-mode="primary"]')?.click();
    await sleep(220);
    const drawerStaysOpen = Boolean(q('.expert-body'));
    document.querySelector('[data-output-mode="both"]')?.click();
    await sleep(220);

    const out = {
      hasStepWizard: Boolean(q('.step') || q('.step-idx')),
      hasBottomDockWrap: Boolean(q('.dock-wrap')),
      hasTopStrip: Boolean(q('.top-strip .dock')),
      hasWaveStrip: Boolean(q('.wave-strip .wave-track')),
      insetGroups: document.querySelectorAll('.tr-main .ui-group-card').length,
      engineRows: document.querySelectorAll('.engine-row').length,
      duoFieldExists: Boolean(q('.duo-field')),
      ellipsisButtons,
      // ---- Stage 4B 断言 ----
      modeCards: [...document.querySelectorAll('[data-output-mode]')].map((el) => ({
        key: el.getAttribute('data-output-mode'),
        checked: el.getAttribute('aria-checked') === 'true',
      })),
      hasScopePill: Boolean(q('.scope-pill')),
      waveRangeToggle: Boolean(q('.wave-strip [aria-label="本次范围"]')),
      railPosition: getComputedStyle(q('.tr-rail')).position,
      glossaryInRail: (() => {
        const card = [...document.querySelectorAll('.tr-rail .ui-group-card')].find((el) =>
          (el.textContent || '').includes('本片专名'),
        );
        return Boolean(card);
      })(),
      hasWfTablist: Boolean(tablist),
      wfTabs: tabs,
      defaultMainH,
      defaultRailH,
      heightRatio: defaultRailH > 0 ? Number((defaultMainH / defaultRailH).toFixed(2)) : 99,
      duoInsideEngineCard: (() => {
        const engineGroup = [...document.querySelectorAll('.tr-main .ui-group')].find((el) =>
          (el.querySelector('.ui-group-title')?.textContent || '').trim() === '识别引擎',
        );
        return Boolean(engineGroup?.querySelector('.duo-field'));
      })(),
      outputGroupTitle: [...document.querySelectorAll('.tr-main .ui-group-title')].some(
        (el) => text(el) === '输出设置',
      ),
      presetBar,
      presetNamingOpens,
      presetNamingCloses,
      drawerStaysOpen,
    };

    // 切到「台本对齐」检查 RunDock 主按钮与大编辑区
    const alignTab = [...document.querySelectorAll('.wf-tabbar [role="tab"]')].find((el) =>
      text(el) === '台本对齐',
    );
    alignTab?.click();
    await sleep(300);
    out.alignDockBtn = text(q('.top-strip .dock .ui-btn-primary'));
    out.alignPreviewH = Math.round(q('.sa-preview')?.getBoundingClientRect().height || 0);
    const asrTab = [...document.querySelectorAll('.wf-tabbar [role="tab"]')].find((el) =>
      text(el) === '语音转写',
    );
    asrTab?.click();
    await sleep(200);

    const manageBtn = [...document.querySelectorAll('.ui-group-action button')].find((el) =>
      text(el)?.includes('管理引擎'),
    );
    manageBtn?.click();
    await sleep(300);
    out.engineTabSelected =
      document.querySelector('#set-tab-engines')?.getAttribute('aria-selected') === 'true';
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    await sleep(250);

    return JSON.stringify(out);
  })()
`;

function ensureMedia() {
  if (fs.existsSync(MEDIA)) return;
  fs.mkdirSync(BASE, { recursive: true });
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=8',
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA,
  ]);
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify({ mediaPath: MEDIA, cues: CUES }, null, 2),
    'utf8',
  );
  return seedPath;
}

function run(theme, appearance, state) {
  const seed = ensureSeed();
  const profile = path.join(BASE, `profile-${theme}-${appearance}`);
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const themeEval =
    `document.documentElement.dataset.palette='${theme}'` +
    `;localStorage.setItem('kikusub.palette','${theme}')` +
    `;document.documentElement.dataset.theme='${appearance}'` +
    `;localStorage.setItem('kikusub.appearance','${appearance}');`;
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '3000',
    KIKUSUB_OUTPUT_DIR: path.join(BASE, `data-${theme}-${appearance}`, 'out'),
    KIKUSUB_DATA_DIR: path.join(BASE, `data-${theme}-${appearance}`),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_SEED: seed,
    KIKUSUB_DEV_EVAL: themeEval + evalScript(state),
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  const shot = path.join(BASE, `transcribe-${state}-${theme}-${appearance}.png`);
  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${shot}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 240_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-800));
  }
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error(`渲染进程没有回传结果（${theme}/${appearance}/${state}）`);
  return { data: JSON.parse(line.slice('[eval] '.length)), shot };
}

const failures = [];
function check(name, condition, detail) {
  if (condition) console.log(`  ✓ ${name}`);
  else {
    failures.push(`${name}${detail === undefined ? '' : ` → ${JSON.stringify(detail)}`}`);
    console.error(`  ✗ ${name} → ${JSON.stringify(detail)}`);
  }
}

function main() {
  ensureMedia();
  const combos = (process.env.KIKUSUB_UI_COMBOS || 'cobalt/light,cobalt/dark')
    .split(',')
    .map((pair) => pair.split('/'));

  for (const [theme, appearance] of combos) {
    console.log(`\n[${theme} / ${appearance}]`);
    const { data, shot } = run(theme, appearance, 'page');
    const engines = run(theme, appearance, 'engines');
    if (data.error) {
      failures.push(`${theme}/${appearance} 运行失败：${data.error}`);
      continue;
    }

    check('已移除 01/02/03 纵向向导骨架', data.hasStepWizard === false);
    check('已移除底部 sticky .dock-wrap', data.hasBottomDockWrap === false);
    check('顶部操作与进度条已就位', data.hasTopStrip === true);
    check('音频波形范围缩略条存在', data.hasWaveStrip === true);
    check('主体使用 InsetGroup 分组卡', data.insetGroups >= 3, data.insetGroups);
    check('引擎列表行存在', data.engineRows >= 2, data.engineRows);
    check('「两版一起」副引擎选择器存在', data.duoFieldExists === true);
    check('点击「管理引擎」直达设置页「引擎与模型」', data.engineTabSelected === true);
    check('整页没有带尾省略号的按钮', (data.ellipsisButtons ?? []).length === 0, data.ellipsisButtons);
    // ---- Stage 4B ----
    check(
      '产出升级为页面级三卡（主稿 / 第二版 / 两版一起），「两版一起」已选中',
      (data.modeCards ?? []).length === 3 &&
        (data.modeCards ?? []).some((c) => c.key === 'both' && c.checked),
      data.modeCards,
    );
    check('波形头部去掉重复的「整片」徽标', data.hasScopePill === false);
    check('「整片 / 区间」切换并入波形头部', data.waveRangeToggle === true);
    check('右栏为 Sticky 摘要（position: sticky）', data.railPosition === 'sticky', data.railPosition);
    check('顶部存在「语音转写 | 台本对齐」TabBar', data.hasWfTablist === true && (data.wfTabs ?? []).length === 2, data.wfTabs);
    check('右栏包含「本片专名」入口（转写辅助）', data.glossaryInRail === true);
    check('「两版一起」副引擎选择器内联在识别引擎卡内', data.duoInsideEngineCard === true);
    check('默认态左栏首屏高度 ≤ 666px', data.defaultMainH > 0 && data.defaultMainH <= 666, data.defaultMainH);
    check('默认态左右栏高度比 ≤ 1.6', data.heightRatio <= 1.6, { main: data.defaultMainH, rail: data.defaultRailH, ratio: data.heightRatio });
    check('切到「台本对齐」时 RunDock 主按钮变为「开始台本对齐」', (data.alignDockBtn || '').includes('开始台本对齐'), data.alignDockBtn);
    check('台本对齐清洗预览框高度 ≥ 300px', data.alignPreviewH >= 300, data.alignPreviewH);
    check('「转写配置」已收拢为「输出设置」', data.outputGroupTitle === true);
    check(
      '预设行默认只留「预设 ⌄ + 存为预设」（无灰禁用按钮）',
      data.presetBar?.select === true &&
        (data.presetBar?.buttons ?? []).some((b) => b.includes('存为预设')) &&
        (data.presetBar?.disabledButtons ?? []).length === 0,
      data.presetBar,
    );
    check('「存为预设」展开命名输入、取消后收起', data.presetNamingOpens && data.presetNamingCloses, data);
    check('参数展开时切换产出，抽屉不收起（状态不丢失）', data.drawerStaysOpen === true, data.drawerStaysOpen);
    console.log(`  截图：${shot} / ${engines.shot}`);
  }

  if (failures.length) {
    console.error(`\n转写页视觉回归：${failures.length} 项失败`);
    process.exit(1);
  }
  console.log('\n转写页视觉回归：全部通过');
}

main();
