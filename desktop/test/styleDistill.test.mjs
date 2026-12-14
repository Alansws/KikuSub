/**
 * 蒸馏回写的纯文本工具（2026-12-14 / T4）。
 *
 * 锁死三件事：
 *   1. `extractPromptFromReply` 三级降级顺序（标记 → 代码围栏 → 原文）不能换；
 *   2. 占位符比对必须认得出「`{{SRT}}` 被模型改成了 `{{字幕}}`」这种事故；
 *   3. 新模板名的版本号只递增末尾，不吃掉用户自己写的后缀。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  PROMPT_SECTION_MARKER,
  appendPlaceholders,
  extractPlaceholders,
  extractPromptFromReply,
  missingPlaceholders,
  stripOuterFence,
  suggestNextTemplateName,
} from '../renderer/src/lib/styleDistill.ts';

const REPLY_WITH_MARKER = `好的，下面是提炼结果。

=== 风格规则摘要 ===
1. 我慢汁 → 前列腺液
2. 句尾不要用「啦」

${PROMPT_SECTION_MARKER}
\`\`\`markdown
你是日语字幕翻译。把 {{LANG}} 的字幕译出来。

只输出译文。

{{SRT}}
\`\`\`

上面这版已经融入了规则，直接用即可。`;

test('标记段：只取「新版翻译提示词全文」之后的正文，并剥掉代码围栏', () => {
  const out = extractPromptFromReply(REPLY_WITH_MARKER);
  assert.equal(out.source, 'marker');
  assert.equal(out.extracted, true);
  assert.ok(out.content.startsWith('你是日语字幕翻译。'), out.content);
  assert.ok(out.content.includes('{{SRT}}'));
  assert.ok(!out.content.includes('```'), '围栏必须剥掉');
  assert.ok(!out.content.includes('风格规则摘要'), '第一段不该混进正文');
  assert.ok(!out.content.includes('好的，下面是提炼结果'), '开场客套话不该混进正文');
});

test('标记段但没有围栏：整段尾巴都算正文', () => {
  const out = extractPromptFromReply(`=== 风格规则摘要 ===\n规则\n${PROMPT_SECTION_MARKER}\n你是翻译。\n{{SRT}}`);
  assert.equal(out.source, 'marker');
  assert.equal(out.content, '你是翻译。\n{{SRT}}');
});

test('没有标记但有单一代码围栏：取围栏内正文', () => {
  const out = extractPromptFromReply('给你：\n```\n你是翻译。\n{{SRT}}\n```\n以上。');
  assert.equal(out.source, 'fence');
  assert.equal(out.extracted, true);
  assert.equal(out.content, '你是翻译。\n{{SRT}}');
});

test('纯文本（模型只回了正文）：原样返回并标 raw', () => {
  const out = extractPromptFromReply('  你是翻译。\n{{SRT}}  ');
  assert.equal(out.source, 'raw');
  assert.equal(out.extracted, false);
  assert.equal(out.content, '你是翻译。\n{{SRT}}');
});

test('空回复不炸', () => {
  assert.deepEqual(extractPromptFromReply(''), { content: '', extracted: false, source: 'raw' });
  assert.deepEqual(extractPromptFromReply('   \n  '), { content: '', extracted: false, source: 'raw' });
});

test('stripOuterFence：正文内部自带的围栏要留着', () => {
  const body = '```\n外层\n```\n中间提到 ``` 这种写法\n```\n结束\n```';
  // 首尾都是围栏 → 只剥最外一层
  assert.equal(stripOuterFence(body), '外层\n```\n中间提到 ``` 这种写法\n```\n结束');
  // 没有围栏 → 只去首尾空白
  assert.equal(stripOuterFence('\n\n纯文本\n\n'), '纯文本');
});

test('extractPlaceholders：去重且保序，忽略空格差异', () => {
  assert.deepEqual(extractPlaceholders('{{LANG}} 与 {{SRT}} 还有 {{LANG}}'), ['{{LANG}}', '{{SRT}}']);
  assert.deepEqual(extractPlaceholders('{{ LANG }}'), ['{{LANG}}']);
  assert.deepEqual(extractPlaceholders('没有任何占位符'), []);
});

test('missingPlaceholders：模型把 {{SRT}} 改名成 {{字幕}} 必须被抓到', () => {
  const base = '把 {{LANG}} 译成中文。\n{{SRT}}';
  const broken = '把 {{LANG}} 译成中文。\n{{字幕}}';
  assert.deepEqual(missingPlaceholders(base, broken), ['{{SRT}}']);
  assert.deepEqual(missingPlaceholders(base, base), []);
  // 新版多出占位符不算错（用户自己加的）
  assert.deepEqual(missingPlaceholders('{{SRT}}', '{{SRT}} {{EXTRA}}'), []);
});

test('appendPlaceholders：补到末尾且不重复补', () => {
  const fixed = appendPlaceholders('正文\n{{LANG}}', ['{{SRT}}']);
  assert.equal(fixed, '正文\n{{LANG}}\n\n{{SRT}}');
  assert.equal(appendPlaceholders(fixed, ['{{SRT}}']), fixed, '已经有的不重复追加');
  assert.equal(appendPlaceholders('正文', []), '正文');
});

test('suggestNextTemplateName：加分组名并把版本号升到 V2', () => {
  assert.equal(suggestNextTemplateName('通用翻译', '成人互动'), '通用翻译 · 成人互动 V2');
  assert.equal(suggestNextTemplateName('通用翻译', ''), '通用翻译 V2');
  assert.equal(suggestNextTemplateName('通用翻译 V2', '成人互动'), '通用翻译 · 成人互动 V3');
  assert.equal(suggestNextTemplateName('通用翻译 v2', ''), '通用翻译 V3');
  // 带后缀的版本号不动（不吃掉用户自己写的说明）
  assert.equal(suggestNextTemplateName('通用翻译 V2（长句版）', ''), '通用翻译 V2（长句版） V2');
  assert.equal(suggestNextTemplateName('', ''), '翻译模板 V2');
});
