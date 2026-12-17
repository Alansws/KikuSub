import assert from 'node:assert/strict';
import test from 'node:test';

import {
  GLOSSARY_WIDTH,
  INSPECTOR_WIDTH,
  MIN_STAGE_WIDTH,
  shouldCollapseInspectorForGlossary,
} from '../renderer/src/lib/glossaryLayout.ts';

test('shouldCollapseInspectorForGlossary: 同宽槽位下专名抽屉与检查器始终互斥', () => {
  assert.equal(MIN_STAGE_WIDTH, 900);
  assert.equal(GLOSSARY_WIDTH, 368);
  assert.equal(INSPECTOR_WIDTH, 368);

  assert.equal(shouldCollapseInspectorForGlossary(1440, false), true);
  assert.equal(shouldCollapseInspectorForGlossary(1600, false), true);
  assert.equal(shouldCollapseInspectorForGlossary(1600, true), true);
  assert.equal(shouldCollapseInspectorForGlossary(1920, false), true);
  assert.equal(shouldCollapseInspectorForGlossary(1920, true), true);
  assert.equal(shouldCollapseInspectorForGlossary(0, false), false);
});
