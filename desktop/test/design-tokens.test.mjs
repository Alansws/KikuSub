/**
 * 设计令牌「文档 ↔ 代码」对账（2026-12-11 阶段 e / G2）。
 *
 * ## 为什么需要
 *
 * `DESIGN.md §2` 用两张表列出 17 个语义令牌的 hex，`app.css` 用 OKLCH 公式生成同一批颜色。
 * 这是**同一份数据的两个表述**，而且只有 `theme-preview.test.mjs` 那一半被守卫
 * （它只管 `themes.ts ↔ app.css` 的 6 个 key，**完全不看 DESIGN.md**）。
 *
 * 2026-12-11 实测的漂移：`--ink-3` 浅色文档写 `#67696C`、代码解析是 `#5E6164`；
 * 暗色的 `--canvas / --paper / --surface …` 在 `DESIGN.md §2.2` 与
 * `review-console §3.4.25` 各写一份，且都还是三修前的旧值。
 *
 * 结论：**hex 不应该出现在文档里**（阶段 e 把它们删了，只留「语义角色 → token 名」）。
 * 这个守卫就是那次删除的替代品——文档不再抄值，代码里改了也不会有人看不见。
 *
 * ## 判据
 *
 * 1. `DESIGN.md` 里不再出现任何 `#RRGGBB`（例外：三条带用途说明的物理阴影写法，见 ALLOW）；
 * 2. `DESIGN.md` 提到的每个 `--token` 必须真的在 `app.css` 里定义（否则是幽灵令牌）；
 * 3. `app.css` 的语义令牌家族（surface / hairline / text / focus / status 五档）不许被删。
 *
 * 第 2 条防的是「文档讲了一个已经不存在的令牌」，第 3 条防的是「顺手清理把令牌删了」。
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.join(HERE, '..', '..');
const DESIGN = fs.readFileSync(path.join(REPO, 'DESIGN.md'), 'utf8');
const APP_CSS = fs.readFileSync(path.join(HERE, '..', 'renderer', 'src', 'app.css'), 'utf8');

/**
 * `DESIGN.md` 里允许出现的 hex。
 *
 * 目前为空：色值一律以 `app.css` 为准，文档只写语义。真要加，必须是
 * 「不能从 app.css 反推出来、且不随主题变化」的常量（例如某个第三方品牌色），
 * 并在同一行写清为什么它不该进 CSS。
 */
const ALLOWED_HEX = new Set([
  // 反模式条文里的「纯白」是**语义指代**（禁止把 #FFFFFF 当画布），不是某个令牌的值。
  '#FFFFFF',
]);

/**
 * 长得像 `--token` 但不是 CSS 令牌的东西（CLI 长选项）。
 *
 * 白名单必须保持极小：正常情况下一份设计文档里不该出现 CSS 之外的 `--xxx`。
 */
const NOT_CSS_TOKENS = new Set(['--screenshot']);

/** `app.css` 里出现过的令牌名。 */
function cssTokens() {
  const out = new Set();
  for (const match of APP_CSS.matchAll(/--([a-z0-9-]+)\s*:/gi)) out.add(`--${match[1].toLowerCase()}`);
  return out;
}

test('DESIGN.md 不再抄色值（唯一来源是 app.css 的 OKLCH 公式）', () => {
  const offenders = [];
  for (const [index, line] of DESIGN.split('\n').entries()) {
    for (const match of line.matchAll(/#[0-9A-Fa-f]{6}\b/g)) {
      if (ALLOWED_HEX.has(match[0].toUpperCase())) continue;
      offenders.push(`DESIGN.md:${index + 1}  ${match[0]}  ${line.trim().slice(0, 70)}`);
    }
  }
  assert.deepEqual(
    offenders,
    [],
    'DESIGN.md 里又写了 hex——色值以 app.css 为准，文档只写「语义角色 → token 名」：\n' +
      offenders.join('\n') +
      '\n\n新增色请改 app.css 的 OKLCH 色阶，再用主题缩略图看效果（theme-preview 守卫会对账）。',
  );
});

test('DESIGN.md 提到的每个 --token 都真实存在于 app.css', () => {
  const tokens = cssTokens();
  const ghosts = [];
  for (const [index, line] of DESIGN.split('\n').entries()) {
    for (const match of line.matchAll(/`(--[a-z0-9-]+)`/g)) {
      if (NOT_CSS_TOKENS.has(match[1])) continue;
      if (!tokens.has(match[1])) ghosts.push(`DESIGN.md:${index + 1}  ${match[1]}`);
    }
  }
  assert.deepEqual(ghosts, [], '文档讲了 app.css 里不存在的令牌（幽灵令牌）：\n' + ghosts.join('\n'));
});

test('五档语义令牌家族仍然完整（surface / hairline / text / focus / status）', () => {
  const tokens = cssTokens();
  const required = [
    // surface
    '--canvas', '--paper', '--surface', '--raise', '--well', '--input-bg', '--bg-inspector', '--stage-bg',
    // hairline
    '--line', '--line-2', '--rule',
    // text
    '--ink', '--ink-2', '--ink-3',
    // focus
    '--accent', '--accent-ui', '--accent-text',
    // status
    '--danger', '--warn', '--success',
  ];
  const missing = required.filter((token) => !tokens.has(token));
  assert.deepEqual(missing, [], 'app.css 缺了语义令牌（五档是界面唯一的颜色入口）：\n' + missing.join('\n'));
});
