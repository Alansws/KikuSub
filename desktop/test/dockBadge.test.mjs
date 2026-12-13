/**
 * Dock 双胶囊的文案与几何（纯函数）。
 *
 * 守三件事：1 位小数百分比、`M:SS` / `H:MM` 的剩余时间、暂停态换文案与配色；
 * 以及「没有 DOM 时 composeDockBadge 返回 null」——`node --test` 里不能因为
 * 想画图就崩掉。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  DOCK_CANVAS_SIZE,
  capsuleSpecs,
  composeDockBadge,
  dockBadgePayload,
  dockBadgeSignature,
  dockEtaText,
  dockPercentText,
} from '../renderer/src/lib/dockBadge.ts';

test('百分比固定 1 位小数并夹在 0–100', () => {
  assert.equal(dockPercentText(93.72), '93.7%');
  assert.equal(dockPercentText(0), '0.0%');
  assert.equal(dockPercentText(120), '100.0%');
  assert.equal(dockPercentText(Number.NaN), '0.0%');
});

test('剩余时间：1 小时内 M:SS，超过 1 小时 H:MM，未知 --:--', () => {
  assert.equal(dockEtaText(22), '0:22');
  assert.equal(dockEtaText(725), '12:05');
  assert.equal(dockEtaText(5100), '1:25');
  assert.equal(dockEtaText(null), '--:--');
  assert.equal(dockEtaText(Number.NaN), '--:--');
});

test('payload：进行中双胶囊，暂停只留上胶囊且换文案', () => {
  const running = dockBadgePayload({ percentFloat: 93.72 }, 22);
  assert.deepEqual(running, { percentText: '93.7%', etaText: '0:22', state: 'running' });
  const paused = dockBadgePayload({ percentFloat: 93.72 }, 22, true);
  assert.equal(paused.percentText, '已暂停');
  assert.equal(paused.etaText, '');
  assert.equal(paused.state, 'paused');
});

test('签名只由两行文本与状态决定（同样的数字不重绘）', () => {
  const a = { percentText: '93.7%', etaText: '0:22', state: 'running' };
  assert.equal(dockBadgeSignature(a), dockBadgeSignature({ ...a }));
  assert.notEqual(dockBadgeSignature(a), dockBadgeSignature({ ...a, etaText: '0:21' }));
});

test('胶囊几何：两枚胶囊在图标下半部、互不重叠', () => {
  const specs = capsuleSpecs({ percentText: '93.7%', etaText: '0:22', state: 'running' });
  assert.equal(specs.length, 2);
  const [top, bottom] = specs;
  assert.ok(top.top >= DOCK_CANVAS_SIZE * 0.4);
  assert.ok(bottom.top > top.top + top.height);
  assert.ok(bottom.top + bottom.height <= DOCK_CANVAS_SIZE);
  // 暂停态换成琥珀色，仍保两枚胶囊的位置
  const paused = capsuleSpecs({ percentText: '已暂停', etaText: '', state: 'paused' });
  assert.equal(paused.length, 1, '暂停时没有剩余时间胶囊');
});

test('没有 DOM 时 composeDockBadge 返回 null（不抛异常）', () => {
  assert.equal(composeDockBadge(null, { percentText: '1.0%', etaText: '0:01', state: 'running' }), null);
});
