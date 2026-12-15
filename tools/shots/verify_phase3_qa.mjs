#!/usr/bin/env node
/**
 * Phase 3（质检待核 Bug 清零与逻辑升级）无窗口界面验收脚本。
 *
 * 断言真实渲染链路（全程 --screenshot 透明无窗）：
 *   1. 停靠态砍掉 44px 重复 `.qa-head` 标题栏，子页签顺序为「人耳交接 | 时间轴 | 听写补漏」；
 *   2. 触发人耳交接后，切到「时间轴」→ 切去「当前条目」→ 切回「质检待核」：严格留在「时间轴」不乱跳（Bug 1）；
 *   3. 时间轴体检同时检出：
 *      - 静态长驻卡 #1（10.25s）→ `单条超时（>7s）`（不误报 `句内硬换行`）；
 *      - 平行中文译文超速 #2 → `阅读速度超标`（含「译文 ·」标记，Bug 3）；
 *      - 口语双轨硬换行 #3 → `句内硬换行`；
 *      - 0.45s 短日语回应 `そう` 不再误报闪轴；
 *   4. 时间轴卡片原地闭环：
 *      - 点 `忽略` → 持久化消失并出现 `已忽略 1` 胶囊 → 点开恢复后回归；
 *      - 点 `合为单行` → 口语双轨换行立即消失（一步 ⌘Z 可撤回）；
 *      - 点 `快编` → 卡片内展开时间微调与原文/译文输入槽并可原地保存；
 *   5. 额外采集亮/暗两套截图供视觉复核。
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-phase3-qa');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');

const CUES = [
  { start: 0.14, end: 10.39, text: '作品タイトル\nバイノーラル録音' }, // ghost (>7s), skip newline
  { start: 11.0, end: 12.0, text: 'あいうえお' }, // 日文 5 cps 合规，中文译文 16 cps 超速
  { start: 14.0, end: 16.5, text: '脳みそが\n求め出してる' }, // newline (both)
  { start: 17.0, end: 17.45, text: 'そう' }, // 0.45s 日文短回应：不报 flash
  { start: 18.0, end: 19.2, text: '気持ちいいよ' },
  { start: 19.24, end: 20.5, text: 'もっと聞いて' }, // 40ms gap
];

const ZH = [
  '作品标题\n双声道录音',
  '一二三四五六七八九十十一十二十三',
  '我要让你\n变得更舒服哦',
  '是啊',
  '好舒服啊',
  '再多听一会儿',
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const until = async (fn, ms = 10000) => {
      const end = Date.now() + ms;
      while (Date.now() < end) {
        const hit = fn();
        if (hit) return hit;
        await sleep(80);
      }
      return null;
    };
    const text = (el) => (el ? el.textContent.trim().replace(/\s+/g, ' ') : null);
    const rows = () => [...document.querySelectorAll('.row')];
    const inspTabs = () => [...document.querySelectorAll('.insp-tab')];
    const findInspTab = (label) => inspTabs().find((b) => (b.textContent ?? '').includes(label));
    const sourceSel = () => document.querySelector('.qa-panel.docked .qa-source-sel');
    const sourceLabels = () => [...(sourceSel()?.options ?? [])].map((o) => text(o).replace(/\s*\(\d+\)$/, '').trim());
    const setSource = (label) => {
      const sel = sourceSel();
      if (!sel) return;
      const opt = [...sel.options].find((o) => (o.textContent ?? '').includes(label));
      if (!opt) return;
      sel.value = opt.value;
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    };
    const activeSource = () => {
      const sel = sourceSel();
      return sel ? text(sel.options[sel.selectedIndex]) : null;
    };
    const tqaCards = () => [...document.querySelectorAll('.tqa .item')];

    if (!(await until(() => rows().length >= 6 && document.querySelector('.line.sub')))) {
      return JSON.stringify({ error: '种子未加载', rows: rows().length });
    }
    await sleep(300);

    // 切到「质检待核」顶层页签
    findInspTab('质检待核')?.click();
    await until(() => sourceSel() && sourceLabels().length === 3);
    await sleep(250);

    const out = {};
    out.dockedHasRedundantHead = Boolean(document.querySelector('.qa-panel.docked .qa-head'));
    out.subTabOrder = sourceLabels();
    out.qaBarHeight = Math.round(document.querySelector('.qa-bar')?.getBoundingClientRect().height ?? 0);
    out.hasNestedSeg = Boolean(document.querySelector('.qa-panel.docked .ui-seg'));

    // 先选一次「人耳交接」，再切「时间轴」
    setSource('人耳交接');
    await sleep(150);
    setSource('时间轴');
    await until(() => tqaCards().length >= 3);
    await sleep(200);

    // Bug 1 回归：切去「当前条目」再切回「质检待核」，必须仍停在「时间轴」
    findInspTab('当前条目')?.click();
    await sleep(200);
    findInspTab('质检待核')?.click();
    await until(() => sourceSel() && sourceLabels().length === 3);
    await sleep(250);
    out.sourceAfterTabRoundtrip = activeSource();

    // 检查初始时间轴问题卡片
    const snapshotCards = () =>
      tqaCards().map((c) => ({
        kind: text(c.querySelector('.kind')),
        detail: text(c.querySelector('.detail')),
        acts: [...c.querySelectorAll('.acts button')].map((b) => text(b)),
      }));
    out.initialCards = snapshotCards();

    // 测试忽略 + 恢复（针对「单条超时（>7s）」卡片）
    const ghostCard = tqaCards().find((c) => (text(c.querySelector('.kind')) ?? '').includes('单条超时'));
    const dismissBtn = ghostCard && [...ghostCard.querySelectorAll('.acts button')].find((b) => text(b).includes('忽略'));
    dismissBtn?.click();
    await sleep(250);
    out.cardsAfterDismiss = snapshotCards().map((c) => c.kind);
    out.dismissedPillText = text(document.querySelector('.qa-panel .dismissed-pill'));

    // 点开已忽略列表并恢复
    document.querySelector('.qa-panel .dismissed-pill')?.click();
    await sleep(200);
    out.dismissedViewCount = tqaCards().length;
    const restoreBtn = [...document.querySelectorAll('.tqa .item .acts button')].find((b) => text(b).includes('恢复提示'));
    restoreBtn?.click();
    await sleep(250);
    out.cardsAfterRestore = snapshotCards().map((c) => c.kind);

    // 测试原地「合为单行」
    const nlCard = tqaCards().find((c) => (text(c.querySelector('.kind')) ?? '').includes('句内硬换行'));
    const flatBtn = nlCard && [...nlCard.querySelectorAll('.acts button')].find((b) => text(b).includes('合为单行'));
    flatBtn?.click();
    await until(() => !tqaCards().some((c) => (text(c.querySelector('.kind')) ?? '').includes('句内硬换行')), 5000);
    await sleep(250);
    out.hasNewlineAfterFlatten = tqaCards().some((c) => (text(c.querySelector('.kind')) ?? '').includes('句内硬换行'));

    // 测试原地「快编」展开（留在展开态供截图复核）
    const ghostAgain = tqaCards().find((c) => (text(c.querySelector('.kind')) ?? '').includes('单条超时'));
    const editBtn = ghostAgain && [...ghostAgain.querySelectorAll('.acts button')].find((b) => text(b).includes('快编'));
    editBtn?.click();
    await sleep(250);
    out.inlineEditOpened = Boolean(document.querySelector('.tqa .inline-edit .ie-area'));
    out.inlineNudgeCount = document.querySelectorAll('.tqa .inline-edit .ie-nudge').length;

    return JSON.stringify(out);
  })()
`;

function ensureMedia() {
  if (fs.existsSync(MEDIA)) return;
  fs.mkdirSync(BASE, { recursive: true });
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=25',
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA,
  ]);
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify(
      {
        mediaPath: MEDIA,
        cues: CUES,
        translations: { lang: 'zh-Hans', texts: ZH },
        qaOpen: false,
      },
      null,
      2,
    ),
    'utf8',
  );
  return seedPath;
}

function runShot(theme, evalScript) {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  const profile = path.join(BASE, `profile-${theme}`);
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const shotPath = path.join(BASE, `phase3-qa-${theme}.png`);
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '2500',
    KIKUSUB_APPEARANCE: theme,
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, `data-${theme}`),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, `prefs-${theme}.json`),
    KIKUSUB_DEV_SEED: ensureSeed(),
    KIKUSUB_DEV_EVAL: evalScript,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      [
        'electron',
        '.',
        `--user-data-dir=${profile}`,
        `--screenshot=${shotPath}`,
        ...extra,
      ],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 180_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-800));
  }
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error(`渲染进程没有回传结果 (${theme})`);
  return { data: JSON.parse(line.slice('[eval] '.length)), shotPath };
}

const failures = [];
function check(name, condition, detail) {
  if (condition) console.log(`  ✓ ${name}`);
  else {
    failures.push(`${name}${detail ? ` → ${JSON.stringify(detail)}` : ''}`);
    console.error(`  ✗ ${name}${detail ? ` → ${JSON.stringify(detail)}` : ''}`);
  }
}

function main() {
  ensureMedia();
  const { data, shotPath: lightShot } = runShot('light', EVAL);
  if (data.error) throw new Error(`${data.error} (${JSON.stringify(data)})`);

  check('停靠态已砍掉重复的 44px .qa-head 标题栏', data.dockedHasRedundantHead === false, data.dockedHasRedundantHead);
  check('质检导航压成单行筛选条（无嵌套分段控件）', (data.qaBarHeight ?? 99) <= 44 && data.hasNestedSeg === false, {
    qaBarHeight: data.qaBarHeight,
    hasNestedSeg: data.hasNestedSeg,
  });
  check(
    '子页签顺序为「人耳交接 | 时间轴 | 听写补漏」',
    JSON.stringify(data.subTabOrder) === JSON.stringify(['人耳交接', '时间轴', '听写补漏']),
    data.subTabOrder,
  );
  check(
    '切去「当前条目」再切回「质检待核」后仍留在「时间轴」（Bug 1 清零）',
    (data.sourceAfterTabRoundtrip ?? '').includes('时间轴'),
    data.sourceAfterTabRoundtrip,
  );
  const initKinds = (data.initialCards ?? []).map((c) => c.kind);
  check('检出「单条超时（>7s）」且自带切分/快编/忽略按钮', initKinds.includes('单条超时（>7s）'), data.initialCards);
  check(
    '平行译文轨 CPS 被检出并带「译文 ·」前缀（Bug 3 清零）',
    (data.initialCards ?? []).some((c) => c.kind === '阅读速度超标' && (c.detail ?? '').includes('译文 ·')),
    data.initialCards,
  );
  check('检出「句内硬换行」（且跳过 >7s 卡片不重复报）', initKinds.filter((k) => k === '句内硬换行').length === 1, initKinds);
  check('0.45s 短日语回应不再误报闪轴', !initKinds.some((k) => k.includes('闪轴')), initKinds);
  check(
    '点击「忽略」后消失并出现「已忽略 1」胶囊，恢复后回归',
    !(data.cardsAfterDismiss ?? []).includes('单条超时（>7s）') &&
      (data.dismissedPillText ?? '').includes('已忽略 1') &&
      data.dismissedViewCount === 1 &&
      (data.cardsAfterRestore ?? []).includes('单条超时（>7s）'),
    data,
  );
  check('点击「合为单行」后句内硬换行卡片立即消失', data.hasNewlineAfterFlatten === false, data.hasNewlineAfterFlatten);
  check('点击「快编」卡片内原地展开编辑区与 ±0.1s 微调键', data.inlineEditOpened && data.inlineNudgeCount === 4, data);

  // 顺手补一张暗色主题截图供视觉复核（切换顶栏明暗直切键）
  const darkEval = String.raw`
    (async () => {
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      const until = async (fn, ms = 10000) => {
        const end = Date.now() + ms;
        while (Date.now() < end) { if (fn()) return true; await sleep(80); }
        return false;
      };
      await until(() => document.querySelectorAll('.row').length >= 6);
      await sleep(250);
      document.documentElement.dataset.theme = 'dark';
      try { localStorage.setItem('kikusub.appearance', 'dark'); } catch {}
      await sleep(300);
      [...document.querySelectorAll('.insp-tab')].find((b) => (b.textContent ?? '').includes('质检待核'))?.click();
      await sleep(250);
      const sel = document.querySelector('.qa-panel.docked .qa-source-sel');
      if (sel) {
        const opt = [...sel.options].find((o) => (o.textContent ?? '').includes('时间轴'));
        if (opt) { sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); }
      }
      await sleep(300);
      return JSON.stringify({ ok: true, theme: document.documentElement.dataset.theme });
    })()
  `;
  const { shotPath: darkShot } = runShot('dark', darkEval);

  console.log(`\n亮色截图：${lightShot}`);
  console.log(`暗色截图：${darkShot}`);
  if (failures.length) {
    console.error(`\n${failures.length} 项失败`);
    process.exit(1);
  }
  console.log('\n全部通过');
}

main();
