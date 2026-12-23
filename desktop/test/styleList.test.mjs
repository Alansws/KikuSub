/**
 * 风格校准库列表口径（`lib/styleList.ts`）单测。
 *
 * 锁的都是「看起来对、点下去才发现错」的行为：
 *   - 刚加的样本必须落在第一行（旧实现按磁盘顺序，新条目在最后）；
 *   - 搜索多词是 AND、全角/半角空格等价；
 *   - 近重复只提示「同原文 + 不同译法」，同一条自身不算。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  buildHarvestCuratePrompt,
  diffStylePair,
  extractTimecode,
  filterStyleExamples,
  foldJpKey,
  formatStyleExamplesForCopy,
  idsInRange,
  nearDuplicates,
  normalizeForMatch,
  parseCuratedReply,
  partitionInheritedTermPrefs,
  segmentStyleExamples,
  selectAllState,
  siblingCount,
  sortStyleExamples,
  styleListRows,
} from '../renderer/src/lib/styleList.ts';

const row = (id, over = {}) => ({
  id,
  profile: 'default',
  jp: '原文',
  bad_zh: '',
  good_zh: '理想',
  reason: '',
  terms: [],
  pinned: false,
  source: '',
  used_count: 0,
  created_at: 0,
  updated_at: 0,
  ...over,
});

test('normalizeForMatch 折叠空白与全角', () => {
  const canonical = normalizeForMatch('やばい やばやばやば');
  assert.equal(normalizeForMatch('やばい  やばやばやば'), canonical);
  assert.equal(normalizeForMatch('やばい\tやばやばやば'), canonical);
  assert.equal(normalizeForMatch('やばい\nやばやばやば'), canonical);
  assert.equal(normalizeForMatch('やばい　やばやばやば'), canonical);
  assert.equal(normalizeForMatch('  AbC  '), 'abc');
});

test('默认排序：最近更新的在最上面', () => {
  const rows = [
    row('old', { updated_at: 100 }),
    row('new', { updated_at: 300 }),
    row('mid', { updated_at: 200 }),
  ];
  assert.deepEqual(
    sortStyleExamples(rows, 'updated').map((r) => r.id),
    ['new', 'mid', 'old'],
  );
});

test('黄金优先：置顶在前，同组内仍按最近更新', () => {
  const rows = [
    row('a', { updated_at: 300 }),
    row('b', { pinned: true, updated_at: 100 }),
    row('c', { pinned: true, updated_at: 200 }),
  ];
  assert.deepEqual(
    sortStyleExamples(rows, 'pinned').map((r) => r.id),
    ['c', 'b', 'a'],
  );
});

test('使用最多：按命中次数，同分回落最近更新', () => {
  const rows = [
    row('a', { used_count: 1, updated_at: 100 }),
    row('b', { used_count: 9, updated_at: 100 }),
    row('c', { used_count: 1, updated_at: 200 }),
  ];
  assert.deepEqual(
    sortStyleExamples(rows, 'used').map((r) => r.id),
    ['b', 'c', 'a'],
  );
});

test('排序不改原数组（$derived 反复调用要稳定）', () => {
  const rows = [row('a', { updated_at: 1 }), row('b', { updated_at: 2 })];
  sortStyleExamples(rows, 'updated');
  assert.deepEqual(rows.map((r) => r.id), ['a', 'b']);
});

test('搜索：多词 AND，覆盖反例/理想/备注/词锚', () => {
  const rows = [
    row('a', { jp: 'やばい  やばやばやば', bad_zh: '糟糕，真的要射出来了', good_zh: '不行，真的要射了' }),
    row('b', { jp: 'すっごい立ってるわ', good_zh: '勃起得好厉害' }),
    row('c', { jp: '焦らされて', reason: '短句节奏', terms: ['焦らす'] }),
  ];
  assert.deepEqual(filterStyleExamples(rows, 'やばい 射了').map((r) => r.id), ['a']);
  assert.deepEqual(filterStyleExamples(rows, '短句').map((r) => r.id), ['c']);
  assert.deepEqual(filterStyleExamples(rows, '焦らす').map((r) => r.id), ['c']);
  // 空查询不过滤
  assert.equal(filterStyleExamples(rows, '   ').length, 3);
});

test('分段：黄金置顶 / 带反例', () => {
  const rows = [row('a', { pinned: true }), row('b', { bad_zh: '机翻' }), row('c')];
  assert.deepEqual(segmentStyleExamples(rows, 'pinned').map((r) => r.id), ['a']);
  assert.deepEqual(segmentStyleExamples(rows, 'with_bad').map((r) => r.id), ['b']);
  assert.equal(segmentStyleExamples(rows, 'all').length, 3);
});

test('近重复：同原文不同译法才算，自己不算', () => {
  const rows = [
    row('a', { jp: 'やばい やばやばやば', good_zh: '不行' }),
    row('b', { jp: 'やばい  やばやばやば', good_zh: '糟了' }),
    row('c', { jp: '別の文', good_zh: '不行' }),
  ];
  // 双空格与单空格算同一句（与后端 fold 同口径）
  assert.deepEqual(nearDuplicates(rows, { jp: 'やばい やばやばやば', good_zh: '不行' }).map((r) => r.id), ['b']);
  // 编辑自己时不能提示自己
  assert.deepEqual(
    nearDuplicates(rows, { id: 'a', jp: 'やばい やばやばやば', good_zh: '不行' }).map((r) => r.id),
    ['b'],
  );
  // 空原文没有提示
  assert.deepEqual(nearDuplicates(rows, { jp: '  ', good_zh: 'x' }), []);
});

test('siblingCount 统计同原文的其它译法条数', () => {
  const rows = [
    row('a', { jp: 'やばい', good_zh: '不行' }),
    row('b', { jp: 'やばい', good_zh: '糟了' }),
    row('c', { jp: '別', good_zh: '不行' }),
  ];
  assert.equal(siblingCount(rows, rows[0]), 1);
  assert.equal(siblingCount(rows, rows[2]), 0);
});

test('管线顺序：分段 → 搜索 → 排序', () => {
  const rows = [
    row('a', { jp: 'あ', pinned: true, updated_at: 100 }),
    row('b', { jp: 'あ い', updated_at: 300 }),
    row('c', { jp: 'あ', updated_at: 200 }),
  ];
  assert.deepEqual(
    styleListRows(rows, { filter: 'pinned', sort: 'updated' }).map((r) => r.id),
    ['a'],
  );
  assert.deepEqual(
    styleListRows(rows, { query: 'あ', sort: 'updated' }).map((r) => r.id),
    ['b', 'c', 'a'],
  );
});

// --------------------------------------------------------------------------- 复制 / 连选（T3/T4）

test('formatStyleExamplesForCopy：三列 / 两列与 parse_triplet_text 互逆', () => {
  const rows = [
    { jp: 'おはよう', bad_zh: '早上好', good_zh: '早安' },
    { jp: 'いただきます', bad_zh: '', good_zh: '我开动了' },
    { jp: '  もう一杯  ', bad_zh: '  再来一杯  ', good_zh: ' 再来一碗 ' },
    { jp: '', bad_zh: 'x', good_zh: 'y' },
  ];
  assert.equal(
    formatStyleExamplesForCopy(rows),
    ['おはよう；早上好；早安', 'いただきます；我开动了', 'もう一杯；再来一杯；再来一碗'].join('\n'),
  );
});

test('formatStyleExamplesForCopy：空列表返回空串（不产出空行）', () => {
  assert.equal(formatStyleExamplesForCopy([]), '');
});

test('idsInRange：⇧ 连选按可见顺序整段勾上 / 取消', () => {
  const visible = ['a', 'b', 'c', 'd'];
  assert.deepEqual(idsInRange(visible, 'a', 'c', true, []), ['a', 'b', 'c']);
  assert.deepEqual(idsInRange(visible, 'c', 'a', true, []), ['a', 'b', 'c'], '反向连选同一段');
  assert.deepEqual(idsInRange(visible, 'b', 'd', false, ['a', 'b', 'c', 'd']), ['a']);
  // 锚点不在可见列表里（筛选后旧锚点消失）：退化成只勾这一条
  assert.deepEqual(idsInRange(visible, 'zz', 'b', true, []), ['b']);
});

test('selectAllState：全勾 / 半选 / 一个没勾', () => {
  assert.equal(selectAllState(['a', 'b'], []), 'none');
  assert.equal(selectAllState(['a', 'b'], ['a']), 'some');
  assert.equal(selectAllState(['a', 'b'], ['a', 'b']), 'all');
  assert.equal(selectAllState([], []), 'none', '空列表不该显示成「全选」');
});

// --------------------------------------------------------------------------- Diff / 时间码 / 外部 AI 精选

test('diffStylePair：空反例、相同文本、局部替换与长句退化', () => {
  assert.deepEqual(diffStylePair('', '你好'), {
    bad: [],
    good: [{ text: '你好', changed: false }],
  });
  assert.deepEqual(diffStylePair('一样', '一样'), {
    bad: [{ text: '一样', changed: false }],
    good: [{ text: '一样', changed: false }],
  });

  const local = diffStylePair('糟糕，真的要射出来了', '不行，真的要射了');
  assert.deepEqual(local.bad, [
    { text: '糟糕', changed: true },
    { text: '，真的要射', changed: false },
    { text: '出来', changed: true },
    { text: '了', changed: false },
  ]);
  assert.deepEqual(local.good, [
    { text: '不行', changed: true },
    { text: '，真的要射了', changed: false },
  ]);

  const longA = '前缀_' + '甲'.repeat(180) + '_后缀';
  const longB = '前缀_' + '乙'.repeat(180) + '_后缀';
  const longDiff = diffStylePair(longA, longB);
  assert.equal(longDiff.bad[0].changed, false);
  assert.equal(longDiff.bad[1].changed, true);
  assert.equal(longDiff.bad[2].changed, false);
  assert.equal(longDiff.good[1].text, '乙'.repeat(180));
});

test('extractTimecode：提取末尾 HH:MM:SS 或 MM:SS', () => {
  assert.equal(extractTimecode('TRACK1 开始执行强制舔耳之刑.wav 00:16:22'), '00:16:22');
  assert.equal(extractTimecode('clip.mp4 12:34'), '12:34');
  assert.equal(extractTimecode('00:05:10'), '00:05:10');
  assert.equal(extractTimecode('TRACK1.wav'), '');
  assert.equal(extractTimecode(''), '');
});

test('buildHarvestCuratePrompt：带参考示例与无参考示例', () => {
  const candidates = [{ jp: 'やばい', bad_zh: '糟糕', good_zh: '不行' }];
  const anchors = [{ jp: 'だめ', bad_zh: '不行', good_zh: '别这样' }];

  const withRef = buildHarvestCuratePrompt(candidates, anchors, {
    profileName: 'RJ01',
    mediaName: 'TRACK1.wav',
  });
  assert.match(withRef, /分组「RJ01」/);
  assert.match(withRef, /影片《TRACK1\.wav》/);
  assert.match(withRef, /风格参考示例/);
  assert.match(withRef, /だめ；不行；别这样/);
  assert.match(withRef, /1\. やばい；糟糕；不行/);
  assert.doesNotMatch(withRef, /标尺/);

  const noRef = buildHarvestCuratePrompt(candidates, []);
  assert.doesNotMatch(noRef, /风格参考示例/);
  assert.match(noRef, /1\. やばい；糟糕；不行/);
});

test('parseCuratedReply：剥离围栏/表格/序号、两列与空反例、去重与出处回填', () => {
  const raw = [
    '# AI 精选结果',
    '```markdown',
    '| 原文 | AI 初译 | 我的理想译文 |',
    '| --- | --- | --- |',
    '| やばい | 糟糕 | 不行 |',
    '1. もう限界；已经到极限了；真的不行了',
    '- いただきます；我开动了',
    '• だめだ；；别这样',
    'やばい；糟糕；不行',
    '```',
  ].join('\n');

  assert.deepEqual(parseCuratedReply(raw, 'TRACK1.wav'), [
    { jp: 'やばい', bad_zh: '糟糕', good_zh: '不行', source: 'TRACK1.wav' },
    { jp: 'もう限界', bad_zh: '已经到极限了', good_zh: '真的不行了', source: 'TRACK1.wav' },
    { jp: 'いただきます', bad_zh: '', good_zh: '我开动了', source: 'TRACK1.wav' },
    { jp: 'だめだ', bad_zh: '', good_zh: '别这样', source: 'TRACK1.wav' },
  ]);
});

// --------------------------------------------------------------------------- 术语偏好折叠与继承分区

test('foldJpKey：片假名/平假名/半角片假名/空白/大小写折叠与后端一致', () => {
  assert.equal(foldJpKey('チャームボイス'), foldJpKey('ちゃーむぼいす'));
  assert.equal(foldJpKey('ﾁｬｰﾑ'), foldJpKey('ちゃーむ'));
  assert.equal(foldJpKey('  やばい　AbC  '), 'やばい abc');
  assert.equal(foldJpKey(''), '');
});

test('partitionInheritedTermPrefs：按 foldJpKey 拆分生效与已被本组覆写，保持原序', () => {
  const own = [{ id: 'o1', jp: 'ちゃーむぼいす' }];
  const inherited = [
    { id: 'd1', jp: '先生' },
    { id: 'd2', jp: 'チャームボイス' },
    { id: 'd3', jp: '先輩' },
  ];
  const res = partitionInheritedTermPrefs(own, inherited);
  assert.deepEqual(
    res.active.map((r) => r.id),
    ['d1', 'd3'],
  );
  assert.deepEqual(
    res.overridden.map((r) => r.id),
    ['d2'],
  );
});
