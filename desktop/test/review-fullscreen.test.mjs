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

describe('核对台全屏播放器结构与接线守卫', () => {
  it('Icon.svelte 包含 expand 与 compress 图标路径', () => {
    const iconSrc = read('renderer/src/components/Icon.svelte');
    assert.match(iconSrc, /\bexpand\s*:/);
    assert.match(iconSrc, /\bcompress\s*:/);
  });

  it('stageFullscreen.svelte.ts 提供完整状态机与降级能力', () => {
    const fsSrc = read('renderer/src/lib/stageFullscreen.svelte.ts');
    for (const sym of [
      'stageFullscreen',
      'enterStageFullscreen',
      'exitStageFullscreen',
      'toggleStageFullscreen',
      'pingFullscreenHud',
      'bindFullscreenSync',
    ]) {
      assert.match(fsSrc, new RegExp(`export (?:const|async function|function) ${sym}\\b`));
    }
    assert.match(fsSrc, /requestFullscreen/);
    assert.match(fsSrc, /fallback/);
  });

  it('ReviewStage.svelte 包含 .frame-fullscreen、ReviewFullscreenHud、高特异性全屏样式与切页退出逻辑', () => {
    const stageSrc = read('renderer/src/components/review/ReviewStage.svelte');
    assert.match(stageSrc, /\.frame-fullscreen/);
    assert.match(stageSrc, /<ReviewFullscreenHud\s*\/>/);
    assert.match(stageSrc, /\.stage\s+\.player\s+\.frame:fullscreen,\s*\.stage\s+\.player\s+\.frame\.is-fullscreen/);
    assert.match(stageSrc, /app\.view\s*!==\s*'review'/);
    assert.match(stageSrc, /exitStageFullscreen/);
  });

  it('App.svelte 在 Escape 链顶部优先拦截 stageFullscreen.active', () => {
    const appSrc = read('renderer/src/App.svelte');
    const fsEscapeIdx = appSrc.indexOf("stageFullscreen.active && e.key === 'Escape'");
    const cmdEscapeIdx = appSrc.indexOf("commandPalette.open && e.key === 'Escape'");
    assert.ok(fsEscapeIdx !== -1, 'App.svelte 缺少 stageFullscreen.active Escape 拦截');
    assert.ok(cmdEscapeIdx !== -1, 'App.svelte 缺少 commandPalette.open Escape 拦截');
    assert.ok(fsEscapeIdx < cmdEscapeIdx, 'stageFullscreen.active 必须排在 commandPalette.open 之前');
  });

  it('ReviewFullscreenHud.svelte 使用 setRate 而非不存在的 setPlaybackRate', () => {
    const hudSrc = read('renderer/src/components/review/ReviewFullscreenHud.svelte');
    assert.match(hudSrc, /\bsetRate\b/);
    assert.doesNotMatch(hudSrc, /\bsetPlaybackRate\b/);
  });

  it('ReviewView.svelte 未新增任何全屏相关 props', () => {
    const reviewSrc = read('renderer/src/views/ReviewView.svelte');
    assert.doesNotMatch(reviewSrc, /stageFullscreen|ReviewFullscreenHud|onfullscreen/i);
  });
});
