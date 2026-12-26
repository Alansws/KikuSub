import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

const ROOT = path.resolve(import.meta.dirname, '..');
const storeSrc = fs.readFileSync(
  path.join(ROOT, 'renderer/src/lib/projectLifecycle.svelte.ts'),
  'utf8',
);
const syncSrc = fs.readFileSync(
  path.join(ROOT, 'renderer/src/lib/workspaceSync.svelte.ts'),
  'utf8',
);

test('openMedia only auto-restores when reviewDraft has cues', () => {
  assert.match(
    storeSrc,
    /if\s*\(reviewDraft\.exists\s*&&\s*reviewDraft\.count\s*>\s*0\)\s*await\s+restoreDraft\(\{\s*auto:\s*true\s*\}\)/,
    'openMedia must not call restoreDraft({ auto: true }) when reviewDraft.count === 0',
  );
});

test('restoreDraft stays silent when auto-restoring or when no restorable draft exists', () => {
  const fnMatch = storeSrc.match(
    /export async function restoreDraft[\s\S]*?finally\s*\{\s*reviewDraft\.restoring\s*=\s*false;\s*\}\s*\}/,
  );
  assert.ok(fnMatch, 'restoreDraft function must exist');
  const body = fnMatch[0];
  assert.match(
    body,
    /if\s*\(!reviewDraft\.exists\s*\|\|\s*reviewDraft\.count\s*<=\s*0\s*\|\|\s*reviewDraft\.restoring\)\s*return;/,
    'restoreDraft must exit early when reviewDraft.count <= 0',
  );
  assert.match(
    body,
    /if\s*\(opts\.auto\s*\|\|\s*msg\.includes\('还没有可恢复的暂存草稿'\)\)/,
    'restoreDraft must swallow auto-restore / missing-draft errors silently without popping an error toast',
  );
});

test('workspaceSync only marks reviewDraft.exists when cue_count > 0', () => {
  assert.match(
    syncSrc,
    /status\.workspace_saved_at\s*>\s*0\s*&&\s*status\.cue_count\s*>\s*0/,
    'workspaceSync must not mark an empty 0-cue workspace snapshot as a restorable draft',
  );
});
