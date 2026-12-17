/**
 * 词库速查浮层与收录/编辑/导入弹窗之间的状态互斥回归契约。
 *
 * 防止「点击速查词条进入编辑」或「打开收录/导入弹窗」时，
 * `lookupOpen` 未关闭导致 `.lookup-scrim (z-index: 270)` 压住 `ModalSheet (210)`。
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const lexiconSrc = fs.readFileSync(path.join(ROOT, 'renderer/src/lib/lexicon.svelte.ts'), 'utf8');

function extractFunctionBody(source, fnName) {
  const sigRe = new RegExp(`export\\s+(?:async\\s+)?function\\s+${fnName}\\b[\\s\\S]*?\\)\\s*(?::[^{]+)?\\{`);
  const match = sigRe.exec(source);
  assert.ok(match, `missing function ${fnName}`);
  let depth = 1;
  let i = match.index + match[0].length;
  while (i < source.length && depth > 0) {
    const ch = source[i];
    if (ch === '{') depth += 1;
    else if (ch === '}') depth -= 1;
    i += 1;
  }
  assert.equal(depth, 0, `unbalanced braces in ${fnName}`);
  return source.slice(match.index, i);
}

test('打开任何词库 ModalSheet 弹窗时必须显式关闭速查浮层 lookupOpen', () => {
  for (const fnName of [
    'openLexiconEdit',
    'openLexiconCapture',
    'openLexiconNew',
    'openLexiconImport',
  ]) {
    const body = extractFunctionBody(lexiconSrc, fnName);
    assert.match(
      body,
      /lexicon\.lookupOpen\s*=\s*false\s*;/,
      `${fnName} 必须显式设置 lexicon.lookupOpen = false`,
    );
  }
});

test('openLexiconLookup 必须包含对 captureOpen 与 importOpen 的互斥保护', () => {
  const body = extractFunctionBody(lexiconSrc, 'openLexiconLookup');
  assert.match(
    body,
    /if\s*\([^)]*lexicon\.captureOpen[^)]*\)\s*return\s*;/,
    'openLexiconLookup 必须在 lexicon.captureOpen 为真时提前返回',
  );
  assert.match(
    body,
    /if\s*\([^)]*lexicon\.importOpen[^)]*\)\s*return\s*;/,
    'openLexiconLookup 必须在 lexicon.importOpen 为真时提前返回',
  );
});
