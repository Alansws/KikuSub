#!/usr/bin/env node
/**
 * 「音频急救候选条」无窗口回归（2026-12-09）。
 *
 * 覆盖方案 §7 / §8 里能在界面上验证的部分：
 *   - 选区工具条出现「急救」checkbox，**默认关**；
 *   - 勾上之后主按钮变成「生成候选」（语义从「写入」变成「只生成」）；
 *   - 候选条渲染四条轨（A/B/C/D）、顺序固定、每条带模型转录文本；
 *   - 「当前稿」对照行存在，且显示的是现有稿文字；
 *   - ↑↓ 切换高亮、Space 试听（高亮状态变化）、Esc 关闭且**一个字都不写**；
 *   - 关闭后字幕表条数与打开前一致（"不采纳 = 一个字都不写"）；
 *   - 采纳后字幕被替换、条数符合候选、⌘Z 一步退回。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现。断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_audio_rescue.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_audio_rescue.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-audio-rescue');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'rescue.mp4');
const SHOT = path.join(BASE, 'audio-rescue.png');
const DURATION = 60;

/** 选区覆盖第 2 / 3 条（1.5–4.6s）。 */
const CUES = [
  { start: 0.0, end: 1.4, text: 'よう、久しぶり。' },
  { start: 1.5, end: 2.9, text: '御影なのに、まとまらに' },
  { start: 3.0, end: 4.6, text: '喜んでるの？' },
  { start: 4.7, end: 6.2, text: '雨の日だけ、君はここに来る。' },
];

/** 四条候选：L 最清楚、R 次之、M_lvl / M 都是残句。 */
const RESCUE = {
  range: { start: 1.5, end: 4.6 },
  elapsed: 2.4,
  channels: 2,
  active: 0,
  candidates: [
    {
      id: 'L',
      label: '只留左声道',
      recipe: '左声道 · 峰值归一化',
      cues: [
        { start: 1.5, end: 2.9, text: 'イッたばっかりなのに、またこんなに' },
        { start: 3.0, end: 4.6, text: 'ギンギンれすから' },
      ],
      quality: { flag: 'clean', cue_count: 2 },
      audio_url: '/media/rescue/aaaaaaaaaaaaaaaa.wav',
    },
    {
      id: 'R',
      label: '只留右声道',
      recipe: '右声道 · 峰值归一化',
      cues: [
        { start: 1.5, end: 2.9, text: 'イッた日陰なのに、またこんなに' },
        { start: 3.0, end: 4.6, text: 'ギンギンれすから' },
      ],
      quality: { flag: 'clean', cue_count: 2 },
      audio_url: '/media/rescue/bbbbbbbbbbbbbbbb.wav',
    },
    {
      id: 'M_lvl',
      label: '单声道 + 局部电平归一化',
      recipe: '单声道 · 0.5s 块局部归一化 · 限幅 0.9',
      cues: [
        { start: 1.5, end: 2.9, text: '御影なのに、まとまらに' },
        { start: 3.0, end: 4.6, text: '喜んでるの？' },
      ],
      quality: { flag: 'weak', cue_count: 2 },
      audio_url: '/media/rescue/cccccccccccccccc.wav',
    },
    {
      id: 'M',
      label: '单声道',
      recipe: '单声道 · 峰值归一化',
      cues: [],
      quality: { flag: 'empty', blank: true, cue_count: 0 },
      audio_url: '/media/rescue/dddddddddddddddd.wav',
    },
  ],
  baseline: { text: '御影なのに、まとまらに\n喜んでるの？', audio_url: '/media/rescue/eeeeeeeeeeeeeeee.wav' },
};

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 20000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(80);
      }
      return null;
    };
    const wave = () => document.querySelector('.wave-wrap');
    const bar = () => document.querySelector('[data-rescue-bar]');
    const rows = () => [...document.querySelectorAll('[data-rescue-row]')];
    const rowIds = () => rows().map((el) => el.getAttribute('data-rescue-row'));
    const rowTexts = () =>
      rows().map((el) =>
        [...el.querySelectorAll('.rescue-line')].map((n) => (n.textContent || '').trim()),
      );
    const rowLabels = () =>
      rows().map((el) => (el.querySelector('.rescue-label')?.textContent || '').trim());
    const activeId = () =>
      rows().find((el) => el.classList.contains('is-active'))?.getAttribute('data-rescue-row') ?? '';
    const emptyRows = () => rows().filter((el) => el.classList.contains('is-blank')).length;
    const baseline = () => document.querySelector('[data-rescue-baseline]');
    const baselineText = () =>
      [...(baseline()?.querySelectorAll('.rescue-line') ?? [])].map((n) => (n.textContent || '').trim());
    const moreLabels = () =>
      [...document.querySelectorAll('.rescue-more')].map((n) => (n.textContent || '').trim());
    // 2026-12：勾选原语迁到 CheckBox（button[role=checkbox]）。
    const rescueCheckbox = () =>
      [...document.querySelectorAll('.sel-rescue input[type=checkbox], .sel-rescue [role="checkbox"]')][0] ??
      null;
    const isChecked = (el) =>
      !el ? null : el.type === 'checkbox' ? el.checked : el.getAttribute('aria-checked') === 'true';
    const primaryBtn = () => document.querySelector('.sel-bar .hud-primary');
    const cueTexts = () =>
      [...document.querySelectorAll('.rows .row .c-text')].map((el) => (el.textContent || '').trim());
    const cueCount = () => document.querySelectorAll('.rows .row').length;
    const press = async (key, opts = {}) => {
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
      await sleep(opts.wait ?? 260);
    };
    const clickAt = async (t) => {
      const el = wave();
      const rect = el.getBoundingClientRect();
      const p = { x: rect.left + (t / ${DURATION}) * rect.width, y: rect.top + 40 };
      for (const type of ['pointerdown', 'pointerup']) {
        el.dispatchEvent(
          new PointerEvent(type, {
            bubbles: true,
            clientX: p.x,
            clientY: p.y,
            pointerId: 1,
            button: 0,
            pointerType: 'mouse',
          }),
        );
      }
      await sleep(260);
    };

    await waitFor(() => wave() && document.querySelector('video'));
    await sleep(800);

    const before = { cues: cueCount(), text: cueTexts() };

    // 1) 选一段：按下 → 拖 → 松开（与真人框选同一条路径）
    const rect = wave().getBoundingClientRect();
    const at = (t) => ({ x: rect.left + (t / ${DURATION}) * rect.width, y: rect.top + 40 });
    const p0 = at(1.5);
    const p1 = at(4.6);
    wave().dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, clientX: p0.x, clientY: p0.y, pointerId: 1, button: 0, pointerType: 'mouse' }));
    await sleep(60);
    wave().dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: p1.x, clientY: p1.y, pointerId: 1, button: 0, pointerType: 'mouse' }));
    await sleep(60);
    wave().dispatchEvent(new PointerEvent('pointerup', { bubbles: true, clientX: p1.x, clientY: p1.y, pointerId: 1, button: 0, pointerType: 'mouse' }));
    await sleep(320);

    const selectionBar = Boolean(document.querySelector('.sel-bar'));
    const checkbox = rescueCheckbox();
    const defaultOff = checkbox ? isChecked(checkbox) === false : null;
    const labelBefore = (primaryBtn()?.textContent || '').trim();

    // 2) 勾上「急救」→ 主按钮文案变化
    checkbox?.click();
    await sleep(260);
    const checked = isChecked(rescueCheckbox()) === true;
    const labelAfter = (primaryBtn()?.textContent || '').trim();

    // 3) 打开候选条（开发者种子里已灌好候选，这里只负责让它显示）
    window.__kikusubDevRescue?.();
    await sleep(420);
    const opened = {
      bar: Boolean(bar()),
      ids: rowIds(),
      labels: rowLabels(),
      texts: rowTexts(),
      active: activeId(),
      emptyRows: emptyRows(),
      baseline: baselineText(),
      more: moreLabels(),
      // 导出入口（2026-12-10）：四条候选各一颗 + 「当前稿」一颗。
      // 只断言「在不在、可不可用」——真点会弹原生保存对话框，无窗口回归里
      // 没有人去点它，脚本会卡在那里。
      exportIds: [...document.querySelectorAll('[data-rescue-export]')].map((el) =>
        el.getAttribute('data-rescue-export'),
      ),
      exportTitles: [...document.querySelectorAll('[data-rescue-export]')].map((el) =>
        (el.getAttribute('title') || '').trim(),
      ),
      exportEnabled: [...document.querySelectorAll('[data-rescue-export]')].every(
        (el) => !el.disabled,
      ),
      exportIconCount: document.querySelectorAll('[data-rescue-export] svg').length,
    };

    // 4) ↓ 切换高亮
    bar()?.focus?.();
    document.querySelector('[data-rescue-bar]')?.focus?.();
    await press('ArrowDown', { code: 'ArrowDown' });
    const afterDown = activeId();
    await press('ArrowDown', { code: 'ArrowDown' });
    const afterDown2 = activeId();
    await press('ArrowUp', { code: 'ArrowUp' });
    const afterUp = activeId();

    // 5) Space 试听（高亮条目的播放键进入 active 态）
    await press(' ', { code: 'Space', wait: 400 });

    const playingId =
      rows().find((el) => el.querySelector('.rescue-play.ui-btn-active'))?.getAttribute('data-rescue-row') ?? '';
    await press(' ', { code: 'Space', wait: 240 });
    const playingAfterStop =
      rows().find((el) => el.querySelector('.rescue-play.ui-btn-active'))?.getAttribute('data-rescue-row') ?? '';

    // 6) Esc 关闭：一个字都不写
    await press('Escape', { code: 'Escape', wait: 320 });
    const afterEsc = { bar: Boolean(bar()), cues: cueCount(), text: cueTexts() };

    // 7) 再打开、采纳 A（L 的文本与原稿明显不同，用它验证替换写入）
    window.__kikusubDevRescue?.();
    await sleep(360);
    document.querySelector('[data-rescue-row="L"]')?.click();
    await sleep(160);
    const activeBeforeAdopt = activeId();
    const adoptBtn = document.querySelector('.rescue-foot .hud-primary');
    const adoptLabel = (adoptBtn?.textContent || '').trim();
    const adoptDisabled = Boolean(adoptBtn?.disabled);
    adoptBtn?.click();
    await sleep(1200);
    const adopted = { bar: Boolean(bar()), cues: cueCount(), text: cueTexts() };

    // 8) ⌘Z 一步退回
    await press('z', { code: 'KeyZ', meta: true, wait: 900 });
    const undone = { cues: cueCount(), text: cueTexts() };

    // 9) 截图取证：重新打开候选条（上面所有断言都已经跑完，这里只为了让
    //    截图拍到的是「候选条打开的样子」，而不是撤销后的空态）。
    //    注意：EVAL 是模板字符串，注释里**不能出现反引号**，否则会提前闭合。
    window.__kikusubDevRescue?.();
    await sleep(500);

    return JSON.stringify({
      before,
      selectionBar,
      hasCheckbox: Boolean(checkbox),
      defaultOff,
      labelBefore,
      checked,
      labelAfter,
      opened,
      afterDown,
      afterDown2,
      afterUp,
      playingId,
      playingAfterStop,

      afterEsc,
      activeBeforeAdopt,
      adoptLabel,
      adoptDisabled,
      adopted,
      undone,
    });
  })()
`;

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) fs.rmSync(MEDIA);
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
  fs.writeFileSync(
    seedPath,
    JSON.stringify({ mediaPath: MEDIA, cues: CUES, rescue: RESCUE }, null, 2),
    'utf8',
  );
  return seedPath;
}

/**
 * 真实候选音频：种子里的 `audio_url` 指向 `/media/rescue/<token>.wav`，
 * 服务端按 `OUTPUT_DIR/rescue/<token>.wav` 提供。这里生成同名的短 wav，
 * 让「试听」走**真实的播放链路**（假 URL 只会触发 error → 永远「没在播」）。
 */
const CANDIDATE_TOKENS = [
  'aaaaaaaaaaaaaaaa',
  'bbbbbbbbbbbbbbbb',
  'cccccccccccccccc',
  'dddddddddddddddd',
  'eeeeeeeeeeeeeeee',
];

/**
 * 候选音频必须落在 sidecar **真正读的那个目录**（`OUTPUT_DIR/rescue`），否则
 * `/media/rescue/<token>` 会 404、试听永远起不来。
 *
 * 什么时候写：**媒体绑定之后**。`bind_media` 会调 `clear_all()` 清空候选目录
 * （换片语义，见 `server/routes_session.py`），先写会被它删掉。
 * 所以这一步由页面内的 `seedCandidateAudio()` 在打开媒体之后执行。
 */
function ensureCandidateAudio(dir) {
  fs.mkdirSync(dir, { recursive: true });
  CANDIDATE_TOKENS.forEach((token, index) => {
    const target = path.join(dir, `${token}.wav`);
    if (fs.existsSync(target)) return;
    execFileSync('ffmpeg', [
      '-y', '-v', 'error',
      '-f', 'lavfi', '-i', `sine=frequency=${440 + index * 30}:sample_rate=44100:duration=3`,
      '-ac', '1', '-c:a', 'pcm_s16le', target,
    ]);
  });
}

function run() {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  // 换片只会清掉**上一部片**的候选（`clear_for_media`），不会扫掉这里的占位音频，
  // 所以现在写就够，不需要等页面绑定完媒体。
  ensureCandidateAudio(path.join(OUT, 'rescue'));

  fs.rmSync(SHOT, { force: true });
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  // `--autoplay-policy=no-user-gesture-required`：脚本里的 Space 是**合成事件**，
  // 没有用户激活，Chromium 会拒掉 `audio.play()`（真人点按不受影响）。这是纯粹的
  // 测试环境开关，不改进产品代码。
  const extra = [
    '--autoplay-policy=no-user-gesture-required',
    ...(process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean),
  ];
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '3200',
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

check('选区工具条出现', r.selectionBar === true);
check('有「急救」checkbox 且默认关', r.hasCheckbox === true && r.defaultOff === true, {
  has: r.hasCheckbox,
  off: r.defaultOff,
});
check('勾上后主按钮从「转写选区」变成「生成候选」', r.labelBefore.includes('转写选区') && r.labelAfter.includes('生成候选'), {
  before: r.labelBefore,
  after: r.labelAfter,
});
check('checkbox 勾上生效', r.checked === true);
check('候选条渲染出来', r.opened.bar === true);
check('四条候选顺序固定 L / R / M_lvl / M', JSON.stringify(r.opened.ids) === JSON.stringify(['L', 'R', 'M_lvl', 'M']), r.opened.ids);
check('每条候选带标签与模型转录文本', r.opened.labels.length === 4 && r.opened.texts.filter((t) => t.length > 0).length >= 3, {
  labels: r.opened.labels,
  texts: r.opened.texts,
});
check('默认高亮第一条（A）', r.opened.active === 'L', r.opened.active);
check('空轨被标成 is-blank（M 没转出字）', r.opened.emptyRows === 1, r.opened.emptyRows);
check('「当前稿」对照行显示现有稿文字', r.opened.baseline.join('').includes('御影'), r.opened.baseline);
check('↓ 切换高亮到 B', r.afterDown === 'R', r.afterDown);
check('再 ↓ 到 C', r.afterDown2 === 'M_lvl', r.afterDown2);
check('↑ 回到 B', r.afterUp === 'R', r.afterUp);
// 导出入口（2026-12-10）：四条候选各一颗 + 「当前稿」一颗，都用令牌形态寻址。
check(
  '每条候选都有导出按钮，外加「当前稿」对照一颗',
  JSON.stringify(r.opened.exportIds) === JSON.stringify(['L', 'R', 'M_lvl', 'M', 'base']),
  r.opened.exportIds,
);
check(
  '导出按钮有图标且在有音频时可用',
  r.opened.exportEnabled === true && r.opened.exportIconCount === 5,
  { enabled: r.opened.exportEnabled, icons: r.opened.exportIconCount },
);
check(
  '导出按钮的 title 说清「不写字幕」',
  r.opened.exportTitles.every((t) => t.includes('不写字幕')),
  r.opened.exportTitles,
);
check('Space 试听高亮条目', r.playingId === 'R', { playing: r.playingId, active: r.afterUp });
check('再按 Space 停止试听', r.playingAfterStop === '', r.playingAfterStop);
check('Esc 关闭候选条', r.afterEsc.bar === false);
check('关闭后一个字都不写（条数与文本都不变）', r.afterEsc.cues === r.before.cues && JSON.stringify(r.afterEsc.text) === JSON.stringify(r.before.text), {
  before: r.before,
  after: r.afterEsc,
});
check('采纳按钮在高亮空轨/有效轨时状态正确', r.adoptDisabled === false && r.adoptLabel.includes('采纳'), {
  label: r.adoptLabel,
  disabled: r.adoptDisabled,
});
check('采纳 C 之后候选条关闭', r.adopted.bar === false);
check(
  '采纳把候选字幕写进表里（文字变成了候选 L 的内容）',
  r.adopted.text.join('').includes('イッたばっかり') &&
    !r.adopted.text.join('').includes('御影なのに'),
  { before: r.before.text, after: r.adopted.text },
);
check('⌘Z 一步退回原稿', JSON.stringify(r.undone.text) === JSON.stringify(r.before.text), {
  undone: r.undone.text,
  before: r.before.text,
});
check('截图落盘', fs.existsSync(SHOT));
check('截图不是空白（文件大于 20KB）', fs.existsSync(SHOT) && fs.statSync(SHOT).size > 20000);

if (failures.length) {
  console.error(`\n${failures.length} 项未通过：\n- ${failures.join('\n- ')}`);
  process.exit(1);
}
// 清掉自己灌的占位音频与索引：仓库 `outputs/rescue/` 是运行数据目录，
// 回归脚本不该在那里留垃圾（真候选由应用自己生成）。
for (const token of CANDIDATE_TOKENS) {
  try {
    fs.rmSync(path.join(OUT, 'rescue', `${token}.wav`), { force: true });
  } catch {
    /* 已经不在就算了 */
  }
}

console.log(`\n截图：${SHOT}`);
console.log('全部通过');
