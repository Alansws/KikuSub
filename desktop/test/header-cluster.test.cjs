'use strict';

/**
 * 守卫：表头右端那一簇（疑难胶囊 + 校对断点徽章）不许再自己 `right:` 到父级坐标。
 *
 * 2026-12-09 报障：疑难胶囊与断点徽章**叠在一起**，用户截图里旗标、铅笔与「2/2」
 * 糊成一团。根因是 `ReviewBookmarkChip.svelte` 的 `.bk-wrap` 写了
 * `position:absolute; right:52px`——它脱离 `.hdr-tools` 的 flex 流，父级只量到胶囊
 * 的宽度，徽章又钉在同一个右缘上，于是两者占同一块像素。
 *
 * 这类 bug 编译期完全看不出来（两个组件各自都「对」），只能在结构上守：
 *   - 表头簇的定位只归 `ReviewTable.svelte` 的 `.hdr-tools`；
 *   - 被它包住的子组件里，`.bk-wrap` / `.fg` 不许出现 `position:absolute` 或 `right:`。
 */

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const REVIEW = path.join(__dirname, '..', 'renderer', 'src', 'components', 'review');

function styleOf(file) {
  const text = fs.readFileSync(path.join(REVIEW, file), 'utf8');
  const m = text.match(/<style>([\s\S]*?)<\/style>/);
  assert.ok(m, `${file} 没有 <style> 块`);
  return m[1];
}

/**
 * 取某个选择器的规则体（只认最外层，够用且不引依赖）。
 *
 * 注释要先剥掉：这些样式块里都写着「为什么这么写」的长注释，里面会提到
 * `position:absolute` 这类词（正是这次要禁的东西），不剥会把注释当声明。
 */
function ruleBody(css, selector) {
  const clean = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const re = new RegExp(`(?:^|\\n)\\s*${escaped}\\s*\\{([^}]*)\\}`, 'm');
  const m = clean.match(re);
  return m ? m[1] : '';
}

test('断点徽章在表头簇里是流内元素，不自己绝对定位', () => {
  const body = ruleBody(styleOf('ReviewBookmarkChip.svelte'), '.bk-wrap');
  assert.ok(body, '找不到 .bk-wrap 的样式');
  assert.ok(
    !/position\s*:\s*absolute/.test(body),
    '.bk-wrap 不许 position:absolute：它会脱离 .hdr-tools 的 flex 流，和疑难胶囊叠在一起',
  );
  assert.ok(
    !/(^|[;\s])right\s*:/.test(body),
    '.bk-wrap 不许自己写 right: —— 表头右端的定位只归 .hdr-tools 管',
  );
});

test('疑难胶囊也不自己绝对定位', () => {
  const body = ruleBody(styleOf('UncertainCueBar.svelte'), '.fg');
  assert.ok(body, '找不到 .fg 的样式');
  assert.ok(!/position\s*:\s*absolute/.test(body), '.fg 不许 position:absolute（表头簇由 .hdr-tools 排）');
});

test('表头簇本身仍是绝对定位的整体，并且给右侧动作列留出位置', () => {
  const table = fs.readFileSync(path.join(REVIEW, 'ReviewTable.svelte'), 'utf8');
  const body = ruleBody(table.match(/<style>([\s\S]*?)<\/style>/)[1], '.hdr-tools');
  assert.ok(body, '找不到 .hdr-tools 的样式');
  assert.match(body, /position\s*:\s*absolute/, '.hdr-tools 负责表头右端的整体定位');
  assert.match(body, /display\s*:\s*inline-flex/, '.hdr-tools 必须是 flex：子项靠它并排');
});

test('页边里的疑难小旗是固定占位的一格，不是覆盖在质检记号上的浮层', () => {
  const table = fs.readFileSync(path.join(REVIEW, 'ReviewTable.svelte'), 'utf8');
  const css = table.match(/<style>([\s\S]*?)<\/style>/)[1];
  const flag = ruleBody(css, '.cue-flag');
  assert.ok(flag, '找不到 .cue-flag 的样式');
  assert.ok(
    !/position\s*:\s*absolute/.test(flag),
    '.cue-flag 不许绝对定位：它会压在质检记号（朱点 / 打勾 / 铅笔）上',
  );
  assert.match(flag, /flex\s*:\s*0\s+0\s+10px/, '.cue-flag 必须是固定 10px 的一格，没标记时也要占位');
  // 模板里必须无条件渲染这一格（只在有标记时插进 flex 流会把句号列挤歪）
  const markup = table.match(/<span\s+class="cue-flag"[\s\S]*?<\/span>/);
  assert.ok(markup, '模板里找不到 .cue-flag');
  assert.ok(
    !/\{#if flagged\}\s*<span\s+class="cue-flag"/.test(table),
    '.cue-flag 必须无条件渲染（用 class:on 控制显影），否则句号列会随标记左右跳',
  );
});
