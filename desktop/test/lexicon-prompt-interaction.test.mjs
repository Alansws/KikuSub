import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.resolve(__dirname, '../renderer/src');

function read(rel) {
  return fs.readFileSync(path.join(SRC, rel), 'utf8');
}

test('lexicon store 导出 toggleLexiconDrawer 支持同卡单击开关抽屉', () => {
  const src = read('lib/lexicon.svelte.ts');
  assert.match(
    src,
    /export function toggleLexiconDrawer\(id:\s*string\):\s*void\s*\{\s*lexicon\.drawerId\s*=\s*lexicon\.drawerId\s*===\s*id\s*\?\s*''\s*:\s*id;\s*\}/,
  );
});

test('LexiconCardGrid 单击切换抽屉、双击进入释义行内编辑、高亮打开态且去重朗读按钮', () => {
  const src = read('components/lexicon/LexiconCardGrid.svelte');

  assert.match(src, /toggleLexiconDrawer\(card\.id\)/, '单击卡片必须调用 toggleLexiconDrawer');
  assert.match(src, /ondblclick=\{\(e\)\s*=>\s*handleCardDblClick\(card,\s*e\)\}/, '卡片必须绑定 ondblclick');
  assert.match(src, /function handleCardDblClick[\s\S]*?void startInline\(card\)/, '双击卡片必须进入行内释义编辑');
  assert.match(src, /class:active=\{lexicon\.drawerId === card\.id\}/, '打开抽屉的卡片必须具备 active 高亮态');
  assert.match(src, /\.card:focus\s*\{\s*outline:\s*none;\s*\}/, '卡片鼠标点击不得残留原生焦点外框');
  assert.match(src, /\.card\.active\s*\{[^}]*inset 0 0 0 1\.5px var\(--accent-line\)/, '.card.active 必须使用内嵌 --accent-line 避免越界裁切');
  assert.doesNotMatch(src, /setTimeout\(/, '单击卡片必须 0ms 即时响应，不得用 setTimeout 拖慢抽屉开关');

  // 非遮罩 .meaning 不再是单击触发 startInline 的按钮
  assert.doesNotMatch(
    src,
    /<button[^>]*class="meaning"[^>]*>[\s\S]*?startInline/,
    '非遮罩 .meaning 禁止单击触发 startInline',
  );
  assert.match(src, /<div[\s\S]*?class="meaning"[\s\S]*?双击补充释义/, '非遮罩 .meaning 应为 div 且提示双击补充释义');

  // 卡片内只保留底栏 1 个「朗读词条」按钮，不再在 hover 操作条重复出现
  const speakBtnMatches = src.match(/label="朗读词条"/g) ?? [];
  assert.equal(speakBtnMatches.length, 1, `卡片内只应有 1 个「朗读词条」按钮，实际为 ${speakBtnMatches.length}`);
});

test('PromptView 正文灰框支持双击进入编辑并具备脏状态保护与快捷键', () => {
  const src = read('views/PromptView.svelte');

  assert.match(
    src,
    /<pre[\s\S]*?class="ph-preview"[\s\S]*?ondblclick=\{\(\)\s*=>\s*void startEdit\(true\)\}/,
    '.ph-preview 必须支持双击进入编辑并聚焦正文',
  );
  assert.match(src, /async function startEdit\(focusContent = false\)[\s\S]*?editorEl\?\.focus\(\)/, '双击进入编辑后应聚焦 editorEl');
  assert.match(src, /async function confirmDiscardEdit\(\):\s*Promise<boolean>/, '必须具备未保存修改的放弃确认逻辑');
  assert.match(src, /<svelte:window onkeydown=\{handleWindowKeydown\} \/>/, '必须挂载窗口键盘快捷键监听');
  assert.match(src, /e\.key\.toLowerCase\(\)\s*===\s*'s'[\s\S]*?saveDraft\(\)/, '必须支持 Cmd/Ctrl+S 保存');
  assert.match(src, /e\.key === 'Escape'[\s\S]*?confirmDiscardEdit\(\)/, '必须支持 Esc 退出编辑（脏态先确认）');
});
