/**
 * S9：`store ↔ cueInsert` / `store ↔ trackRemoval` 两个环已解开，且不许再长回来。
 *
 * 环的成因很具体：这两个动作模块要读 `app` / 调 `applyCueSnapshot` 等 store 导出，
 * 而 store 为了「只留一行再导出」又 `export { insertCueAt } from './cueInsert.svelte'`，
 * 于是两个模块在加载期互相依赖。ESM 能跑（靠提升），但 `T4 lib 模块图无环`
 * 会把它们记成一个环，且真实风险是「改其中一个的导出顺序时，另一个拿到 undefined」。
 *
 * 做法：删掉 store 的两条再导出，调用方直接从 lib 模块 import。
 * 这条测试盯住三件事：不再有再导出、调用方都从 lib 进、动作本身还在。
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.join(HERE, '..', 'renderer', 'src');
const STORE = path.join(SRC, 'lib', 'store.svelte.ts');

const read = (rel) => fs.readFileSync(path.join(SRC, rel), 'utf8');
const stripComments = (text) =>
  text.replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/\/\/[^\n]*/g, ' ');

const MOVED = {
  insertCueAt: 'lib/cueInsert.svelte.ts',
  clearOriginalTrack: 'lib/trackRemoval.svelte.ts',
  removeTranslationTrack: 'lib/trackRemoval.svelte.ts',
};

function walk(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, out);
    else if (/\.(svelte|ts)$/.test(entry.name)) out.push(full);
  }
  return out;
}

test('store 不再从这两个模块再导出（那两条边就是环）', () => {
  const code = stripComments(fs.readFileSync(STORE, 'utf8'));
  for (const mod of ['cueInsert.svelte', 'trackRemoval.svelte']) {
    assert.equal(
      new RegExp(`from\\s*['"]\\./${mod.replace('.', '\\.')}['"]`).test(code),
      false,
      `store 又 import/再导出了 ${mod}——环会立刻回来（T4 会红）`,
    );
  }
});

test('三个动作仍然从各自的 lib 模块导出', () => {
  for (const [name, rel] of Object.entries(MOVED)) {
    const code = fs.readFileSync(path.join(SRC, rel), 'utf8');
    assert.ok(
      new RegExp(`export\\s+(async\\s+)?function\\s+${name}\\b`).test(code),
      `${rel} 里找不到 export function ${name}`,
    );
  }
});

test('调用方一律从 lib 模块 import，不从 store 拿', () => {
  const offenders = [];
  for (const file of walk(SRC)) {
    const rel = path.relative(SRC, file).split(path.sep).join('/');
    if (rel === 'lib/store.svelte.ts') continue;
    if (Object.values(MOVED).includes(rel)) continue; // 定义模块自己不算调用方
    const code = stripComments(fs.readFileSync(file, 'utf8'));
    for (const [name, target] of Object.entries(MOVED)) {
      if (!new RegExp(`\\b${name}\\b`).test(code)) continue;
      const fromStore = new RegExp(
        `import\\s*\\{[^}]*\\b${name}\\b[^}]*\\}\\s*from\\s*['"][^'"]*lib/store\\.svelte['"]`,
        's',
      ).test(code);
      if (fromStore) offenders.push(`${rel}: ${name} 仍从 store 取`);
      // import 说明符不带 .ts 后缀：'../lib/trackRemoval.svelte' 或同目录 './trackRemoval.svelte'
      const spec = target.replace(/\.ts$/, '').replace(/^lib\//, '(?:lib/|\\./)');
      const fromLib = new RegExp(
        `import\\s*\\{[^}]*\\b${name}\\b[^}]*\\}\\s*from\\s*['"][^'"]*${spec}['"]`,
        's',
      ).test(code);
      if (!fromLib) offenders.push(`${rel}: ${name} 没有从 ${target} import`);
    }
  }
  assert.deepEqual(offenders, [], `调用方还在走 store 的旧入口：\n  ${offenders.join('\n  ')}`);
});
