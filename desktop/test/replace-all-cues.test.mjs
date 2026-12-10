import assert from 'node:assert/strict';
import test from 'node:test';

import { cuesWithIds } from '../renderer/src/lib/replaceAllCues.ts';

/**
 * 整表提交必须搬运 `cue.id`（BUG-1 的前端一半）。
 *
 * id 由（起止时间 + 文本）算出，改完文本重新构造对象就换号，而疑难句标记按 id 跟随，
 * 所以「少写一个 id 字段」的代价是清一次标点静默丢一批标记。这条用例就是那道闸门。
 */

const CUES = [
  { start: 0, end: 1, text: 'あっ、すごい', id: 'cue_a' },
  { start: 1, end: 2, text: 'そうだね', id: 'cue_b' },
];

test('cuesWithIds 保留每条 cue.id', () => {
  const payload = cuesWithIds(CUES, ['すごい', 'そうだね']);
  assert.deepEqual(
    payload.map((cue) => cue.id),
    ['cue_a', 'cue_b'],
  );
});

test('cuesWithIds 用新文本，时间码原样搬', () => {
  const payload = cuesWithIds(CUES, ['すごい', 'そうだね']);
  assert.equal(payload[0].text, 'すごい');
  assert.equal(payload[0].start, 0);
  assert.equal(payload[1].end, 2);
});

test('cuesWithIds 遇到缺文本的位置回填原文，不发错位数组', () => {
  const payload = cuesWithIds(CUES, ['すごい']);
  assert.equal(payload[0].text, 'すごい');
  assert.equal(payload[1].text, 'そうだね');
});

test('cuesWithIds 把旧工程缺省的 id 收敛成空串（= 请服务端补号）', () => {
  const payload = cuesWithIds([{ start: 0, end: 1, text: '一' }], ['一']);
  assert.equal(payload[0].id, '');
});
