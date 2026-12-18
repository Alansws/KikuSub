import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');

function read(rel) {
  return fs.readFileSync(path.join(root, rel), 'utf8');
}

describe('核对台主屏「⋯」溢出按钮专业化重构守卫', () => {
  it('ReviewHeader.svelte 彻底移除裸 ⋯，保留 data-punct-trigger 并改为语义化 清理 / 字幕 菜单', () => {
    const src = read('renderer/src/components/review/ReviewHeader.svelte');
    assert.doesNotMatch(src, />⋯</);
    assert.doesNotMatch(src, /name="more"/);
    assert.match(src, /data-punct-trigger/);
    assert.match(src, /clean-menu-trigger/);
    assert.match(src, /sub-menu-trigger/);
    assert.match(src, /<span class="act-label">清理<\/span>/);
    assert.match(src, /<span class="act-label">字幕<\/span>/);
  });

  it('TrackBar.svelte 移除裸 more 与 SelectControl，改为语义化 {langName} + chevron-down + .tb-trigger', () => {
    const src = read('renderer/src/components/inspector/TrackBar.svelte');
    assert.doesNotMatch(src, /name="more"/);
    assert.doesNotMatch(src, /SelectControl/);
    assert.match(src, /class="tb-trigger"/);
    assert.match(src, /\{langName\}/);
    assert.match(src, /name="chevron-down"/);
    assert.match(src, /data-track-status=/);
  });

  it('CuePane.svelte 移除 .cue-more / cue-more-menu，直接平铺 [data-export-clip] 与 [data-cue-delete] IconButton', () => {
    const src = read('renderer/src/components/inspector/CuePane.svelte');
    assert.doesNotMatch(src, /cue-more/);
    assert.doesNotMatch(src, /name="more"/);
    assert.match(src, /<IconButton[\s\S]*?data-export-clip/);
    assert.match(src, /<IconButton[\s\S]*?data-cue-delete/);
  });
});
