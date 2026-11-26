import assert from 'node:assert/strict';
import test from 'node:test';

import { isSubtitlePath, monitorFilePath } from '../renderer/src/lib/mediaPath.ts';

test('isSubtitlePath 只认 SRT / VTT（大小写无关）', () => {
  assert.equal(isSubtitlePath('/tmp/a.srt'), true);
  assert.equal(isSubtitlePath('/tmp/a.VTT'), true);
  assert.equal(isSubtitlePath('/tmp/a.mkv'), false);
  assert.equal(isSubtitlePath(''), false);
});

test('monitorFilePath：优先服务端返回的当前监看文件，缺省退回原片', () => {
  assert.equal(
    monitorFilePath({ path: '/films/ep.mkv', monitor_path: '/cache/proxy.mp4' }),
    '/cache/proxy.mp4',
  );
  assert.equal(monitorFilePath({ path: '/films/ep.mkv' }), '/films/ep.mkv');
  assert.equal(monitorFilePath({ path: '/films/ep.mkv', monitor_path: '' }), '/films/ep.mkv');
  assert.equal(monitorFilePath(null), '');
});
