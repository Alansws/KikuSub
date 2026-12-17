import assert from 'node:assert/strict';
import test from 'node:test';

import { resolveCanvasWorker } from '../renderer/src/lib/waveformWorkerResolve.ts';

test('resolveCanvasWorker: Worker 构造失败时不调用 transferControlToOffscreen，保留 2D 回退能力', () => {
  let transferCalled = 0;
  const canvas = {
    transferControlToOffscreen() {
      transferCalled += 1;
      return /** @type {OffscreenCanvas} */ ({});
    },
  };

  const result = resolveCanvasWorker(
    canvas,
    () => {
      throw new Error('CSP blocked blob worker');
    },
    true,
  );

  assert.equal(result, null);
  assert.equal(transferCalled, 0, 'Worker 构造失败前绝不能剥离 canvas 主线程 2D 控制权');

  // 二次调用直接命中 fallback 缓存，不再尝试构造 Worker
  let secondCreateCalled = 0;
  const second = resolveCanvasWorker(
    canvas,
    () => {
      secondCreateCalled += 1;
      throw new Error('should not be called');
    },
    true,
  );
  assert.equal(second, null);
  assert.equal(secondCreateCalled, 0);
});

test('resolveCanvasWorker: Worker 构造成功后挂载 onerror 并转移 OffscreenCanvas', () => {
  const events = [];
  const offscreen = /** @type {OffscreenCanvas} */ ({ id: 'offscreen' });
  const canvas = {
    transferControlToOffscreen() {
      events.push('transfer');
      return offscreen;
    },
  };
  const posted = [];
  const worker = {
    onerror: null,
    postMessage(msg, transfer) {
      events.push('postMessage');
      posted.push({ msg, transfer });
    },
  };

  const result = resolveCanvasWorker(
    canvas,
    () => {
      events.push('construct');
      return worker;
    },
    true,
  );

  assert.equal(result, worker);
  assert.deepEqual(events, ['construct', 'transfer', 'postMessage']);
  assert.equal(typeof worker.onerror, 'function');
  assert.deepEqual(posted, [{ msg: { type: 'init', canvas: offscreen }, transfer: [offscreen] }]);
});
