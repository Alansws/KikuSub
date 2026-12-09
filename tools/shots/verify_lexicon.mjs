#!/usr/bin/env node
/**
 * 「个人词库」端到端回归（2026-12-09）——真实界面里的静默断言。
 *
 * 覆盖用户会手点的六步（就是执行方案 §7.3 的人肉验收清单）：
 *
 *   1. 核对台右键「收入个人词库」→ 面板预填当前句 JP 例句 → 存一张卡；
 *   2. 「保存并继续收录」保留例句、清空其余字段 → 在同一句里再录第二个词；
 *   3. `⌘⇧Y` 速查：**罗马音**（guchuguchu）与**错写**（kingking）两条路径都能搜到
 *      同一张卡，且**不切走当前句**（选中句与显示视图都不变）；
 *   4. 速查浮层底部「+ 收录当前句」直达收录面板；
 *   5. 设置页第 5 页签「个人词库」：词条列表、过滤、导出落文件；
 *   6. 切 `lexicon_inject`：浮层里的分段控件改完，设置页那一份同步显示同一个值
 *      （两处共用同一个 `$state`，不是各自缓存）。
 *
 * 走主进程自带的 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现，跑完自己退出。断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_lexicon.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_lexicon.mjs
 *   KIKUSUB_LEXICON_THEME=dark node tools/shots/verify_lexicon.mjs    # 深色取证
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const THEME = process.env.KIKUSUB_LEXICON_THEME === 'dark' ? 'dark' : 'light';
const BASE = path.join(os.tmpdir(), 'kikusub-lexicon-verify');
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');

/**
 * 种子字幕：第 2 句是「收录两句」的那一句（`ぐちゅぐちゅ` + `言ってる` 是拆语块的
 * 真实场景），第 4 句故意带 `kingking`，让 `match` 与速查都能命中。
 */
const CUES = [
  { start: 0.0, end: 1.4, text: 'おはよう、今日も元気だね' },
  { start: 1.5, end: 3.4, text: 'ぐちゅぐちゅ言ってる' },
  { start: 3.5, end: 5.0, text: 'ちょっと待ってくれる' },
  { start: 5.1, end: 6.8, text: 'あの kingking やばい' },
  { start: 7.0, end: 8.4, text: 'もう一回言って' },
];

/** 种子译文：收录面板的 ZH 例句来自这一轨（第 2 句）。 */
const TRANSLATIONS = [
  '早上好，今天也很有精神呢',
  '咕啾咕啾地说着',
  '等我一下好吗',
  '那个涨得好硬啊',
  '再说一遍',
];

/** 第 2 句（0 基 index 1）：连续收录两个词的那一句。 */
const TARGET_INDEX = 1;
const EXPECT = {
  totalCues: CUES.length,
  /** 第一次收录的词。 */
  firstTerm: 'ぐちゅぐちゅ',
  firstRomaji: 'guchuguchu',
  firstReading: 'ぐちゅぐちゅ',
  /** 「保存并继续」之后收录的第二个词（同一句里的语块）。 */
  secondTerm: '言ってる',
  /** 速度查用的两条路径：罗马音 + 错写形态。 */
  searchRomaji: 'guchuguchu',
  searchWrong: 'kingking',
  /** 错写卡（让「错写也能搜到」这条有意义）。 */
  wrongCardTerm: 'ギンギン',
  wrongCardWrong: 'kingking',
  injectSettingKey: 'kikusub.settingsTab',
};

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
    const text = (el) => (el ? el.textContent.trim() : null);
    const rows = () => [...document.querySelectorAll('.row')];
    const sheet = () => document.querySelector('.ui-sheet');
    const sheetTitle = () => text(sheet()?.querySelector('.ui-sheet-title'));
    const input = (sel) => document.querySelector(sel);
    const setInput = (el, value) => {
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(
        el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype,
        'value',
      ).set;
      setter.call(el, value);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    // 选中行的类名是 row-sel（ReviewTable 的 isSelected）；data-i 是 0 基下标。
    const selectedIndex = () => {
      const row = document.querySelector('.row.row-sel');
      return row ? Number(row.getAttribute('data-i')) : -1;
    };
    const toast = () => text(document.querySelector('.toast'));

    if (!(await until(() => rows().length >= ${CUES.length}))) {
      return JSON.stringify({ error: '种子没有落地', rows: rows().length });
    }
    // 切到目标句（第 2 句）：右键菜单与收录面板都以「当前句」为准
    rows()[${TARGET_INDEX}]?.click();
    await sleep(320);
    const indexBefore = ${TARGET_INDEX};
    const viewBefore = document.querySelector('.sb-item.active')?.getAttribute('aria-label') || '';
    const lineBefore = text(rows()[${TARGET_INDEX}]?.querySelector('.c-text > .line:not(.sub)'));

    const out = { viewBefore, lineBefore, indexBefore };

    // ---- ① 右键「收入个人词库」→ 预填 → 保存
    rows()[${TARGET_INDEX}]?.dispatchEvent(
      new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 520, clientY: 380 }),
    );
    await sleep(300);
    const menuItem = [...document.querySelectorAll('.ctx-menu .ctx-item')].find((el) =>
      (el.textContent ?? '').includes('收入个人词库'),
    );
    out.menuLabel = text(menuItem?.querySelector('.ctx-label'));
    out.menuLabelHasEllipsis = (out.menuLabel ?? '').includes('…');
    menuItem?.click();
    out.sheetOpened = Boolean(await until(() => sheet()?.querySelector('[data-lx-term]')));
    if (!out.sheetOpened) return JSON.stringify({ ...out, error: '收录面板没有打开' });
    out.sheetTitle = sheetTitle();
    out.prefill = {
      term: input('[data-lx-term]')?.value ?? '',
      exampleJp: text(sheet()?.querySelector('[data-lx-example-jp] .lx-quote-text')),
      exampleZh: input('[data-lx-example-zh]')?.value ?? '',
      source: input('[data-lx-source]')?.value ?? '',
    };
    out.prefillMatchesCue = out.prefill.exampleJp === ${JSON.stringify(CUES[TARGET_INDEX].text)};
    out.prefillMatchesTranslation = out.prefill.exampleZh === ${JSON.stringify(TRANSLATIONS[TARGET_INDEX])};
    out.prefillSourceHasName = (out.prefill.source ?? '').startsWith('media ');

    // 第一次收录：罗马音留空之外都填上（假名由后端从罗马音补）
    setInput(input('[data-lx-term]'), ${JSON.stringify(EXPECT.firstTerm)});
    setInput(input('[data-lx-romaji]'), ${JSON.stringify(EXPECT.firstRomaji)});
    setInput(input('[data-lx-meaning]'), '咕啾咕啾（湿黏的声音）');
    setInput(input('[data-lx-wrong]'), 'guchuguchu');
    await sleep(120);
    document.querySelector('[data-lx-save-next]')?.click();
    await until(() => (toast() ?? '').includes('已收录'), 6000);
    await sleep(500);
    out.firstSaveToast = toast();
    out.afterFirstSave = {
      stillOpen: Boolean(sheet()?.querySelector('[data-lx-term]')),
      term: input('[data-lx-term]')?.value ?? '',
      romaji: input('[data-lx-romaji]')?.value ?? '',
      meaning: input('[data-lx-meaning]')?.value ?? '',
      wrong: input('[data-lx-wrong]')?.value ?? '',
      exampleJp: text(sheet()?.querySelector('[data-lx-example-jp] .lx-quote-text')),
      exampleZh: input('[data-lx-example-zh]')?.value ?? '',
    };

    // ---- ② 「保存并继续」之后接着录第二个词（例句必须还在）
    setInput(input('[data-lx-term]'), ${JSON.stringify(EXPECT.secondTerm)});
    setInput(input('[data-lx-romaji]'), 'itteru');
    await sleep(120);
    document.querySelector('[data-lx-save]')?.click();
    await until(() => !sheet()?.querySelector('[data-lx-term]'), 6000);
    await sleep(400);
    out.secondSaveToast = toast();
    out.sheetClosedAfterSave = !sheet()?.querySelector('[data-lx-term]');

    // ---- ③ ⌘⇧Y 速查：罗马音与错写两条路径
    // 先补一张「错写卡」（kingking → ギンギン）：当前句里没有这个词，用收录面板
    // 造不出来。走产品同一个 api 客户端（seed.devApi 挂出来的窄接口）——
    // 这不是绕开 UI，而是让速查的两条路径都有数据可搜。
    const devApi = window.__kikusubDevApi;
    out.devApiReady = Boolean(devApi?.saveLexiconCard);
    try {
      await devApi.saveLexiconCard({
        term: ${JSON.stringify(EXPECT.wrongCardTerm)},
        romaji: 'gingin',
        meaning: '硬邦邦的',
        wrong_forms: [${JSON.stringify(EXPECT.wrongCardWrong)}, 'キンキン'],
      });
      await devApi.reloadLexicon();
    } catch (err) {
      out.seedWrongCard = String(err);
    }

    const openLookup = async () => {
      window.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'y', metaKey: true, shiftKey: true, bubbles: true }),
      );
      return Boolean(await until(() => document.querySelector('[data-lx-query]'), 6000));
    };
    out.lookupOpened = await openLookup();
    if (!out.lookupOpened) return JSON.stringify({ ...out, error: '⌘⇧Y 没有打开速查浮层' });
    out.lookupKeepsSelection = selectedIndex() === indexBefore;
    out.lookupKeepsView =
      (document.querySelector('.sb-item.active')?.getAttribute('aria-label') || '') === viewBefore;

    const searchAndRead = async (query) => {
      setInput(document.querySelector('[data-lx-query]'), query);
      document.querySelector('[data-lx-query]')?.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }),
      );
      await sleep(700);
      return [...document.querySelectorAll('.lx-hit')].map((el) => ({
        term: text(el.querySelector('.lx-hit-term')),
        reading: text(el.querySelector('.lx-hit-reading')),
        mean: text(el.querySelector('.lx-hit-mean')),
      }));
    };
    out.searchRomajiHits = await searchAndRead(${JSON.stringify(EXPECT.searchRomaji)});
    out.lookupKeepsSelectionAfterSearch = selectedIndex() === indexBefore;
    out.searchWrongHits = await searchAndRead(${JSON.stringify(EXPECT.searchWrong)});
    out.lookupKeepsSelectionAfterWrong = selectedIndex() === indexBefore;

    // ---- ④ 速查浮层底部「+ 收录当前句」直达收录面板
    document.querySelector('[data-lx-capture-current]')?.click();
    out.captureFromLookup = Boolean(await until(() => sheet()?.querySelector('[data-lx-term]')));
    out.captureFromLookupPrefill = text(sheet()?.querySelector('[data-lx-example-jp] .lx-quote-text'));
    // 关掉收录面板（取消），回到核对台
    [...(sheet()?.querySelectorAll('.lx-foot button') ?? [])]
      .find((b) => text(b) === '取消')
      ?.click();
    await until(() => !sheet()?.querySelector('[data-lx-term]'), 4000);

    // ---- ⑤ 设置页第 5 页签：列表 / 过滤 / 导出
    const settingsBtn = [...document.querySelectorAll('.sb-item')].pop();
    settingsBtn?.click();
    await sleep(2400);
    out.prefWinOpened = Boolean(document.querySelector('.pref-window'));
    out.hasLexiconTab = Boolean(document.querySelector('#set-tab-lexicon'));
    out.tabLabels = [...document.querySelectorAll('.set-nav .ui-seg-item')].map((el) => text(el.querySelector('.ui-seg-label')));
    document.querySelector('#set-tab-lexicon')?.click();
    await sleep(700);
    out.lexiconTabSelected =
      document.querySelector('#set-tab-lexicon')?.getAttribute('aria-selected') === 'true';
    out.tabCards = [...document.querySelectorAll('[data-lx-card]')].map((el) =>
      text(el.querySelector('.lx-row-term')),
    );
    out.exportButtons = Boolean(
      document.querySelector('[data-lx-export]') && document.querySelector('[data-lx-export-csv]'),
    );
    // 过滤
    setInput(document.querySelector('[data-lx-filter]'), ${JSON.stringify(EXPECT.wrongCardTerm)});
    await sleep(320);
    out.filteredCards = [...document.querySelectorAll('[data-lx-card]')].map((el) =>
      text(el.querySelector('.lx-row-term')),
    );
    setInput(document.querySelector('[data-lx-filter]'), '');
    await sleep(260);

    // 导出：原生保存对话框在截图模式里没人点，所以直接调服务端把文件落到 out 目录，
    // 再断言「响应里只有路径与条数，没有词条正文」——那正是这条接口的契约。
    const exportPath = ${JSON.stringify(path.join(OUT, 'lexicon.json'))};
    try {
      const body = await devApi.exportLexicon({ format: 'json', out: exportPath });
      out.export = {
        path: body.path,
        count: body.count,
        bytes: body.bytes,
        hasItems: 'items' in body || 'cards' in body,
      };
      out.exportHasNoBody = !/ギンギン|guchuguchu|硬邦邦/.test(JSON.stringify(body));
    } catch (err) {
      out.export = { error: String(err) };
    }

    // ---- ⑥ 注入开关：浮层里改，设置页同步
    out.injectBefore = (document.querySelector('#set-pane-lexicon .ui-seg-item.active')?.textContent ?? '').trim();
    [...document.querySelectorAll('#set-pane-lexicon .ui-seg-item')]
      .find((el) => (el.textContent ?? '').trim() === '仅润色')
      ?.click();
    await sleep(900);
    out.injectAfter = (document.querySelector('#set-pane-lexicon .ui-seg-item.active')?.textContent ?? '').trim();

    // 回到核对台再开浮层：浮层底部那份开关要跟着显示「仅润色」
    [...document.querySelectorAll('.sb-item')].find((el) =>
      (el.getAttribute('aria-label') ?? '').includes('核对'),
    )?.click();
    await sleep(900);
    out.lookupAfterSettings = await openLookup();
    out.lookupInjectLabel = (document.querySelector('.lx-inject .ui-seg-item.active')?.textContent ?? '').trim();

    return JSON.stringify(out);
  })()
`;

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

function ensureMedia() {
  if (fs.existsSync(MEDIA)) return;
  fs.mkdirSync(BASE, { recursive: true });
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=640x360:d=9',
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
        translations: { lang: 'zh-Hans', texts: TRANSLATIONS },
        qaOpen: false,
        // 截图脚本用产品同一套 api 客户端准备夹具（token / 会话头 / 错误翻译）
        devApi: true,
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
  // 设置与数据目录也清掉：`lexicon_inject` 是持久化的（`settings.json` 落在
  // `OUTPUT_DIR.parent`，即这里的 BASE），上一轮跑完留下「仅润色」会让这一轮的
  // 「默认是关」断言假红（实测踩过）。
  fs.rmSync(path.join(BASE, `data-${THEME}`), { recursive: true, force: true });
  fs.rmSync(path.join(BASE, 'settings.json'), { force: true });
  fs.rmSync(path.join(BASE, 'prefs.json'), { force: true });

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
    KIKUSUB_SHOT_DELAY: '2600',
    KIKUSUB_OUTPUT_DIR: OUT,
    KIKUSUB_DATA_DIR: path.join(BASE, `data-${THEME}`),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    // 词库落在 tmp：绝不能碰仓库根的 lexicon.json
    KIKUSUB_LEXICON_PATH: path.join(BASE, `lexicon-${THEME}.json`),
    KIKUSUB_DEV_SEED: ensureSeed(),
    KIKUSUB_DEV_EVAL: themeEval + EVAL,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;
  fs.rmSync(env.KIKUSUB_LEXICON_PATH, { force: true });

  const shot = path.join(BASE, `lexicon-${THEME}.png`);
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
  if (process.env.KIKUSUB_VERIFY_DEBUG) console.error(stdout.slice(-5000));
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error('渲染进程没有回传结果');
  return { data: JSON.parse(line.slice('[eval] '.length)), shot };
}

function main() {
  ensureMedia();
  const { data, shot } = run();
  if (data.error) throw new Error(`${data.error}（${JSON.stringify(data)}）`);
  if (process.env.KIKUSUB_VERIFY_DEBUG) console.error(JSON.stringify(data, null, 2));

  console.log(`\n[${THEME}]`);
  // ---- ① 入口与预填
  check('右键菜单里有「收入个人词库」', data.menuLabel === '收入个人词库', data.menuLabel);
  check('动作标签不带尾部省略号', data.menuLabelHasEllipsis === false, data.menuLabel);
  check('收录面板打开了', data.sheetOpened === true);
  check('面板标题是「收入个人词库」', data.sheetTitle === '收入个人词库', data.sheetTitle);
  check('JP 例句预填成当前句原文', data.prefillMatchesCue === true, data.prefill);
  check('ZH 例句预填成当前句译文', data.prefillMatchesTranslation === true, data.prefill);
  check('出处是「片名 + 时间码」而不是绝对路径', data.prefillSourceHasName === true, data.prefill?.source);

  // ---- ② 连续收录
  check('保存后 toast 报出词条', has(data.firstSaveToast, '已收录'), data.firstSaveToast);
  check('「保存并继续收录」后面板仍然开着', data.afterFirstSave?.stillOpen === true);
  check('「保存并继续」清空了词条', data.afterFirstSave?.term === '', data.afterFirstSave);
  check('「保存并继续」清空了罗马音', data.afterFirstSave?.romaji === '', data.afterFirstSave);
  check('「保存并继续」清空了释义', data.afterFirstSave?.meaning === '', data.afterFirstSave);
  check('「保存并继续」清空了错写', data.afterFirstSave?.wrong === '', data.afterFirstSave);
  check(
    '「保存并继续」保留了 JP 例句',
    data.afterFirstSave?.exampleJp === CUES[TARGET_INDEX].text,
    data.afterFirstSave?.exampleJp,
  );
  check(
    '「保存并继续」保留了 ZH 例句',
    data.afterFirstSave?.exampleZh === TRANSLATIONS[TARGET_INDEX],
    data.afterFirstSave?.exampleZh,
  );
  check('第二张卡存完后面板关闭', data.sheetClosedAfterSave === true, data.secondSaveToast);

  // ---- ③ 速查两条路径
  check('⌘⇧Y 打开速查浮层', data.lookupOpened === true);
  check('速查不切走当前句', data.lookupKeepsSelection === true, data.indexBefore);
  check('速查不切走当前视图', data.lookupKeepsView === true, data.viewBefore);
  check(
    '罗马音能搜到刚录的卡',
    (data.searchRomajiHits ?? []).some((row) => row.term === EXPECT.firstTerm || row.reading === EXPECT.firstReading),
    data.searchRomajiHits,
  );
  check('搜索之后仍然不切走当前句', data.lookupKeepsSelectionAfterSearch === true);
  check(
    '错写形态能搜到同一张卡',
    (data.searchWrongHits ?? []).some((row) => row.term === EXPECT.wrongCardTerm),
    data.searchWrongHits,
  );
  check('错写搜索之后仍然不切走当前句', data.lookupKeepsSelectionAfterWrong === true);

  // ---- ④ 从浮层直达收录
  check('浮层里「+ 收录当前句」直达收录面板', data.captureFromLookup === true);
  check(
    '从浮层打开时 JP 例句仍是当前句',
    data.captureFromLookupPrefill === CUES[TARGET_INDEX].text,
    data.captureFromLookupPrefill,
  );

  // ---- ⑤ 设置页第 5 页签
  check('偏好设置浮窗打开了', data.prefWinOpened === true);
  check('设置页有第 5 个页签', data.hasLexiconTab === true);
  check(
    '5 个页签的标签是「引擎 / 外观 / Agent 与 AI / 环境与诊断 / 个人词库」',
    JSON.stringify(data.tabLabels) ===
      JSON.stringify(['引擎', '外观', 'Agent 与 AI', '环境与诊断', '个人词库']),
    data.tabLabels,
  );
  check('第 5 页签可选中', data.lexiconTabSelected === true);
  check(
    '词条列表里能看到刚录的两张卡',
    (data.tabCards ?? []).includes(EXPECT.firstTerm) && (data.tabCards ?? []).includes(EXPECT.secondTerm),
    data.tabCards,
  );
  check('导出与 CSV 两颗按钮都在', data.exportButtons === true);
  check(
    '过滤能收窄到一条',
    JSON.stringify(data.filteredCards) === JSON.stringify([EXPECT.wrongCardTerm]),
    data.filteredCards,
  );
  check('导出写了文件并回报条数', Number(data.export?.count) > 0, data.export);
  check('导出响应里没有词条正文', data.exportHasNoBody === true, data.export);

  // ---- ⑥ 注入开关
  check('注入开关默认是「关」', data.injectBefore === '关', data.injectBefore);
  check('切到「仅润色」生效', data.injectAfter === '仅润色', data.injectAfter);
  check('浮层底部那份开关同步显示「仅润色」', data.lookupInjectLabel === '仅润色', data.lookupInjectLabel);

  if (fs.existsSync(shot)) console.log(`\n截图：${shot}`);
  else console.error('\n截图缺失（--screenshot 没跑通？）');

  if (failures.length) {
    console.error(`\n${failures.length} 项失败`);
    process.exit(1);
  }
  console.log('\n全部通过');
}

main();
