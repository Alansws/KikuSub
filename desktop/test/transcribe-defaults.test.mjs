/**
 * S5 行为锁定：转写请求体里的「人声分离」两项，重构前后必须完全一致。
 *
 * 重构前 `lib/api.ts::createTranscribeJob` 读全局 `vocalSeparation` 补默认值。
 * 这条链上有个容易踩空的点：`store.svelte.ts` 有**两处**调用——`startTranscribe()`
 * （整片）与 `transcribeRange()`（核对台重转此句 / 选区），后者当时根本没传这两个字段，
 * 全靠传输层兜底。只改一处 = 选区重转的人声分离静默失效。
 *
 * 所以这里锁的不是「函数返回值好看」，而是 **JSON.stringify 之后的请求体**：
 * 关掉时键必须整个消失（不是 false），打开时必须是 true + 对应 mode。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import { vocalSeparationFields } from '../renderer/src/lib/transcribeDefaults.ts';

const ON = { enabled: true, mode: 'vad_only' };
const ON_ASR = { enabled: true, mode: 'to_asr' };
const OFF = { enabled: false, mode: 'vad_only' };

/** 与 store 里的写法完全一致：默认值展开在前，显式字段在后（显式值赢）。 */
const withFields = (payload, prefs) => ({ ...vocalSeparationFields(prefs), ...payload });

const FULL = {
  media_id: 'm1',
  kind: 'transcribe',
  engine: 'qwen',
  start: null,
  end: null,
  apply: 'replace',
};

const RANGE = {
  media_id: 'm1',
  engine: 'qwen',
  start: 12.5,
  end: 30,
  keep_absolute_timeline: true,
  apply: 'replace_range',
};

test('整片转写 × 全局关闭：请求体里没有 separate_vocals 这个键', () => {
  const body = JSON.parse(JSON.stringify(withFields(FULL, OFF)));
  assert.equal('separate_vocals' in body, false);
  assert.equal(body.separate_mode, 'vad_only');
  assert.deepEqual(body, { ...FULL, separate_mode: 'vad_only' });
});

test('整片转写 × 全局打开：separate_vocals=true，mode 跟随全局', () => {
  const body = JSON.parse(JSON.stringify(withFields(FULL, ON)));
  assert.equal(body.separate_vocals, true);
  assert.equal(body.separate_mode, 'vad_only');
});

test('选区重转 × 全局打开：和整片走同一条规则（这是只改一处会漏掉的那条链）', () => {
  const body = JSON.parse(JSON.stringify(withFields(RANGE, ON)));
  assert.equal(body.separate_vocals, true);
  assert.equal(body.separate_mode, 'vad_only');
  assert.equal(body.start, 12.5);
  assert.equal(body.end, 30);
});

test('选区重转 × 全局关闭：同样不带 separate_vocals', () => {
  const body = JSON.parse(JSON.stringify(withFields(RANGE, OFF)));
  assert.equal('separate_vocals' in body, false);
});

test('高级档 to_asr 原样透传', () => {
  const body = JSON.parse(JSON.stringify(withFields(FULL, ON_ASR)));
  assert.equal(body.separate_mode, 'to_asr');
});

test('调用方显式覆盖优先于全局勾选', () => {
  const off = JSON.parse(
    JSON.stringify(withFields({ ...FULL, separate_vocals: false }, ON)),
  );
  assert.equal(off.separate_vocals, false);

  const on = JSON.parse(
    JSON.stringify(withFields({ ...FULL, separate_vocals: true, separate_mode: 'to_asr' }, OFF)),
  );
  assert.equal(on.separate_vocals, true);
  assert.equal(on.separate_mode, 'to_asr');
});

test('不改动调用方传进来的对象（纯函数）', () => {
  const payload = { ...FULL };
  withFields(payload, ON);
  assert.equal('separate_vocals' in payload, false);
});
