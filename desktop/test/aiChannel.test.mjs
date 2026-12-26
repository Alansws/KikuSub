import assert from 'node:assert/strict';
import test from 'node:test';

import { isLoopbackBaseUrl, resolveChannelView } from '../renderer/src/lib/aiChannel.ts';

test('supportsApi=false（重排页）永远返回 manual 且不可切换', () => {
  const view = resolveChannelView({ apiReady: true, isLoopback: true, preferred: 'api', supportsApi: false });
  assert.deepEqual(view, {
    effective: 'manual',
    canSwitch: false,
    pillLabel: '外部手动',
    primaryActionLabel: '复制提示词',
    isApi: false,
  });
});

test('!apiReady 时即使 preferred=api 也强制回退 manual（修死锁 Bug）', () => {
  const view = resolveChannelView({ apiReady: false, isLoopback: false, preferred: 'api', supportsApi: true });
  assert.equal(view.effective, 'manual');
  assert.equal(view.canSwitch, false);
  assert.equal(view.isApi, false);
});

test('apiReady + preferred=api 区分本机模型与云端 API', () => {
  const local = resolveChannelView({ apiReady: true, isLoopback: true, preferred: 'api', supportsApi: true });
  assert.equal(local.effective, 'local');
  assert.equal(local.canSwitch, true);
  assert.equal(local.pillLabel, '本机模型');
  assert.equal(local.primaryActionLabel, '本机生成');
  assert.equal(local.isApi, true);

  const cloud = resolveChannelView({ apiReady: true, isLoopback: false, preferred: 'api', supportsApi: true });
  assert.equal(cloud.effective, 'cloud');
  assert.equal(cloud.canSwitch, true);
  assert.equal(cloud.pillLabel, '云端 API');
  assert.equal(cloud.primaryActionLabel, 'API 生成');
  assert.equal(cloud.isApi, true);
});

test('apiReady + preferred=manual 保持 manual 且允许切回 API', () => {
  const view = resolveChannelView({ apiReady: true, isLoopback: true, preferred: 'manual', supportsApi: true });
  assert.equal(view.effective, 'manual');
  assert.equal(view.canSwitch, true);
  assert.equal(view.isApi, false);
});

test('isLoopbackBaseUrl 识别 localhost / 127.0.0.1 / ::1', () => {
  assert.equal(isLoopbackBaseUrl('http://localhost:1234/v1'), true);
  assert.equal(isLoopbackBaseUrl('http://127.0.0.1:1234/v1'), true);
  assert.equal(isLoopbackBaseUrl('http://[::1]:1234/v1'), true);
  assert.equal(isLoopbackBaseUrl('https://api.openai.com/v1'), false);
  assert.equal(isLoopbackBaseUrl(''), false);
});
