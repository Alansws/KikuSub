import assert from 'node:assert/strict';
import test from 'node:test';

import {
  computeGroupState,
  describeDerivedRule,
  fileStatusBadge,
  initDeleteMap,
  keepPathsFromDeleteMap,
  resetGroupToRecommended,
  toggleGroupDelete,
  toggleItemDelete,
} from '../renderer/src/lib/quitCleanupState.ts';

const SAMPLE_FILES = [
  {
    path: '/out/ep01_00m00s-00m10s.srt',
    name: 'ep01_00m00s-00m10s.srt',
    kind: 'fragment',
    size: 100,
    mtime: 1,
    mediaStem: 'ep01',
    superseded: true,
    defaultKeep: false,
  },
  {
    path: '/out/ep02_00m00s-00m10s.srt',
    name: 'ep02_00m00s-00m10s.srt',
    kind: 'fragment',
    size: 200,
    mtime: 2,
    mediaStem: 'ep02',
    superseded: false,
    defaultKeep: true,
  },
  {
    path: '/out/web_proxies/ep01_1_preview.mp4',
    name: 'ep01_1_preview.mp4',
    kind: 'proxy',
    size: 1000,
    mtime: 3,
    mediaStem: 'ep01',
    current: true,
    defaultKeep: true,
  },
  {
    path: '/out/web_proxies/ep02_2_preview.mp4',
    name: 'ep02_2_preview.mp4',
    kind: 'proxy',
    size: 2000,
    mtime: 4,
    mediaStem: 'ep02',
    current: false,
    defaultKeep: false,
  },
  {
    path: '/out/web_proxies/ep03_3_preview.part.mp4',
    name: 'ep03_3_preview.part.mp4',
    kind: 'proxy',
    size: 500,
    mtime: 5,
    mediaStem: 'ep03',
    current: false,
    orphanPart: true,
    defaultKeep: false,
  },
];

test('initDeleteMap 与 keepPathsFromDeleteMap：勾选即清理', () => {
  const map = initDeleteMap(SAMPLE_FILES);
  assert.equal(map['/out/ep01_00m00s-00m10s.srt'], true);
  assert.equal(map['/out/ep02_00m00s-00m10s.srt'], false);
  assert.equal(map['/out/web_proxies/ep01_1_preview.mp4'], false);
  assert.equal(map['/out/web_proxies/ep02_2_preview.mp4'], true);
  assert.equal(map['/out/web_proxies/ep03_3_preview.part.mp4'], true);

  const keep = keepPathsFromDeleteMap(SAMPLE_FILES, map);
  assert.deepEqual(keep, [
    '/out/ep02_00m00s-00m10s.srt',
    '/out/web_proxies/ep01_1_preview.mp4',
  ]);
});

test('computeGroupState 三态与恢复推荐', () => {
  let map = initDeleteMap(SAMPLE_FILES);
  let fragState = computeGroupState(SAMPLE_FILES, map, 'fragment');
  assert.equal(fragState.totalCount, 2);
  assert.equal(fragState.deleteCount, 1);
  assert.equal(fragState.deleteBytes, 100);
  assert.equal(fragState.allSelected, false);
  assert.equal(fragState.someSelected, true);
  assert.equal(fragState.matchesRecommended, true);

  // 组全选清理
  map = toggleGroupDelete(SAMPLE_FILES, map, 'fragment', true);
  fragState = computeGroupState(SAMPLE_FILES, map, 'fragment');
  assert.equal(fragState.allSelected, true);
  assert.equal(fragState.someSelected, false);
  assert.equal(fragState.matchesRecommended, false);

  // 恢复推荐
  map = resetGroupToRecommended(SAMPLE_FILES, map, 'fragment');
  fragState = computeGroupState(SAMPLE_FILES, map, 'fragment');
  assert.equal(fragState.deleteCount, 1);
  assert.equal(fragState.matchesRecommended, true);

  // 组全不选（全部保留）
  map = toggleGroupDelete(SAMPLE_FILES, map, 'proxy', false);
  const proxyState = computeGroupState(SAMPLE_FILES, map, 'proxy');
  assert.equal(proxyState.deleteCount, 0);
  assert.equal(proxyState.allSelected, false);
  assert.equal(proxyState.someSelected, false);
  assert.equal(proxyState.matchesRecommended, false);

  // 单条切换
  map = toggleItemDelete(map, '/out/web_proxies/ep01_1_preview.mp4');
  assert.equal(computeGroupState(SAMPLE_FILES, map, 'proxy').deleteCount, 1);
});

test('100 条碎片 + 1 条代理的大列表统计准确', () => {
  const many = Array.from({ length: 100 }, (_, i) => ({
    path: `/out/ep_${i}_00m00s-00m01s.srt`,
    name: `ep_${i}_00m00s-00m01s.srt`,
    kind: 'fragment',
    size: 10,
    mtime: i,
    mediaStem: `ep_${i}`,
    superseded: i % 2 === 0,
    defaultKeep: i % 2 !== 0,
  }));
  many.push({
    path: '/out/web_proxies/ep_0_1_preview.mp4',
    name: 'ep_0_1_preview.mp4',
    kind: 'proxy',
    size: 5000,
    mtime: 101,
    mediaStem: 'ep_0',
    current: true,
    defaultKeep: true,
  });

  const map = initDeleteMap(many);
  const frag = computeGroupState(many, map, 'fragment');
  const proxy = computeGroupState(many, map, 'proxy');
  assert.equal(frag.totalCount, 100);
  assert.equal(frag.deleteCount, 50);
  assert.equal(frag.deleteBytes, 500);
  assert.equal(proxy.totalCount, 1);
  assert.equal(proxy.deleteCount, 0);
});

test('fileStatusBadge 覆盖全部 5 种状态', () => {
  assert.deepEqual(fileStatusBadge(SAMPLE_FILES[0]), { label: '已被工程覆盖', tone: 'neutral' });
  assert.deepEqual(fileStatusBadge(SAMPLE_FILES[1]), { label: '唯一副本', tone: 'warn' });
  assert.deepEqual(fileStatusBadge(SAMPLE_FILES[2]), { label: '当前影片', tone: 'info' });
  assert.deepEqual(fileStatusBadge(SAMPLE_FILES[3]), { label: '可重建', tone: 'neutral' });
  assert.deepEqual(fileStatusBadge(SAMPLE_FILES[4]), { label: '残留半成品', tone: 'warn' });
});

test('describeDerivedRule：推荐全删不误判为无条件全删，全留切换为不再清理', () => {
  const allRecommendedDelete = [
    SAMPLE_FILES[0], // superseded fragment -> defaultKeep: false
    SAMPLE_FILES[3], // non-current proxy -> defaultKeep: false
  ];
  const recMap = initDeleteMap(allRecommendedDelete);
  assert.equal(
    describeDerivedRule(allRecommendedDelete, recMap),
    '将自动清理已覆盖片段与非当前代理',
  );

  // 全部取消勾选（全留）
  let keepAllMap = toggleGroupDelete(SAMPLE_FILES, {}, 'fragment', false);
  keepAllMap = toggleGroupDelete(SAMPLE_FILES, keepAllMap, 'proxy', false);
  assert.equal(
    describeDerivedRule(SAMPLE_FILES, keepAllMap),
    '退出时不再清理临时文件（全部保留）',
  );

  // 仅清理全部片段，保留全部代理
  let fragAllProxyKeep = toggleGroupDelete(SAMPLE_FILES, {}, 'fragment', true);
  fragAllProxyKeep = toggleGroupDelete(SAMPLE_FILES, fragAllProxyKeep, 'proxy', false);
  assert.equal(
    describeDerivedRule(SAMPLE_FILES, fragAllProxyKeep),
    '将自动清理全部片段字幕，保留全部视频代理',
  );
});
