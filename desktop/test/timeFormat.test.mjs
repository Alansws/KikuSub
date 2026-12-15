import assert from 'node:assert/strict';
import test from 'node:test';
import { tcShort } from '../renderer/src/lib/time.ts';

test('tcShort：毫秒进位不会产出四位数毫秒（波形拖选的边界值）', () => {
  // 11.9996s 旧实现会拼成 00:11.1000（floor 得 11、round 得 1000）
  assert.equal(tcShort(11.9996), '00:12.000');
  assert.equal(tcShort(59.9996), '01:00.000');
  assert.equal(tcShort(11.1), '00:11.100');
  assert.equal(tcShort(0), '00:00.000');
  assert.equal(tcShort(-3), '00:00.000');
});
