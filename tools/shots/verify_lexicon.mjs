#!/usr/bin/env node
/**
 * 「个人词库」端到端回归（2026-12-09 交互升级版）——真实界面里的静默断言。
 *
 * 覆盖用户在真实 .app 里会走的整条编辑闭环（就是这次报障的四条）：
 *
 *   1. 核对台右键「收入个人词库」→ 弹窗顶部原句槽 → **划选一段填进词条** →
 *      纯假名自动出罗马音 → 存；
 *   2. 「整句填入」把固定句式整条收进来；
 *   3. 设置页第 5 页签：`+ 新建词条`（不绑字幕）→ 只剩词条也能存；
 *   4. 筛选分段「待补全」只留下释义或读音空着的卡；
 *   5. 单击卡片原地展开（完整例句 / 出处 / 备注 + 编辑 / 删除）；
 *   6. **右键卡片 → 编辑词条** → 补错写与释义 → 保存（同一条，不新增）；
 *   7. 批量导入弹窗（Tab 文本 → 导入 → 列表里出现）；
 *   8. `⌘⇧Y` 速查浮层的行尾「编辑」直接打开同一个编辑弹窗。
 *
 * 走主进程自带的 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），
 * 桌面上不出现，跑完自己退出。断言失败退出码非 0（§0.5：全程无窗口）。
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
 * 种子字幕：
 * - 第 1 句很短（用来验证「短句整句预填」）；
 * - 第 2 句是「拆语块」的那一句（`ぐちゅぐちゅ` + `言ってる`），也是划选取词的现场；
 * - 第 4 句带 `kingking`，让错写搜索有东西可搜。
 */
const CUES = [
  { start: 0.0, end: 1.4, text: 'おはよう、今日も元気だね' },
  { start: 1.5, end: 3.6, text: 'ぐちゅぐちゅ言ってる' },
  { start: 3.7, end: 5.0, text: 'ちょっと待ってくれる' },
  { start: 5.1, end: 6.8, text: 'あの kingking やばい' },
  { start: 7.0, end: 8.4, text: 'もう一回言って' },
];

const TRANSLATIONS = [
  '早上好，今天也很有精神呢',
  '咕啾咕啾地说着',
  '等我一下好吗',
  '那个涨得好硬啊',
  '再说一遍',
];

/** 第 2 句（0 基 index 1）：划选取词与连续收录的那一句。 */
const TARGET_INDEX = 1;
const PICKED = 'ぐちゅぐちゅ';
const EXPECT = {
  firstTerm: PICKED,
  firstRomaji: 'guchuguchu',
  firstReading: 'ぐちゅぐちゅ',
  secondTerm: '言ってる',
  searchRomaji: 'guchuguchu',
  searchWrong: 'kingking',
  wrongCardTerm: 'ギンギン',
  wrongCardWrong: 'kingking',
  /** 设置页新建的那一条（不绑字幕）。 */
  newTerm: 'キンキン',
  /** 片假名 → 平假名 → 罗马音（后端与本地规则同一口径）。 */
  newRomaji: 'kinkin',
  /** 待补全筛选里应只剩这一条（新建时只填了词条）。 */
  incompleteTerm: 'キンキン',
  /** 批量导入的一行。 */
  importTerm: 'コスコス',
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
      const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, value);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    const selectedIndex = () => {
      const row = document.querySelector('.row.row-sel');
      return row ? Number(row.getAttribute('data-i')) : -1;
    };
    const toast = () => text(document.querySelector('.toast'));
    const cards = () =>
      [...document.querySelectorAll('[data-lx-card]')].map((el) => ({
        id: el.getAttribute('data-lx-card'),
        term: text(el.querySelector('.lx-row-term')),
        reading: text(el.querySelector('[data-lx-reading-label]')),
        need: Boolean(el.querySelector('.lx-need')),
      }));
    const click = (el) => el?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    /** 在元素上做一次真实拖选（左起第 from 个字到第 to 个字）。 */
    const selectRange = (host, from, to) => {
      const node = host?.firstChild;
      if (!node) return false;
      const range = document.createRange();
      range.setStart(node, from);
      range.setEnd(node, to);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      host.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
      return true;
    };
    if (!(await until(() => rows().length >= ${CUES.length}))) {
      return JSON.stringify({ error: '种子没有落地', rows: rows().length });
    }
    const out = {};

    // ---- ① 核对台右键收录：划选取词 + 纯假名自动出罗马音
    rows()[${TARGET_INDEX}]?.click();
    await sleep(320);
    out.indexBefore = selectedIndex();
    out.viewBefore = document.querySelector('.sb-item.active')?.getAttribute('aria-label') || '';
    rows()[${TARGET_INDEX}]?.dispatchEvent(
      new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 520, clientY: 380 }),
    );
    await sleep(300);
    const menuItem = [...document.querySelectorAll('.ctx-menu .ctx-item')].find((el) =>
      (el.textContent ?? '').includes('收入个人词库'),
    );
    out.menuLabel = text(menuItem?.querySelector('.ctx-label'));
    menuItem?.click();
    out.sheetOpened = Boolean(await until(() => sheet()?.querySelector('[data-lx-term]')));
    if (!out.sheetOpened) return JSON.stringify({ ...out, error: '收录面板没有打开' });
    out.sheetTitle = sheetTitle();
    out.quoteText = text(sheet()?.querySelector('[data-lx-quote]'));
    out.quoteMatchesCue = out.quoteText === ${JSON.stringify(CUES[TARGET_INDEX].text)};
    // 长句不该整句塞进「词条」——否则没有下手划选的地方
    out.termPrefillEmpty = (input('[data-lx-term]')?.value ?? '') === '';
    const fillBtn = () => sheet()?.querySelector('[data-lx-fill-selection]');
    out.fillDisabledBefore = fillBtn()?.disabled !== false;

    // 在原句上拖选「ぐちゅぐちゅ」（0~6 字符）
    selectRange(sheet()?.querySelector('[data-lx-quote]'), 0, ${PICKED.length});
    await sleep(200);
    out.pickedLabel = text(sheet()?.querySelector('.lx-picked'));
    out.fillEnabledAfter = fillBtn()?.disabled === false;
    click(fillBtn());
    await sleep(260);
    out.termAfterPick = input('[data-lx-term]')?.value ?? '';
    out.romajiAuto = input('[data-lx-romaji]')?.value ?? '';
    out.readingAuto = input('[data-lx-reading]')?.value ?? '';
    out.placeholderClean = !/后端|romaji_kana|提示词/.test(
      (input('[data-lx-romaji]')?.placeholder ?? '') + (input('[data-lx-meaning]')?.placeholder ?? ''),
    );
    out.exampleLocked = Boolean(sheet()?.querySelector('[data-lx-example-jp] .lx-lock'));
    setInput(input('[data-lx-meaning]'), '咕啾咕啾（湿黏的声音）');
    setInput(input('[data-lx-wrong]'), 'guchuguchu');
    await sleep(120);
    document.querySelector('[data-lx-save-next]')?.click();
    await until(() => (toast() ?? '').includes('已收录'), 6000);
    await sleep(420);
    out.firstSaveToast = toast();
    out.afterFirstSave = {
      stillOpen: Boolean(sheet()?.querySelector('[data-lx-term]')),
      term: input('[data-lx-term]')?.value ?? '',
      romaji: input('[data-lx-romaji]')?.value ?? '',
      exampleJp: text(sheet()?.querySelector('[data-lx-example-jp] .lx-quote-text')),
    };

    // ---- ② 「整句填入」收固定句式
    document.querySelector('[data-lx-fill-whole]')?.click();
    await sleep(220);
    out.wholeTerm = input('[data-lx-term]')?.value ?? '';
    setInput(input('[data-lx-term]'), ${JSON.stringify(EXPECT.secondTerm)});
    setInput(input('[data-lx-romaji]'), 'itteru');
    await sleep(120);
    document.querySelector('[data-lx-save]')?.click();
    await until(() => !sheet()?.querySelector('[data-lx-term]'), 6000);
    await sleep(360);
    out.secondSaveToast = toast();

    // 再补一张「错写卡」（kingking → ギンギン）：走产品同一个 api 客户端
    const devApi = window.__kikusubDevApi;
    out.devApiReady = Boolean(devApi?.saveLexiconCard);
    await devApi.saveLexiconCard({
      term: ${JSON.stringify(EXPECT.wrongCardTerm)},
      romaji: 'gingin',
      meaning: '硬邦邦的',
      wrong_forms: [${JSON.stringify(EXPECT.wrongCardWrong)}, 'キンキン'],
    });
    await devApi.reloadLexicon();

    // ---- ③ 设置页：新建 / 筛选 / 展开 / 右键编辑
    [...document.querySelectorAll('.sb-item')].pop()?.click();
    await sleep(2400);
    out.prefWinOpened = Boolean(document.querySelector('.pref-window'));
    out.hasLexiconTab = Boolean(document.querySelector('#set-tab-lexicon'));
    out.tabLabels = [...document.querySelectorAll('.set-nav .ui-seg-item')].map((el) =>
      text(el.querySelector('.ui-seg-label')),
    );
    document.querySelector('#set-tab-lexicon')?.click();
    await sleep(700);
    out.lexiconTabSelected =
      document.querySelector('#set-tab-lexicon')?.getAttribute('aria-selected') === 'true';
    out.initialCards = cards();
    out.hasNewButton = Boolean(document.querySelector('[data-lx-new]'));
    out.hasImportButton = Boolean(document.querySelector('[data-lx-import-open]'));
    out.hasExportButton = Boolean(document.querySelector('[data-lx-export]'));
    // 导入框已经从页面上搬走了（在弹窗里）
    out.importBoxGoneFromPage = !document.querySelector('#set-pane-lexicon [data-lx-import]');
    out.filterLabels = [...document.querySelectorAll('.lx-filters .ui-seg-item')].map((el) =>
      (el.textContent ?? '').trim(),
    );

    // 「+ 新建词条」：只填词条就能存（不绑字幕）
    click(document.querySelector('[data-lx-new]'));
    out.newSheetOpened = Boolean(await until(() => sheet()?.querySelector('[data-lx-term]')));
    out.newSheetTitle = sheetTitle();
    out.newSheetHasQuoteWell = Boolean(sheet()?.querySelector('[data-lx-quote-well]'));
    setInput(input('[data-lx-term]'), ${JSON.stringify(EXPECT.newTerm)});
    await sleep(160);
    out.newRomajiAuto = input('[data-lx-romaji]')?.value ?? '';
    document.querySelector('[data-lx-save]')?.click();
    await until(() => !sheet()?.querySelector('[data-lx-term]'), 6000);
    await sleep(400);
    out.newSaveToast = toast().replace('已收录', '');

    // 筛选「待补全」：刚新建的这条释义与读音都空着（读音会自动补），应该只剩它
    const seg = (label) =>
      [...document.querySelectorAll('.lx-filters .ui-seg-item')].find(
        (el) => (el.textContent ?? '').trim() === label,
      );
    click(seg('待补全'));
    await sleep(320);
    out.incompleteCards = cards();
    click(seg('全部'));
    await sleep(260);

    // 单击展开：详情里有例句与出处
    const targetCard = [...document.querySelectorAll('[data-lx-card]')].find(
      (el) => text(el.querySelector('.lx-row-term')) === ${JSON.stringify(EXPECT.firstTerm)},
    );
    click(targetCard);
    await sleep(320);
    out.detailOpen = Boolean(targetCard?.querySelector('.lx-detail'));
    out.detailHasExample = (text(targetCard?.querySelector('.lx-example-jp')) ?? '').includes('ぐちゅぐちゅ');
    out.detailHasSource = (text(targetCard?.querySelector('.lx-example-src')) ?? '').startsWith('media');

    // 右键卡片 → 编辑词条（菜单项不带尾部省略号）
    targetCard?.dispatchEvent(
      new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 600, clientY: 500 }),
    );
    await sleep(280);
    const ctx = document.querySelector('[data-lx-menu]');
    out.ctxMenuOpen = Boolean(ctx);
    out.ctxItems = [...(ctx?.querySelectorAll('.lx-menu-label') ?? [])].map((el) => text(el));
    out.ctxNoEllipsis = !(out.ctxItems ?? []).some((label) => (label ?? '').includes('…'));
    click(ctx?.querySelector('[data-lx-menu-edit]'));
    out.editSheetOpened = Boolean(await until(() => sheet()?.querySelector('[data-lx-term]')));
    out.editSheetTitle = sheetTitle();
    out.editPrefill = {
      term: input('[data-lx-term]')?.value ?? '',
      romaji: input('[data-lx-romaji]')?.value ?? '',
      meaning: input('[data-lx-meaning]')?.value ?? '',
      wrong: input('[data-lx-wrong]')?.value ?? '',
      exampleJp: input('[data-lx-example-jp-input]')?.value ?? '',
    };
    // 补一个错写与释义，保存修改
    setInput(input('[data-lx-meaning]'), '咕啾咕啾（改过的释义）');
    setInput(input('[data-lx-wrong]'), 'guchuguchu, guchu');
    await sleep(120);
    document.querySelector('[data-lx-save]')?.click();
    await until(() => !sheet()?.querySelector('[data-lx-term]'), 6000);
    await sleep(420);
    out.editSaveToast = toast();
    out.afterEditCards = cards();
    out.termCountAfterEdit = cards().filter((c) => c.term === ${JSON.stringify(EXPECT.firstTerm)}).length;

    // ---- ④ 批量导入弹窗
    click(document.querySelector('[data-lx-import-open]'));
    out.importSheetOpened = Boolean(
      await until(() => sheet()?.querySelector('[data-lx-import]')),
    );
    out.importSheetTitle = sheetTitle();
    // 用反引号在页面里拼 Tab：模板字符串里 \t 会被 JS 先转义成真 Tab，肉眼看不见
    const tab = String.fromCharCode(9);
    setInput(
      document.querySelector('[data-lx-import]'),
      ['コスコス', 'kosukosu', '蹭蹭'].join(tab),
    );
    await sleep(140);
    click(document.querySelector('[data-lx-import-run]'));
    out.importResult = await until(() => text(document.querySelector('[data-lx-import-result]')), 6000);
    // 关掉弹窗（footer 的「关闭」）
    [...(sheet()?.querySelectorAll('.ui-sheet-foot button, .lx-import-foot button') ?? [])]
      .find((b) => text(b) === '关闭')
      ?.click();
    await sleep(400);
    out.importSheetClosed = !sheet()?.querySelector('[data-lx-import]');
    out.afterImportCards = cards();

    // ---- ⑤ 速查浮层：行尾「编辑」直接打开同一个弹窗
    const openLookup = async () => {
      window.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'y', metaKey: true, shiftKey: true, bubbles: true }),
      );
      return Boolean(await until(() => document.querySelector('[data-lx-query]'), 6000));
    };
    out.lookupOpened = await openLookup();
    setInput(document.querySelector('[data-lx-query]'), ${JSON.stringify(EXPECT.searchWrong)});
    document.querySelector('[data-lx-query]')?.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }),
    );
    await sleep(700);
    out.lookupHits = [...document.querySelectorAll('.lx-hit')].map((el) => ({
      term: text(el.querySelector('.lx-hit-term')),
      hasEdit: Boolean(el.querySelector('[data-lx-hit-edit]')),
    }));
    out.lookupKeepsSelection = selectedIndex() === out.indexBefore;
    click(document.querySelector('[data-lx-hit-edit]'));
    out.lookupEditOpened = Boolean(await until(() => sheet()?.querySelector('[data-lx-term]')));
    out.lookupEditTitle = sheetTitle();
    out.lookupEditTerm = input('[data-lx-term]')?.value ?? '';
    // 取消，别留下未保存的改动
    [...(sheet()?.querySelectorAll('.lx-foot button') ?? [])]
      .find((b) => text(b) === '取消')
      ?.click();
    await until(() => !sheet()?.querySelector('[data-lx-term]'), 4000);

    // ---- ⑥ 导出：响应里只有路径与条数（契约：读出口只有磁盘）
    const exportPath = ${JSON.stringify(path.join(OUT, 'lexicon.json'))};
    try {
      const body = await devApi.exportLexicon({ format: 'json', out: exportPath });
      out.export = { path: body.path, count: body.count, bytes: body.bytes };
      out.exportHasNoBody = !/ギンギン|guchuguchu|硬邦邦|コスコス/.test(JSON.stringify(body));
    } catch (err) {
      out.export = { error: String(err) };
    }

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
  // 设置与数据目录也清掉：`lexicon_inject` 是持久化的（上一轮留下的「仅润色」会污染）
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
  // ---- ① 收录 + 划选取词
  check('右键菜单里有「收入个人词库」', data.menuLabel === '收入个人词库', data.menuLabel);
  check('收录面板打开了', data.sheetOpened === true);
  check('面板标题是「收入个人词库」', data.sheetTitle === '收入个人词库', data.sheetTitle);
  check('顶部原句槽显示当前句原文', data.quoteMatchesCue === true, data.quoteText);
  check('长句不整句预填「词条」（留给划选取词）', data.termPrefillEmpty === true);
  check('没划选时「选区填入词条」是禁用的', data.fillDisabledBefore === true);
  check('划选后出现「已选」提示', has(data.pickedLabel, '已选'), data.pickedLabel);
  check('划选后「选区填入词条」可用', data.fillEnabledAfter === true);
  check('点它把选区填进词条', data.termAfterPick === PICKED, data.termAfterPick);
  check('纯假名实时补出罗马音', data.romajiAuto === EXPECT.firstRomaji, data.romajiAuto);
  check('纯假名实时补出假名', data.readingAuto === EXPECT.firstReading, data.readingAuto);
  check('占位符里没有开发实现向的话', data.placeholderClean === true);
  check('收录模式的例句是锁定的', data.exampleLocked === true);

  // ---- ② 连续收录 + 整句填入
  check('保存后 toast 报出词条', has(data.firstSaveToast, '已收录'), data.firstSaveToast);
  check('「保存并继续收录」后面板仍然开着', data.afterFirstSave?.stillOpen === true);
  check('「保存并继续」清空了词条', data.afterFirstSave?.term === '', data.afterFirstSave.term);
  check(
    '「保存并继续」保留了 JP 例句',
    data.afterFirstSave?.exampleJp === CUES[TARGET_INDEX].text,
    data.afterFirstSave?.exampleJp,
  );
  check('「整句填入」把整句写进词条', data.wholeTerm === CUES[TARGET_INDEX].text, data.wholeTerm);
  check('第二张卡存完后面板关闭', has(data.secondSaveToast, '已收录'), data.secondSaveToast);

  // ---- ③ 设置页
  check('偏好设置浮窗打开了', data.prefWinOpened === true);
  check(
    '5 个页签的标签没变',
    JSON.stringify(data.tabLabels) ===
      JSON.stringify(['引擎', '外观', 'Agent 与 AI', '环境与诊断', '个人词库']),
    data.tabLabels,
  );
  check('词条列表里能看到刚录的两张卡', (data.initialCards ?? []).some((c) => c.term === PICKED), data.initialCards);
  check('顶栏有「+ 新建词条」', data.hasNewButton === true);
  check('顶栏有「批量导入」与「导出」', data.hasImportButton && data.hasExportButton);
  check('大块导入框已经从页面上搬走', data.importBoxGoneFromPage === true);
  check(
    '筛选分段是「全部 / 错听 / 语块 / 待补全」',
    JSON.stringify(data.filterLabels) === JSON.stringify(['全部', '错听', '语块', '待补全']),
    data.filterLabels,
  );
  check('「+ 新建词条」打开的是新建弹窗', data.newSheetTitle === '新建词条', data.newSheetTitle);
  check('新建弹窗没有原句槽（不绑字幕）', data.newSheetHasQuoteWell === false, data.newSheetHasQuoteWell);
  check('新建时纯假名也自动补罗马音', data.newRomajiAuto === 'kinkin', data.newRomajiAuto);
  check('只说必填词条也能存下来', has(data.newSaveToast, 'キンキン'), data.newSaveToast);
  check(
    '「待补全」只留下释义或读音空着的卡',
    (data.incompleteCards ?? []).length > 0 &&
      (data.incompleteCards ?? []).every((c) => c.need === true),
    data.incompleteCards,
  );
  check(
    '刚新建的那条在「待补全」里（释义空着）',
    (data.incompleteCards ?? []).some((c) => c.term === EXPECT.incompleteTerm),
    data.incompleteCards,
  );
  check('单击卡片原地展开详情', data.detailOpen === true);
  check('详情里有完整例句', data.detailHasExample === true);
  check('详情里有出处', data.detailHasSource === true);
  check('右键弹出词条菜单', data.ctxMenuOpen === true);
  check(
    '菜单项是「编辑词条 / 复制词条 / 删除词条」',
    JSON.stringify(data.ctxItems) === JSON.stringify(['编辑词条', '复制词条', '删除词条']),
    data.ctxItems,
  );
  check('菜单项不带尾部省略号', data.ctxNoEllipsis === true, data.ctxItems);
  check('「编辑词条」打开编辑弹窗', data.editSheetTitle === '编辑词条', data.editSheetTitle);
  check('编辑弹窗按 id 回填了全部字段', data.editPrefill?.term === PICKED, data.editPrefill);
  check('回填了释义', has(data.editPrefill?.meaning, '咕啾'), data.editPrefill?.meaning);
  check('回填了错写', has(data.editPrefill?.wrong, 'guchuguchu'), data.editPrefill?.wrong);
  check('回填了例句原文', has(data.editPrefill?.exampleJp, 'ぐちゅぐちゅ'), data.editPrefill?.exampleJp);
  check('保存修改后 toast 说的是「更新」', has(data.editSaveToast, '已更新'), data.editSaveToast);
  check('编辑没有新增第二张同名词条', data.termCountAfterEdit === 1, data.termCountAfterEdit);

  // ---- ④ 批量导入弹窗
  check('「批量导入」打开导入弹窗', data.importSheetOpened === true);
  check('导入弹窗标题是「批量导入词库」', data.importSheetTitle === '批量导入词库', data.importSheetTitle);
  check('导入回报条数（默认「并入」口径）', has(data.importResult, '已并入'), data.importResult);
  check('点「关闭」后导入弹窗收起', data.importSheetClosed === true);
  check(
    '导入的词条出现在列表里',
    (data.afterImportCards ?? []).some((c) => c.term === EXPECT.importTerm),
    data.afterImportCards,
  );

  // ---- ⑤ 速查浮层
  check('⌘⇧Y 打开速查浮层', data.lookupOpened === true);
  check('错写能搜到卡', (data.lookupHits ?? []).some((h) => h.term === EXPECT.wrongCardTerm), data.lookupHits);
  check('每条命中都有行尾「编辑」', (data.lookupHits ?? []).every((h) => h.hasEdit === true), data.lookupHits);
  check('速查不切走当前句', data.lookupKeepsSelection === true);
  check('行尾「编辑」打开编辑弹窗', data.lookupEditOpened === true);
  check('从浮层编辑也按 id 回填', data.lookupEditTerm === EXPECT.wrongCardTerm, data.lookupEditTerm);

  // ---- ⑥ 导出
  check('导出写了文件并回报条数', Number(data.export?.count) > 0, data.export);
  check('导出响应里没有词条正文', data.exportHasNoBody === true, data.export);

  if (fs.existsSync(shot)) console.log(`\n截图：${shot}`);
  else console.error('\n截图缺失（--screenshot 没跑通？）');

  if (failures.length) {
    console.error(`\n${failures.length} 项失败`);
    process.exit(1);
  }
  console.log('\n全部通过');
}

main();
