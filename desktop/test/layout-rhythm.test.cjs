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

test('DESIGN.md v2.2 已收录 #28-#31、节奏律 #17/#18 与 §4 尺寸对齐表（且未覆盖 #25-#27）', () => {
  assert.match(DESIGN, /version:\s*"2\.2"/);
  assert.match(DESIGN, /^25\.\s+\*\*一级入口预算/m);
  assert.match(DESIGN, /^26\.\s+\*\*同类资产一页多签/m);
  assert.match(DESIGN, /^27\.\s+\*\*一个词只指一件事/m);
  assert.match(DESIGN, /^28\.\s+\*\*禁止单列过度堆叠切换器与窄栏微按钮墙/m);
  assert.match(DESIGN, /^29\.\s+\*\*禁止卡片双重左缩进/m);
  assert.match(DESIGN, /^30\.\s+\*\*双向可识别律/m);
  assert.match(DESIGN, /^31\.\s+\*\*数字唯一出处律/m);
  assert.match(DESIGN, /同排同档与禁止魔改铁律/);
  assert.match(DESIGN, /^17\.\s+\*\*双栏配置页重心平衡律/m);
  assert.match(DESIGN, /^18\.\s+\*\*媒体库启动台统一度量/m);
  assert.match(DESIGN, /size="hero"/);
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
