import assert from 'node:assert/strict';
import test from 'node:test';

import {
  clampSpeed,
  initialTtsCloneEngine,
  initialTtsDefaultKind,
  initialTtsDefaultVoiceId,
  initialTtsSpeed,
  initialTtsVoiceId,
  normalizeCloneEngine,
  resolveTtsMode,
} from '../renderer/src/lib/ttsPrefs.ts';
import {
  describeRestoreReport,
  makeOfflineRecord,
  offlineSessionLabel,
} from '../renderer/src/lib/sessionResume.ts';

/** 内存版 localStorage：这两个模块只用到 getItem。 */
function store(entries = {}) {
  return { getItem: (key) => (key in entries ? String(entries[key]) : null) };
}

test('倍速夹紧到 0.5–2.0，保留一位小数', () => {
  assert.equal(clampSpeed(1.234), 1.2);
  assert.equal(clampSpeed(0.1), 0.5);
  assert.equal(clampSpeed(9), 2.0);
  assert.equal(clampSpeed(Number.NaN), 1.0);
});

test('新键优先：已存过倍速就不再折算旧语速', () => {
  assert.equal(initialTtsSpeed(store({ 'kikusub.ttsSpeed': '1.4', 'kikusub.ttsRate': '260' })), 1.4);
});

test('旧 say 语速按 175 wpm 折算，没调过仍是 1.0×', () => {
  assert.equal(initialTtsSpeed(store({ 'kikusub.ttsRate': '175' })), 1.0);
  assert.equal(initialTtsSpeed(store({ 'kikusub.ttsRate': '350' })), 2.0);
  assert.equal(initialTtsSpeed(store({})), 1.0);
});

test('旧音色名补 system: 前缀；新键原样返回', () => {
  assert.equal(initialTtsVoiceId(store({ 'kikusub.ttsVoice': 'Kyoko' })), 'system:Kyoko');
  assert.equal(initialTtsVoiceId(store({ 'kikusub.ttsVoiceId': 'clone:abc' })), 'clone:abc');
  assert.equal(initialTtsVoiceId(store({})), '');
});

test('默认朗读方式只有明确选过 clone 才是克隆', () => {
  assert.equal(initialTtsDefaultKind(store({})), 'system');
  assert.equal(initialTtsDefaultKind(store({ 'kikusub.ttsDefaultKind': 'clone' })), 'clone');
  assert.equal(initialTtsDefaultVoiceId(store({ 'kikusub.ttsDefaultVoiceId': 'v1' })), 'v1');
});

test('默认克隆引擎优先 zonos3 极速，显式选过 omnivoice 才切高保真', () => {
  assert.equal(initialTtsCloneEngine(store({})), 'zonos3');
  assert.equal(initialTtsCloneEngine(store({ 'kikusub.ttsCloneEngine': 'zonos3' })), 'zonos3');
  assert.equal(initialTtsCloneEngine(store({ 'kikusub.ttsCloneEngine': 'omnivoice' })), 'omnivoice');
  assert.equal(initialTtsCloneEngine(store({ 'kikusub.ttsCloneEngine': 'unknown' })), 'zonos3');
  assert.equal(normalizeCloneEngine('omnivoice'), 'omnivoice');
  assert.equal(normalizeCloneEngine('other'), 'zonos3');
  assert.equal(resolveTtsMode('system', 'zonos3'), 'system');
  assert.equal(resolveTtsMode('clone', 'zonos3'), 'zonos3');
  assert.equal(resolveTtsMode('clone', 'omnivoice'), 'omnivoice');
});

test('恢复报告：没有异常时不出声', () => {
  assert.equal(describeRestoreReport(null), '');
  assert.equal(describeRestoreReport({ restored: true, aligned: {}, dropped: [] }), '');
});

test('恢复报告：对齐救回与整轨丢弃都要说出来', () => {
  const note = describeRestoreReport({
    restored: true,
    cues: 10,
    translations: { 'zh-Hans': 9 },
    aligned: { 'zh-Hans': { matched: 9, total: 10 } },
    dropped: ['en'],
    source: 'workspace',
  });
  assert.match(note, /已自动对齐恢复译文 zh-Hans 9\/10 条/);
  assert.match(note, /en 译文轨条数偏差过大未恢复/);
});

test('离线记录不因空路径产生脏数据', () => {
  assert.equal(makeOfflineRecord(''), null);
  assert.equal(makeOfflineRecord('   '), null);
  const record = makeOfflineRecord('/Volumes/NAS/剧集/ep01.mkv', 123);
  assert.equal(record.at, 123);
  assert.equal(offlineSessionLabel(record), '剧集/ep01.mkv');
});
