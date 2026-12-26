import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

const UI = path.join(import.meta.dirname, '..', 'renderer', 'src', 'components', 'ui');

function source(file) {
  return fs.readFileSync(path.join(UI, file), 'utf8');
}

function styleOf(file) {
  const m = source(file).match(/<style>([\s\S]*?)<\/style>/);
  assert.ok(m, `${file} 没有 <style> 块`);
  return m[1];
}

/**
 * 三个新原语的**结构守卫**（2026-12 前端优化 · B1 / N1–N3）。
 *
 * 这三条能机械判，所以不该靠人记得：
 *
 * 1. **开关与勾选语义必须分开**（N1 vs N3）。混用会让「同时导出 SRT」这种
 *    二态设置长成一个方框，用户分不清「已开」还是「可勾选」。
 * 2. **`SelectControl` 必须是原生 `<select>`**（A2）。自造下拉框要自己处理
 *    上下键 / 首字母检索 / 滚动关闭 / 焦点回退 / 视口翻转，暗病高发，
 *    还会弄坏现有按 `<select>` 取值的自动化脚本。
 * 3. **无障碍基线**：命中区 ≥ 28×28（`DESIGN.md`），焦点环用 `--accent-ring`。
 *
 * 组件渲染出来的 DOM 形状由 `tools/shots/` 下的静默脚本验；这里守的是
 * 「源码层面不该再退化的地方」。
 */

test('N1 ToggleSwitch：开关语义 + macOS 尺寸 + 28px 命中区', () => {
  const text = source('ToggleSwitch.svelte');
  assert.match(text, /role="switch"/, '必须是 switch 语义（不是 checkbox）');
  assert.match(text, /aria-checked=\{checked\}/, '必须暴露 aria-checked');
  assert.match(text, /:focus-visible[\s\S]*?--accent-ring/, '必须有 --accent-ring 焦点环');

  const css = styleOf('ToggleSwitch.svelte');
  assert.match(css, /\.ui-toggle-md\s*\{[^}]*width:\s*38px/, '默认尺寸必须是 38px 宽');
  assert.match(css, /\.ui-toggle-md\s*\{[^}]*height:\s*22px/, '默认尺寸必须是 22px 高');
  assert.match(css, /\.ui-toggle\s*\{[^}]*border-radius:\s*11px/, '圆角必须是 11px');
  assert.match(css, /\.ui-toggle\.on\s*\{[^}]*--control-on/, '开启底色必须走 --control-on');
  assert.match(css, /::after[\s\S]*?width:\s*28px/, '命中区必须扩到 28px');
  assert.match(css, /::after[\s\S]*?height:\s*28px/, '命中区必须扩到 28px');
});

test('N1 旧 .switch 已全站退役（2026-12 完成迁移）', () => {
  const appCss = fs.readFileSync(
    path.join(import.meta.dirname, '..', 'renderer', 'src', 'app.css'),
    'utf8',
  );
  // 迁移前这条断言是反的（「必须保留 .switch」）。2026-12 把最后 5 处
  // （EngineCard / AiPanel / LocalModelPanel / ChapterNaming /
  // ReviewInteractionPrefs / ParamPanel）迁到 ToggleSwitch 之后，
  // 旧类留着就是「两套开关并存」，所以改成必须不存在。
  assert.ok(
    !/\.switch\s*\{/.test(appCss),
    '旧的 .switch 类应当已删除；开关统一走 ui/ToggleSwitch.svelte',
  );
  const toggle = source('ToggleSwitch.svelte');
  assert.ok(
    !/class="[^"]*\bswitch\b/.test(toggle),
    'ToggleSwitch 必须用独立的 ui-toggle 类名，不许复用旧 .switch',
  );
});

test('N2 SelectControl：原生 select + 保留兼容类名钩子', () => {
  const text = source('SelectControl.svelte');
  assert.match(text, /<select/, '外壳里必须真的有 <select>（原生菜单）');
  assert.match(text, /appearance:\s*none/, '原生 select 必须 appearance:none（自己画箭头）');
  assert.match(text, /pointer-events:\s*none/, '自绘箭头必须 pointer-events:none');
  assert.match(text, /chevron-down/, '必须自绘 chevron-down 箭头');

  // 绝不许用 PopoverControl 那套自造弹层（只查代码，注释里可以提到它）
  const code = text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/<!--[\s\S]*?-->/g, '');
  assert.ok(
    !/PopoverControl|use:portal/.test(code),
    'SelectControl 不许用 PopoverControl / portal 自造下拉框（A2 修订）',
  );

  const css = styleOf('SelectControl.svelte');
  assert.match(css, /--raise/, '外壳底色必须是 --raise');
  assert.match(css, /--btn-line/, '外壳边框必须是 --btn-line');
  assert.match(css, /--shadow-btn/, '外壳阴影必须是 --shadow-btn');
  assert.match(css, /--rad-control/, '外壳圆角必须是 --rad-control');
});

test('N3 CheckBox：勾选语义 + 照抄 QaPanel 的 .check 规格', () => {
  const text = source('CheckBox.svelte');
  assert.match(text, /role="checkbox"/, '必须是 checkbox 语义（不是 switch）');
  // 2026-12-14（T4）：表头「全选」需要半选态，`aria-checked` 现在是
  // `indeterminate ? 'mixed' : checked`——两种形态都必须挂在 button 上。
  assert.match(text, /aria-checked=\{indeterminate \? 'mixed' : checked\}/, '必须暴露 aria-checked（含 mixed）');
  assert.ok(
    !/role="switch"/.test(text),
    'CheckBox 不许用 switch 语义（N1 与 N3 语义严格分开）',
  );

  const css = styleOf('CheckBox.svelte');
  assert.match(css, /\.ui-check-md\s*\{[^}]*width:\s*16px/, '默认 16px 见方');
  assert.match(css, /\.ui-check-md\s*\{[^}]*height:\s*16px/, '默认 16px 见方');
  assert.match(css, /border-radius:\s*5px/, '圆角必须是 5px');
  assert.match(css, /\.ui-check\.on\s*\{[^}]*--control-on/, '勾选态必须用 --control-on');
  assert.match(css, /--accent-ring/, '必须有 --accent-ring 焦点环');
});

test('三个原语都从 components/ui/index.ts 导出（页面不许直接深链）', () => {
  const index = fs.readFileSync(path.join(UI, 'index.ts'), 'utf8');
  for (const name of ['ToggleSwitch', 'SelectControl', 'CheckBox']) {
    assert.match(index, new RegExp(`export \\{ default as ${name} \\}`), `index.ts 漏了 ${name}`);
  }
});

/**
 * 2026-12 前端设计规范（§2.1 / §2.2 / §2.3）新增原语的结构守卫。
 *
 * 这几条都是「漏了就靠人眼审不出来」的地方：`aria-label` 缺一个没人发现、
 * 只读徽标长了 hover 用户会去点、页签少了 `aria-selected` 屏幕阅读器读不出层级。
 * 能机械判的就不该靠人记得。
 */

test('R8 IconButton：label 必填 + 自动出 aria-label/title + active 映射 aria-pressed', () => {
  const text = source('IconButton.svelte');
  // `label: string` 必须是必填（没有 `?`），否则编译期拦不住漏写。
  assert.match(text, /label:\s*string;/, 'label 必须是必填的 string');
  assert.ok(!/label\?:\s*string/.test(text), 'label 不许变成可选');
  assert.match(text, /ariaLabel=\{label\}/, '必须把 label 绑到 aria-label');
  assert.match(text, /\{title\}/, '必须输出 title');
  assert.match(text, /resolvedAriaPressed/, 'active 必须通过 resolvedAriaPressed 映射到 aria-pressed（菜单触发器除外）');
  assert.match(text, /ariaHaspopup === 'menu'/, '菜单触发器必须抑制 aria-pressed 避免与 aria-expanded 冲突');
  assert.match(text, /ariaPressed=\{resolvedAriaPressed\}/, '必须传递 resolvedAriaPressed');
  assert.match(text, /from '\.\/MacButton\.svelte'/, '必须基于 MacButton 封装（不另写一套皮肤）');
});

test('§2.2 Badge：只读徽标禁 hover / 禁 pointer / 无阴影', () => {
  const text = source('Badge.svelte');
  const css = styleOf('Badge.svelte');
  assert.match(text, /tone\?:\s*'ok' \| 'warn' \| 'bad' \| 'info' \| 'neutral'/, 'tone 必须是五档');
  assert.match(css, /cursor:\s*default/, '只读徽标必须 cursor:default');
  assert.ok(!/:hover/.test(css), '只读徽标不许有 :hover 反馈（用户会以为能点）');
  assert.ok(!/cursor:\s*pointer/.test(css), '只读徽标不许 cursor:pointer');
  assert.ok(!/box-shadow:\s*(?!none)/.test(css), '只读徽标不许有阴影（那是按钮的语汇）');
  assert.match(css, /tabular-nums/, 'count 计数必须等宽对齐');
});

test('§2.3 TabBar：下划线页签 + tablist/tab/aria-selected + 左右键', () => {
  const text = source('TabBar.svelte');
  assert.match(text, /role="tablist"/, '必须是 tablist');
  assert.match(text, /role="tab"/, '每个页签必须是 tab');
  assert.match(text, /aria-selected=\{active\}/, '必须暴露 aria-selected');
  assert.match(text, /ArrowLeft|ArrowRight/, '必须支持左右键切换');
  const css = styleOf('TabBar.svelte');
  assert.match(css, /\.ui-tab\.active::after[\s\S]*?background:\s*var\(--accent\)/, '选中态必须是下划线');
  assert.ok(!/background:\s*var\(--well\)/.test(css), '页签不许用凹槽底（那是 SegmentedControl 的语汇）');
});

test('§2.1 MacButton 的 link 档：无底无框，只给跳转用', () => {
  const text = source('MacButton.svelte');
  assert.match(text, /'link'/, 'Variant 必须包含 link');
  const css = styleOf('MacButton.svelte');
  assert.match(css, /\.ui-btn-link\s*\{[\s\S]*?background:\s*transparent/, 'link 必须无底色');
  assert.match(css, /\.ui-btn-link:hover[\s\S]*?text-decoration:\s*underline/, 'link 悬停必须有下划线');
});

test('MacButton secondary.active 激活态样式齐备', () => {
  const css = styleOf('MacButton.svelte');
  assert.match(css, /\.ui-btn-secondary\.ui-btn-active\s*\{[\s\S]*?--accent-soft/, 'secondary.active 必须使用 --accent-soft');
  assert.match(css, /\.ui-btn-secondary\.ui-btn-active:hover/, 'secondary.active 必须有 hover 反馈');
});

test('OverflowMenu 原语：surface 双档映射 + 复用 PopoverControl 与 IconButton + ariaHaspopup="menu"', () => {
  const text = source('OverflowMenu.svelte');
  assert.match(text, /surface = 'canvas'/, '默认 surface 必须是 canvas（实体按钮防悬空裸黑点）');
  assert.match(text, /surface === 'canvas' \? 'secondary' : 'ghost'/, 'canvas 必须映射 secondary，bar 映射 ghost');
  assert.match(text, /from '\.\/PopoverControl\.svelte'/, '必须复用 PopoverControl');
  assert.match(text, /from '\.\/IconButton\.svelte'/, '必须复用 IconButton');
  assert.match(text, /ariaHaspopup="menu"/, '触发器必须声明 ariaHaspopup="menu"');
  assert.match(text, /\{\.\.\.triggerAttrs\}/, '必须透传 triggerAttrs 兼容自动化脚本钩子');
  const index = fs.readFileSync(path.join(UI, 'index.ts'), 'utf8');
  assert.match(index, /export \{ default as OverflowMenu \}/, 'index.ts 漏了 OverflowMenu');
});

test('新原语全部从 components/ui/index.ts 导出（页面不许深链）', () => {
  const index = fs.readFileSync(path.join(UI, 'index.ts'), 'utf8');
  for (const name of ['Badge', 'IconButton', 'TabBar', 'TagChip']) {
    assert.match(index, new RegExp(`export \\{ default as ${name} \\}`), `index.ts 漏了 ${name}`);
  }
});

test('CheckBox 没传 onclick 时自己翻状态（bind:checked 才有意义）', () => {
  const text = source('CheckBox.svelte');
  assert.match(text, /else checked = !checked/, '没有 onclick 时必须自己翻，否则 bind:checked 是死绑定');
});

test('TagChip 原语：双变体 + --accent-ring 焦点环 + tabular-nums + 禁 --fill 脏灰回流', () => {
  const text = source('TagChip.svelte');
  const css = styleOf('TagChip.svelte');
  assert.match(text, /type Variant = 'surface' \| 'tag'/, '必须支持 surface | tag 两种形态');
  assert.match(text, /aria-pressed=\{role \? undefined : active\}/, 'role="option" 时不得混挂 aria-pressed');
  assert.match(css, /:focus-visible[\s\S]*?--accent-ring/, '必须有 --accent-ring 焦点环');
  assert.match(css, /tabular-nums/, '计数必须等宽对齐');
  assert.ok(!/background:\s*var\(--fill\)/.test(css), '禁止回流 background: var(--fill) 脏灰胶囊');
});
