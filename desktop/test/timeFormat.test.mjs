import assert from 'node:assert/strict';
import test from 'node:test';
import { formatDuration, parseTimeInput, tc, tcShort } from '../renderer/src/lib/time.ts';

test('tcShort：毫秒进位不会产出四位数毫秒（波形拖选的边界值）', () => {
  // 11.9996s 旧实现会拼成 00:11.1000（floor 得 11、round 得 1000）
  assert.equal(tcShort(11.9996), '00:12.000');
  assert.equal(tcShort(59.9996), '01:00.000');
  assert.equal(tcShort(11.1), '00:11.100');
  assert.equal(tcShort(0), '00:00.000');
  assert.equal(tcShort(-3), '00:00.000');
});

test('tc / tcShort / formatDuration：>= 3600s 规范进位为 H:MM:SS 且支持往返解析', () => {
  assert.equal(tc(11.9996, true), '00:00:12.000');
  assert.equal(tc(3599.9996, true), '01:00:00.000');
  assert.equal(tc(3600, false), '01:00:00');
  assert.equal(tcShort(3599.9996), '1:00:00.000');
  assert.equal(tcShort(3600), '1:00:00.000');
  assert.equal(tcShort(4276.619), '1:11:16.619');
  assert.equal(parseTimeInput(tcShort(4276.619)), 4276.619);
  assert.equal(formatDuration(59.6), '1:00');
  assert.equal(formatDuration(3600), '1:00:00');
  assert.equal(formatDuration(10712), '2:58:32');
});
