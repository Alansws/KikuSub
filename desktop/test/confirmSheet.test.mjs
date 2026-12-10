import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import {
  createConfirmSheetQueue,
  normalizeConfirmRequest,
} from '../renderer/src/lib/confirmSheetQueue.ts';

const SRC = path.join(import.meta.dirname, '..', 'renderer', 'src');

function walk(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    return entry.isDirectory() ? walk(full) : [full];
  });
}

test('确认框串行展示，不丢后来请求', async () => {
  const queue = createConfirmSheetQueue();
  const results = [];
  let resolveFirst;
  let resolveSecond;
  const first = new Promise((resolve) => { resolveFirst = resolve; });
  const second = new Promise((resolve) => { resolveSecond = resolve; });
  queue.ask({ message: '第一条', resolve: resolveFirst, promise: first });
  queue.ask({ message: '第二条', resolve: resolveSecond, promise: second });
  first.then((ok) => results.push(['first', ok]));
  second.then((ok) => results.push(['second', ok]));
  assert.equal(queue.take().message, '第一条');
  assert.equal(queue.size, 2);
  assert.equal(queue.take().message, '第一条');
  assert.equal(queue.confirm(), true);
  // 当前已结算但下一条尚未 take：这次确认不能误结算下一条。
  assert.equal(queue.confirm(), false, '结算后无 active 时必须幂等');
  assert.equal(queue.take().message, '第二条');
  assert.equal(queue.cancel(), true);
  assert.equal(queue.cancel(), false);
  assert.equal(queue.take(), null);
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(results, [['first', true], ['second', false]]);
});

test('宿主卸载时全部待确认请求以 false 结算，不永久挂起', async () => {
  const queue = createConfirmSheetQueue();
  const results = [];
  for (const message of ['当前', '排队 1', '排队 2']) {
    let resolve;
    const promise = new Promise((done) => { resolve = done; });
    queue.ask({ message, resolve, promise });
    promise.then((ok) => results.push(ok));
  }
  queue.take();
  assert.equal(queue.settleAllCancelled(), 3);
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(results, [false, false, false]);
  assert.equal(queue.size, 0);
});

test('全部卸载结算（无 take 的情况）', async () => {
  const queue = createConfirmSheetQueue();
  const results = [];
  for (const message of ['a', 'b']) {
    let resolve;
    const promise = new Promise((done) => { resolve = done; });
    queue.ask({ message, resolve, promise });
    promise.then((ok) => results.push(ok));
  }
  assert.equal(queue.settleAllCancelled(), 2);
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(results, [false, false]);
  assert.equal(queue.size, 0);
});

test('默认标题/按钮与 destructive 归一化', () => {
  assert.deepEqual(
    normalizeConfirmRequest({ message: '继续？', resolve() {} }),
    { title: '确认操作', message: '继续？', confirmLabel: '确定', destructive: false },
  );
  assert.deepEqual(
    normalizeConfirmRequest({
      title: '  删除字幕  ', message: '不能撤回', confirmLabel: ' 删除 ', destructive: true, resolve() {},
    }),
    { title: '删除字幕', message: '不能撤回', confirmLabel: '删除', destructive: true },
  );
});

test('renderer 内 window.confirm 彻底清零（含注释）', () => {
  const offenders = walk(SRC)
    .filter((file) => /\.(?:svelte|ts|js)$/.test(file))
    .filter((file) => fs.readFileSync(file, 'utf8').includes('window.confirm'));
  assert.deepEqual(offenders.map((file) => path.relative(SRC, file)), []);
});

test('迁移入口保留 await，确认宿主复用 ModalSheet 且独立挂载', () => {
  const host = fs.readFileSync(path.join(SRC, 'components/ConfirmSheetHost.svelte'), 'utf8');
  assert.match(host, /<ModalSheet/, '必须复用现有 ModalSheet');
  assert.match(host, /variant=\{pending\?\.destructive \? 'destructive' : 'primary'\}/);
  assert.match(host, /onclose=\{cancel\}/, 'Esc / 关闭 / 遮罩统一返回 false');
  assert.match(host, /event\.key === 'Enter'/, 'Enter 确认');
  assert.match(host, /confirmButton\?\.contains\(target\)/, 'Enter 不得绕过取消按钮的键盘语义');
  const main = fs.readFileSync(path.join(SRC, 'main.ts'), 'utf8');
  assert.match(main, /mount\(ConfirmSheetHost/, '宿主独立挂载，不碰 App.svelte');
});
