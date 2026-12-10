#!/usr/bin/env node
/**
 * 「删错句」无窗口回归（2026-12-10，用户报障）。
 *
 * 用户原话：在右侧检查器改完一句 → 点空白处取消焦点 → 按空格继续播放 → 播放头
 * 继续往后走到下一句字幕时按删除，**删掉的却是上一次点过的那一句**。
 *
 * 根因不是播放头，是 `deleteTargets()` 的「轨道多选优先」：单击行 / 点字幕块都会
 * 把 `laneSelection` 写成一条「残留」，而播放头走到下一句时「自动跟随当前行」的
 * effect 只改 `play.selected`、不改它。于是删除键拿着陈旧的一条去覆盖当前句。
 *
 * 这个脚本在真实界面里复现整条路径并断言「删的是播放头当前那一句」：
 *
 *   1. 单击第 2 行（写入 laneSelection = 第 2 句）+ 在检查器文本框里编辑并点空白；
 *   2. 按空格播放，等播放头自然走进第 3 / 第 4 句（不点任何表格行）；
 *   3. 此时按删除（默认 Enter，等价于用户按的删除键）→ 断言被删的是**当前句**；
 *   4. 再验一次「真·多选」：⌘ 选三块后删，必须三条一起没（不能被缩成一句）。
 *
 * 走 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），桌面上不出现。
 * 断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_delete_follows_playhead.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_delete_follows_playhead.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-delete-follows-playhead');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'delete-follows-playhead.png');
const DURATION = 20;

/**
 * 字幕排得很密（每句约 1.4s、句间 0.2s）：这样播放头在几秒内必然走进下一句，
 * 不必等很久；同时足够 6 句，多选用得上。
 */
const CUES = [
  { start: 0.4, end: 1.8, text: '第一句' },
  { start: 2.0, end: 3.4, text: '第二句' },
  { start: 3.6, end: 5.0, text: '第三句' },
  { start: 5.2, end: 6.6, text: '第四句' },
  { start: 6.8, end: 8.2, text: '第五句' },
  { start: 8.4, end: 9.8, text: '第六句' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 15000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(80);
      }
      return null;
    };
    const rows = () => [...document.querySelectorAll('.rows .row')];
    const texts = () => rows().map((el) => (el.querySelector('.c-text')?.textContent || '').trim());
    const selectedIndex = () => {
      const row = document.querySelector('.row-sel');
      return row ? Number(row.getAttribute('data-i')) : -1;
    };
    const wave = () => document.querySelector('.wave-wrap');
    const playTime = () => {
      const el = document.querySelector('.tp-time');
      const raw = (el?.textContent || '').trim();
      const m = /(\d+):(\d+(?:\.\d+)?)/.exec(raw);
      return m ? Number(m[1]) * 60 + Number(m[2]) : NaN;
    };
    const press = async (key, opts = {}) => {
      const target = document.activeElement ?? window;
      target.dispatchEvent(
        new KeyboardEvent('keydown', {
          key,
          code: opts.code ?? '',
          metaKey: Boolean(opts.meta),
          bubbles: true,
          cancelable: true,
        }),
      );
      await sleep(opts.wait ?? 260);
    };
    /** 空格 = 播放 / 暂停（全局分派，焦点在空白处时才生效）。 */
    const togglePlay = async () => {
      document.body.focus?.();
      document.activeElement?.blur?.();
      await press(' ', { code: 'Space', wait: 300 });
    };
    const metaClick = async (index) => {
      const row = document.querySelector('.row[data-i="' + index + '"]');
      if (!row) return false;
      row.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, metaKey: true }));
      await sleep(220);
      return true;
    };
    const plainClick = async (index) => {
      const row = document.querySelector('.row[data-i="' + index + '"]');
      if (!row) return false;
      row.click();
      await sleep(260);
      return true;
    };
    /** 点波形空白处（不命中任何字幕块的横向位置）：用来「取消焦点 + 让空格回到播放」。 */
    const clickWaveBlank = async (atSecond) => {
      const el = wave();
      if (!el) return false;
      const rect = el.getBoundingClientRect();
      const opts = {
        bubbles: true,
        cancelable: true,
        button: 0,
        clientX: rect.left + (atSecond / ${DURATION}) * rect.width,
        clientY: rect.top + 35,
        pointerId: 9,
        pointerType: 'mouse',
      };
      el.dispatchEvent(new PointerEvent('pointerdown', opts));
      await sleep(50);
      el.dispatchEvent(new PointerEvent('pointerup', opts));
      await sleep(280);
      return true;
    };

    await waitFor(() => wave() && document.querySelector('video') && rows().length === 6);
    await sleep(600);

    const out = { initial: texts() };

    // ---- 场景一：用户报障的那条路径 ----
    // 1) 单击第 2 行（= laneSelection 写入第 2 句），再在检查器文本框里改一下
    await plainClick(1);
    const textarea = document.querySelector('.inspector textarea');
    if (textarea) {
      textarea.focus();
      textarea.value = (textarea.value || '').trim() + '！';
      textarea.dispatchEvent(new Event('input', { bubbles: true }));
      await sleep(150);
    }
    out.afterClickSecond = { selected: selectedIndex(), texts: texts() };

    // 2) 点空白处取消焦点（用户原话：随便点个空白的地方把光标取消）
    await clickWaveBlank(2.6);

    // 3) 按空格播放，等播放头自然走进后面的字幕（不点任何表格行）
    await togglePlay();
    const entered = await waitFor(() => (selectedIndex() >= 3 ? selectedIndex() : null), 20000);
    out.playingReached = { selected: selectedIndex(), time: playTime(), entered };
    // 暂停，避免删完句子后播放头继续跑
    await togglePlay();
    await sleep(300);
    const currentBefore = selectedIndex();
    const currentTextBefore = texts()[currentBefore];

    // 4) 按删除：必须删掉「当前句」，而不是上一次点过的那一句
    await press('Enter', { code: 'Enter', wait: 700 });
    out.afterDelete = {
      currentBefore,
      currentTextBefore,
      texts: texts(),
      removed: out.initial.length - texts().length,
      stillHasSecond: texts().includes('第二句！'),
      stillHasCurrent: texts().includes(currentTextBefore),
    };

    // ---- 场景二：真·多选仍然整批删除 ----
    // 先确认还剩足够多条，再 ⌘ 选三条（1 / 2 / 3）删掉
    await waitFor(() => rows().length >= 4);
    const beforeMulti = texts();
    await plainClick(0);
    await metaClick(1);
    await metaClick(2);
    const laneCountText = (document.querySelector('.sel-count')?.textContent || '').trim();
    const beforeMultiLen = texts().length;
    await press('Enter', { code: 'Enter', wait: 800 });
    out.multiSelect = {
      laneCountText,
      before: beforeMulti,
      beforeLen: beforeMultiLen,
      after: texts(),
      removed: beforeMultiLen - texts().length,
    };

    return JSON.stringify(out);
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) return;
  execFileSync('ffmpeg', [
    '-y', '-v', 'error',
    '-f', 'lavfi', '-i', `color=c=0x1d2430:s=640x360:d=${DURATION}:r=24`,
    '-f', 'lavfi', '-i', `sine=frequency=440:duration=${DURATION}`,
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast',
    '-c:a', 'aac', '-shortest', MEDIA,
  ]);
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(seedPath, JSON.stringify({ mediaPath: MEDIA, cues: CUES }, null, 2), 'utf8');
  return seedPath;
}

function run() {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  fs.rmSync(SHOT, { force: true });
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const extra = [
    '--autoplay-policy=no-user-gesture-required',
    ...(process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean),
  ];
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '3000',
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_SEED: ensureSeed(),
    KIKUSUB_DEV_EVAL: EVAL,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${SHOT}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 240_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-1600));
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
const r = run();

if (r.fatal) { console.error('EVAL 抛错：' + r.fatal); process.exit(1); }
check('起始 6 条字幕', Array.isArray(r.initial) && r.initial.length === 6, r.initial);
check('单击第 2 行成为当前行', r.afterClickSecond?.selected === 1, r.afterClickSecond);
check(
  '播放头自然走进后面的句子（当前行跟着换，没点任何表格行）',
  r.playingReached?.selected >= 3,
  r.playingReached,
);
check(
  '删除的是播放头当前那一句',
  r.afterDelete?.stillHasCurrent === false && r.afterDelete?.stillHasSecond === true,
  r.afterDelete,
);
check('只删掉一条', r.afterDelete?.removed === 1, r.afterDelete);

check(
  '⌘ 多选三块时工具条报「已选 3 块」',
  (r.multiSelect?.laneCountText || '').includes('3'),
  r.multiSelect?.laneCountText,
);
check('真·多选仍然整批删除（3 条）', r.multiSelect?.removed === 3, r.multiSelect);
check('截图落盘', fs.existsSync(SHOT));
check('截图不是空白（文件大于 20KB）', fs.existsSync(SHOT) && fs.statSync(SHOT).size > 20000);

if (failures.length) {
  console.error(`\n${failures.length} 项未通过：\n- ${failures.join('\n- ')}`);
  process.exit(1);
}
console.log(`\n截图：${SHOT}`);
console.log('全部通过');
