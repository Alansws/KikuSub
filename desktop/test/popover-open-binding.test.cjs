'use strict';

/**
 * 守卫：`<PopoverControl>` 的 `open` 必须是**双向绑定**（`bind:open`）。
 *
 * ## 为什么变成用例
 *
 * 2026-12-11 用户报障：CLI Agent 转录完整片、侧栏「Agent 托管动态」里 80 条记录
 * 都在，但顶栏的「撤销 / 重做历史」面板写着「还没有可回溯的操作 · 全部操作 0/50」。
 * 服务端时间线其实有 37 步（`GET /api/cues/history` 直接查得到）。
 *
 * 根因不是服务端，是 2026-12-09 的 `74402de`（顶栏「⋯」与撤销历史迁到
 * `PopoverControl`）把历史面板写成了**单向** `open={cueHistory.open}`，触发器又用
 * 原语内部的 `toggle`。于是点击只翻转了原语自己的局部 `open`：
 *   - 面板渲染出来了（看起来正常），
 *   - 但 store 里的 `cueHistory.open` 永远是 `false`，
 *   - `toggleCueHistory()` / `loadCueHistory()` 从未被调用，
 *   - `store.svelte.ts` 里所有 `if (cueHistory.open) void loadCueHistory()` 的刷新
 *     钩子同时失效——面板开着时，CLI 写盘也不会刷新。
 *
 * 这类 bug 编译期、类型检查、SFC 语法检查全都看不出来：单向绑定是完全合法的
 * Svelte 写法，只是「原语自己开关」的语义下必然错。所以按机械判据守住：
 *
 * ## 判据
 *
 * 扫 `desktop/renderer/src/**\/*.svelte` 里的 `<PopoverControl>` 开标签：
 *   - 不传 `open`（非受控，由原语自己管）→ 允许；
 *   - 传了 `open` → 必须是 `bind:open`，`open={...}` 一律报错。
 *
 * 新增浮层请照抄 `TrackBar.svelte` / `LexiconLookupPopover.svelte` 的写法：
 * `bind:open` + 触发器回调走**自己 store 的**开关函数（它负责拉数据）。
 */

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const SRC = path.join(__dirname, '..', 'renderer', 'src');

function walk(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, out);
    else if (entry.name.endsWith('.svelte')) out.push(full);
  }
  return out;
}

/**
 * 取出所有 `<PopoverControl ...>` 开标签。
 *
 * 只认「行首到 `>` 为止」的朴素写法（本仓库的用法都是这种），不引 Svelte 解析器：
 * 守卫要在 `node --test` 里零依赖跑起来。
 */
function openTags(text) {
  // 箭头函数的 `=>` 会被下面「截到第一个 `>`」的朴素扫描误判成标签结束
  // （`onclose={() => …}` 很常见），先把它抹平成 `=`：判据只关心属性名，不受影响。
  const scan = text.replace(/=>/g, '=');
  const tags = [];
  const re = /<PopoverControl\b([\s\S]*?)\/?>/g;
  for (const m of scan.matchAll(re)) {
    const body = m[1];
    const line = scan.slice(0, m.index).split('\n').length;
    tags.push({ body, line });
  }
  return tags;
}

/** 收集「传了单向 open」的违规点。 */
function oneWayOpens() {
  const offenders = [];
  for (const file of walk(SRC)) {
    const rel = path.relative(SRC, file).replace(/\\/g, '/');
    const text = fs.readFileSync(file, 'utf8');
    if (!text.includes('<PopoverControl')) continue;
    for (const { body, line } of openTags(text)) {
      // `bind:open` / `bind:open={...}` 是双向；其余形如 `open=` 的都是单向。
      const attrs = body
        .replace(/\{[^{}]*\}/g, '{}') // 花括号表达式里出现 `open=` 的可能（字符串）先抹平
        .split(/\s+/)
        .filter(Boolean);
      for (const attr of attrs) {
        if (!attr.startsWith('open')) continue;
        offenders.push(`${rel}:${line} -> ${attr}`);
      }
    }
  }
  return offenders;
}

test('PopoverControl 的 open 必须用 bind:open（单向 open= 会让 store 永远不知道面板开着）', () => {
  const offenders = oneWayOpens();
  assert.deepEqual(
    offenders,
    [],
    [
      '以下 <PopoverControl> 传了单向 open（应为 bind:open）：',
      ...offenders.map((item) => `  - ${item}`),
      '',
      '单向 open 的后果：原语内部 toggle 只改自己的局部状态，',
      'store 的 open 恒为 false —— 打开时不拉数据，开着时也不刷新。',
    ].join('\n'),
  );
});

test('至少扫到一处 bind:open（防止正则失效导致用例变成永真）', () => {
  let bound = 0;
  for (const file of walk(SRC)) {
    const text = fs.readFileSync(file, 'utf8');
    bound += (text.match(/bind:open/g) || []).length;
  }
  assert.ok(bound >= 5, `扫到的 bind:open 只有 ${bound} 处，正则可能失效了`);
});
