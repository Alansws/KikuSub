import assert from 'node:assert/strict';
import test from 'node:test';

import {
  INITIAL_EXPORT_PHASE_STATE,
  deriveExportFlags,
  transitionExportPhase,
} from '../renderer/src/lib/exportPhase.ts';

test('ExportPhase 正常状态迁移路径：idle -> loading_meta -> planning -> ready -> running -> completed', () => {
  let s = INITIAL_EXPORT_PHASE_STATE;
  s = transitionExportPhase(s, { type: 'LOAD_META_START' });
  assert.equal(s.phase, 'loading_meta');

  s = transitionExportPhase(s, { type: 'OPTIONS_LOADED' });
  assert.equal(s.phase, 'loading_meta');
  s = transitionExportPhase(s, { type: 'STYLES_LOADED' });
  assert.equal(s.phase, 'idle');
  assert.equal(s.optionsLoaded, true);
  assert.equal(s.stylesLoaded, true);

  s = transitionExportPhase(s, { type: 'PLAN_START' });
  assert.equal(s.phase, 'planning');
  assert.equal(deriveExportFlags(s).planLoading, true);
  assert.equal(deriveExportFlags(s).running, false);

  s = transitionExportPhase(s, { type: 'PLAN_OK' });
  assert.equal(s.phase, 'ready');
  assert.equal(s.hasPlan, true);

  s = transitionExportPhase(s, { type: 'EXPORT_START' });
  assert.equal(s.phase, 'running');
  assert.equal(deriveExportFlags(s).running, true);
  assert.equal(deriveExportFlags(s).planLoading, false);

  s = transitionExportPhase(s, { type: 'EXPORT_DONE' });
  assert.equal(s.phase, 'completed');
  assert.equal(deriveExportFlags(s).running, false);
});

test('ExportPhase 杜绝非法状态迁移：running 期间不切回 planning，非 running 时忽略 EXPORT_DONE', () => {
  let s = transitionExportPhase(INITIAL_EXPORT_PHASE_STATE, { type: 'EXPORT_DONE' });
  assert.equal(s.phase, 'idle');

  s = transitionExportPhase(s, { type: 'EXPORT_START' });
  assert.equal(s.phase, 'running');
  s = transitionExportPhase(s, { type: 'PLAN_START' });
  assert.equal(s.phase, 'running');
  s = transitionExportPhase(s, { type: 'PLAN_OK' });
  assert.equal(s.phase, 'running');
  assert.equal(s.hasPlan, true);

  s = transitionExportPhase(s, { type: 'EXPORT_CANCELLED' });
  assert.equal(s.phase, 'ready');
});
