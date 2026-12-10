#!/usr/bin/env node
/**
 * 「清理句首语气词」端到端回归（2026-12-09）——真实界面里的静默断言。
 *
 * 覆盖的六件事（就是用户会手点的那六步，§7.3）：
 *
 *   1. 打开面板（顶栏 ⋯ → 清理句首语气词…）能预览出命中；
 *   2. 切「含敏感档」命中变多（安全档 → 全档），且统计的两个数字都对；
 *   3. 点「以后别删「あー」」之后命中减少（`fillers.muted` 生效，整表重算）；
 *   4. 勾选子集后提交：只有勾选的那几条改，**时间码一条不动**；
 *   5. 清理后**疑难句标记仍在**（BUG-1 的人肉验收点）；
 *   6. `⌘Z` 一次全退。
 *
 * 走主进程自带的 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现，跑完自己退出。断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_filler_clean.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_filler_clean.mjs
 *   KIKUSUB_FILLER_THEME=dark node tools/shots/verify_filler_clean.mjs   # 深色取证
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const THEME = process.env.KIKUSUB_FILLER_THEME === 'dark' ? 'dark' : 'light';
/** 收尾停在哪个状态：`safe`（默认，安全档全选命中）/ `multiword`（全档 + 展开一条多词命中）。 */
const FINAL = process.env.KIKUSUB_FILLER_FINAL === 'multiword' ? 'multiword' : 'safe';
const BASE = path.join(os.tmpdir(), 'kikusub-filler-verify');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');

/**
 * 种子字幕 = 执行方案 §7.2 那 11 条安全档命中 + 5 条只有敏感档才命中 + 4 条护栏反例。
 * 顺序刻意与真片一致（长的、短的、带引号的混排），面板的命中列表才有真实的观感。
 */
const CUES = [
  { start: 0.0, end: 1.4, text: 'ちゅ…ん…くる…' },
  { start: 1.5, end: 3.0, text: 'ちゅ…んんっ' },
  { start: 3.1, end: 4.4, text: 'ちゅ…どんどん' },
  { start: 4.5, end: 5.6, text: 'はぁ、マゾせーし…' },
  { start: 5.7, end: 6.9, text: 'あー、そうそうそうそうそう' },
  { start: 7.0, end: 8.2, text: 'あー…すごい出て' },
  { start: 8.3, end: 9.5, text: 'あー、ダメダメ' },
  { start: 9.6, end: 11.0, text: 'あー、ちょっと我慢して…' },
  { start: 11.1, end: 12.3, text: 'ぺろっ、気持ちいいね…' },
  { start: 12.4, end: 13.6, text: 'じゅるっ、じゅるるっ…' },
  { start: 13.7, end: 15.0, text: 'すぅ…きんたんから…' },
  // ---- 敏感档才会命中
  { start: 15.1, end: 16.3, text: 'ん、あむぅ…' },
  { start: 16.4, end: 17.8, text: 'ん、ふぅ…はぁ…ん、だす' },
  { start: 17.9, end: 19.0, text: 'ん、出したら…' },
  { start: 19.1, end: 20.2, text: 'ん、ちゅ…' },
  { start: 20.3, end: 21.5, text: 'その、全身から…' },
  // ---- 护栏反例：安全档一条都不许动
  { start: 21.6, end: 23.0, text: 'あーそうだよね、早く動かしたい' },
  { start: 23.1, end: 24.4, text: 'いっぱいしたいでしょ?' },
  { start: 24.5, end: 25.8, text: 'はぁ？何それ' },
  { start: 25.9, end: 27.2, text: 'ぺろっ、ぺろぺろ…' },
];

/**
 * 打疑难标记的那一条（0 基）。刻意选**会被清理掉**的第 1 条：
 * 文本一变 id 就换，标记只能靠服务端回传旧 id 才跟得过来 —— 这才是 BUG-1 的真正场景。
 */
const FLAG_INDEX = 0;

const EXPECT = {
  /** 安全档：11 条命中（§7.2 的 ch01 数字）。 */
  safeHits: 11,
  /** 全档：16 条。 */
  allHits: 16,
  totalCues: CUES.length,
  /** 「以后别删「あー」」之后剩下的命中：`ちゅ` 三条 + `はぁ`/`ぺろっ`/`じゅるっ`/`すぅ` = 7。 */
  afterMute: 7,
  /** 提交时勾选的条号（0 基）：必须落在 muted 之后仍命中的那 7 条里。 */
  picked: [0, 8],
  pickedAfter: ['ん…くる…', '気持ちいいね…'],
  /** 没勾选、也没被 muted 影响的一条：提交后必须原样保留。 */
  untouched: { index: 3, text: 'はぁ、マゾせーし…' },
  prefsKey: 'kikusub.fillerClean.v1',
};

const EVAL = String.raw`
  (async () => {
    const FINAL = ${JSON.stringify(FINAL)};
    const reopenedToMultiword = () => FINAL === 'multiword';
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
    const text = (el) => (el ? el.textContent.trim() : null);
    // 诊断：抓住清理请求的请求体与回包（只在 KIKUSUB_VERIFY_DEBUG 时用得上）
    window.__fcCalls = [];
    if (!window.__fcPatched) {
      window.__fcPatched = true;
      const origFetch = window.fetch;
      window.fetch = function (input, init) {
        const url = typeof input === 'string' ? input : (input && input.url) || '';
        const rec = { url };
        if (init?.body) { try { rec.body = JSON.parse(init.body); } catch { rec.body = String(init.body); } }
        const out = origFetch.apply(this, arguments);
        if (url.includes('/api/cues')) {
          out.then((res) => res.clone().json().then((data) => {
            rec.resp = { applied_indices: data.applied_indices ?? data.changed,
                         uncertain: Array.isArray(data.uncertain) ? data.uncertain.length : data.count,
                         dropped: data.uncertain_dropped, can_undo: data.can_undo,
                         flag_ids: Array.isArray(data.uncertain) ? data.uncertain.map((f) => f.id) : null };
          }).catch(() => {})).catch(() => {});
        }
        window.__fcCalls.push(rec);
        return out;
      };
    }
    const sheet = () => document.querySelector('.ui-sheet');
    const sheetStat = () => text(sheet()?.querySelector('.fc-stat'));
    const hitRows = () => [...(sheet()?.querySelectorAll('.fc-hit') ?? [])];
    const rowText = (row) => ({
      before: text(row.querySelector('.fc-before')),
      after: text(row.querySelector('.fc-after')),
      idx: text(row.querySelector('.fc-idx')),
    });
    const segBy = (label) =>
      [...(sheet()?.querySelectorAll('.fc-seg-ctl') ?? [])].find(
        (seg) => seg.getAttribute('aria-label') === label,
      );
    const pick = (label, index) => segBy(label)?.querySelectorAll('button')[index]?.click();
    const primary = () => sheet()?.querySelector('.fc-foot button.ui-btn-primary');
    const rows = () => [...document.querySelectorAll('.row')];
    const srcLine = (i) => text(rows()[i]?.querySelector('.c-text > .line:not(.sub)'));
    const toast = () => text(document.querySelector('.toast'));
    const openMenu = async () => {
      const more = [...document.querySelectorAll('button')].find(
        (b) => (b.getAttribute('aria-label') ?? '') === '更多',
      );
      more?.click();
      await sleep(250);
      const item = [...document.querySelectorAll('.more-menu .menu-item')].find((b) =>
        (b.textContent ?? '').includes('清理句首语气词'),
      );
      item?.click();
      return Boolean(item);
    };
    /** 时间码：核对表每行有两列 .c-t（起 / 止），取前 8 行的快照做「没动」取证。 */
    const timecodes = () =>
      rows()
        .slice(0, 8)
        .map((row) =>
          [...row.querySelectorAll('.c-t')].map((el) => text(el)).join('→'),
        );

    if (!(await until(() => rows().length >= 20))) {
      return JSON.stringify({ error: '种子没有落地', rows: rows().length });
    }
    await sleep(400);

    // 疑难标记由种子预置（uncertainIndices）：那一条正是**会被清理掉**的第 1 条，
    // 文本一变 id 就换，标记只能靠服务端回传旧 id 才跟得过来（BUG-1 的验收点）。
    // 这里只读它，不点 —— 点一次就会把种子里那条取消掉。
    const flaggedAtStart = await until(
      () =>
        document.querySelector('[data-flag-filter]') &&
        rows()[${FLAG_INDEX}]?.querySelector('.row-flag-btn[aria-pressed="true"]'),
    );
    const flagBefore = text(document.querySelector('[data-flag-filter]'));
    const flagDomSnapshots = [['atStart', flagBefore]];

    const timeBefore = timecodes();

    const out = { flaggedAtStart: Boolean(flaggedAtStart), menuItem: await openMenu() };

    out.opened = Boolean(await until(() => sheet()?.querySelector('.fc-hit')));
    if (!out.opened) return JSON.stringify({ ...out, error: '面板没有命中列表' });
    out.safe = {
      stat: sheetStat(),
      hits: hitRows().length,
      firstRows: hitRows().slice(0, 3).map(rowText),
    };

    // ---- 切「含敏感档」：命中必须变多
    pick('词表档位', 1);
    await sleep(700);
    out.all = { stat: sheetStat(), hits: hitRows().length };
    // ---- 多词命中：展开一条，看「以后别删」按词拆开的横排
    const multiRow = [...(sheet()?.querySelectorAll('.fc-hit') ?? [])].find((row) =>
      ((row.querySelector('.fc-actions button')?.textContent) ?? '').includes('以后别删（'),
    );
    multiRow?.querySelector('.fc-actions button')?.click();
    await sleep(250);
    out.multiword = {
      collapsedLabel: text(multiRow?.querySelector('.fc-actions button')),
      // 展开后那枚按钮的文案要报出词数（以后别删…（4））
      wordButtons: [...(multiRow?.querySelectorAll('.fc-wordbar button') ?? [])].map((b) =>
        text(b),
      ),
      rowBefore: text(multiRow?.querySelector('.fc-before')),
      rowAfter: text(multiRow?.querySelector('.fc-after')),
    };
    // 再点一次收起，别把「以后别删」展开态带到后面
    multiRow?.querySelector('.fc-actions button')?.click();
    await sleep(200);

    pick('词表档位', 0);
    await sleep(700);

    // ---- 「以后别删「あー」」（多词条里那条是单命中：あー、そうそう…）
    const muteBtn = [...(sheet()?.querySelectorAll('.fc-hit .fc-actions button') ?? [])].find(
      (b) => (b.textContent ?? '').trim() === '以后别删「あー」',
    );
    muteBtn?.click();
    await sleep(900);
    out.muted = {
      stat: sheetStat(),
      hits: hitRows().length,
      rowTexts: hitRows().map((row) => text(row.querySelector('.fc-before'))),
    };

    // ---- 勾选子集（取消全选，再点两条）
    const allBtn = sheet()?.querySelector('.fc-list-head .fc-check');
    allBtn?.click();
    await sleep(200);
    out.afterUncheckAll = sheetStat();
    const wanted = ${JSON.stringify(EXPECT.picked)};
    for (const index of wanted) {
      const hit = [...(sheet()?.querySelectorAll('.fc-hit') ?? [])].find(
        (row) => text(row.querySelector('.fc-idx')) === String(index + 1),
      );
      hit?.querySelector('.fc-hit-check')?.click();
      await sleep(120);
    }
    out.afterPick = sheetStat();

    // ---- 提交
    primary()?.click();
    await until(() => (toast() ?? '').includes('已清理'));
    out.applyToast = toast();
    await sleep(900);
    out.afterApply = {
      lines: wanted.map((index) => srcLine(index)),
      untouched: srcLine(${EXPECT.untouched.index}),
      flag: text(document.querySelector('[data-flag-filter]')),
      time: timecodes(),
    };

    // ---- ⌘Z 一步全退
    const undo = [...document.querySelectorAll('button')].find(
      (b) => (b.getAttribute('title') ?? '').startsWith('撤回：'),
    );
    undo?.click();
    await sleep(1000);
    out.afterUndo = {
      lines: wanted.map((index) => srcLine(index)),
      flag: text(document.querySelector('[data-flag-filter]')),
      time: timecodes(),
    };

    out.flagBefore = flagBefore;
    out.calls = (window.__fcCalls || [])
      .filter((c) => c.url.includes('/api/cues/clean-fillers'))
      .map((c) => ({ body: c.body, resp: c.resp }));
    out.cueGets = (window.__fcCalls || [])
      .filter((c) => c.url.includes('/api/cues') && !c.url.includes('clean-fillers'))
      .map((c) => ({ url: c.url, resp: c.resp }));
    out.uncertainAfterFlag = null;
    out.timeBefore = timeBefore;

    // 停在面板展开态：截图本身就是「命中列表 + 前后对照 + 统计」的取证。
    // FINAL=multiword 时改成停在「含敏感档 + 展开一条多词命中」，专门取证多词交互。
    await openMenu();
    out.reopened = Boolean(await until(() => sheet()?.querySelector('.fc-hit')));
    if (reopenedToMultiword()) {
      pick('词表档位', 1);
      await sleep(900);
      const expandable = [...(sheet()?.querySelectorAll('.fc-hit') ?? [])].find((row) =>
        ((row.querySelector('.fc-actions button')?.textContent) ?? '').includes('以后别删（'),
      );
      expandable?.querySelector('.fc-actions button')?.click();
      await sleep(500);
      out.finalState = 'multiword';
    } else {
      out.finalState = 'safe';
    }
    out.prefs = localStorage.getItem('${EXPECT.prefsKey}');
    return JSON.stringify(out);
  })()
`;

function ensureMedia() {
  if (fs.existsSync(MEDIA)) return;
  fs.mkdirSync(BASE, { recursive: true });
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=28',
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
        // 预置一条疑难句：清理后它必须还在（BUG-1 的人肉验收）
        uncertainIndices: [FLAG_INDEX],
        qaOpen: false,
      },
      null,
      2,
    ),
    'utf8',
  );
  return seedPath;
}

function run() {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  const profile = path.join(BASE, `profile-${THEME}`);
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const themeEval =
    `document.documentElement.dataset.theme='${THEME}'` +
    `;localStorage.setItem('kikusub.appearance','${THEME}');` +
    `document.documentElement.dataset.palette='cobalt';` +
    `localStorage.setItem('kikusub.palette','cobalt');`;
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '2500',
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, `data-${THEME}`),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    // 句首词表落在 tmp：绝不能碰仓库根的 lexicon.json
    KIKUSUB_LEXICON_PATH: path.join(BASE, `lexicon-${THEME}.json`),
    KIKUSUB_DEV_SEED: ensureSeed(),
    KIKUSUB_DEV_EVAL: themeEval + EVAL,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;
  fs.rmSync(env.KIKUSUB_LEXICON_PATH, { force: true });

  const shot = path.join(BASE, `filler-clean-${THEME}.png`);
  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${shot}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 240_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-900));
  }
  if (process.env.KIKUSUB_VERIFY_DEBUG) console.error(stdout.slice(-4000));
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error('渲染进程没有回传结果');
  return { data: JSON.parse(line.slice('[eval] '.length)), shot };
}

const failures = [];
function check(name, condition, detail) {
  if (condition) console.log(`  ✓ ${name}`);
  else {
    const tail = detail === undefined ? '' : ` → ${JSON.stringify(detail)}`;
    failures.push(`${name}${tail}`);
    console.error(`  ✗ ${name}${tail}`);
  }
}
const has = (value, part) => String(value ?? '').includes(part);

function main() {
  ensureMedia();
  const { data, shot } = run();
  if (data.error) throw new Error(`${data.error}（${JSON.stringify(data)}）`);
  if (process.env.KIKUSUB_VERIFY_DEBUG) console.error(JSON.stringify(data, null, 2));

  console.log(`\n[${THEME}]`);
  check('⋯ 菜单里有「清理句首语气词」', data.menuItem === true);
  check('面板打开展示命中列表', data.opened === true);

  // ---- 安全档
  check(
    `安全档命中 ${EXPECT.safeHits} 条`,
    data.safe?.hits === EXPECT.safeHits,
    data.safe,
  );
  check(
    `统计行报「命中 ${EXPECT.safeHits} 条 / 共 ${EXPECT.totalCues} 条」`,
    has(data.safe?.stat, `命中 ${EXPECT.safeHits} 条`) && has(data.safe?.stat, `${EXPECT.totalCues} 条`),
    data.safe?.stat,
  );
  const firstHit = (data.safe?.firstRows ?? [])[0];
  check(
    '第一条命中的前后对照正确（ちゅ…ん…くる… → ん…くる…）',
    firstHit?.before === CUES[0].text && has(firstHit?.after, 'ん…くる…'),
    firstHit,
  );
  check('命中行带条号', firstHit?.idx === '1', firstHit?.idx);

  // ---- 多词命中：展开后按词拆开，点哪个加哪个
  check(
    '多词命中折叠时按钮报出词数',
    has(data.multiword?.collapsedLabel, '以后别删（') && has(data.multiword?.collapsedLabel, '个词'),
    data.multiword?.collapsedLabel,
  );
  check(
    '多词命中展开后每个剥掉的词各有一枚「+ 别删」',
    (data.multiword?.wordButtons ?? []).length >= 2 &&
      (data.multiword?.wordButtons ?? []).every((label) => has(label, '别删「')),
    data.multiword?.wordButtons,
  );
  check(
    '多词命中的前后对照都渲染出来（不是空行）',
    Boolean(data.multiword?.rowBefore) && Boolean(data.multiword?.rowAfter),
    { before: data.multiword?.rowBefore, after: data.multiword?.rowAfter },
  );

  // ---- 敏感档
  check(
    `切「含敏感档」命中变多（${EXPECT.safeHits} → ${EXPECT.allHits}）`,
    data.all?.hits === EXPECT.allHits,
    data.all,
  );
  check(
    `敏感档统计行报 ${EXPECT.allHits} 条`,
    has(data.all?.stat, `命中 ${EXPECT.allHits} 条`),
    data.all?.stat,
  );

  // ---- muted
  check(
    `点「以后别删「あー」」后命中减少（${EXPECT.safeHits} → ${EXPECT.afterMute}）`,
    data.muted?.hits === EXPECT.afterMute,
    data.muted,
  );
  check(
    '减少的正是あー打头的四条',
    !(data.muted?.rowTexts ?? []).some((row) => String(row).startsWith('あー')),
    data.muted?.rowTexts,
  );

  // ---- 勾选子集
  check('取消全选后「已选 0 条」', has(data.afterUncheckAll, '已选 0 条'), data.afterUncheckAll);
  check(
    `勾选 ${EXPECT.picked.length} 条后统计随之变化`,
    has(data.afterPick, `已选 ${EXPECT.picked.length} 条`),
    data.afterPick,
  );

  // ---- 提交
  check('提交后 toast 报出条数', has(data.applyToast, `已清理 ${EXPECT.picked.length} 条`), data.applyToast);
  check(
    '勾选的两条已被清理',
    data.afterApply?.lines?.[0] === EXPECT.pickedAfter[0] &&
      data.afterApply?.lines?.[1] === EXPECT.pickedAfter[1],
    data.afterApply?.lines,
  );
  check(
    '没勾选的那条原样保留',
    data.afterApply?.untouched === EXPECT.untouched.text,
    data.afterApply?.untouched,
  );
  check(
    '时间码一条不动',
    JSON.stringify(data.afterApply?.time) === JSON.stringify(data.timeBefore),
    { before: data.timeBefore, after: data.afterApply?.time },
  );
  check(
    '清理后疑难句标记仍在（BUG-1 回归）',
    Boolean(data.afterApply?.flag) && data.afterApply?.flag === data.flagBefore,
    { before: data.flagBefore, after: data.afterApply?.flag },
  );

  // ---- ⌘Z
  check(
    '⌘Z 一步全退：正文复原',
    data.afterUndo?.lines?.[0] === CUES[EXPECT.picked[0]].text &&
      data.afterUndo?.lines?.[1] === CUES[EXPECT.picked[1]].text,
    data.afterUndo?.lines,
  );
  check(
    '撤回后疑难句标记仍在',
    Boolean(data.afterUndo?.flag) && data.afterUndo?.flag === data.flagBefore,
    data.afterUndo?.flag,
  );
  check(
    '撤回后时间码仍没动',
    JSON.stringify(data.afterUndo?.time) === JSON.stringify(data.timeBefore),
    data.afterUndo?.time,
  );

  // ---- 偏好与重开
  const prefs = data.prefs ? JSON.parse(data.prefs) : null;
  check(
    '偏好落在 kikusub.fillerClean.v1 且档位正确',
    // 收尾停在 multiword 时最后一步切到了「含敏感档」，偏好理应记成 all
    prefs?.tier === (FINAL === 'multiword' ? 'all' : 'safe') && prefs?.scope === 'scope',
    data.prefs,
  );
  check('撤销后还能重新打开面板', data.reopened === true, data.reopened);

  if (fs.existsSync(shot)) console.log(`\n截图：${shot}`);
  else console.error('\n截图缺失（--screenshot 没跑通？）');

  if (failures.length) {
    console.error(`\n${failures.length} 项失败`);
    process.exit(1);
  }
  console.log('\n全部通过');
}

main();
