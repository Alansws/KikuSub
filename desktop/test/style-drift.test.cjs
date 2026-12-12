'use strict';

/**
 * 样式漂移守卫（2026-11-13 起）。
 *
 * 背景：颜色早就收敛到 app.css 的令牌了，但**布局节奏**没有——同一个语义块在不同页面
 * 各写一套，于是 `.sec-head` 在导出/设置里是 `align-items:flex-start`，在报告页变成
 * `baseline`；间距散着 7/9/11/13/14 这些一次性数值。这是「每个地方单独实现一套样式」
 * 的残留，靠人自觉守不住，所以在这里冻结基线、只许往下走。
 *
 * 三条规则：
 *   1. 共享块（.sec / .sec-head / .actions / .empty）不得在新文件里再定义一份；
 *   2. 间距属性不得再写与刻度等值的裸 px（出现就必须用 var(--sp-N)）；
 *   3. app.css 的 --sp-* 刻度不能被删减。
 *
 * 需要放宽时改 style-baseline.json，并在提交信息里写清理由。
 */

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const { pathToFileURL } = require('node:url');

const SRC = path.join(__dirname, '..', 'renderer', 'src');
const APP_CSS = path.join(SRC, 'app.css');
const BASELINE = JSON.parse(fs.readFileSync(path.join(__dirname, 'style-baseline.json'), 'utf8'));

const SPACING_PROPS =
  /(?:^|[;{\s])(gap|row-gap|column-gap|margin|margin-top|margin-right|margin-bottom|margin-left|padding|padding-top|padding-right|padding-bottom|padding-left)\s*:\s*([^;{}]+);/g;

function walk(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, out);
    else if (entry.name.endsWith('.svelte')) out.push(full);
  }
  return out;
}

function styleBlocks() {
  return walk(SRC)
    .map((file) => {
      const text = fs.readFileSync(file, 'utf8');
      const m = text.match(/<style>([\s\S]*?)<\/style>/);
      return m ? { file: path.relative(SRC, file).replace(/\\/g, '/'), css: m[1] } : null;
    })
    .filter(Boolean);
}

function allRendererSources() {
  return walk(SRC).concat(
    [...fs.readdirSync(SRC)]
      .filter((name) => name.endsWith('.css'))
      .map((name) => path.join(SRC, name)),
  );
}

test('共享块没有在新文件里各写一套', () => {
  const blocks = styleBlocks();
  const offenders = [];

  for (const [name, max] of Object.entries(BASELINE.sharedBlocks)) {
    const files = blocks
      .filter(({ css }) => new RegExp(`\\.${name}(?![\\w-])[^{]*\\{`).test(css))
      .map(({ file }) => file);
    if (files.length > max) {
      offenders.push(`.${name}: ${files.length} 个文件（基线 ${max}）→ ${files.join(', ')}`);
    }
  }

  assert.deepEqual(offenders, [], `共享块被重复实现：\n${offenders.join('\n')}`);
});

test('间距属性不再写与刻度等值的裸 px', () => {
  const scale = new Set(BASELINE.tokenScale);
  const offenders = [];

  for (const { file, css } of styleBlocks()) {
    for (const decl of css.matchAll(SPACING_PROPS)) {
      const value = decl[2];
      if (value.includes('var(') || value.includes('calc(')) continue;
      for (const px of value.matchAll(/(?<![\w.-])(\d+(?:\.\d+)?)px/g)) {
        const n = Number(px[1]);
        if (scale.has(n)) offenders.push(`${file}: ${decl[1]}: ${value.trim()}`);
      }
    }
  }

  assert.deepEqual(offenders, [], `这些间距该用 var(--sp-N)：\n${offenders.join('\n')}`);
});

test('app.css 保留完整间距刻度', () => {
  const css = fs.readFileSync(APP_CSS, 'utf8');
  const declared = new Set(
    [...css.matchAll(/--sp-\d+\s*:\s*(\d+)px/g)].map((m) => Number(m[1])),
  );
  const missing = BASELINE.tokenScale.filter((v) => !declared.has(v));
  assert.deepEqual(missing, [], `间距刻度缺失：${missing.join(', ')}`);
});

test('--text / --text-2 / --text-3 旧文字令牌全仓退场', () => {
  const offenders = [];
  for (const file of allRendererSources()) {
    const text = fs.readFileSync(file, 'utf8');
    for (const match of text.matchAll(/--text(?:-[23])?(?![\w-])/g)) {
      const line = text.slice(0, match.index).split('\n').length;
      offenders.push(`${path.relative(SRC, file)}:${line}: ${match[0]}`);
    }
  }
  assert.deepEqual(
    offenders,
    [],
    '旧文字令牌会形成双轨真源；请迁移到 --ink / --ink-2 / --ink-3：\n' + offenders.join('\n'),
  );
});

test('组件不再手写主题分支，禁止把主题色钉成第二份 hex', () => {
  const offenders = [];
  // 2026-12：这张豁免表已清零。
  // 原来的 8 个 hex 全部收敛到 app.css 的语义令牌：
  //   `#ff9c92` / `#c43828` → `--danger` / `--danger-soft`（S2 那轮已改）
  //   `#0a0b0e` / `#2b3140` / `#12151c` / `#090b0f` → `--stage-room*`（监看暗室固定中性色）
  //   `#ffd08a` / `#8fd6ff` → `--hud-warn` / `--hud-accent`（HUD 固定提示色）
  // 留着空集是有意的：**新豁免必须在这里显式加并写理由**，否则这条守卫就白设了。
  const legacyNeutralHex = new Set([]);
  for (const { file, css } of styleBlocks()) {
    if (/html\s*\[\s*data-(?:theme|palette)\s*=/.test(css)) {
      offenders.push(`${file}: 组件样式不得包含 data-theme / data-palette 选择器`);
    }
    for (const match of css.matchAll(/(?:color|background(?:-color)?|border(?:-color)?|fill|stroke)\s*:\s*([^;{}]+);/gi)) {
      for (const hex of match[1].match(/#[0-9a-f]{3,8}\b/gi) ?? []) {
        if (!['#000', '#000000', '#fff', '#ffffff'].includes(hex.toLowerCase()) && !legacyNeutralHex.has(hex.toLowerCase())) {
          offenders.push(`${file}: 主题相关硬编码色值 ${hex} 应改为语义令牌`);
        }
      }
    }
  }
  assert.deepEqual(
    offenders,
    [],
    '主题色必须只走令牌；遮罩只允许黑/白：\n' + offenders.join('\n'),
  );
});

test('四套色板共享 OKLCH 角色，只改色相并守住彩度天花板', () => {
  const css = fs.readFileSync(APP_CSS, 'utf8');
  const declarations = new Map(
    [...css.matchAll(/(--[a-z0-9-]+)\s*:\s*([^;]+);/gi)].map((m) => [m[1], m[2].trim()]),
  );
  for (const [role, max] of Object.entries({
    '--accent': 0.115,
    '--accent-hover': 0.115,
    '--accent-ui': 0.1,
    '--accent-text': 0.1,
    '--wave-played': 0.09,
    '--danger': 0.12,
    '--warn': 0.12,
    '--success': 0.12,
  })) {
    const formula = declarations.get(role) ?? '';
    const match = formula.match(/^oklch\(([\d.]+) ([\d.]+) (?:var\(--hue\)|[\d.]+)\)$/);
    assert.ok(match, `${role} 必须从共享 OKLCH 色阶派生，实际 ${formula}`);
    assert.ok(Number(match[2]) <= max, `${role} 彩度 ${match[2]} 超过天花板 ${max}`);
  }
  const nonNeutralHex = [...css.matchAll(/#[0-9a-f]{3,8}\b/gi)]
    .map((m) => m[0].toLowerCase())
    .filter((hex) => !['#000', '#000000', '#fff', '#ffffff'].includes(hex))
    .filter((hex) => {
      // 监看暗室、外缝与 HUD 是固定专用中性色，不随色板变化；只排除中性色，彩色 hex 仍禁止。
      const n = hex.length === 4 ? hex.slice(1).split('').map((c) => c + c).join('') : hex.slice(1);
      const [r, g, b] = [0, 2, 4].map((i) => parseInt(n.slice(i, i + 2), 16));
      return Math.max(r, g, b) - Math.min(r, g, b) > 3;
    });
  assert.deepEqual(
    [...new Set(nonNeutralHex)],
    [],
    'app.css 仍有第二份手调彩色 hex；请把角色收敛到 OKLCH 色阶',
  );
});

test('DESIGN.md 只讲语义，色值真源是 app.css', async () => {
  // 2026-12-11（阶段 e / G2）：这条以前要求 DESIGN.md 里抄一份 accent 的解析 hex 与派生公式。
  // 实测结果是两份真源各自漂移——`--ink-3` 文档写 #67696C、代码解析是 #5E6164；
  // 三修换掉的暗色阶梯在 DESIGN.md 与 review-console 各留了一份旧值。
  // 现在反过来：DESIGN.md **不许**出现 hex（守卫在 design-tokens.test.mjs），
  // 这里只保证它真的把四套色板与关键角色登记了、公式确实在 app.css 里。
  const design = fs.readFileSync(path.join(__dirname, '..', '..', 'DESIGN.md'), 'utf8');
  const css = fs.readFileSync(APP_CSS, 'utf8');
  const { PALETTES } = await import(pathToFileURL(path.join(SRC, 'lib', 'themes.ts')).href);

  assert.equal(PALETTES.length, 4, '色板注册表必须是 4 套');
  for (const palette of PALETTES) {
    assert.match(design, new RegExp('\\| `' + palette.id + '` \\|'), `DESIGN.md 缺少 ${palette.id} 色板`);
  }
  assert.match(design, /深色底 C ≤ 0\.008/, 'DESIGN.md 必须同步深色中性底彩度上限');
  assert.ok(design.includes('app.css'), 'DESIGN.md 必须写清色值真源是 app.css');

  for (const role of ['--accent', '--accent-hover', '--accent-ui', '--accent-text', '--wave-played']) {
    const formula = css.match(new RegExp(role + '\\s*:\\s*([^;]+);'))?.[1]?.trim();
    assert.ok(formula, `app.css 缺少 ${role}`);
    assert.match(formula, /oklch\(/, `${role} 必须从共享 OKLCH 色阶派生，实际 ${formula}`);
  }
});
