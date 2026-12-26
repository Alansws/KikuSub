import test from 'node:test';
import assert from 'node:assert/strict';
import {
  flagBannerMeta,
  resolveAssistantMode,
  resolvePrimaryAction,
} from '../renderer/src/lib/inspectorDensity.ts';

const baseMode = {
  bRunning: false,
  arbRunning: false,
  hasB: false,
  diffEqual: false,
  hasArbResult: false,
  hasArbError: false,
  arbThreadStale: false,
  manualExpand: false,
};

test('resolveAssistantMode: clean cue defaults to compact', () => {
  assert.equal(resolveAssistantMode(baseMode), 'compact');
});

test('resolveAssistantMode: running always forces running mode', () => {
  assert.equal(resolveAssistantMode({ ...baseMode, bRunning: true }), 'running');
  assert.equal(resolveAssistantMode({ ...baseMode, arbRunning: true }), 'running');
  assert.equal(
    resolveAssistantMode({ ...baseMode, arbRunning: true, hasB: true, diffEqual: true }),
    'running',
  );
});

test('resolveAssistantMode: AI result / error / stale force full mode', () => {
  assert.equal(resolveAssistantMode({ ...baseMode, hasArbResult: true }), 'full');
  assert.equal(resolveAssistantMode({ ...baseMode, hasArbError: true }), 'full');
  assert.equal(resolveAssistantMode({ ...baseMode, arbThreadStale: true }), 'full');
  assert.equal(
    resolveAssistantMode({ ...baseMode, hasB: true, diffEqual: true, hasArbResult: true }),
    'full',
  );
});

test('resolveAssistantMode: B diff opens diff; B match folds to match unless expanded', () => {
  assert.equal(
    resolveAssistantMode({ ...baseMode, hasB: true, diffEqual: false }),
    'diff',
  );
  assert.equal(
    resolveAssistantMode({ ...baseMode, hasB: true, diffEqual: true }),
    'match',
  );
  assert.equal(
    resolveAssistantMode({ ...baseMode, hasB: true, diffEqual: true, manualExpand: true }),
    'diff',
  );
});

test('resolvePrimaryAction enforces strict priority chain (max 1 primary)', () => {
  assert.equal(
    resolvePrimaryAction({ isDirty: true, canAdoptAi: true, hasAdoptableB: true }),
    'save',
  );
  assert.equal(
    resolvePrimaryAction({ isDirty: false, canAdoptAi: true, hasAdoptableB: true }),
    'adopt-ai',
  );
  assert.equal(
    resolvePrimaryAction({ isDirty: false, canAdoptAi: false, hasAdoptableB: true }),
    'adopt-b',
  );
  assert.equal(
    resolvePrimaryAction({ isDirty: false, canAdoptAi: false, hasAdoptableB: false }),
    'none',
  );
});

test('flagBannerMeta shows banner only for reviewed / needs_human / noted open flags', () => {
  const openEmpty = flagBannerMeta('open', '', '');
  assert.equal(openEmpty.show, false);
  assert.equal(openEmpty.actionLabel, '取消标记');
  const noted = flagBannerMeta('open', '这里像やばい', '');
  assert.equal(noted.show, true);
  assert.equal(noted.tone, 'warn');
  assert.equal(noted.label, '待回听');
  assert.equal(noted.text, '这里像やばい');
  assert.equal(noted.actionLabel, '取消标记');

  const reviewed = flagBannerMeta('reviewed', '人工备注', 'Agent 复核：确认为「すごい」');
  assert.equal(reviewed.show, true);
  assert.equal(reviewed.tone, 'ok');
  assert.equal(reviewed.label, 'Agent 已复核');
  assert.equal(reviewed.text, 'Agent 复核：确认为「すごい」');
  assert.equal(reviewed.actionLabel, '验收取消');

  const human = flagBannerMeta('needs_human', '', '背景音太大需亲耳听');
  assert.equal(human.show, true);
  assert.equal(human.tone, 'bad');
  assert.equal(human.label, '需人工拍板');
  assert.equal(human.text, '背景音太大需亲耳听');
  assert.equal(human.actionLabel, '取消标记');
});
