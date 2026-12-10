/**
 * toast 状态机（`lib/toast.ts`）单测。
 *
 * 这一轮把「导出成功」从常驻结果卡片改成一次性提示 + 可点动作，所以计时、
 * 覆盖、幂等这三件事必须有回归：提示不消失会挡住界面，动作重复执行会导出两次。
 */
import assert from 'node:assert/strict';
import test from 'node:test';

import { createToast, TOAST_ACTION_MS, TOAST_PLAIN_MS } from '../renderer/src/lib/toast.ts';

/** 假计时器：手动推进，不依赖真实时间。 */
function makeClock() {
  let now = 0;
  let seq = 0;
  const pending = new Map();
  return {
    host: { toast: '', toastKind: 'info', toastAction: null },
    setTimer(fn, ms) {
      const id = ++seq;
      pending.set(id, { fn, at: now + ms });
      return id;
    },
    clearTimer(id) {
      if (id !== undefined) pending.delete(id);
    },
    advance(ms) {
      now += ms;
      for (const [id, item] of [...pending]) {
        if (item.at <= now) {
          pending.delete(id);
          item.fn();
        }
      }
    },
    get size() {
      return pending.size;
    },
  };
}

test('普通提示：写入文案与类型，到时自动消失', () => {
  const c = makeClock();
  const t = createToast(c.host, c.setTimer, c.clearTimer);
  t.show('保存成功', 'info');
  assert.equal(c.host.toast, '保存成功');
  assert.equal(c.host.toastKind, 'info');
  assert.equal(c.host.toastAction, null);
  c.advance(TOAST_PLAIN_MS - 1);
  assert.equal(c.host.toast, '保存成功');
  c.advance(2);
  assert.equal(c.host.toast, '');
});

test('带动作的提示：停留更久，动作能执行一次并立刻收掉提示', () => {
  const c = makeClock();
  const t = createToast(c.host, c.setTimer, c.clearTimer);
  let calls = 0;
  t.show('已导出 a.wav', 'info', { label: '在访达中显示', run: () => (calls += 1) });
  assert.equal(c.host.toastAction?.label, '在访达中显示');
  // 动作态停留时间 > 普通提示
  assert.ok(TOAST_ACTION_MS > TOAST_PLAIN_MS);
  c.advance(TOAST_PLAIN_MS + 100);
  assert.equal(c.host.toast, '已导出 a.wav', '带动作时不应该在普通时长就消失');

  t.runAction();
  assert.equal(calls, 1);
  assert.equal(c.host.toast, '');
  assert.equal(c.host.toastAction, null);
  // 再点一次不会重复执行
  t.runAction();
  assert.equal(calls, 1);
});

test('新提示覆盖旧提示：旧计时器被清掉，不会提前收掉新的', () => {
  const c = makeClock();
  const t = createToast(c.host, c.setTimer, c.clearTimer);
  t.show('第一条', 'info');
  c.advance(TOAST_PLAIN_MS - 200);
  t.show('第二条', 'warn');
  assert.equal(c.host.toast, '第二条');
  c.advance(300); // 第一条的到期时刻已过
  assert.equal(c.host.toast, '第二条', '旧计时器不该把新提示抹掉');
  c.advance(TOAST_PLAIN_MS);
  assert.equal(c.host.toast, '');
});

test('错误提示停留更久', () => {
  const c = makeClock();
  const t = createToast(c.host, c.setTimer, c.clearTimer);
  t.show('失败了', 'error');
  c.advance(TOAST_PLAIN_MS + 500);
  assert.equal(c.host.toast, '失败了');
  c.advance(TOAST_ACTION_MS);
  assert.equal(c.host.toast, '');
});

test('文案清洗由注入的 plain 决定（去 emoji / 折叠空白）', () => {
  const c = makeClock();
  const t = createToast(c.host, c.setTimer, c.clearTimer, (m) =>
    String(m).replace(/✅/g, '').replace(/\s{2,}/g, ' ').trim(),
  );
  t.show('✅  导出成功', 'info');
  assert.equal(c.host.toast, '导出成功');
});

test('动作抛错不影响提示收掉（不弹第二条错误）', () => {
  const c = makeClock();
  const t = createToast(c.host, c.setTimer, c.clearTimer);
  t.show('已导出', 'info', {
    label: '在访达中显示',
    run: () => {
      throw new Error('boom');
    },
  });
  assert.doesNotThrow(() => t.runAction());
  assert.equal(c.host.toast, '');
});

test('dispose 清掉在途计时器', () => {
  const c = makeClock();
  const t = createToast(c.host, c.setTimer, c.clearTimer);
  t.show('x', 'info');
  t.dispose();
  assert.equal(c.size, 0);
});
