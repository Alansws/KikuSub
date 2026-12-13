#!/usr/bin/env node
/**
 * 「风格校准库」端到端静默回归（2026-12-11）。
 *
 * 覆盖复利飞轮的整条闭环：
 *
 *   1. 一级页面：5 条种子样本 / 统计条（样本 / 黄金置顶 / 通过率）；
 *   2. 三列快速录入 → 入库 +1；
 *   3. 置顶星标 → 黄金置顶 +1；
 *   4. 「高频词译法偏好」折叠卡：展开 → 添加 `我慢汁 → 前列腺液`；
 *   5. 「提炼风格规则」：弹窗里有样本正文；
 *   6. 批量粘贴导入；
 *   7. 全片收割：应用 AI 译文 → 人工改一句 → 收割抽屉出现候选 → 入库；
 *   8. 核对台单句「记入风格校准」按钮（有 AI 初译且被改过才出现）；
 *   9. 「双语翻译」页的风格分组下拉存在且可切换。
 *
 * 走 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit）。
 *
 * 用法：
 *   node tools/shots/verify_style_memory.mjs
 *   KIKUSUB_SHOT_ELECTRON_ARGS=--no-sandbox node tools/shots/verify_style_memory.mjs
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-style-verify-'));
const OUT = path.join(BASE, 'out');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'style-memory.png');
const SEED = path.join(BASE, 'seed.json');
const STORE = path.join(BASE, 'translation_style.json');

const CUES = [
  { start: 0.4, end: 1.6, text: '我慢汁出ちゃってるなの？' },
  { start: 1.8, end: 3.2, text: 'すっごい立ってるわ' },
  { start: 3.4, end: 5.0, text: '焦らされて怒ってるでしょ' },
];
const AI_TEXTS = ['先走汁都流出来啦？', '翘得好厉害呀', '被吊着胃口不爽了吧'];
// 刻意与种子样本不同：收割抽屉会过滤「已入库」的同一对（那是正确行为）。
const HUMAN_EDITS = {
  0: '前列腺液都溢出来了？',
  1: '硬得不得了',
  2: '被我们这么撩，受不了吧',
};

const STORE_SEED = {
  version: 1,
  active_profile: 'default',
  profiles: [
    { id: 'default', name: '通用默认', description: '', max_inject: 12, max_pinned: 5 },
    { id: 'pf_adul', name: '成人互动', description: '直白、口语、不委婉', max_inject: 12, max_pinned: 5 },
  ],
  examples: [
    {
      id: 'sty_a1', profile: 'default', jp: '我慢汁出ちゃってるなの？',
      bad_zh: '先走汁都流出来啦？', good_zh: '前列腺液都流出来了？',
      reason: '生理词直译', terms: ['我慢汁'], pinned: true, source: 'GVH-710',
      used_count: 3, created_at: 1796800000, updated_at: 1796800000,
    },
    {
      id: 'sty_a2', profile: 'default', jp: 'すっごい立ってるわ',
      bad_zh: '翘得好厉害呀', good_zh: '勃起得好厉害',
      reason: '直白度对齐', terms: ['立ってる'], pinned: true, source: '',
      used_count: 1, created_at: 1796810000, updated_at: 1796810000,
    },
    {
      id: 'sty_a3', profile: 'default', jp: '焦らされて怒ってるでしょ',
      bad_zh: '被吊着胃口不爽了吧', good_zh: '被我们这样挑逗，受不了吧',
      reason: '保留人称与语序', terms: [], pinned: true, source: '',
      used_count: 0, created_at: 1796820000, updated_at: 1796820000,
    },
    {
      id: 'sty_a4', profile: 'default', jp: 'ちんぽ汁溜まってる?',
      bad_zh: '憋了一肚子浓汁吧？', good_zh: '精液攒了好多吧？',
      reason: '', terms: ['ちんぽ汁'], pinned: false, source: '',
      used_count: 0, created_at: 1796830000, updated_at: 1796830000,
    },
    {
      id: 'sty_a5', profile: 'default', jp: 'どうしたの、そんなに見つめて',
      bad_zh: '', good_zh: '怎么了，这么盯着我看',
      reason: '', terms: [], pinned: false, source: '',
      used_count: 0, created_at: 1796840000, updated_at: 1796840000,
    },
  ],
  term_prefs: [
    { id: 'tp_1', profile: 'default', jp: '我慢汁', prefer: '前列腺液', avoid: ['先走汁'], updated_at: 1796800000 },
    { id: 'tp_2', profile: 'default', jp: 'ちんぽ汁', prefer: '精液', avoid: [], updated_at: 1796810000 },
  ],
  film_metrics: [
    {
      media_key: 'k1', media_name: 'GVH-710_restored', profile: 'default',
      total_cues: 420, ai_accepted_as_is: 355, human_edited: 65, pass_rate: 0.845,
      recorded_at: 1796800000,
    },
  ],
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
    const click = (el) => el && el.click();
    const setInput = (el, value) => {
      if (!el) return false;
      const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, value);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    const sidebar = (label) =>
      [...document.querySelectorAll('.sb-item')].find((el) =>
        (el.getAttribute('aria-label') || '').startsWith(label),
      );
    const buttonByText = (root, label) =>
      [...(root || document).querySelectorAll('button')].find(
        (el) => (el.textContent || '').trim() === label,
      );
    const rows = () => document.querySelectorAll('[data-sty-row]');
    const out = {};

    // ---- ① 页面与统计
    click(sidebar('风格校准'));
    if (!(await until(() => document.querySelector('[data-sty-page]'), 8000))) {
      return JSON.stringify({ error: '风格校准页面没有渲染' });
    }
    await until(() => rows().length >= 5, 8000);
    out.initialRows = rows().length;
    out.statsLine = text(document.querySelector('[data-sty-page] .stats'));

    // ---- ② 快速录入（三列已升级为 2 行 textarea）
    const quick = document.querySelector('.sty-page .quick');
    setInput(quick.querySelector('[data-sty-quick-jp]'), 'どうぞ召し上がれ');
    setInput(quick.querySelector('[data-sty-quick-bad]'), '请享用吧');
    setInput(quick.querySelector('[data-sty-quick-good]'), '来，尝尝');
    await sleep(200);
    click(quick.querySelector('[data-sty-quick-add]'));
    await until(() => rows().length === 6, 8000);
    out.afterQuick = rows().length;
    // 刚加的必须落在第一行（W2-3：默认按 updated_at 降序）
    out.newRowFirst = (rows()[0]?.textContent || '').includes('どうぞ召し上がれ');

    // ---- ②b 编辑已有样本（旧版只能删不能改）
    click(rows()[0]?.querySelector('[data-sty-edit]'));
    const editGood = await until(() => document.querySelector('[data-sty-edit-good]'), 6000);
    out.editOpened = Boolean(editGood);
    out.editPrefill = editGood?.value || '';
    setInput(editGood, '来，尝尝看');
    await sleep(200);
    click(document.querySelector('[data-sty-edit-save]'));
    await until(() => !document.querySelector('[data-sty-edit-good]'), 8000);
    await sleep(400);
    out.afterEdit = rows().length;
    out.editApplied = (rows()[0]?.textContent || '').includes('来，尝尝看');

    // ---- ③ 置顶
    const unpinned = [...rows()].find((row) =>
      row.querySelector('.mini[aria-label="置顶为黄金示范（每批固定带入）"]'),
    );
    click(unpinned?.querySelector('.mini[aria-label="置顶为黄金示范（每批固定带入）"]'));
    await sleep(600);
    out.statsAfterPin = text(document.querySelector('[data-sty-page] .stats'));

    // ---- ④ 词偏好折叠卡
    click(document.querySelector('[data-sty-prefs-toggle]'));
    await sleep(300);
    const prefInputs = document.querySelectorAll('.pref-add input');
    setInput(prefInputs[0], '興奮');
    setInput(prefInputs[1], '兴奋');
    await sleep(200);
    click(document.querySelector('.pref-add .ui-btn'));
    await until(() => document.querySelectorAll('.pref-row').length >= 3, 6000);
    out.prefRows = document.querySelectorAll('.pref-row').length;

    // ---- ⑤ 蒸馏
    click(document.querySelector('[data-sty-distill]'));
    const promptEl = await until(() => document.querySelector('.distill textarea'), 8000);
    out.distillOpened = Boolean(promptEl);
    out.distillHasSample = (promptEl?.value || '').includes('我慢汁出ちゃってるなの？');
    out.distillHasBase = (promptEl?.value || '').includes('V1');
    click(buttonByText(document.querySelector('.ui-sheet-foot'), '关闭'));
    await sleep(300);

    // ---- ⑥ 批量导入
    click(document.querySelector('[data-sty-import]'));
    const box = await until(() => document.querySelector('[data-sty-import-box]'), 6000);
    setInput(box, 'またね；下次见；回头见\nもう一回言って；再说一次；再说一遍');
    await sleep(200);
    click(buttonByText(document.querySelector('.import-foot'), '导入'));
    await until(() => rows().length === 8, 8000);
    out.afterImport = rows().length;

    // ---- ⑦ 全片收割：先应用 AI 译文，再逐句精修
    const dev = await until(() => window.__kikusubDevApi, 20000);
    if (!dev) return JSON.stringify({ ...out, error: 'devApi 没有挂载' });
    await dev.api.applyTranslation({ lang: 'zh-Hans', texts: ${JSON.stringify(AI_TEXTS)} });
    for (const [index, value] of Object.entries(${JSON.stringify(HUMAN_EDITS)})) {
      await dev.api.patchTranslation('zh-Hans', Number(index), value);
    }
    await dev.reloadTranslations();
    await dev.refreshCues();
    click(sidebar('风格校准'));
    await sleep(500);
    click(document.querySelector('[data-sty-harvest]'));
    const harvest = await until(() => document.querySelector('.harvest .item'), 12000);
    out.harvestCandidates = document.querySelectorAll('.harvest .item').length;
    out.harvestPass = text(document.querySelector('.harvest .pass-bar'));
    // 默认已勾选前 15 条；不要再点第一条（那会把它取消勾选）
    const harvestBtn = [...document.querySelectorAll('.ui-sheet-foot button')].find((el) =>
      (el.textContent || '').includes('批量入库'),
    );
    click(harvestBtn);
    await until(() => !document.querySelector('.harvest'), 12000);
    await sleep(800);
    out.afterHarvest = rows().length;

    // 再改一版（与收割入库的那几条都不同），单句收录才有新的三元组可收
    await dev.api.patchTranslation('zh-Hans', 1, '硬得不行');
    await dev.reloadTranslations();
    await sleep(300);

    // ---- ⑧ 核对台单句「记入风格校准」（有 AI 初译且被改过）
    click(sidebar('核对台'));
    await until(() => document.querySelectorAll('.row').length >= 3, 8000);
    await sleep(600);
    const cueRows = [...document.querySelectorAll('.row')];
    cueRows[1]?.click();
    await sleep(800);
    const captureBtn = document.querySelector('[data-style-capture]');
    out.captureButton = Boolean(captureBtn);
    click(captureBtn);
    const badEl = await until(() => document.querySelector('[data-sty-capture-bad]'), 5000);
    out.captureBad = badEl?.value || '';
    const goodEl = document.querySelector('[data-sty-capture-good]');
    out.captureGood = goodEl?.value || '';
    // 2026-12：勾选原语迁到 CheckBox（button[role=checkbox]），状态读 aria-checked。
    const isOn = (el) =>
      !el ? false : el.type === 'checkbox' ? Boolean(el.checked) : el.getAttribute('aria-checked') === 'true';
    out.captureWriteBackDefault = isOn(document.querySelector('[data-sty-capture-writeback]'));
    const saveBtn = buttonByText(document.querySelector('.ui-sheet-foot'), '收进风格库');
    out.captureSaveDisabled = Boolean(saveBtn?.disabled);
    click(saveBtn);
    await sleep(900);
    out.captureSheetStillOpen = Boolean(document.querySelector('[data-sty-capture-bad]'));
    out.captureToast = text(document.querySelector('.toast'));
    await sleep(500);
    click(sidebar('风格校准'));
    await sleep(800);
    out.afterCapture = rows().length;

    // ---- ⑧b 「没有 AI 初译差异」也能收（W2-4 的核心）：把译文改回 AI 初译，
    // 差异消失 → 旧实现这里按钮整片隐身；新实现常驻一枚小星。
    await dev.api.patchTranslation('zh-Hans', 1, ${JSON.stringify(AI_TEXTS[1])});
    await dev.reloadTranslations();
    click(sidebar('核对台'));
    await sleep(700);
    [...document.querySelectorAll('.row')][1]?.click();
    await sleep(700);
    const starBtn = document.querySelector('[data-style-capture]');
    out.noDiffEntry = Boolean(starBtn);
    out.noDiffIsIcon = Boolean(starBtn?.classList.contains('style-star'));
    click(starBtn);
    const bad2 = await until(() => document.querySelector('[data-sty-capture-bad]'), 5000);
    out.noDiffBad = bad2?.value || '';
    const good2 = document.querySelector('[data-sty-capture-good]');
    out.noDiffGoodEmpty = !(good2?.value || '').trim();
    out.noDiffWriteBack = isOn(document.querySelector('[data-sty-capture-writeback]'));
    setInput(good2, '硬得不得了呀');
    await sleep(200);
    click(document.querySelector('[data-sty-capture-save]'));
    await sleep(1200);
    out.noDiffClosed = !document.querySelector('[data-sty-capture-bad]');
    // 勾了「写回当前句译文轨」：一次 ⌘↵ 同时改译文 + 入库
    out.writeBackApplied = String(dev.app.translations?.['zh-Hans']?.texts?.[1] || '') === '硬得不得了呀';
    click(sidebar('风格校准'));
    await sleep(700);
    out.afterNoDiffCapture = rows().length;

    // ---- ⑨ 翻译页风格分组下拉
    click(sidebar('双语翻译'));
    const pick = await until(() => document.querySelector('[data-style-pick]'), 8000);
    out.stylePicker = Boolean(pick);
    out.styleOptions = pick ? [...pick.options].map((opt) => opt.textContent.trim()) : [];
    if (pick) {
      const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
      setter.call(pick, 'default');
      pick.dispatchEvent(new Event('change', { bubbles: true }));
    }
    await sleep(300);
    out.styleValue = document.querySelector('[data-style-pick]')?.value ?? '';

    // ---- ⑩ 预览本次示范（不写盘、不推进 used_count）
    // 2026-12-14 T4：这枚入口从顶栏裸按钮收进了右上角 `⋯` 菜单，所以先开菜单。
    click(document.querySelector('[aria-label="更多操作"]'));
    await sleep(250);
    click(document.querySelector('[data-style-preview]'));
    const preview = await until(() => document.querySelector('.prev .chip'), 8000);
    out.previewOpened = Boolean(preview);
    out.previewChips = [...document.querySelectorAll('.prev .chip')].map((el) => el.textContent.trim());
    click(buttonByText(document.querySelector('.ui-sheet-foot'), '知道了'));
    await sleep(250);
    out.previewClosed = !document.querySelector('.prev');

    return JSON.stringify(out);
  })()
`;

function prepare() {
  fs.mkdirSync(path.join(BASE, 'data'), { recursive: true });
  fs.mkdirSync(path.join(BASE, 'out'), { recursive: true });
  fs.mkdirSync(OUT, { recursive: true });
  execFileSync('ffmpeg', [
    '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x223344:s=320x180:d=6',
    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', MEDIA,
  ]);
  fs.writeFileSync(STORE, JSON.stringify(STORE_SEED, null, 2));
  fs.writeFileSync(SEED, JSON.stringify({ mediaPath: MEDIA, cues: CUES, devApi: true }, null, 2));
}

function run() {
  prepare();
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1440x880',
    KIKUSUB_SHOT_DELAY: '2600',
    KIKUSUB_OUTPUT_DIR: path.join(BASE, 'out'),
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_STYLE_MEMORY_PATH: STORE,
    KIKUSUB_LEXICON_PATH: path.join(BASE, 'lexicon.json'),
    KIKUSUB_DEV_SEED: SEED,
    KIKUSUB_DEV_EVAL: EVAL,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;
  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const log = path.join(BASE, 'electron.log');
  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', '--user-data-dir=' + path.join(BASE, 'profile'), ...extra, '--screenshot=' + SHOT],
      { cwd: path.join(ROOT, 'desktop'), env, encoding: 'utf8', timeout: 180000 },
    );
  } catch (err) {
    stdout = `${err.stdout || ''}\n${err.stderr || ''}`;
  }
  fs.writeFileSync(log, stdout);
  const line = stdout.split('\n').reverse().find((entry) => entry.includes('[eval]'));
  if (!line) {
    console.error('没有拿到 [eval] 结果，见 ' + log);
    process.exit(1);
  }
  const payload = JSON.parse(line.slice(line.indexOf('[eval]') + 6).trim());
  console.log('payload=' + JSON.stringify(payload));
  if (payload.error) {
    console.error('❌ ' + payload.error, payload);
    process.exit(1);
  }

  const failures = [];
  const expect = (cond, label, actual) => {
    if (!cond) failures.push(`${label}（实际：${JSON.stringify(actual)}）`);
  };
  expect(payload.initialRows === 5, '种子样本条数', payload.initialRows);
  expect(String(payload.statsLine || '').includes('5 条对比样本'), '统计条样本数', payload.statsLine);
  expect(String(payload.statsLine || '').includes('黄金置顶'), '统计条置顶数', payload.statsLine);
  expect(payload.afterQuick === 6, '快速录入 +1', payload.afterQuick);
  expect(payload.newRowFirst, '新样本落在第一行', payload.newRowFirst);
  expect(payload.editOpened, '编辑弹窗可打开', payload.editOpened);
  expect(payload.editPrefill === '来，尝尝', '编辑弹窗预填原文/理想', payload.editPrefill);
  expect(payload.afterEdit === 6, '编辑不新增条目', payload.afterEdit);
  expect(payload.editApplied, '编辑结果落到列表', payload.editApplied);
  expect(String(payload.statsAfterPin || '').includes('4 黄金置顶'), '置顶后黄金 +1', payload.statsAfterPin);
  expect(payload.prefRows === 3, '词偏好新增一行', payload.prefRows);
  expect(payload.distillOpened, '蒸馏弹窗打开', payload.distillOpened);
  expect(payload.distillHasSample, '蒸馏提示词包含样本正文', payload.distillHasSample);
  expect(payload.distillHasBase, '蒸馏提示词带 V1 模板', payload.distillHasBase);
  expect(payload.afterImport === 8, '批量导入 +2', payload.afterImport);
  expect(payload.harvestCandidates >= 1, '收割抽屉出现候选', payload.harvestCandidates);
  expect(String(payload.harvestPass || '').includes('通过率'), '收割抽屉通过率', payload.harvestPass);
  expect(payload.afterHarvest > payload.afterImport, '收割后样本增加', payload.afterHarvest);
  expect(payload.captureButton, '核对台出现「记入风格校准」', payload.captureButton);
  expect(payload.captureBad, '确认条预填 AI 初译', payload.captureBad);
  expect(payload.captureGood, '确认条预填我的终稿', payload.captureGood);
  expect(payload.afterCapture === payload.afterHarvest + 1, '单句收录后样本 +1', payload.afterCapture);
  expect(payload.captureToast === '已记入风格校准库', '单句收录 toast', payload.captureToast);
  expect(payload.captureWriteBackDefault === false, '有差异时默认不写回译文', payload.captureWriteBackDefault);
  expect(payload.noDiffEntry, '没有 AI 初译差异也有入口', payload.noDiffEntry);
  expect(payload.noDiffIsIcon, '无差异时收成小星（不挤爆 348px）', payload.noDiffIsIcon);
  expect(payload.noDiffBad === AI_TEXTS[1], '无差异时把当前译文当反例', payload.noDiffBad);
  expect(payload.noDiffGoodEmpty, '无差异时理想译文留空待填', payload.noDiffGoodEmpty);
  expect(payload.noDiffWriteBack, '无差异时默认勾选写回译文轨', payload.noDiffWriteBack);
  expect(payload.noDiffClosed, '无差异收录后弹窗关闭', payload.noDiffClosed);
  expect(payload.writeBackApplied, '勾选后译文轨同步写回', payload.writeBackApplied);
  expect(
    payload.afterNoDiffCapture === payload.afterCapture + 1,
    '无差异收录后样本 +1',
    payload.afterNoDiffCapture,
  );
  expect(payload.stylePicker, '翻译页有风格分组下拉', payload.stylePicker);
  // 2026-12-13（S-B2）：下拉改成三态——「关闭/自动」一枚哨兵 + 每个分组一枚。
  // 选项数量不再是固定 3，只要「有关闭项 + 至少两个分组」就算齐全。
  expect(
    Array.isArray(payload.styleOptions) && payload.styleOptions.length >= 3,
    '下拉含「关闭 + 两个分组」',
    payload.styleOptions,
  );
  expect(payload.styleValue === 'default', '下拉可切换分组', payload.styleValue);
  expect(payload.previewOpened, '预览弹窗打开', payload.previewOpened);
  expect(
    Array.isArray(payload.previewChips) && payload.previewChips.some((chip) => chip.includes('条示范')),
    '预览给出命中条数',
    payload.previewChips,
  );
  expect(payload.previewClosed, '预览可关闭', payload.previewClosed);

  if (failures.length) {
    console.error('❌ 风格校准库回归失败：');
    for (const failure of failures) console.error('  · ' + failure);
    console.error('截图：' + SHOT);
    process.exit(1);
  }
  console.log('✅ 风格校准库回归全部通过');
  console.log('   截图：' + SHOT);
  console.log('   结果：' + JSON.stringify(payload, null, 2));
}

run();
