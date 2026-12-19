import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  createEmptyProposalSnapshot,
  reconcileProposalSnapshot,
} from '../renderer/src/lib/proposalWatchState.ts';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('冷启动首轮建立基线时不误报已有历史提案', () => {
  const initial = createEmptyProposalSnapshot();
  const res = reconcileProposalSnapshot(initial, 'EP01', [
    { kind: 'translate', lang: 'zh-Hans', mtime: 1700000001.1, mtime_ns: 1700000001100000000 },
  ]);
  assert.equal(res.mediaSwitched, false);
  assert.deepEqual(res.changed, []);
  assert.equal(res.next.mediaStem, 'EP01');
});

test('无媒体冷启动后打开带历史提案的早期工程时静默重建基线，绝不弹外部 Agent 提示', () => {
  const step0 = reconcileProposalSnapshot(createEmptyProposalSnapshot(), '', []);
  assert.deepEqual(step0.changed, []);

  // 打开早期工程：磁盘上本来就留着旧的翻译/润色提案
  const step1 = reconcileProposalSnapshot(step0.next, 'GVH-710_restored', [
    { kind: 'translate', lang: 'zh-Hans', mtime: 1700000010.2, mtime_ns: 1700000010200000000 },
    { kind: 'polish', lang: '', mtime: 1700000005.0, mtime_ns: 1700000005000000000 },
  ]);
  assert.equal(step1.mediaSwitched, true);
  assert.deepEqual(step1.changed, []);
  assert.equal(step1.next.mediaStem, 'GVH-710_restored');

  // 后续轮询无变化时继续保持静默
  const step2 = reconcileProposalSnapshot(step1.next, 'GVH-710_restored', [
    { kind: 'translate', lang: 'zh-Hans', mtime: 1700000010.2, mtime_ns: 1700000010200000000 },
    { kind: 'polish', lang: '', mtime: 1700000005.0, mtime_ns: 1700000005000000000 },
  ]);
  assert.equal(step2.mediaSwitched, false);
  assert.deepEqual(step2.changed, []);
});

test('工程 A 切换到工程 B 时不把工程 B 磁盘已有提案误判为外部 Agent 新提交', () => {
  const a = reconcileProposalSnapshot(createEmptyProposalSnapshot(), 'ProjectA', []);
  const b = reconcileProposalSnapshot(a.next, 'ProjectB', [
    { kind: 'reshape', lang: '', mtime: 1700000099.5, mtime_ns: 1700000099500000000 },
  ]);
  assert.equal(b.mediaSwitched, true);
  assert.deepEqual(b.changed, []);
  assert.equal(b.next.mediaStem, 'ProjectB');
});

test('同一工程下真正新增或更新提案时正常上报变更，删除不报、重新出现再报', () => {
  const base = reconcileProposalSnapshot(createEmptyProposalSnapshot(), 'EP02', [
    { kind: 'polish', lang: '', mtime: 100.0, mtime_ns: 100_000_000_000 },
  ]);

  // 外部 Agent 更新了润色提案并新增翻译提案
  const updated = reconcileProposalSnapshot(base.next, 'EP02', [
    { kind: 'polish', lang: '', mtime: 101.0, mtime_ns: 101_000_000_000 },
    { kind: 'translate', lang: 'zh-Hans', mtime: 102.0, mtime_ns: 102_000_000_000 },
  ]);
  assert.equal(updated.mediaSwitched, false);
  assert.deepEqual(
    updated.changed.map((x) => `${x.kind}:${x.lang}`),
    ['polish:', 'translate:zh-Hans'],
  );

  // 删除翻译提案：不触发提示
  const removed = reconcileProposalSnapshot(updated.next, 'EP02', [
    { kind: 'polish', lang: '', mtime: 101.0, mtime_ns: 101_000_000_000 },
  ]);
  assert.equal(removed.mediaSwitched, false);
  assert.deepEqual(removed.changed, []);

  // 重新出现翻译提案：正常触发
  const recreated = reconcileProposalSnapshot(removed.next, 'EP02', [
    { kind: 'polish', lang: '', mtime: 101.0, mtime_ns: 101_000_000_000 },
    { kind: 'translate', lang: 'zh-Hans', mtime: 103.0, mtime_ns: 103_000_000_000 },
  ]);
  assert.equal(recreated.mediaSwitched, false);
  assert.deepEqual(
    recreated.changed.map((x) => `${x.kind}:${x.lang}`),
    ['translate:zh-Hans'],
  );
});

test('externalProposals.svelte.ts 与 App.svelte 正确接入 media_stem 切换与内核断开重置', () => {
  const watcherSrc = fs.readFileSync(
    path.join(__dirname, '..', 'renderer', 'src', 'lib', 'externalProposals.svelte.ts'),
    'utf8',
  );
  assert.match(watcherSrc, /reconcileProposalSnapshot\(snapshot,\s*mediaStem,\s*items\)/);
  assert.match(watcherSrc, /watchRevision\(payload\.media_stem \|\| '',\s*payload\.items \|\| \[\]\)/);
  assert.match(watcherSrc, /if \(mediaSwitched\)[\s\S]*externalProposals\.reshape = null/);

  const appSrc = fs.readFileSync(
    path.join(__dirname, '..', 'renderer', 'src', 'App.svelte'),
    'utf8',
  );
  assert.match(appSrc, /onSidecarDown\(\(\) => \{[\s\S]*resetProposalWatcher\(\);/);
});
