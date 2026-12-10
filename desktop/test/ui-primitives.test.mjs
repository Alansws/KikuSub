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
 * 3. **无障碍基线**：命中区 ≥ 28×28（`PRODUCT.md`），焦点环用 `--accent-ring`。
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

test('N1 不许动旧的 .switch 类（渐进迁移，不是本轮范围）', () => {
  const appCss = fs.readFileSync(
    path.join(import.meta.dirname, '..', 'renderer', 'src', 'app.css'),
    'utf8',
  );
  assert.match(appCss, /\.switch\s*\{/, '旧的 .switch 类必须保留（7 处旧代码还在用）');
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
  assert.match(text, /aria-checked=\{checked\}/, '必须暴露 aria-checked');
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
