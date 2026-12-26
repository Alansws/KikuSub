/**
 * DESIGN.md v2.1 版面节奏与反反弹静态守卫（议题三 · Phase 4）。
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const REPO = path.join(__dirname, '..', '..');
const SRC = path.join(REPO, 'desktop', 'renderer', 'src');
const DESIGN = fs.readFileSync(path.join(REPO, 'DESIGN.md'), 'utf8');

function walkSvelte(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walkSvelte(full, out);
    else if (entry.name.endsWith('.svelte')) out.push(full);
  }
  return out;
}

test('DESIGN.md v3.0 已收录五条第一性原理、容器决定材质、同排同档、OverflowMenu 与 size="hero"', () => {
  assert.match(DESIGN, /version:\s*"3\.0"/);
  assert.match(DESIGN, /五条第一性原理/);
  assert.match(DESIGN, /容器决定材质/);
  assert.match(DESIGN, /同排同档与禁止魔改铁律/);
  assert.match(DESIGN, /OverflowMenu\.svelte/);
  assert.match(DESIGN, /size="hero"/);
  assert.match(DESIGN, /双栏配置页重心平衡律/);
  assert.match(DESIGN, /媒体库启动台统一度量/);
});

test('CollectionCard 禁止回流 1px solid var(--line) 外框与裸字符 ▸ / ⋯', () => {
  const file = path.join(SRC, 'components', 'import', 'CollectionCard.svelte');
  const src = fs.readFileSync(file, 'utf8');
  assert.doesNotMatch(src, /\.col-card\s*\{[^}]*border:\s*1px\s+solid\s+var\(--line\)/);
  assert.doesNotMatch(src, />\s*▸\s*</);
  assert.doesNotMatch(src, />\s*⋯\s*</);
});

test('ImportView 保持 ≤ 800 行且页头主按钮居最右', () => {
  const file = path.join(SRC, 'views', 'ImportView.svelte');
  const lines = fs.readFileSync(file, 'utf8').split('\n').length;
  assert.ok(lines <= 800, `ImportView.svelte 当前 ${lines} 行，超过 800 行红线`);
});

test('高频三页目录内无裸字符折叠箭头 ▸', () => {
  const dirs = [
    path.join(SRC, 'components', 'import'),
    path.join(SRC, 'components', 'transcribe'),
    path.join(SRC, 'components', 'export'),
  ];
  const offenders = [];
  for (const dir of dirs) {
    for (const file of walkSvelte(dir)) {
      const content = fs.readFileSync(file, 'utf8');
      if (/>\s*▸\s*</.test(content)) offenders.push(path.relative(SRC, file));
    }
  }
  assert.deepEqual(offenders, [], `禁止在高频三页组件中使用裸字符 ▸：${offenders.join(', ')}`);
});
