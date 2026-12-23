import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  FONT_BASE_RATIO,
  FONT_FAMILY_CSS,
  FONT_WEIGHT_CSS,
  GLOW_BLUR_RATIO,
  GLOW_SPREAD_RATIO,
  OUTLINE_RATIO,
  SHADOW_RATIO,
  captionLayout,
  captionStyleVars,
  fontStack,
  secondaryFontKey,
  styleMatches,
} from '../renderer/src/lib/exportStyleRender.ts';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const BACKEND = path.resolve(HERE, '..', '..', 'core', 'video_export_render.py');
/** 字体表的准一真源（2026-12 Wave 4 起从 video_export 抽到 core/fonts.py）。 */
const FONT_MODULE = path.resolve(HERE, '..', '..', 'core', 'fonts.py');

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
  secondary_font: 'auto',
};

/** 后端 `GET /api/export/styles` 的字体数据（测试里用最小可用的假数据）。 */
const FONTS = {
  stacks: {
    pingfang: '"PingFang SC", "Hiragino Sans", "Arial Unicode MS", sans-serif',
    'biz-ud': '"BIZ UDGothic", "PingFang SC", "Arial Unicode MS", sans-serif',
    'hiragino-jp': '"Hiragino Sans", "PingFang SC", sans-serif',
  },
  secondaryAuto: { pingfang: 'hiragino-jp', 'biz-ud': 'biz-ud' },
};

/** 读后端源码里的常量：前端抄了一份公式，两边必须对得上。 */
function backendConst(name) {
  const text = readFileSync(BACKEND, 'utf8');
  const match = text.match(new RegExp(`^${name}\\s*=\\s*([0-9.]+)`, 'm'));
  assert.ok(match, `后端源码里找不到 ${name}`);
  return Number(match[1]);
}

test('字号 / 描边 / 阴影 / 外发光比例常量与 core/video_export_render.py 完全一致', () => {
  assert.equal(FONT_BASE_RATIO, backendConst('FONT_BASE_RATIO'));
  assert.equal(OUTLINE_RATIO, backendConst('OUTLINE_RATIO'));
  assert.equal(SHADOW_RATIO, backendConst('SHADOW_RATIO'));
  assert.equal(GLOW_SPREAD_RATIO, backendConst('GLOW_SPREAD_RATIO'));
  assert.equal(GLOW_BLUR_RATIO, backendConst('GLOW_BLUR_RATIO'));
});

test('字体表覆盖后端 core/fonts.py 的全部可选字体 key', () => {
  // 2026-12（Wave 4）：字体表的准一真源搬到 core/fonts.py（`FontFamily(key="…")`）。
  const text = readFileSync(FONT_MODULE, 'utf8');
  const keys = [...text.matchAll(/FontFamily\(\s*\n?\s*key="([^"]+)"/g)].map((m) => m[1]);
  assert.ok(keys.length >= 11, `后端字体数量不对：${keys.length}`);
  for (const key of keys) {
    // 前端必须有离线兜底的 CSS 族名（真源是后端下发的 css_stack）。
    assert.ok(FONT_FAMILY_CSS[key], `前端缺少字体映射 ${key}`);
  }
  // 内置中文字体与日式字体都必须在，防止哪天被误删。
  for (const key of ['pingfang', 'songti', 'biz-ud', 'tsukushi-maru', 'hiragino-jp']) {
    assert.ok(keys.includes(key), `后端缺少字体 ${key}`);
  }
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

test('字体栈优先用后端下发的 css_stack（监看与成片同一条回退链）', () => {
  const layout = captionLayout({ ...STYLE, font: 'biz-ud' }, 1280, 720, FONTS);
  assert.equal(layout.fontFamily, FONTS.stacks['biz-ud']);
  // 没有下发数据时退回本地静态表，仍然带 `var(--font-cue)` 兜底。
  const offline = captionLayout({ ...STYLE, font: 'biz-ud' }, 1280, 720);
  assert.equal(offline.fontFamily, `${FONT_FAMILY_CSS['biz-ud']}, var(--font-cue)`);
  assert.equal(fontStack('biz-ud', FONTS), FONTS.stacks['biz-ud']);
});

test('双语副行字体：auto 走后端配对表，手动指定则用指定字体', () => {
  assert.equal(secondaryFontKey({ ...STYLE, font: 'pingfang' }, FONTS), 'hiragino-jp');
  assert.equal(secondaryFontKey({ ...STYLE, font: 'pingfang', secondary_font: 'songti' }, FONTS), 'songti');
  const auto = captionLayout({ ...STYLE, font: 'pingfang' }, 1280, 720, FONTS);
  assert.equal(auto.secondaryFamily, FONTS.stacks['hiragino-jp']);
  const pinned = captionLayout({ ...STYLE, font: 'pingfang', secondary_font: 'biz-ud' }, 1280, 720, FONTS);
  assert.equal(pinned.secondaryFamily, FONTS.stacks['biz-ud']);
  // 没有后端数据时副行跟随主行，绝不出现 `undefined`。
  const bare = captionLayout({ ...STYLE, font: 'pingfang' }, 1280, 720);
  assert.match(bare.secondaryFamily, /PingFang SC/);
});

test('副行字体写进 CSS 变量，样式面板与监看共用同一条栈', () => {
  const css = captionStyleVars(captionLayout({ ...STYLE, font: 'pingfang' }, 1280, 720, FONTS));
  assert.match(css, /--caption-secondary-family:"Hiragino Sans"/);
});

test('描边写在 -webkit-text-stroke 且保留 paint-order', () => {
  const css = captionStyleVars(captionLayout({ ...STYLE, outline: 1 }, 1280, 720));
  assert.match(css, /-webkit-text-stroke:[0-9.]+px #000000/);
  assert.match(css, /paint-order:stroke fill/);
});

test('外发光与阴影组合产生正确的 textShadow', () => {
  const glowOnly = captionLayout(
    { ...STYLE, shadow: false, glow: true, glow_color: '#CC22C8', glow_radius: 1 },
    1280,
    720,
  );
  assert.match(glowOnly.textShadow, /0 0 [0-9]+px #CC22C8, 0 0 [0-9]+px #CC22C8/);
  assert.doesNotMatch(glowOnly.textShadow, /rgba\(0, 0, 0, 0\.85\)/);

  const glowAndShadow = captionLayout(
    { ...STYLE, shadow: true, glow: true, glow_color: '#CC22C8', glow_radius: 1 },
    1280,
    720,
  );
  assert.match(glowAndShadow.textShadow, /#CC22C8/);
  assert.match(glowAndShadow.textShadow, /rgba\(0, 0, 0, 0\.85\)/);

  const neither = captionLayout({ ...STYLE, shadow: false, glow: false }, 1280, 720);
  assert.equal(neither.textShadow, 'none');

  assert.equal(
    styleMatches({ ...STYLE, glow: false, glow_color: '#112233' }, { ...STYLE, glow: false, glow_color: '#CC22C8' }),
    true,
  );
  assert.equal(
    styleMatches({ ...STYLE, glow: true, glow_color: '#112233' }, { ...STYLE, glow: true, glow_color: '#CC22C8' }),
    false,
  );
});
