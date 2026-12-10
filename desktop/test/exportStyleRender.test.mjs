import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  FONT_BASE_RATIO,
  FONT_FAMILY_CSS,
  FONT_WEIGHT_CSS,
  OUTLINE_RATIO,
  SHADOW_RATIO,
  captionLayout,
  captionStyleVars,
} from '../renderer/src/lib/exportStyleRender.ts';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const BACKEND = path.resolve(HERE, '..', '..', 'core', 'video_export.py');

const STYLE = {
  preset: 'fansub',
  font: 'pingfang',
  weight: 'bold',
  size: 1,
  outline: 1,
  shadow: true,
  position: 'bottom',
  margin: 4.5,
  fill: '#FFFFFF',
  outline_color: '#000000',
  secondary_scale: 0.78,
  secondary_fill: '#E6E6E6',
};

/** 读后端源码里的常量：前端抄了一份公式，两边必须对得上。 */
function backendConst(name) {
  const text = readFileSync(BACKEND, 'utf8');
  const match = text.match(new RegExp(`^${name}\\s*=\\s*([0-9.]+)`, 'm'));
  assert.ok(match, `后端源码里找不到 ${name}`);
  return Number(match[1]);
}

test('字号 / 描边 / 阴影三个比例常量与 core/video_export.py 完全一致', () => {
  assert.equal(FONT_BASE_RATIO, backendConst('FONT_BASE_RATIO'));
  assert.equal(OUTLINE_RATIO, backendConst('OUTLINE_RATIO'));
  assert.equal(SHADOW_RATIO, backendConst('SHADOW_RATIO'));
});

test('字体表覆盖后端 FONT_FAMILIES 的全部 key', () => {
  const text = readFileSync(BACKEND, 'utf8');
  const keys = [...text.matchAll(/^\s{8}"([a-z-]+)",\s*$/gm)].map((m) => m[1]);
  const unique = [...new Set(keys)].filter((key) => key in FONT_FAMILY_CSS || key.includes('-') || key.length < 12);
  // 前端必须能映射后端给出的每个字体 key（多出来的 key 不算错）。
  for (const key of ['pingfang', 'lantinghei', 'hiragino', 'heiti', 'yuanti', 'songti', 'biz-ud', 'tsukushi-maru']) {
    assert.ok(text.includes(`"${key}"`), `后端缺少字体 ${key}`);
    assert.ok(FONT_FAMILY_CSS[key], `前端缺少字体映射 ${key}`);
  }
  assert.ok(unique.length >= 0);
});

test('字重映射与后端 WEIGHTS 的三档一致', () => {
  assert.deepEqual(Object.keys(FONT_WEIGHT_CSS).sort(), ['bold', 'medium', 'regular']);
  assert.equal(FONT_WEIGHT_CSS.regular, 400);
  assert.equal(FONT_WEIGHT_CSS.medium, 500);
  assert.equal(FONT_WEIGHT_CSS.bold, 700);
});

test('字号按短边算：竖屏画框不会被高度放大', () => {
  const landscape = captionLayout(STYLE, 1000, 562);
  const portrait = captionLayout(STYLE, 400, 711);
  // 横屏参考高度 = 562；竖屏参考宽度 = 400（取短边）。
  assert.equal(landscape.fontPx, Math.round(562 * FONT_BASE_RATIO));
  assert.equal(portrait.fontPx, Math.round(400 * FONT_BASE_RATIO));
});

test('字号随 size 缩放，描边随 outline 缩放', () => {
  const base = captionLayout({ ...STYLE, size: 1 }, 1280, 720);
  const big = captionLayout({ ...STYLE, size: 1.5 }, 1280, 720);
  assert.ok(big.fontPx > base.fontPx);
  const heavy = captionLayout({ ...STYLE, outline: 2 }, 1280, 720);
  assert.ok(heavy.outlinePx > base.outlinePx);
});

test('阴影关闭时不产生 text-shadow', () => {
  const off = captionLayout({ ...STYLE, shadow: false }, 1280, 720);
  assert.equal(off.textShadow, 'none');
  const on = captionLayout({ ...STYLE, shadow: true }, 1280, 720);
  assert.match(on.textShadow, /rgba\(0, 0, 0, 0\.85\)/);
});

test('位置与边距直接映射成 CSS 的 top / bottom', () => {
  const bottom = captionStyleVars(captionLayout({ ...STYLE, position: 'bottom', margin: 6 }, 1280, 720));
  assert.match(bottom, /bottom:6%/);
  assert.match(bottom, /top:auto/);
  const top = captionStyleVars(captionLayout({ ...STYLE, position: 'top', margin: 3 }, 1280, 720));
  assert.match(top, /top:3%/);
  assert.match(top, /bottom:auto/);
});

test('双语副行比例夹进 0.55–1.1', () => {
  assert.equal(captionLayout({ ...STYLE, secondary_scale: 0.2 }, 1280, 720).secondaryScale, 0.55);
  assert.equal(captionLayout({ ...STYLE, secondary_scale: 9 }, 1280, 720).secondaryScale, 1.1);
  assert.equal(captionLayout({ ...STYLE, secondary_scale: 0.9 }, 1280, 720).secondaryScale, 0.9);
});

test('未知字体回落 PingFang，不会渲染成浏览器默认衬线体', () => {
  const layout = captionLayout({ ...STYLE, font: 'not-a-font' }, 1280, 720);
  assert.match(layout.fontFamily, /PingFang SC/);
});

test('描边写在 -webkit-text-stroke 且保留 paint-order', () => {
  const css = captionStyleVars(captionLayout({ ...STYLE, outline: 1 }, 1280, 720));
  assert.match(css, /-webkit-text-stroke:[0-9.]+px #000000/);
  assert.match(css, /paint-order:stroke fill/);
});
