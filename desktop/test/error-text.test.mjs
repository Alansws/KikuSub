/**
 * 错误码 → 文案映射（`lib/errorText.ts`）。
 *
 * 钉的是「不再靠中文文本匹配」这件事：只要 `code` 对，服务端改文案也不影响提示。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import { ERROR_TEXT, errorText, isRetryable } from '../renderer/src/lib/errorText.ts';

test('known code maps to its own sentence', () => {
  assert.equal(errorText({ code: 'JOB_BUSY', message: '当前有任务在跑' }), '当前有任务在跑，等它结束再试');
  assert.equal(errorText({ code: 'DISK_FULL', message: '磁盘空间不足：还需要 1.2 GB' }), '磁盘空间不足，清理一下或换个目录');
});

test('hint is appended only when a code is known', () => {
  assert.equal(
    errorText({ code: 'JOB_BUSY', hint: '先取消再试' }),
    '当前有任务在跑，等它结束再试（先取消再试）',
  );
  // 没有 code 时不追加 hint：避免把服务端长句拼两遍
  assert.equal(errorText({ hint: '先取消再试', message: '原始错误' }), '原始错误');
});

test('unknown code falls back to the server message', () => {
  assert.equal(errorText({ code: 'SOMETHING_NEW', message: '服务端新文案' }), '服务端新文案');
});

test('empty input never returns an empty string', () => {
  assert.equal(errorText(null), ERROR_TEXT.UNKNOWN);
  assert.equal(errorText({}), ERROR_TEXT.UNKNOWN);
  assert.equal(errorText(new Error('')), ERROR_TEXT.UNKNOWN);
});

test('retryable honours the server flag first', () => {
  assert.equal(isRetryable({ code: 'JOB_BUSY', retryable: true, status: 409 }), true);
  assert.equal(isRetryable({ code: 'MEDIA_MOVED', retryable: false, status: 409 }), false);
});

test('retryable falls back to status when the flag is absent', () => {
  assert.equal(isRetryable({ status: 0 }), true); // 网络层
  assert.equal(isRetryable({ status: 502 }), true);
  assert.equal(isRetryable({ status: 409 }), false);
});

test('every mapped sentence is non-empty and has no trailing punctuation drift', () => {
  for (const [code, text] of Object.entries(ERROR_TEXT)) {
    assert.ok(text.trim().length > 0, code);
    assert.ok(!text.endsWith('。'), `${code} 文案不要用句号结尾（按钮/提示里会显得重）`);
  }
});
