import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.resolve(__dirname, '../renderer/src/components');

function readComp(rel) {
  return fs.readFileSync(path.join(SRC, rel), 'utf8');
}

test('ReviewTransport 释放主轨空间并收纳精听模式，保留 SelectionBar', () => {
  const src = readComp('review/ReviewTransport.svelte');
  assert.ok(!src.includes('class="grow"'), 'ReviewTransport 不应再包含 class="grow"');
  assert.ok(!src.includes('ReviewGlossaryEntry'), 'ReviewTransport 不应再包含 ReviewGlossaryEntry');
  assert.ok(src.includes('ReviewPlaybackModes'), 'ReviewTransport 应挂载 ReviewPlaybackModes');
  assert.ok(src.includes('<SelectionBar'), 'ReviewTransport 应保留 SelectionBar');
});

test('ReviewHeader 承接 ReviewGlossaryEntry 专名入口', () => {
  const src = readComp('review/ReviewHeader.svelte');
  assert.ok(src.includes('ReviewGlossaryEntry'), 'ReviewHeader 应包含 ReviewGlossaryEntry');
});

test('SelectionBar 升级为双主题原生浮条并接入溢出菜单', () => {
  const src = readComp('SelectionBar.svelte');
  assert.ok(!src.includes('FloatingPill'), 'SelectionBar 不应再使用 FloatingPill');
  for (const token of [
    '.sel-hud-anchor',
    '.sel-bar',
    '.sel-range',
    'sel-rescue',
    '.hud-primary',
    '画面文字',
    '同步到转写页',
    'PopoverControl',
    'insertCueAt',
    'addRangeChapter',
  ]) {
    assert.ok(src.includes(token), `SelectionBar 应包含 ${token}`);
  }
});

test('ReviewPlaybackModes 使用 PopoverControl 与 ToggleSwitch（onclick）', () => {
  const src = readComp('review/ReviewPlaybackModes.svelte');
  assert.ok(src.includes('condensedState'), 'ReviewPlaybackModes 应引用 condensedState');
  assert.ok(src.includes('snapPrefs'), 'ReviewPlaybackModes 应引用 snapPrefs');
  assert.ok(src.includes('PopoverControl'), 'ReviewPlaybackModes 应使用 PopoverControl');
  assert.ok(src.includes('ToggleSwitch'), 'ReviewPlaybackModes 应使用 ToggleSwitch');
  assert.ok(!src.includes('onchange='), 'ToggleSwitch 不得使用 onchange=');
});
