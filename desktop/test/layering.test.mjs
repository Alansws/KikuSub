/**
 * 守卫：渲染层的单向依赖（G2，2026-12-11）。
 *
 * 为什么需要：`lib/` 是纯逻辑/API/状态，`views/` 与 `components/` 是界面。
 * 方向一旦反过来（`lib/api.ts` 去读 `vocalSeparation` 的勾选、组件去写 `exporter.*`），
 * 「这个请求为什么带了人声分离」「撤销为什么回不到上一条字幕」就无法从调用栈看出来。
 *
 * 检查口径（全部基于**剥离注释后**的源码，只认真实的 `import` / `export … from`）：
 *   T1 `lib/**` 不得 import `views/**` / `components/**`          —— 硬失败，零容忍
 *   T2 `components/**` 不得 import `views/**`                      —— 冻结存量
 *   T3 纯 `.ts` 不得 import `.svelte.ts`（runes 只许待在 `.svelte.ts`）—— 冻结存量
 *   T4 `lib/` 的模块图无环（同一个 SCC 记一条）                     —— 冻结存量
 *   T5 `views/**` / `components/**` 不得直写 `exporter.*`（红线 8） —— 冻结存量
 *   T6 `lib/` 里能写 `exporter.*` 的只有 store 本体与已声明的 setter 模块 —— 硬失败
 *
 * 存量一律进 `layering-baseline.json`，比对用 `deepEqual`：**修好一处就必须删一行**，
 * 否则这条测试会红（白名单只许变短，不许变成没人敢动的化石）。
 *
 * 为什么不用 dependency-cruiser / madge：会带 lock 噪音、与 `node --test` 体系不搭；
 * 139 个文件的正则扫描 <50ms，和 `svelte-imports.test.cjs` 同构。
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const RENDERER = path.join(HERE, '..', 'renderer', 'src');
const BASELINE_PATH = path.join(HERE, 'layering-baseline.json');

/**
 * `lib/` 里允许直接写 `exporter.*` 的模块。
 * - `store.svelte.ts`：`exporter` 的宿主，`setExport*` / 内部同步都写在这里；
 * - `exportRateControl.svelte.ts`：码控四个 setter 的薄包装，写入全部发生在
 *   `editExportUi(...)` 回调里（回调本身就是合规的历史入口），所以是合法写入口；
 * - `exportDefaults.svelte.ts`：进页默认值回填，**必须不进历史**（见该文件注释）。
 * 新增一条要在这里写清理由。
 */
const EXPORT_WRITERS = new Set([
  // 导出状态与 `setExport*` 动作宿主（含并入的码控/预设/文件名 setter，全部走 editExportUi）。
  'lib/exportStore.svelte.ts',
  // 进导出页时的默认值回填、体积试算与暂停恢复：仅 `syncExport*` 刻意不进历史，
  // 由 `export-view-sync.test.mjs` 静态断言不碰 `editExportUi` / `checkpoint`。
  'lib/exportActions.svelte.ts',
]);

const SOURCE_RE = /\.(ts|svelte|js)$/;

// ---------------------------------------------------------------- 源码读取

/** 剥注释（保留字符串，import 的模块说明符在字符串里）。 */
function stripComments(src) {
  let out = '';
  let mode = 'code';
  let quote = '';
  for (let i = 0; i < src.length; i += 1) {
    const c = src[i];
    const d = src[i + 1];
    if (mode === 'code') {
      if (c === '/' && d === '/') { mode = 'line'; i += 1; continue; }
      if (c === '/' && d === '*') { mode = 'block'; i += 1; continue; }
      if (c === '"' || c === "'" || c === '`') { mode = 'str'; quote = c; }
      out += c;
    } else if (mode === 'line') {
      if (c === '\n') { mode = 'code'; out += c; }
    } else if (mode === 'block') {
      if (c === '*' && d === '/') { mode = 'code'; i += 1; continue; }
      if (c === '\n') out += c;
    } else {
      if (c === '\\') { out += c + (d ?? ''); i += 1; continue; }
      if (c === quote) mode = 'code';
      out += c;
    }
  }
  return out;
}

function walk(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, out);
    else if (SOURCE_RE.test(entry.name)) out.push(full);
  }
  return out;
}

const rel = (file) => path.relative(RENDERER, file).split(path.sep).join('/');

/** 相对说明符 → 真实文件；解析不出来（裸包名 / 目录 import 失败）返回 null。 */
function resolveSpec(fromFile, spec) {
  if (!spec.startsWith('.')) return null;
  const base = path.resolve(path.dirname(fromFile), spec);
  for (const cand of [base, `${base}.ts`, `${base}.svelte.ts`, `${base}.svelte`, `${base}.js`,
    path.join(base, 'index.ts')]) {
    try {
      if (fs.statSync(cand).isFile()) return cand;
    } catch { /* 试下一个 */ }
  }
  return null;
}

/**
 * 只认真实语句：行首 `import` / `export … from`。
 *
 * `static` = 模块加载时就会求值的依赖（会成环）；`dynamic` = 函数里的
 * `import('…')`，那是打破重依赖环的既定手法，**不算**环（与 Python 侧
 * 「函数内延迟 import 不算模块级环」同一条口径）。
 */
function specsOf(source) {
  const staticSpecs = [];
  const dynamicSpecs = [];
  for (const re of [
    /^[ \t]*(?:import|export)\b[^;]*?from\s*['"]([^'"]+)['"]/gm,
    /^[ \t]*import\s*['"]([^'"]+)['"]/gm,
  ]) {
    for (const match of source.matchAll(re)) staticSpecs.push(match[1]);
  }
  for (const match of source.matchAll(/\bimport\(\s*['"]([^'"]+)['"]\s*\)/g)) {
    dynamicSpecs.push(match[1]);
  }
  return { staticSpecs, dynamicSpecs };
}

function layerOf(relPath) {
  const [head] = relPath.split('/');
  return head === 'lib' || head === 'views' || head === 'components' ? head : 'other';
}

function loadGraph() {
  const files = walk(RENDERER);
  const graph = new Map();
  const staticGraph = new Map();
  for (const file of files) {
    const { staticSpecs, dynamicSpecs } = specsOf(stripComments(fs.readFileSync(file, 'utf8')));
    graph.set(file, [...staticSpecs, ...dynamicSpecs].map((s) => resolveSpec(file, s)).filter(Boolean));
    staticGraph.set(file, staticSpecs.map((s) => resolveSpec(file, s)).filter(Boolean));
  }
  return { files, graph, staticGraph };
}

// ---------------------------------------------------------------- 规则

function libImportsUi({ files, graph }) {
  const out = [];
  for (const [file, targets] of graph) {
    if (layerOf(rel(file)) !== 'lib') continue;
    for (const target of targets) {
      const layer = layerOf(rel(target));
      if (layer === 'views' || layer === 'components') out.push(`${rel(file)} -> ${rel(target)}`);
    }
  }
  return out.sort();
}

function componentsImportViews({ graph }) {
  const out = [];
  for (const [file, targets] of graph) {
    if (layerOf(rel(file)) !== 'components') continue;
    for (const target of targets) {
      if (layerOf(rel(target)) === 'views') out.push(`${rel(file)} -> ${rel(target)}`);
    }
  }
  return out.sort();
}

function pureTsImportsRunes({ files, graph }) {
  const out = [];
  for (const [file, targets] of graph) {
    const name = rel(file);
    if (!name.endsWith('.ts') || name.endsWith('.svelte.ts')) continue;
    for (const target of targets) {
      if (rel(target).endsWith('.svelte.ts')) out.push(`${name} -> ${rel(target)}`);
    }
  }
  return out.sort();
}

/**
 * 纯 `import type` 说明符（独立成行）。TS 编译后整体擦除，不产生运行期环；
 * 只给 T4（环检测）用，T3 的冻结存量仍按源码 import 统计。
 */
function typeOnlySpecsOf(source) {
  const out = new Set();
  for (const match of source.matchAll(/^[ \t]*import\s+type\b[^;]*?from\s*['"]([^'"]+)['"]/gm)) {
    out.add(match[1]);
  }
  return out;
}

/** Tarjan：返回所有强连通分量（>1 个成员，或自环），每个分量记一条。 */
function libCycles({ files, staticGraph }) {
  const libs = files.filter((f) => layerOf(rel(f)) === 'lib');
  const inLib = new Set(libs);
  const edges = new Map(libs.map((f) => {
    const typeSpecs = typeOnlySpecsOf(stripComments(fs.readFileSync(f, 'utf8')));
    const typeTargets = new Set([...typeSpecs].map((spec) => resolveSpec(f, spec)).filter(Boolean));
    // 去掉纯 `import type` 行后重新取说明符：同一目标若两边都有，仍按运行期边算。
    const runtimeSource = stripComments(fs.readFileSync(f, 'utf8')).replace(
      /^[ \t]*import\s+type\b[^;]*?from\s*['"][^'"]+['"]\s*;?/gm,
      '',
    );
    const runtimeTargets = new Set(
      specsOf(runtimeSource).staticSpecs.map((spec) => resolveSpec(f, spec)).filter(Boolean),
    );
    return [f, (staticGraph.get(f) ?? []).filter((t) => inLib.has(t) && runtimeTargets.has(t))];
  }));

  let counter = 0;
  const index = new Map();
  const low = new Map();
  const stack = [];
  const onStack = new Set();
  const cycles = [];

  const strong = (v) => {
    index.set(v, counter);
    low.set(v, counter);
    counter += 1;
    stack.push(v);
    onStack.add(v);
    for (const w of edges.get(v) ?? []) {
      if (!index.has(w)) {
        strong(w);
        low.set(v, Math.min(low.get(v), low.get(w)));
      } else if (onStack.has(w)) {
        low.set(v, Math.min(low.get(v), index.get(w)));
      }
    }
    if (low.get(v) === index.get(v)) {
      const component = [];
      let w;
      do {
        w = stack.pop();
        onStack.delete(w);
        component.push(w);
      } while (w !== v);
      const selfLoop = (edges.get(v) ?? []).includes(v);
      if (component.length > 1 || selfLoop) cycles.push(component.map(rel).sort().join(' | '));
    }
  };

  for (const file of libs) if (!index.has(file)) strong(file);
  return cycles.sort();
}

const WRITE_RE = /\bexporter\.([A-Za-z_$][\w$]*)\s*(=(?!=)|\+=|-=|\+\+|--)/g;

function exporterWrites({ files }) {
  const out = [];
  for (const file of files) {
    const name = rel(file);
    const layer = layerOf(name);
    if (layer !== 'views' && layer !== 'components') continue;
    const source = stripComments(fs.readFileSync(file, 'utf8'));
    for (const match of source.matchAll(WRITE_RE)) out.push(`${name} exporter.${match[1]}`);
  }
  return out.sort();
}

function libWritersOutsideAllowlist({ files }) {
  const out = [];
  for (const file of files) {
    const name = rel(file);
    if (layerOf(name) !== 'lib' || EXPORT_WRITERS.has(name)) continue;
    const source = stripComments(fs.readFileSync(file, 'utf8'));
    for (const match of source.matchAll(WRITE_RE)) out.push(`${name} exporter.${match[1]}`);
  }
  return out.sort();
}

// ---------------------------------------------------------------- 比对

const BASELINE = JSON.parse(fs.readFileSync(BASELINE_PATH, 'utf8'));

function diff(actual, frozen) {
  const remaining = [...frozen];
  const added = [];
  for (const item of actual) {
    const at = remaining.indexOf(item);
    if (at >= 0) remaining.splice(at, 1);
    else added.push(item);
  }
  return { added, fixed: remaining };
}

function expectFrozen(actual, key, hint) {
  const { added, fixed } = diff(actual, BASELINE[key] ?? []);
  assert.deepEqual(
    { added, fixed },
    { added: [], fixed: [] },
    [
      hint,
      added.length ? `新增违规（必须修代码，不许加白名单）：\n  ${added.join('\n  ')}` : '',
      fixed.length ? `已修好的条目请从 layering-baseline.json 的 "${key}" 删掉：\n  ${fixed.join('\n  ')}` : '',
    ].filter(Boolean).join('\n'),
  );
}

// ---------------------------------------------------------------- 用例

test('T1 lib 不得 import views / components（零容忍）', () => {
  const bad = libImportsUi(loadGraph());
  assert.deepEqual(bad, [], `lib 反向依赖了界面层：\n  ${bad.join('\n  ')}`);
});

test('T2 components 不得 import views（冻结存量）', () => {
  expectFrozen(componentsImportViews(loadGraph()), 'components_import_views',
    'components 借用了视图模块：把共享部分抽到 components/ 或 lib/。');
});

test('T3 纯 .ts 不得 import .svelte.ts（冻结存量）', () => {
  expectFrozen(pureTsImportsRunes(loadGraph()), 'pure_ts_imports_svelte_ts',
    '纯 TS 模块读了 runes：把需要的值当参数传进来，或把该模块改成 .svelte.ts。');
});

test('T4 lib 模块图无环（冻结存量）', () => {
  expectFrozen(libCycles(loadGraph()), 'lib_cycles',
    'lib 内部成环：把「读 store 再调 setter」的胶水挪回 store，或抽共享接口。');
});

test('T5 views / components 不得直写 exporter.*（红线 8，冻结存量）', () => {
  expectFrozen(exporterWrites(loadGraph()), 'view_exporter_writes',
    '界面直接写了导出设置：一律走 setExport*，否则这次改动不进历史、⌘Z 撤不回。');
});

test('T6 lib 里只有 store 与已声明的 setter 模块能写 exporter.*（零容忍）', () => {
  const bad = libWritersOutsideAllowlist(loadGraph());
  assert.deepEqual(bad, [], `lib 里出现了未声明的 exporter 写入方：\n  ${bad.join('\n  ')}\n`
    + '如果确实是合法 setter，把模块加进本文件的 EXPORT_WRITERS 并写清理由。');
});

test('T7 lib 不得再引入 register*Bridge 运行时注入（零容忍）', () => {
  const hits = [];
  for (const file of walk(path.join(RENDERER, 'lib'))) {
    const src = stripComments(fs.readFileSync(file, 'utf8'));
    for (const m of src.matchAll(/\bregister[A-Z][A-Za-z0-9]*Bridge\b/g)) {
      hits.push(`${rel(file)}: ${m[0]}`);
    }
  }
  assert.deepEqual(hits, [], `lib 里出现了被禁止的 register*Bridge：\n  ${hits.join('\n  ')}`);
});
