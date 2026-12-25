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
    const sidebar = (label) => {
      if (label === '风格校准' || label === '译文风格') {
        const btn = document.querySelector('.sb-item[data-sb-view="style"]');
        if (btn) {
          btn.click();
          const styleTab = [...document.querySelectorAll('.rh-tab')].find((el) =>
            (el.textContent || '').includes('译文风格'),
          );
          if (styleTab) return styleTab;
        }
        return btn;
      }
      return [...document.querySelectorAll('.sb-item')].find((el) =>
        (el.getAttribute('aria-label') || '').startsWith(label),
      );
    };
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

    // ---- ② 快速录入（默认折叠为「记一条对比」入口，先展开再填三列）
    if (!document.querySelector('.sty-page .quick')) {
      click(document.querySelector('[data-sty-quick-toggle]'));
      await until(() => document.querySelector('.sty-page .quick'), 3000);
      await sleep(150);
    }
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

    // ---- ⑤ 蒸馏（2026-12-14：两步闭环）
    // 「挖出规律」已按用户要求移除，这里顺手断言它不再出现（防回归复活）。
    out.mineButtonGone = !document.querySelector('[data-sty-mine]');
    click(document.querySelector('[data-sty-distill]'));
    // 弹窗一打开就渲染 textarea（此时还在打包，value 是空的）：要等**有内容**才算就绪。
    const promptEl = await until(() => {
      const el = document.querySelector('.distill textarea');
      return el && el.value ? el : null;
    }, 12000);
    out.distillOpened = Boolean(promptEl);
    out.distillHasSample = (promptEl?.value || '').includes('我慢汁出ちゃってるなの？');
    out.distillHasBase = (promptEl?.value || '').includes('V1');
    // 顶部统计行：全量打包（样本数 / 词偏好数 / 字符数）
    out.distillStat = text(document.querySelector('[data-sty-distill-stat]'));
    out.distillHasScope = Boolean(document.querySelector('[data-sty-distill-profile]'));
    out.distillHasTemplatePick = Boolean(document.querySelector('[data-sty-distill-template]'));

    // 从提示词里切出「V1 基准正文」，再当成外部 AI 的回复粘回去：
    // 这样占位符天然齐全，能一路走到「另存为新翻译模板并启用」。
    const promptVal = promptEl?.value || '';
    const v1At = promptVal.indexOf('【当前的翻译提示词 V1】');
    const afterV1 = v1At >= 0 ? promptVal.slice(v1At + '【当前的翻译提示词 V1】'.length) : '';
    // V1 正文到下一个方括号小节为止（后面紧跟词偏好与对比样本）。
    const cutAt = afterV1.search(/\n\n【/);
    const baseBody = (cutAt >= 0 ? afterV1.slice(0, cutAt) : afterV1).trim();
    out.baseHasSrt = baseBody.includes('{{SRT}}');
    const nextBody = baseBody + '\n\n补充规则：句尾不要用「啦」，生理词一律直译。';

    click(document.querySelector('[data-sty-distill-reply-toggle]'));
    const replyBox = await until(() => document.querySelector('[data-sty-distill-reply]'), 4000);
    out.replyOpened = Boolean(replyBox);
    // 用波浪号围栏而不是反引号：这段 EVAL 本身写在模板字符串里，反引号会截断它。
    setInput(
      replyBox,
      '好的，下面是提炼结果。\n\n=== 风格规则摘要 ===\n1. 我慢汁 → 前列腺液\n2. 句尾不要用「啦」\n\n' +
        '=== 新版翻译提示词全文 ===\n~~~markdown\n' +
        nextBody +
        '\n~~~\n\n上面这版已经融入规则，直接用即可。',
    );
    await sleep(150);
    click(document.querySelector('[data-sty-distill-extract]'));
    const finalBox = await until(() => document.querySelector('[data-sty-distill-final]'), 4000);
    out.extractedContent = finalBox?.value || '';
    out.extractedNoFence = !out.extractedContent.includes(String.fromCharCode(96, 96, 96));
    out.extractedNoChatter = !out.extractedContent.includes('好的，下面是提炼结果');
    out.extractedKeepsSrt = out.extractedContent.includes('{{SRT}}');
    out.suggestedName = document.querySelector('[data-sty-distill-name]')?.value || '';
    out.missingWarned = Boolean(document.querySelector('[data-sty-distill-missing]'));
    click(document.querySelector('[data-sty-distill-save-new]'));
    await until(() => !document.querySelector('[data-sty-distill-final]'), 10000);
    out.distillClosedAfterSave = !document.querySelector('[data-sty-distill-final]');
    const promptsAfter = (await until(() => window.__kikusubDevApi, 20000))
      ? await window.__kikusubDevApi.api.getPrompts()
      : { templates: [], selected: '' };
    const createdTemplate = (promptsAfter.templates || []).find(
      (row) => row.name === out.suggestedName && row.category === 'translate',
    );
    out.templateCreated = Boolean(createdTemplate);
    out.templateEnabled = Boolean(createdTemplate) && promptsAfter.selected === createdTemplate.id;
    out.templateHasBody = Boolean(createdTemplate) && createdTemplate.content.includes('{{SRT}}');
    if (document.querySelector('.distill')) {
      click(buttonByText(document.querySelector('.ui-sheet-foot'), '关闭'));
      await sleep(300);
    }

    // ---- ⑥ 批量导入（低频入口收进页头「⋯」菜单）
    click(document.querySelector('[data-sty-more]'));
    await sleep(200);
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
    const saveBtn = buttonByText(document.querySelector('.ui-sheet-foot'), '记入风格库');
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
    // 2026-12-18：移除 ⋯ 溢出菜单后，预览按钮直接紧贴风格校准下拉右侧。
    click(document.querySelector('[data-style-preview]'));
    const preview = await until(() => document.querySelector('.prev .chip'), 8000);
    out.previewOpened = Boolean(preview);
    out.previewChips = [...document.querySelectorAll('.prev .chip')].map((el) => el.textContent.trim());
    click(buttonByText(document.querySelector('.ui-sheet-foot'), '知道了'));
    await sleep(250);
    out.previewClosed = !document.querySelector('.prev');

    // ---- ②c 新建分组：回车 / 失焦 / Escape 各只产生一个（或零个）
    // 老实现那个输入框同时绑了 onkeydown(Enter) 与 onblur，且没有防重入：
    // 回车提交时输入框被卸载 → 触发 blur → 再发一次 POST，磁盘上就多出一个同名分组。
    click(sidebar('风格校准'));
    await sleep(700);
    const groupCount = () =>
      document.querySelectorAll('.profile-bar .ui-seg [role="tab"]').length;
    const groupNames = () =>
      [...document.querySelectorAll('.profile-bar .ui-seg [role="tab"]')].map((el) =>
        (el.textContent || '').trim(),
      );
    out.groupsBefore = groupCount();

    // ① 回车
    click(document.querySelector('.profile-add'));
    let box2 = await until(() => document.querySelector('.profile-new'), 4000);
    setInput(box2, '回车分组');
    await sleep(120);
    box2?.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }),
    );
    await sleep(1200);
    out.afterEnterGroups = groupCount();
    out.enterGroupCount = groupNames().filter((name) => name === '回车分组').length;

    // ② 失焦
    click(document.querySelector('.profile-add'));
    box2 = await until(() => document.querySelector('.profile-new'), 4000);
    setInput(box2, '失焦分组');
    await sleep(120);
    box2?.dispatchEvent(new FocusEvent('blur', { bubbles: false }));
    await sleep(1200);
    out.afterBlurGroups = groupCount();
    out.blurGroupCount = groupNames().filter((name) => name === '失焦分组').length;

    // ③ Escape：一个都不该建
    click(document.querySelector('.profile-add'));
    box2 = await until(() => document.querySelector('.profile-new'), 4000);
    setInput(box2, '取消分组');
    await sleep(120);
    box2?.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }),
    );
    await sleep(1000);
    out.afterEscapeGroups = groupCount();
    out.escapeGroupCount = groupNames().filter((name) => name === '取消分组').length;
    out.escapeInputGone = !document.querySelector('.profile-new');

    // 切回「通用默认」：后面的蒸馏 / 导入都假设当前分组是它。
    click(
      [...document.querySelectorAll('.profile-bar .ui-seg [role="tab"]')].find(
        (el) => (el.textContent || '').trim() === '通用默认',
      ),
    );
    await sleep(800);
    out.activeBackToDefault = Boolean(
      [...document.querySelectorAll('.profile-bar .ui-seg [role="tab"]')].find(
        (el) =>
          (el.textContent || '').trim() === '通用默认' &&
          (el.getAttribute('aria-selected') === 'true' || el.classList.contains('on')),
      ),
    );

    // ---- ⑪ 核对台单句收录：目标分组可选，保存后自动停在该分组
    await dev.api.patchTranslation('zh-Hans', 1, '硬邦邦的');
    await dev.reloadTranslations();
    click(sidebar('核对台'));
    await until(() => document.querySelectorAll('.row').length >= 3, 8000);
    await sleep(600);
    [...document.querySelectorAll('.row')][1]?.click();
    await sleep(700);
    click(document.querySelector('[data-style-capture]'));
    const capProf = await until(() => document.querySelector('[data-sty-capture-profile]'), 5000);
    out.captureProfileControl = Boolean(capProf);
    if (capProf) {
      const selSetter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
      selSetter.call(capProf, 'pf_adul');
      capProf.dispatchEvent(new Event('change', { bubbles: true }));
    }
    await sleep(200);
    click(document.querySelector('[data-sty-capture-save]'));
    const capToast = await until(() => {
      const t = text(document.querySelector('.toast'));
      return t && t.includes('成人互动') ? t : null;
    }, 6000);
    out.captureToAdultToast = capToast || text(document.querySelector('.toast'));
    click(sidebar('风格校准'));
    await sleep(900);
    const activeTab = () =>
      [...document.querySelectorAll('.profile-bar .ui-seg [role="tab"]')].find(
        (el) => el.getAttribute('aria-selected') === 'true' || el.classList.contains('on'),
      );
    out.captureActiveName = text(activeTab());
    out.captureAdultRows = rows().length;
    out.captureAdultHasNew = [...rows()].some((row) =>
      (row.textContent || '').includes('硬邦邦的'),
    );

    // ---- ⑫ 整行点击选中 + 批量「复制（原组保留）」/「移动（原组移除）」
    const tabByName = (name) =>
      [...document.querySelectorAll('.profile-bar .ui-seg [role="tab"]')].find(
        (el) => (el.textContent || '').trim() === name,
      );
    click(tabByName('通用默认'));
    await sleep(800);
    const defaultBefore = rows().length;
    out.batchDefaultBefore = defaultBefore;
    const adultCount = async () => {
      click(tabByName('成人互动'));
      await sleep(700);
      const n = rows().length;
      click(tabByName('通用默认'));
      await sleep(700);
      return n;
    };
    const adultBefore = await adultCount();
    out.batchAdultBefore = adultBefore;

    // 整行点击（点行体而非 16px 勾选框）
    rows()[0]?.querySelector('.cell.jp')?.click();
    await sleep(300);
    out.rowClickSelected = Boolean(document.querySelector('[data-sty-bulk]'));
    click(document.querySelector('[data-sty-bulk-move-trigger]'));
    const copyPanel = await until(
      () => document.querySelector('.sty-move-pop [data-sty-transfer-mode]'),
      4000,
    );
    out.bulkMovePanel = Boolean(copyPanel);
    const copyTab = [...(copyPanel || document).querySelectorAll('[role="tab"]')].find((el) =>
      (el.textContent || '').includes('复制'),
    );
    click(copyTab);
    await sleep(200);
    click(document.querySelector('.sty-move-pop [data-sty-move-option="pf_adul"]'));
    const copyToast = await until(() => {
      const t = text(document.querySelector('.toast'));
      return t && t.includes('已复制') ? t : null;
    }, 6000);
    out.bulkCopyToast = copyToast || text(document.querySelector('.toast'));
    out.batchDefaultAfterCopy = rows().length;
    const adultAfterCopy = await adultCount();
    out.batchAdultAfterCopy = adultAfterCopy;

    // 再整行勾选另一条（避开刚复制过的那条）→ 移动（原组移除）
    rows()[1]?.querySelector('.cell.jp')?.click();
    await sleep(300);
    click(document.querySelector('[data-sty-bulk-move-trigger]'));
    const movePanel = await until(
      () => document.querySelector('.sty-move-pop [data-sty-transfer-mode]'),
      4000,
    );
    const moveTab = [...(movePanel || document).querySelectorAll('[role="tab"]')].find((el) =>
      (el.textContent || '').includes('移动'),
    );
    click(moveTab);
    await sleep(200);
    click(document.querySelector('.sty-move-pop [data-sty-move-option="pf_adul"]'));
    const moveToast = await until(() => {
      const t = text(document.querySelector('.toast'));
      return t && t.includes('已移动') ? t : null;
    }, 6000);
    out.bulkMoveToast = moveToast || text(document.querySelector('.toast'));
    await until(() => rows().length === defaultBefore - 1, 6000);
    out.batchDefaultAfterMove = rows().length;
    out.batchStillDefault = text(activeTab()) === '通用默认';
    const adultAfterMove = await adultCount();
    out.batchAdultAfterMove = adultAfterMove;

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
  // 2026-12-14 T3：回车 / 失焦 / Escape 三种提交路径
  expect(
    payload.enterGroupCount === 1 && payload.afterEnterGroups === payload.groupsBefore + 1,
    '回车只新建 1 个分组',
    { count: payload.enterGroupCount, groups: payload.afterEnterGroups, before: payload.groupsBefore },
  );
  expect(
    payload.blurGroupCount === 1 && payload.afterBlurGroups === payload.groupsBefore + 2,
    '失焦只新建 1 个分组',
    { count: payload.blurGroupCount, groups: payload.afterBlurGroups },
  );
  expect(
    payload.escapeGroupCount === 0 && payload.afterEscapeGroups === payload.groupsBefore + 2,
    'Escape 不建分组',
    { count: payload.escapeGroupCount, groups: payload.afterEscapeGroups },
  );
  expect(payload.escapeInputGone, 'Escape 关闭输入框', payload.escapeInputGone);
  expect(String(payload.statsAfterPin || '').includes('4 黄金置顶'), '置顶后黄金 +1', payload.statsAfterPin);
  expect(payload.prefRows === 3, '词偏好新增一行', payload.prefRows);
  // 2026-12-14：用户不需要「挖出规律」，入口必须真的没了
  expect(payload.mineButtonGone, '「挖出规律」按钮已移除', payload.mineButtonGone);
  expect(payload.distillOpened, '蒸馏弹窗打开', payload.distillOpened);
  expect(payload.distillHasSample, '蒸馏提示词包含样本正文', payload.distillHasSample);
  expect(payload.distillHasBase, '蒸馏提示词带 V1 模板', payload.distillHasBase);
  expect(
    String(payload.distillStat || '').includes('条对比样本') &&
      String(payload.distillStat || '').includes('条词偏好') &&
      String(payload.distillStat || '').includes('字符'),
    '统计行给出样本 / 词偏好 / 字符数',
    payload.distillStat,
  );
  expect(payload.distillHasScope, '弹窗可选风格分组', payload.distillHasScope);
  expect(payload.distillHasTemplatePick, '弹窗可选基准模板', payload.distillHasTemplatePick);
  expect(payload.baseHasSrt, 'V1 基准正文带 {{SRT}}', payload.baseHasSrt);
  expect(payload.replyOpened, '粘贴框可展开', payload.replyOpened);
  expect(payload.extractedNoFence, '自动提取剥掉了代码围栏', payload.extractedContent);
  expect(payload.extractedNoChatter, '自动提取去掉了开场客套话', payload.extractedContent);
  expect(payload.extractedKeepsSrt, '提取后 {{SRT}} 仍在', payload.extractedContent);
  expect(
    String(payload.suggestedName || '').includes('V2'),
    '新模板名自动带版本号',
    payload.suggestedName,
  );
  expect(payload.missingWarned === false, '占位符齐全时不报警', payload.missingWarned);
  expect(payload.distillClosedAfterSave, '另存后弹窗关闭', payload.distillClosedAfterSave);
  expect(payload.templateCreated, '新翻译模板已落库', payload.suggestedName);
  expect(payload.templateEnabled, '新模板已启用为当前翻译模板', payload.templateEnabled);
  expect(payload.templateHasBody, '新模板正文保留 {{SRT}}', payload.templateHasBody);
  expect(payload.afterImport === 8, '批量导入 +2', payload.afterImport);
  expect(payload.harvestCandidates >= 1, '收割抽屉出现候选', payload.harvestCandidates);
  expect(String(payload.harvestPass || '').includes('通过率'), '收割抽屉通过率', payload.harvestPass);
  expect(payload.afterHarvest > payload.afterImport, '收割后样本增加', payload.afterHarvest);
  expect(payload.captureButton, '核对台出现「记入风格校准」', payload.captureButton);
  expect(payload.captureBad, '确认条预填 AI 初译', payload.captureBad);
  expect(payload.captureGood, '确认条预填我的终稿', payload.captureGood);
  expect(payload.afterCapture === payload.afterHarvest + 1, '单句收录后样本 +1', payload.afterCapture);
  expect(payload.captureToast === '已记入风格库', '单句收录 toast', payload.captureToast);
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
  // 2026-12-16：单句收录选目标分组 + 批量移动/复制语义
  expect(payload.captureProfileControl, '单句收录弹窗有目标分组下拉', payload.captureProfileControl);
  expect(
    String(payload.captureToAdultToast || '').includes('成人互动'),
    '单句收录到非默认分组的 toast 带分组名',
    payload.captureToAdultToast,
  );
  expect(payload.captureActiveName === '成人互动', '保存后自动停在目标分组', payload.captureActiveName);
  expect(payload.captureAdultHasNew, '单句已落入目标分组', payload.captureAdultHasNew);
  expect(payload.rowClickSelected, '点击行体即可勾选', payload.rowClickSelected);
  expect(payload.bulkMovePanel, '批量条有移动/复制弹层', payload.bulkMovePanel);
  expect(
    String(payload.bulkCopyToast || '').includes('原分组已保留'),
    '复制语义提示原组保留',
    payload.bulkCopyToast,
  );
  expect(
    payload.batchDefaultAfterCopy === payload.batchDefaultBefore &&
      payload.batchAdultAfterCopy === payload.batchAdultBefore + 1,
    '复制后原组条数不变、目标 +1',
    { d: payload.batchDefaultAfterCopy, a: payload.batchAdultAfterCopy, before: payload.batchDefaultBefore },
  );
  expect(
    String(payload.bulkMoveToast || '').includes('原分组已移除'),
    '移动语义提示原组移除',
    payload.bulkMoveToast,
  );
  expect(
    payload.batchDefaultAfterMove === payload.batchDefaultBefore - 1 &&
      payload.batchStillDefault &&
      payload.batchAdultAfterMove === payload.batchAdultAfterCopy + 1,
    '移动后原组 -1、目标 +1 且视图留在原分组',
    {
      d: payload.batchDefaultAfterMove,
      a: payload.batchAdultAfterMove,
      still: payload.batchStillDefault,
    },
  );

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
