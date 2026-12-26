/**
 * 前端规范守卫（2026-12 前端设计规范 §3 P2）。
 *
 * ## 为什么放进 `desktop/test/`
 *
 * 规范里有 5 条能机械判的规则，但它们全是「改一次代码就可能悄悄退回去」的东西：
 *
 *   1. 裸 `<select>` / 裸 `<input type=checkbox>` / 旧 `.switch` 的数量；
 *   2. `components/ui/` 之外的裸动作 `<button>` 数量；
 *   3. 同一父容器里 `MacButton variant="secondary"` 与 `variant="ghost"` 混排；
 *   4. 图标按钮缺 `title` 或 `aria-label`；
 *   5. `.svelte` 里硬编码 `font-family` 与 `font-size: Npx` 的数量。
 *
 * 写在 `tools/check/` 下的独立脚本不会被任何人跑；写在这里就随
 * `npm run test:main` 与 `tools/check/tier.sh` 自动执行，跟其它 900+ 条单测同一个门禁。
 *
 * ## 棘轮（只降不升）
 *
 * 第 1/2/5 条用基线文件 `ui-hygiene-baseline.json`：当前值 **≤** 基线即通过。
 * 迁移推进后把基线调低（`node test/ui-hygiene.test.mjs --update` 可自动重写），
 * 但**任何情况下不许调高**——调高就是「规范回退」。
 *
 * 第 3/4 条没有基线：它们必须**恒为 0**，出现即报错。
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

const HERE = import.meta.dirname;
const SRC = path.join(HERE, '..', 'renderer', 'src');
const UI_DIR = path.join(SRC, 'components', 'ui');
const BASELINE_PATH = path.join(HERE, 'ui-hygiene-baseline.json');

// ---------------------------------------------------------------- 工具

function walk(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, out);
    else if (entry.name.endsWith('.svelte')) out.push(full);
  }
  return out;
}

const FILES = walk(SRC).map((file) => ({
  rel: path.relative(SRC, file).replace(/\\/g, '/'),
  abs: file,
  raw: fs.readFileSync(file, 'utf8'),
}));

/**
 * 把注释与 `<style>` 块**等长抹成空格**，只留「真会被渲染」的标记。
 *
 * 关键是**保持长度与换行**：这样匹配到的下标可以直接换算回源码行号。
 * 第一版是「删掉」，于是报出来的行号全是删完之后的偏移量 —— 指到别人的代码上，
 * 拿到报错还得自己找（本守卫第一版就坑了一次）。
 */
function blankOut(text, regex) {
  return text.replace(regex, (chunk) => chunk.replace(/[^\n]/g, ' '));
}

function markupOf(raw) {
  let out = blankOut(raw, /<style>[\s\S]*?<\/style>/g);
  out = blankOut(out, /<!--[\s\S]*?-->/g);
  out = blankOut(out, /\/\*[\s\S]*?\*\//g);
  return blankOut(out, /^[ \t]*\/\/.*$/gm);
}

/** `<style>` 块内容 + 它在文件里的起始下标（用于把 style 内的偏移换算成文件行号）。 */
function cssOf(raw) {
  const m = raw.match(/<style>([\s\S]*?)<\/style>/);
  return m ? { css: m[1], offset: m.index + '<style>'.length } : { css: '', offset: 0 };
}

function countIn(regex) {
  let total = 0;
  for (const file of FILES) {
    const hits = markupOf(file.raw).match(regex);
    if (hits) total += hits.length;
  }
  return total;
}

function cssCountIn(regex) {
  let total = 0;
  for (const file of FILES) {
    const hits = cssOf(file.raw).css.match(regex);
    if (hits) total += hits.length;
  }
  return total;
}

/**
 * 从标记里抠出某个标签的**完整**属性串。
 *
 * 不能用 `/<Tag\b([^>]*)>/` —— 属性里的箭头函数（`onclick={() => ...}`）自带
 * 一个 `>`，正则会在那里截断，于是 `title=` / `ariaLabel=` 全被切掉，
 * 明明是合规的按钮会被误报成缺无障碍名（本守卫第一版就这么假红了 19 处）。
 *
 * 这里按字符扫：花括号深度为 0 且不在引号里时遇到的 `>` 才是标签结束。
 */
function tagsOf(markup, name) {
  const out = [];
  const open = `<${name}`;
  let index = 0;
  while ((index = markup.indexOf(open, index)) !== -1) {
    let i = index + open.length;
    let depth = 0;
    let quote = '';
    for (; i < markup.length; i += 1) {
      const ch = markup[i];
      if (quote) {
        if (ch === quote) quote = '';
        continue;
      }
      if (ch === '"' || ch === "'") quote = ch;
      else if (ch === '{') depth += 1;
      else if (ch === '}') depth -= 1;
      else if (ch === '>' && depth === 0) break;
    }
    out.push({ attrs: markup.slice(index + open.length, i), at: index });
    index = i + 1;
  }
  return out;
}

function loadBaseline() {
  return JSON.parse(fs.readFileSync(BASELINE_PATH, 'utf8'));
}

// ---------------------------------------------------------------- 1. 裸控件数量

/**
 * 裸控件：必须走原语的三种。
 *
 * 判据刻意只看**标记**（去掉注释与 style 块），否则「注释里写了 `<select>`」
 * 会被算成违规——本次迁移把 13 处注释写成「裸 `<select>` → SelectControl」，
 * 一加注释就红是典型的假红。
 */
test('裸 <select> 已全部迁到 SelectControl（必须为 0）', () => {
  const hits = [];
  for (const file of FILES) {
    if (file.rel.startsWith('components/ui/')) continue;
    if (/<select[\s>]/.test(markupOf(file.raw))) hits.push(file.rel);
  }
  assert.deepEqual(hits, [], '还有文件直接写 <select>，请迁到 ui/SelectControl.svelte：\n' + hits.join('\n'));
});

test('裸 <input type="checkbox"> 已全部迁到 CheckBox（必须为 0）', () => {
  const hits = [];
  for (const file of FILES) {
    if (file.rel.startsWith('components/ui/')) continue;
    if (/type=["']checkbox["']/.test(markupOf(file.raw))) hits.push(file.rel);
  }
  assert.deepEqual(
    hits,
    [],
    '还有文件直接写 <input type="checkbox">，请迁到 ui/CheckBox.svelte：\n' + hits.join('\n'),
  );
});

test('旧 .switch 类已全站退役（app.css 与组件都必须为 0）', () => {
  const appCss = fs.readFileSync(path.join(SRC, 'app.css'), 'utf8');
  assert.ok(!/\.switch\s*\{/.test(appCss), 'app.css 里还有 .switch 定义');
  // 只认**独立**的 `switch` 类名：`engine-switch` / `switch-row` 是布局类，
  // 与开关本体无关（ParamPanel 的「标签 + 开关」那一行、顶栏引擎切换器）。
  const hits = FILES.filter((f) =>
    /class="[^"]*(?<![\w-])switch(?![\w-])[^"]*"/.test(markupOf(f.raw)),
  ).map((f) => f.rel);
  assert.deepEqual(hits, [], '还有组件用旧 .switch，请迁到 ui/ToggleSwitch.svelte：\n' + hits.join('\n'));
});

// ---------------------------------------------------------------- 2. 裸动作按钮（棘轮）

/**
 * 结构性豁免（不算「裸动作按钮」）：
 *
 * - `role="menuitem"`：下拉 / 右键菜单项（后续可抽 `MenuItem`，本轮不做）；
 * - `role="tab"` / `role="switch"` / `role="checkbox"`：原语内部形态；
 * - 带 `data-row-hit` 的可点击列表行 / 卡片 / 侧栏项；
 * - 行内 / 表头的 18–20px 微控件（`.row-btn` / `.fg-step` / `.bk-chip` 等）：
 *   它们必须压在行高里，换成 24px 的 MacButton 会把表格行撑开。
 *
 * 豁免靠**类名白名单**判定，加新白名单必须在同一行写理由。
 */
const STRUCTURAL_CLASSES = [
  'ins-scrim', // 紧凑检查器的透明关闭遮罩层（无可见图形，不是动作按钮；同 ModalSheet scrim 豁免）
  'toast-act', // 右下角 Toast 内的行内文字动作链接（行内微操作，换 MacButton 会撑高提示条）
  'toast-close', // 右下角 Toast 的 18px 关闭图标按钮（压在提示条行高内）
  'row-btn', // 核对表行内悬浮图标（18×19，热区靠伪元素，撑不开就压行高）
  'fg-step', // 疑难句筛选的上/下/清除微按钮（15×18）
  'fg-count', // 疑难句计数开关（18px，表头零增高约束）
  'fg-accept', // 疑难胶囊表头 18px 一键验收微按钮（与 fg-step / fg-count 同受表头零增高约束）
  'unc-pop-backdrop', // 疑难备注浮层的透明关闭遮罩层（无可见图形，同 ins-scrim 豁免）
  'bk-chip', // 校对断点徽标（20px，表头零增高约束）
  'st-action', // 底栏 18px 状态胶囊按钮（MacButton 会撑高 24px 底栏）
  'detail-btn', // 引擎卡「详情」展开器（现在是 MacButton，留着防回退）
  'menu-item', // 菜单项（多数已带 role="menuitem"，这里兜底）
  'sb-item', // 侧栏项（整行可点，不是动作按钮）
  'sb-edge-hit', // 侧栏右缘 6px 透明双击折叠热区（无可见按钮框，同 ins-scrim 豁免）
  'op-row', // 结构操作行（整行可点）
  'lx-tag', // 词库收录面板的快捷标签胶囊（13px 高，压在折叠区里，换 MacButton 会撑高面板）
  'lx-tag-link', // 同一折叠区里的一行小字链接（「一键转成标签」）
  'parent-badge', // 词卡上的母卡角标（↳ 耳舐め，点击定位母卡，10px）
  'family-pill', // 词卡底角的「衍生 N」轻胶囊（17px 高，卡内零增高约束）
  'ex-src', // 例句出处小字（同片时可点跳回核对台试听，10px）
  'flash-flip', // 闪卡复习的「看答案」大按钮（居中主操作，不是一枚 24px 图标按钮）
  'grade', // 闪卡复习的三档评分按钮（1/2/3 横排，宽度按文字）
  'im-card', // 导入模式选择大卡片（整张卡片作为选项，非行内小按钮）
  'tag-pill', // 词库卡片/列表内的标签胶囊（点击即筛选，16px 紧凑胶囊，换 MacButton 会撑高行/卡）
  'tp-x', // 标签选择器已选标签的移除 × 微按钮（12px 内嵌，压在胶囊内）
  'tp-chip', // 标签选择器候选标签胶囊（联想/快捷点选）
  'meaning', // 词库卡片内点击显隐的遮罩释义文本行（非动作按钮）
  'r-meaning', // 词库列表行内点击显隐的遮罩释义文本单元格
  'missing-row', // 词库体检缺释义列表的整行可点击条（同 op-row）
  'attach-item', // 词族挂靠弹层的整行可点击词条（同 op-row）
  'ungrouped-term', // 未归组词条行的词名点击区（打开详情抽屉）
  'discover-toggle', // 词族页「潜在词族建议」整行折叠触发头
  'ungrouped-head', // 词族页「未归组词条」整行折叠触发头
  'ctx-backdrop', // 右键菜单透明点击关闭遮罩层（无可见图形，同 ins-scrim / unc-pop-backdrop 豁免）
  'col-toggle', // 导入页作品文件夹卡片整行折叠触发头（同 discover-toggle / ungrouped-head）
  'col-member-btn', // 作品文件夹成员列表整行可点击项（同 op-row / sb-item）
  'col-modal-opt', // 作品文件夹风格/移动弹层的整行可点击选项（同 attach-item / op-row）
];

function bareActionButtons() {
  const out = [];
  for (const file of FILES) {
    if (file.rel.startsWith('components/ui/')) continue;
    const markup = markupOf(file.raw);
    for (const match of markup.matchAll(/<button\b([^>]*)>/g)) {
      const attrs = match[1];
      if (/role=["'](menuitem|tab|switch|checkbox|option)["']/.test(attrs)) continue;
      if (/data-row-hit|data-flag-filter|data-ctx-/.test(attrs)) continue;
      const cls = attrs.match(/class=["']([^"']*)["']/)?.[1] ?? '';
      if (STRUCTURAL_CLASSES.some((name) => new RegExp(`\\b${name}\\b`).test(cls))) continue;
      const line = markup.slice(0, match.index).split('\n').length;
      out.push(`${file.rel}:${line}  <button class="${cls}">`);
    }
  }
  return out;
}

test('裸动作 <button> 只降不升（棘轮基线）', () => {
  const baseline = loadBaseline();
  const offenders = bareActionButtons();
  assert.ok(
    offenders.length <= baseline.bareButtons,
    `裸动作按钮从基线 ${baseline.bareButtons} 涨到 ${offenders.length}。` +
      '新增的请改用 MacButton / IconButton / TabBar；确实必须裸写就在 STRUCTURAL_CLASSES 里加类名并写理由。\n' +
      offenders.slice(0, 12).join('\n'),
  );
});

// ---------------------------------------------------------------- 3. 混档按钮组（恒为 0）

/**
 * 同一父容器里 `secondary`（带框）与 `ghost`（无框）并排 —— 规范 R1 的头号问题：
 * 用户会把无框那颗当成状态说明。
 *
 * 判定方式：把模板按「标签层级」粗分块（以缩进为近似），同一缩进块内同时出现
 * 两种 variant 就报错。允许显式豁免：在块内写 `<!-- tier-mix-ok: 理由 -->`。
 */
test('全站 tier-mix-ok 豁免必须清零（必须为 0）', () => {
  const hits = [];
  for (const file of FILES) {
    if (file.rel.startsWith('components/ui/')) continue;
    const rawLines = file.raw.split('\n');
    rawLines.forEach((line, index) => {
      if (line.includes('tier-mix-ok')) hits.push(`${file.rel}:${index + 1}`);
    });
  }
  assert.deepEqual(hits, [], '禁止新增或保留 tier-mix-ok 豁免：\n' + hits.join('\n'));
});

test('同一操作组不混用 secondary 与 ghost（必须为 0）', () => {
  const offenders = [];
  for (const file of FILES) {
    if (file.rel.startsWith('components/ui/')) continue;
    const rawLines = file.raw.split('\n');
    const markup = markupOf(file.raw);
    const lines = markup.split('\n');
    const hits = [];

    const hasNearbyExemption = (lineNo) => {
      for (let d = 1; d <= 2; d += 1) {
        const idx = lineNo - 1 - d;
        if (idx >= 0 && /<!--\s*tier-mix-ok:\s*\S+/.test(rawLines[idx])) return true;
      }
      return false;
    };

    for (const tag of tagsOf(markup, 'MacButton')) {
      const line = markup.slice(0, tag.at).split('\n').length;
      const indent = lines[line - 1].match(/^\s*/)[0].length;
      const m = tag.attrs.match(/variant="(secondary|ghost)"/);
      if (m) {
        hits.push({ variant: m[1], line, indent });
        continue;
      }
      const tm = tag.attrs.match(/variant=\{[^}]*\?\s*'(ghost|secondary)'\s*:\s*'(ghost|secondary)'\s*\}/);
      if (tm && tm[1] !== tm[2]) {
        hits.push({ variant: 'mixed-ternary', line, indent });
      }
    }

    for (const tag of tagsOf(markup, 'IconButton')) {
      const line = markup.slice(0, tag.at).split('\n').length;
      const indent = lines[line - 1].match(/^\s*/)[0].length;
      const m = tag.attrs.match(/variant="(secondary|ghost|toolbar)"/);
      const variant = m ? m[1] : 'ghost';
      if (variant === 'secondary' || variant === 'ghost') {
        hits.push({ variant, line, indent });
      }
    }

    hits.sort((a, b) => a.line - b.line);
    for (let i = 1; i < hits.length; i += 1) {
      const a = hits[i - 1];
      const b = hits[i];
      if (a.variant === b.variant) continue;
      if (Math.abs(a.line - b.line) > 4) continue;
      if (Math.abs(a.indent - b.indent) > 2) continue;
      if (hasNearbyExemption(a.line) || hasNearbyExemption(b.line)) continue;
      const between = lines.slice(a.line, b.line - 1).join('\n');
      if (/\{[:#/]/.test(between)) continue;
      offenders.push(
        `${file.rel}:${a.line}(${a.variant}) ↔ ${b.line}(${b.variant})  —— ${lines[b.line - 1].trim().slice(0, 50)}`,
      );
    }
  }
  assert.deepEqual(
    offenders,
    [],
    '相邻的 secondary 与 ghost 属于同一操作组（R1）：统一档位：\n' + offenders.join('\n'),
  );
});

// ---------------------------------------------------------------- 4. 图标无障碍（恒为 0）

/**
 * 图标按钮必须有 `title` **和** `aria-label`/`ariaLabel`。
 *
 * 2026-12 复核时全站有 6 处缺口，靠人眼审不出来（图标本身看得见，缺的只有
 * 屏幕阅读器与悬停提示）。这条锁 0，新写的漏了立刻红。
 */
test('图标按钮必须同时有 title 与 aria-label（必须为 0）', () => {
  const offenders = [];
  for (const file of FILES) {
    // 原语自身由 ui-primitives.test.mjs 守（IconButton 会自动生成 title，
    // ModalSheet 的关闭钮有 aria-label 就够）——这里只管页面层。
    if (file.rel.startsWith('components/ui/')) continue;
    const markup = markupOf(file.raw);
    for (const tag of tagsOf(markup, 'button')) {
      const { attrs, at } = tag;
      const close = markup.indexOf('</button>', at);
      const inner = close === -1 ? '' : markup.slice(at + attrs.length + 8, close);
      const isIconOnly = !/[\u4e00-\u9fa5A-Za-z0-9]/.test(inner.replace(/<[^>]*>/g, '').trim());
      if (!isIconOnly) continue;
      // 豁免一：**透明点击层**（遮罩 / 空白关闭区 / 拖动把手 / 0×0 定位锚点）。
      // 它们没有可见图形，`title` 悬停提示在整屏遮罩上只会帮倒忙；
      // `aria-label` 才是它们真正需要的无障碍名。
      if (/aria-hidden="true"/.test(attrs)) continue;
      if (/\b(scrim|backdrop|handle|anchor|scrim-layer)\b/.test(attrs)) continue;
      // `{title}` 是 Svelte 的简写绑定，等同于 `title={title}`，必须认。
      const hasTitle = /\btitle\s*=/.test(attrs) || /\{title\}/.test(attrs);
      const hasAria = /aria-label\s*=/.test(attrs);
      if (hasTitle && hasAria) continue;
      const line = markup.slice(0, at).split('\n').length;
      offenders.push(`${file.rel}:${line}  title=${hasTitle} aria-label=${hasAria}`);
    }
    // MacButton[icon] 也必须两样齐全（IconButton 会自动生成，这里是兜底）。
    for (const tag of tagsOf(markup, 'MacButton')) {
      const { attrs, at } = tag;
      if (!/(?<![\w-])icon(?![\w-])/.test(attrs)) continue;
      const hasTitle = /\btitle\s*=/.test(attrs) || /\{title\}/.test(attrs);
      if (hasTitle && /ariaLabel\s*=/.test(attrs)) continue;
      const line = markup.slice(0, at).split('\n').length;
      offenders.push(`${file.rel}:${line}  MacButton[icon] 缺 title 或 ariaLabel`);
    }
  }
  assert.deepEqual(offenders, [], '图标按钮缺无障碍名（用 ui/IconButton 可编译期根治）：\n' + offenders.join('\n'));
});

// ---------------------------------------------------------------- 5. 字体硬编码（棘轮）

test('.svelte 不硬编码 font-family 字符串（必须为 0）', () => {
  const offenders = [];
  for (const file of FILES) {
    const { css, offset } = cssOf(file.raw);
    for (const match of css.matchAll(/font-family\s*:\s*([^;]+);/g)) {
      if (/var\(--font-/.test(match[1])) continue;
      const line = file.raw.slice(0, offset + match.index).split('\n').length;
      offenders.push(`${file.rel}:${line}  ${match[1].trim().slice(0, 40)}`);
    }
  }
  assert.deepEqual(
    offenders,
    [],
    '组件样式里的 font-family 必须走 var(--font-sans / --font-cue / --font-mono)：\n' +
      offenders.join('\n'),
  );
});

test('font-size 字面量只降不升（棘轮基线）', () => {
  const baseline = loadBaseline();
  const total = cssCountIn(/font-size\s*:\s*[\d.]+px/g);
  assert.ok(
    total <= baseline.fontSizeLiterals,
    `font-size 字面量从基线 ${baseline.fontSizeLiterals} 涨到 ${total}。` +
      '新写的请用 var(--fs-label / --fs-sm / --fs-ui / --fs-body / --fs-heading)。',
  );
});

// ---------------------------------------------------------------- 6. 表面材质与触发语义守卫

test('ArbitrationCard 线索输入槽使用 --input-bg，禁止回流 --well', () => {
  const file = FILES.find((f) => f.rel === 'components/ArbitrationCard.svelte');
  assert.ok(file, '未找到 components/ArbitrationCard.svelte');
  const { css } = cssOf(file.raw);
  const rule = css.match(/\.arb-hint\s*\{([^}]*)\}/);
  assert.ok(rule, 'ArbitrationCard.svelte 中未找到 .arb-hint 样式规则');
  assert.ok(rule[1].includes('--input-bg'), '.arb-hint 必须使用 --input-bg 作为输入槽背景');
  assert.ok(!/background\s*:\s*var\(--well\)/.test(rule[1]), '.arb-hint 禁止回流 background: var(--well)');
});

test('ReviewHeader 监看来源按钮（打开面板）禁止带 chevron-down 箭头', () => {
  const file = FILES.find((f) => f.rel === 'components/review/ReviewHeader.svelte');
  assert.ok(file, '未找到 components/review/ReviewHeader.svelte');
  const markup = markupOf(file.raw);
  const btn = markup.match(/<MacButton[\s\S]*?class="proxy-state[\s\S]*?<\/MacButton>/);
  assert.ok(btn, 'ReviewHeader.svelte 中未找到 class="proxy-state" 的 MacButton');
  assert.ok(!btn[0].includes('chevron-down'), '监看来源按钮点击打开独立面板，禁止带 chevron-down');
});

test('滚动容器禁止挂 CSS mask-image（防止 macOS vibrancy 合成层闪白，必须为 0）', () => {
  const offenders = [];
  for (const file of FILES) {
    const { css, offset } = cssOf(file.raw);
    if (!css) continue;
    // 保留换行符去掉注释，保证行号精准且不被注释误报。
    const clean = css.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '));
    for (const block of clean.matchAll(/\{([^{}]*)\}/g)) {
      const body = block[1];
      if (/overflow(?:-[xy])?\s*:\s*(?:auto|scroll)/.test(body) && /(?:^|[;\s])(?:-webkit-)?mask-image\s*:/.test(body)) {
        const line = file.raw.slice(0, offset + block.index).split('\n').length;
        offenders.push(`${file.rel}:${line}`);
      }
    }
  }
  assert.deepEqual(
    offenders,
    [],
    '滚动容器（overflow: auto/scroll）禁止同块使用 mask-image（请改用外层静态渐变伪元素）：\n' +
      offenders.join('\n'),
  );
});

test('SegmentedControl .ui-seg 必须使用 --seg-track，禁止回流 --well', () => {
  const file = FILES.find((f) => f.rel === 'components/ui/SegmentedControl.svelte');
  assert.ok(file, '未找到 components/ui/SegmentedControl.svelte');
  const { css } = cssOf(file.raw);
  const rule = css.match(/\.ui-seg\s*\{([^}]*)\}/);
  assert.ok(rule, 'SegmentedControl.svelte 中未找到 .ui-seg 样式规则');
  assert.ok(rule[1].includes('var(--seg-track)'), '.ui-seg 必须使用 var(--seg-track)');
  assert.ok(!/background\s*:\s*var\(--well\)/.test(rule[1]), '.ui-seg 禁止回流 background: var(--well)');
});

test('高频设置/核对台/转写输入槽禁止回流 background: var(--well)', () => {
  const checks = [
    { rel: 'components/settings/appearance/ChapterNaming.svelte', sel: '.name-input' },
    { rel: 'components/settings/SettingsSidebar.svelte', sel: '.sb-search-field' },
    { rel: 'components/settings/ai/AdvancedParams.svelte', sel: '.adv-input' },
    { rel: 'components/review/ReviewTable.svelte', sel: '.find-input' },
    { rel: 'views/TranscribeView.svelte', sel: '.range-input' },
  ];
  for (const { rel, sel } of checks) {
    const file = FILES.find((f) => f.rel === rel);
    assert.ok(file, `未找到 ${rel}`);
    const { css } = cssOf(file.raw);
    const esc = sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const rule = css.match(new RegExp(`${esc}\\s*\\{([^}]*)\\}`));
    assert.ok(rule, `${rel} 中未找到 ${sel} 样式规则`);
    assert.ok(
      !/background\s*:\s*var\(--well\)/.test(rule[1]),
      `${rel} 的 ${sel} 禁止回流 background: var(--well)`,
    );
  }
});

test('PromptView .ph-catbar 禁止回流 --bg-sidebar，.ph-preview 禁止回流 --well', () => {
  const file = FILES.find((f) => f.rel === 'views/PromptView.svelte');
  assert.ok(file, '未找到 views/PromptView.svelte');
  const { css } = cssOf(file.raw);
  const navRule = css.match(/\.ph-catbar\s*\{([^}]*)\}/);
  assert.ok(navRule, 'PromptView.svelte 中未找到 .ph-catbar 样式规则');
  assert.ok(
    !/background\s*:\s*var\(--bg-sidebar\)/.test(navRule[1]),
    'PromptView .ph-catbar 禁止回流 background: var(--bg-sidebar)',
  );
  const previewRule = css.match(/\.ph-preview\s*\{([^}]*)\}/);
  assert.ok(previewRule, 'PromptView.svelte 中未找到 .ph-preview 样式规则');
  assert.ok(
    !/background\s*:\s*var\(--well\)/.test(previewRule[1]),
    'PromptView .ph-preview 禁止回流 background: var(--well)',
  );
});

test('设置页选中图标在 --sb-tone 局部作用域求值，且主侧栏不再有分组折叠', () => {
  const appCss = fs.readFileSync(path.join(SRC, 'app.css'), 'utf8');
  assert.ok(
    !/--sb-squircle-active-/.test(appCss),
    'app.css 禁止在祖先作用域声明依赖子元素 --sb-tone 的 --sb-squircle-active-*',
  );

  const settingsSidebar = fs.readFileSync(
    path.join(SRC, 'components/settings/SettingsSidebar.svelte'),
    'utf8',
  );
  const activeRule = settingsSidebar.match(/\.sb-item\.is-active\s+\.sb-squircle\s*\{([^}]*)\}/);
  assert.ok(activeRule, 'SettingsSidebar.svelte 中未找到 .sb-item.is-active .sb-squircle 规则');
  assert.ok(
    /background\s*:\s*var\(--sb-tone\)/.test(activeRule[1]),
    'SettingsSidebar.svelte .sb-item.is-active .sb-squircle 必须直接使用 background: var(--sb-tone)',
  );
  assert.ok(
    /:global\(\[data-theme='dark'\]\)\s*\.sb-item\.is-active\s+\.sb-squircle/.test(settingsSidebar),
    'SettingsSidebar.svelte 必须包含暗色模式 :global([data-theme=\'dark\']) .sb-item.is-active .sb-squircle 规则',
  );

  const sidebar = fs.readFileSync(path.join(SRC, 'components/Sidebar.svelte'), 'utf8');
  assert.ok(
    !sidebar.includes('sb-label-btn') && !sidebar.includes('toggleSidebarGroup'),
    'Sidebar.svelte 禁止回流分组折叠（sb-label-btn / toggleSidebarGroup）',
  );
});

// ---------------------------------------------------------------- 6. 2026-12-26 审美一致性与反反弹守卫

test('SelectControl 尺寸档必须与 MacButton 对齐（sm=24px / md=28px，支持前置 icon）', () => {
  const select = fs.readFileSync(path.join(UI_DIR, 'SelectControl.svelte'), 'utf8');
  assert.match(select, /\.ui-select-sm\s+\.ui-select-native\s*\{[^}]*height:\s*24px/, 'SelectControl sm 必须为 24px');
  assert.match(select, /\.ui-select-md\s+\.ui-select-native\s*\{[^}]*height:\s*28px/, 'SelectControl md 必须为 28px');
  assert.match(select, /icon\?:\s*string/, 'SelectControl 必须支持可选前置 icon');
});

test('三个红框与核心页面禁止回流：灰字按钮覆写 / 页头摘要行 / 工具条裸字段标签 / Emoji 按钮', () => {
  const arb = fs.readFileSync(path.join(SRC, 'components/ArbitrationCard.svelte'), 'utf8');
  assert.doesNotMatch(arb, /arb-clue-toggle/, 'ArbitrationCard 线索框默认常驻，禁止回流 .arb-clue-toggle 折叠按钮');
  assert.doesNotMatch(arb, /\.arb-copy-ext-ico/, 'ArbitrationCard 禁止回流 22px 裸复制图标');
  assert.doesNotMatch(arb, />\s*\+(?:线索|追问)/, 'ArbitrationCard 禁止手打 +线索/+追问');

  const styHead = fs.readFileSync(path.join(SRC, 'components/style/StyleHeader.svelte'), 'utf8');
  assert.doesNotMatch(styHead, /class="lead"/, 'StyleHeader 禁止回流独立灰字摘要行 .lead');

  const styView = fs.readFileSync(path.join(SRC, 'views/StyleMemoryView.svelte'), 'utf8');
  assert.doesNotMatch(styView, /<label class="sort">/, 'StyleMemoryView 工具条禁止放表单式 <label class="sort">');
  assert.doesNotMatch(styView, /✓\s*默认生效/, 'StyleMemoryView 禁止手打 ✓ 充当图标');

  const qaItem = fs.readFileSync(path.join(SRC, 'components/qa/QaListenItem.svelte'), 'utf8');
  assert.doesNotMatch(qaItem, /🎧/, 'QaListenItem 禁止用 Emoji 充当复核图标');

  const bq = fs.readFileSync(path.join(SRC, 'components/BatchQueueModal.svelte'), 'utf8');
  assert.doesNotMatch(bq, />\s*[↑↓]\s*<\/IconButton>/, 'BatchQueueModal 禁止在 IconButton 里手打 ↑/↓');
});

// ---------------------------------------------------------------- 基线维护

/**
 * `node test/ui-hygiene.test.mjs --update` 重写基线。
 *
 * 只允许把数字**调低**：脚本会拒绝对某一项调高，避免「顺手 --update 就把规范回退了」。
 */
if (process.argv.includes('--update')) {
  const current = loadBaseline();
  const next = {
    ...current,
    bareButtons: bareActionButtons().length,
    fontSizeLiterals: cssCountIn(/font-size\s*:\s*[\d.]+px/g),
  };
  const raised = Object.keys(next).filter(
    (key) => typeof current[key] === 'number' && next[key] > current[key],
  );
  if (raised.length) {
    console.error(`拒绝调高基线：${raised.join(', ')}（棘轮只许降）`);
    process.exit(1);
  }
  fs.writeFileSync(BASELINE_PATH, `${JSON.stringify(next, null, 2)}\n`, 'utf8');
  console.log('基线已更新：', next);
  process.exit(0);
}
