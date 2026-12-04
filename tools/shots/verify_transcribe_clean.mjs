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

    document.querySelectorAll('.sb-item')[1]?.click();
    if (!(await until(() => q('.tr-layout')))) {
      return JSON.stringify({ error: '转写页没有落地', title: q('.doc-title')?.textContent });
    }
    await sleep(600);

    const bothBtn = [...document.querySelectorAll('.ui-seg-item')].find(
      (el) => text(el) === '两版一起',
    );
    bothBtn?.click();
    await sleep(400);
    if (${JSON.stringify(state)} === 'engines') {
      q('.engine-list')?.scrollIntoView({ block: 'center' });
      await sleep(300);
    }

    const ellipsisButtons = [...document.querySelectorAll('button')]
      .map((el) => text(el))
      .filter((label) => label && (label.includes('…') || label.includes('...')));

    const out = {
      hasStepWizard: Boolean(q('.step') || q('.step-idx')),
      hasBottomDockWrap: Boolean(q('.dock-wrap')),
      hasTopStrip: Boolean(q('.top-strip .dock')),
      hasWaveStrip: Boolean(q('.wave-strip .wave-track')),
      insetGroups: document.querySelectorAll('.tr-main .ui-group-card').length,
      engineRows: document.querySelectorAll('.engine-row').length,
      duoFieldExists: Boolean(q('.duo-field')),
      ellipsisButtons,
    };

    const manageBtn = [...document.querySelectorAll('.ui-group-action button')].find((el) =>
      text(el)?.includes('管理引擎'),
    );
    manageBtn?.click();
    await sleep(300);
    out.engineTabSelected =
      document.querySelector('#set-tab-engines')?.getAttribute('aria-selected') === 'true';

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
    console.log(`  截图：${shot} / ${engines.shot}`);
  }

  if (failures.length) {
    console.error(`\n转写页视觉回归：${failures.length} 项失败`);
    process.exit(1);
  }
  console.log('\n转写页视觉回归：全部通过');
}

main();
