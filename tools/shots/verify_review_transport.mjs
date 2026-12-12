#!/usr/bin/env node
/**
 * 「核对台专业剪辑操作」无窗口回归。
 *
 * 覆盖：
 *   - 视频 fps 探测（24fps 片源，时间码 title 显示 24.000 fps）；
 *   - ← / → 逐帧（自动暂停、帧网格、片头片尾 clamp）；
 *   - ⌘← / ⌘→ 逐秒；
 *   - Q / E 入点 / 出点对齐播放头，服务端一步历史；
 *   - W 在播放头切割，⌘Z 一次还原；
 *   - ⇧Space 试听当前句，到句末自动停；
 *   - ← / → 不改变 URL / history；
 *   - 文本框聚焦时方向键让位；
 *   - 播放按钮获得焦点时方向键仍然生效（allowOnControls）；
 *   - N 磁吸 / ⇧Z 全片切换 / 数字键 1、2、3 倍速（Phase 2–3）。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现。断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_review_transport.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_review_transport.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-review-transport');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'review-transport.png');

/** 3 条字幕；第 2 条 2.0–3.0 是主测试句，1.3–1.9 给入出点/试听用。 */
const CUES = [
  { start: 0.5, end: 1.5, text: '深呼吸して' },
  { start: 2.0, end: 3.0, text: '吸って' },
  { start: 4.0, end: 5.0, text: 'もう一回' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 10000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(80);
      }
      return null;
    };
    const rows = () => [...document.querySelectorAll('.row')];
    const rowInfo = () =>
      rows().map((row) => ({
        i: row.dataset.i,
        start: row.querySelectorAll('.c-t')[0]?.textContent.trim() ?? '',
        end: row.querySelectorAll('.c-t')[1]?.textContent.trim() ?? '',
        text: row.querySelector('.c-text')?.textContent.trim() ?? '',
        sel: row.classList.contains('row-sel'),
      }));
    const timeText = () => document.querySelector('.tp-time')?.textContent.trim() ?? '';
    const timeValue = () => {
      const parts = timeText().split(':').map(Number);
      return parts.length === 3
        ? parts[0] * 3600 + parts[1] * 60 + parts[2]
        : 0;
    };
    const video = () => document.querySelector('video');
    const wave = () => document.querySelector('.wave-wrap');
    const toast = () => document.querySelector('.toast')?.textContent.trim() ?? '';
    const press = async (key, opts = {}) => {
      // 在「当前焦点元素」上派发：真实键盘事件 target 是焦点元素，直接发到 window
      // 会绕过输入框让位规则（测试会误判）。
      const target = document.activeElement ?? window;
      target.dispatchEvent(
        new KeyboardEvent('keydown', {
          key,
          code: opts.code ?? '',
          metaKey: Boolean(opts.meta),
          shiftKey: Boolean(opts.shift),
          bubbles: true,
          cancelable: true,
        }),
      );
      await sleep(opts.wait ?? 180);
    };
    const seekTo = async (t) => {
      const rect = wave().getBoundingClientRect();
      const x = rect.left + (t / 8) * rect.width;
      const y = rect.top + 40;
      for (const type of ['pointerdown', 'pointerup']) {
        wave().dispatchEvent(
          new PointerEvent(type, {
            bubbles: true,
            clientX: x,
            clientY: y,
            pointerId: 1,
            button: 0,
            pointerType: 'mouse',
          }),
        );
      }
      await sleep(260);
    };
    const undo = async () => {
      await press('z', { meta: true, code: 'KeyZ' });
      await sleep(320);
    };
    const laneY = () => wave().getBoundingClientRect().bottom - 10;
    const dragCue = async (fromT, toT) => {
      const rect = wave().getBoundingClientRect();
      const x0 = rect.left + (fromT / 8) * rect.width;
      const x1 = rect.left + (toT / 8) * rect.width;
      const y = laneY();
      const base = { bubbles: true, clientY: y, pointerId: 7, button: 0, pointerType: 'mouse' };
      wave().dispatchEvent(new PointerEvent('pointerdown', { ...base, clientX: x0 }));
      await sleep(90);
      wave().dispatchEvent(new PointerEvent('pointermove', { ...base, clientX: x1 }));
      await sleep(90);
      wave().dispatchEvent(new PointerEvent('pointerup', { ...base, clientX: x1 }));
      await sleep(500);
    };

    await waitFor(() => rows().length === 3 && document.querySelector('video'));
    await sleep(400);
    const initialTitle = document.querySelector('.tp-time')?.getAttribute('title') ?? '';
    const urlBefore = location.href;
    const historyBefore = history.length;

    // 1) 逐帧：2.0s → 2.0417s（24fps），自动暂停
    await seekTo(2.0);
    await press('ArrowRight', { code: 'ArrowRight' });
    const afterForward = { time: timeValue(), paused: video().paused, raw: timeText() };
    await press('ArrowLeft', { code: 'ArrowLeft' });
    const afterBack = { time: timeValue(), paused: video().paused, raw: timeText() };

    // 2) ⌘→ 逐秒：2.0 → 3.0
    await seekTo(2.0);
    await press('ArrowRight', { code: 'ArrowRight', meta: true });
    const afterSecond = { time: timeValue(), raw: timeText() };

    // 3) 高速连按：必须以上一次同步写回的 play.time 推进，不能读异步旧的 currentTime
    await seekTo(0);
    for (let i = 0; i < 10; i += 1) await press('ArrowRight', { code: 'ArrowRight', wait: 20 });
    await sleep(500);
    const afterBurst = { time: timeValue(), paused: video().paused };

    // 4) 片头后退 / 片尾前进 clamp
    await seekTo(0);
    await press('ArrowLeft', { code: 'ArrowLeft' });
    const atHead = timeValue();
    await seekTo(7.96);
    for (let i = 0; i < 6; i += 1) await press('ArrowRight', { code: 'ArrowRight', wait: 80 });
    const atTail = timeValue();

    // 4) 文本框让位：聚焦检查器文本框后按 →，播放头不动
    await seekTo(2.0);
    const inputBefore = timeValue();
    const textarea = document.querySelector('.inspector .cue-text');
    textarea?.focus();
    await press('ArrowRight', { code: 'ArrowRight' });
    const afterInput = { time: timeValue(), focused: document.activeElement === textarea };

    // 5) 播放按钮焦点仍可步进（allowOnControls）
    document.querySelector('.playbtn')?.focus();
    const beforeButton = timeValue();
    await press('ArrowRight', { code: 'ArrowRight' });
    const afterButton = { time: timeValue(), focused: document.activeElement?.className ?? '' };

    // 6) 切割：第 2 条 2.5s → 4 条；一次 ⌘Z 回到 3 条
    //    先选行再 seek：selectCue 会把播放头带到句首 +0.02，顺序反了会切在 2.02s。
    document.querySelector('.row[data-i="1"]')?.click();
    await sleep(120);
    await seekTo(2.5);
    await press('w', { code: 'KeyW' });
    await waitFor(() => rows().length === 4);
    const afterSplit = { rows: rowInfo(), toast: toast() };
    await undo();
    const afterSplitUndo = { rows: rowInfo(), toast: toast() };

    // 7) 入点 / 出点：第 1 条 0.5–1.5 → 0.2–1.2
    document.querySelector('.row[data-i="0"]')?.click();
    await sleep(120);
    await seekTo(0.2);
    await press('q', { code: 'KeyQ' });
    await seekTo(1.2);
    await press('e', { code: 'KeyE' });
    const afterTrim = rowInfo()[0];

    // 8) 试听：从 0.2s 播到 1.2s 自动停
    //    **必须边播边采样**：只断言「暂停 + 时间≈1.2」是假绿——「一帧都没播、直接
    //    卡在出点」同样满足那两条（2026-12-12 第二批踩过：这条断言一直没守住东西）。
    await press(' ', { code: 'Space', shift: true, wait: 120 });
    const auditionTrace = [];
    for (let i = 0; i < 11; i += 1) {
      auditionTrace.push(timeValue());
      await sleep(120);
    }
    await sleep(300);
    const afterAudition = {
      paused: video()?.paused,
      time: timeValue(),
      minTime: Math.min(...auditionTrace),
      trace: auditionTrace,
    };

    // 9) 磁吸：第 3 条 4.0–5.0 的入点拖到 4.47，应吸附到播放头 4.5
    document.querySelector('.row[data-i="2"]')?.click();
    await sleep(120);
    await seekTo(4.5);
    await dragCue(4.0, 4.47);
    const snapOnStart = rowInfo()[2]?.start;
    // N 关闭后再拖 4.5 → 4.53：不应吸附
    await press('n', { code: 'KeyN' });
    const snapOffToast = toast();
    // 把播放头挪开 8px 抓取区，否则 pointerdown 会先被播放头擦洗接走。
    await seekTo(4.2);
    await dragCue(4.5, 4.53);
    const snapOffStart = rowInfo()[2]?.start;
    await press('n', { code: 'KeyN' });
    const snapOnToast = toast();

    // 10) ⇧Z 全片适应 / 回到上次缩放
    document.querySelector('.zbtn[aria-label="放大波形"]')?.click();
    await sleep(150);
    const zoomBeforeFit = document.querySelector('.zoom-slider')?.value ?? '';
    await press('Z', { code: 'KeyZ', shift: true });
    const zoomFitted = document.querySelector('.zoom-slider')?.value ?? '';
    await press('Z', { code: 'KeyZ', shift: true });
    const zoomRestored = document.querySelector('.zoom-slider')?.value ?? '';

    // 11) 倍速（2026-12-11 改为无极 0.25×–4×）：
    //     3 → 1.1× 播放；2 → 暂停保留；点常驻胶囊 → 浮层（读数 + 对数滑杆）；
    //     滑杆 75% → 2×（对数刻度下正好走完一半距离）；预设 4× → 4×；
    //     ⇧3 在 4× 端点停住；⇧1 粗调 −0.5；⇧2 归 1× 且胶囊仍在。
    await press('3', { code: 'Digit3', wait: 260 });
    const rateUp = {
      rate: video().playbackRate,
      pitch: video().preservesPitch,
      playing: !video().paused,
    };
    const badgeText = document.querySelector('.tp-rate')?.textContent.trim() ?? '';
    await press('2', { code: 'Digit2', wait: 220 });
    const ratePaused = { rate: video().playbackRate, paused: video().paused };

    const panel = () => document.querySelector('.ui-pop');
    const readout = () =>
      document.querySelector('[data-rate-readout]')?.textContent.trim() ?? '';
    const badgeLabel = () => document.querySelector('.tp-rate')?.textContent.trim() ?? '';

    document.querySelector('.tp-rate')?.click();
    await sleep(280);
    const box = panel()?.getBoundingClientRect() ?? null;
    const sliderEl = document.querySelector('[data-rate-slider]');
    const openPanel = {
      visible: Boolean(box && box.width > 0 && box.height > 0),
      readout: readout(),
      sliderValue: Number(sliderEl?.value ?? -1),
      // 9 个预设胶囊，含 1× 与 4×
      presets: [...document.querySelectorAll('[data-rate-preset]')].map((el) =>
        (el.textContent || '').trim(),
      ),
      // 浮层必须被夹在视口内：portal + computePopoverPosition，贴着窗口边也不能露出去
      inViewport: Boolean(
        box &&
          box.left >= 0 &&
          box.top >= 0 &&
          box.right <= window.innerWidth + 0.5 &&
          box.bottom <= window.innerHeight + 0.5,
      ),
      keysHint: document.querySelector('.rate-keys')?.textContent.trim() ?? '',
    };

    // 滑杆拖到 75%：对数刻度下正好 2×
    if (sliderEl) {
      sliderEl.value = '75';
      sliderEl.dispatchEvent(new Event('input', { bubbles: true }));
      await sleep(220);
    }
    const rateSlider = { rate: video().playbackRate, readout: readout() };

    document.querySelector('[data-rate-preset="4"]')?.click();
    await sleep(220);
    const ratePreset = { rate: video().playbackRate, readout: readout(), badge: badgeLabel() };

    // 端点上不溢出：4× 再按 ⇧3 仍停在 4×；再按 ⇧1 粗调回到 3.5×
    await press('3', { code: 'Digit3', shift: true, wait: 220 });
    const rateCoarseTop = video().playbackRate;
    await press('1', { code: 'Digit1', shift: true, wait: 220 });
    const rateCoarseDown = video().playbackRate;

    await press('2', { code: 'Digit2', shift: true, wait: 240 });
    const rateAfterShift2 = {
      rate: video().playbackRate,
      badge: badgeLabel(),
      toast: toast(),
    };

    // 截图停在「2× 已暂停」：先 Esc 关浮层（PopoverControl 自己吃掉这个键，不会清选区），
    // 再用预设摆到 2×，最后暂停——让常驻胶囊留在画面里。
    await press('Escape', { code: 'Escape', wait: 240 });
    const panelClosed = !panel();
    document.querySelector('.tp-rate')?.click();
    await sleep(220);
    document.querySelector('[data-rate-preset="2"]')?.click();
    await sleep(200);
    await press('Escape', { code: 'Escape', wait: 220 });
    await press('2', { code: 'Digit2', wait: 200 });
    // 再发给 body 一次 Esc：前两次都被浮层自己吃掉了，这一步才是「清掉时间选区」，
    // 否则选区 HUD 会盖住走带条，截图里看不到倍速胶囊。
    document.body.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true, cancelable: true }),
    );
    await sleep(320);
    const clearedNow = !document.querySelector('.sel-bar');
    // 主进程在 eval 返回 420ms 后才 capturePage：隔一会儿再确认一次，别让
    // 「选区 HUD 又被某条 effect 建回来」把截图糊掉。
    await sleep(700);
    const rateSettled = {
      rate: video().playbackRate,
      badge: badgeLabel(),
      panelOpen: Boolean(panel()),
      selectionCleared: clearedNow,
      stillCleared: !document.querySelector('.sel-bar'),
      hud: Boolean(document.querySelector('.sel-hud-anchor')),
    };

    // 12) URL / history 没有被方向键带走
    const urlAfter = location.href;
    const historyAfter = history.length;

    // 截图停在有字幕、时间正常的核对台
    document.querySelector('.row[data-i="1"]')?.click();
    await sleep(300);

    return JSON.stringify({
      initialTitle,
      afterForward,
      afterBack,
      afterSecond,
      afterBurst,
      atHead,
      atTail,
      inputBefore,
      afterInput,
      beforeButton,
      afterButton,
      afterSplit,
      afterSplitUndo,
      afterTrim,
      afterAudition,
      snapOnStart,
      snapOffStart,
      snapOffToast,
      snapOnToast,
      zoomBeforeFit,
      zoomFitted,
      zoomRestored,
      rateUp,
      badgeText,
      ratePaused,
      openPanel,
      rateSlider,
      ratePreset,
      rateCoarseTop,
      rateCoarseDown,
      rateAfterShift2,
      panelClosed,
      rateSettled,
      urlBefore,
      urlAfter,
      historyBefore,
      historyAfter,
    });
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) fs.rmSync(MEDIA);
  execFileSync('ffmpeg', [
    '-y',
    '-v',
    'error',
    '-f',
    'lavfi',
    '-i',
    'color=c=0x223344:s=640x360:d=8:r=24',
    '-f',
    'lavfi',
    '-i',
    'sine=frequency=440:duration=8',
    '-pix_fmt',
    'yuv420p',
    '-c:v',
    'libx264',
    '-preset',
    'ultrafast',
    '-c:a',
    'aac',
    '-shortest',
    MEDIA,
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

  // `--mute-audio`：断言只读 DOM 状态，出声与否无关；验证常跑在用户戴耳机时。
  // 它只关输出，`video.muted` 仍是 false，不影响任何断言。
  const extra = [
    '--mute-audio',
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
const result = run();

check('时间码 title 显示 24.000 fps', result.initialTitle.includes('24.000 fps'), result.initialTitle);
check(
  '→ 前进 1 帧 = 2.0417s',
  Math.abs(result.afterForward.time - 2.0417) < 0.003,
  result.afterForward,
);
check('逐帧后自动暂停', result.afterForward.paused === true, result.afterForward);
check(
  '← 后退 1 帧回到 2.000s',
  Math.abs(result.afterBack.time - 2.0) < 0.003,
  result.afterBack,
);
check('⌘→ 前进 1 秒 = 3.000s', Math.abs(result.afterSecond.time - 3.0) < 0.02, result.afterSecond);
check(
  '高速连按 10 次 → 前进 10 帧（不读异步旧 currentTime）',
  Math.abs(result.afterBurst.time - 10 / 24) < 0.02,
  result.afterBurst,
);
check('片头后退 clamp 到 0', result.atHead === 0, result.atHead);
check('片尾前进 clamp 到 duration', result.atTail >= 7.99, result.atTail);
check('文本框聚焦时方向键让位（播放头不动）', result.afterInput.time === result.inputBefore, {
  before: result.inputBefore,
  after: result.afterInput,
});
check('文本框仍保持焦点', result.afterInput.focused === true, result.afterInput);
check(
  '播放按钮焦点时 → 仍然步进',
  result.afterButton.time > result.beforeButton,
  result.afterButton,
);
check('W 切割后是 4 条', result.afterSplit.rows.length === 4, result.afterSplit.rows);
check('⌘Z 一次回到 3 条', result.afterSplitUndo.rows.length === 3, result.afterSplitUndo.rows);
check(
  'Q 入点对齐播放头',
  result.afterTrim.start === '00:00.200',
  result.afterTrim,
);
check(
  'E 出点对齐播放头',
  result.afterTrim.end === '00:01.200',
  result.afterTrim,
);
check('⇧Space 播到句末自动暂停', result.afterAudition.paused === true, result.afterAudition);
check(
  '⇧Space 真的从入点播起（不是一帧未播就停在出点）',
  result.afterAudition.minTime < 1.2 - 0.3,
  { minTime: result.afterAudition.minTime, trace: result.afterAudition.trace },
);
check(
  '试听停在出点附近',
  Math.abs(result.afterAudition.time - 1.2) < 0.08,
  result.afterAudition,
);
check('磁吸开：入点吸附到播放头 4.5', result.snapOnStart === '00:04.500', result.snapOnStart);
check('N 关闭磁吸并提示', result.snapOffToast.includes('磁吸吸附：关'), result.snapOffToast);
check('磁吸关：入点停在 4.530 不吸附', result.snapOffStart === '00:04.530', result.snapOffStart);
check('N 再次开启磁吸', result.snapOnToast.includes('磁吸吸附：开'), result.snapOnToast);
check('⇧Z 切到全片（滑杆 0）', result.zoomFitted === '0', {
  before: result.zoomBeforeFit,
  fitted: result.zoomFitted,
});
check('再次 ⇧Z 恢复上次缩放', result.zoomRestored === result.zoomBeforeFit, {
  before: result.zoomBeforeFit,
  restored: result.zoomRestored,
});
check('3 步进到 1.1× 并播放', result.rateUp.rate === 1.1 && result.rateUp.playing, result.rateUp);
check('倍速保持音调（preservesPitch）', result.rateUp.pitch === true, result.rateUp);
check('倍速胶囊显示当前倍速', result.badgeText === '1.1×', result.badgeText);
check('2 暂停但保留 1.1×', result.ratePaused.rate === 1.1 && result.ratePaused.paused, result.ratePaused);
check('点胶囊打开浮层', result.openPanel.visible === true, result.openPanel);
check('浮层读数与当前倍速一致', result.openPanel.readout === '1.1×', {
  readout: result.openPanel.readout,
  slider: result.openPanel.sliderValue,
});
check(
  '浮层有 9 个预设胶囊（含 1× 与 4×）',
  result.openPanel.presets.length === 9 &&
    result.openPanel.presets.includes('1×') &&
    result.openPanel.presets.includes('4×'),
  result.openPanel.presets,
);
check('浮层被夹在视口内（不越窗）', result.openPanel.inViewport === true, result.openPanel);
check(
  '浮层带键位提示（±0.1 / ±0.5 / ⇧2）',
  /±0\.1/.test(result.openPanel.keysHint) && /±0\.5/.test(result.openPanel.keysHint),
  result.openPanel.keysHint,
);
check(
  '滑杆 75% → 2×（对数刻度）',
  result.rateSlider.rate === 2 && result.rateSlider.readout === '2×',
  result.rateSlider,
);
check(
  '点 4× 预设 → 4×',
  result.ratePreset.rate === 4 && result.ratePreset.badge === '4×',
  result.ratePreset,
);
check('⇧3 在 4× 上限停住', result.rateCoarseTop === 4, result.rateCoarseTop);
check('⇧1 粗调 −0.5 → 3.5×', result.rateCoarseDown === 3.5, result.rateCoarseDown);
check(
  '⇧2 归 1× 并提示',
  result.rateAfterShift2.rate === 1 && result.rateAfterShift2.toast.includes('倍速 1×'),
  result.rateAfterShift2,
);
check('⇧2 之后胶囊仍在且写 1×', result.rateAfterShift2.badge === '1×', result.rateAfterShift2.badge);
check('Esc 关掉倍速浮层', result.panelClosed === true, result.panelClosed);
check(
  '截图态：2× 已暂停、浮层已关、选区已清（胶囊不被 HUD 盖住）',
  result.rateSettled.rate === 2 &&
    result.rateSettled.badge === '2×' &&
    result.rateSettled.panelOpen === false &&
    result.rateSettled.selectionCleared === true &&
    result.rateSettled.stillCleared === true &&
    result.rateSettled.hud === false,
  result.rateSettled,
);
check('方向键没有改变 URL', result.urlAfter === result.urlBefore, {
  before: result.urlBefore,
  after: result.urlAfter,
});
check('方向键没有新增 history', result.historyAfter === result.historyBefore, {
  before: result.historyBefore,
  after: result.historyAfter,
});

console.log(`\n截图：${SHOT}`);
if (failures.length) {
  console.error(`\n${failures.length} 项失败：${failures.join(' / ')}`);
  process.exit(1);
}
console.log('全部通过。');
