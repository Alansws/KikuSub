import assert from 'node:assert/strict';
import test from 'node:test';

import {
  DEFAULT_CHAPTER_TEMPLATE,
  MAX_TEMPLATE_LENGTH,
  autoChapterName,
  chapterOrdinal,
  chineseNumber,
  findUncoveredGaps,
  formatChapterName,
  hasOutOfOrderNumbers,
  isAutoTitle,
  matchesTemplate,
  normalizeTemplate,
  parseTemplateOrdinal,
  renumberMarksByTime,
} from '../renderer/src/lib/chapterNaming.ts';

test('中文序号：个位 / 十几 / 几十 / 百位', () => {
  assert.equal(chineseNumber(1), '一');
  assert.equal(chineseNumber(9), '九');
  assert.equal(chineseNumber(10), '十');
  assert.equal(chineseNumber(11), '十一');
  assert.equal(chineseNumber(20), '二十');
  assert.equal(chineseNumber(28), '二十八');
  assert.equal(chineseNumber(100), '一百');
  assert.equal(chineseNumber(105), '一百零五');
  assert.equal(chineseNumber(110), '一百一十');
  assert.equal(chineseNumber(115), '一百一十五');
  assert.equal(chineseNumber(1000), '1000');
});

test('模板收敛：空 / 无占位符 / 超长', () => {
  assert.equal(normalizeTemplate(''), DEFAULT_CHAPTER_TEMPLATE);
  assert.equal(normalizeTemplate(null), DEFAULT_CHAPTER_TEMPLATE);
  assert.equal(normalizeTemplate('  '), DEFAULT_CHAPTER_TEMPLATE);
  assert.equal(normalizeTemplate('章节'), '章节 {num}');
  assert.equal(normalizeTemplate('场景{num}'), '场景{num}');
  assert.equal(normalizeTemplate('第{n}章'), '第{n}章');

  const long = '很长的章节前缀'.repeat(20);
  const capped = normalizeTemplate(long);
  assert.ok(capped.length <= MAX_TEMPLATE_LENGTH, `${capped.length} <= ${MAX_TEMPLATE_LENGTH}`);
  assert.ok(capped.endsWith('{num}'), capped);
});

test('替换占位符', () => {
  assert.equal(formatChapterName('章节{num}', 1), '章节一');
  assert.equal(formatChapterName('章节{num}', 12), '章节十二');
  assert.equal(formatChapterName('场景 {n}', 3), '场景 3');
  assert.equal(formatChapterName('{num}·{n}', 2), '二·2');
  assert.equal(formatChapterName('章节', 2), '章节 二');
});

test('只认系统自动标题（含当前模板生成的序号名，不碰用户自定义名）', () => {
  assert.equal(isAutoTitle(''), true);
  assert.equal(isAutoTitle('时刻点 14:06'), true);
  assert.equal(isAutoTitle('时刻点 0:14:06'), true);
  assert.equal(isAutoTitle('场景 00:10–14:06'), true);
  assert.equal(isAutoTitle('章节一'), true);
  assert.equal(isAutoTitle('章节四', '章节{num}'), true);
  assert.equal(isAutoTitle('Scene 3', 'Scene {n}'), true);
  assert.equal(isAutoTitle('章节一', 'Scene {n}'), false);
  assert.equal(isAutoTitle('场景 3', '章节{num}'), false);
  assert.equal(isAutoTitle('开场'), false);
  assert.equal(isAutoTitle('开场访谈'), false);
  assert.equal(isAutoTitle('章节一 访谈'), false);
});

test('模板精准匹配与序号提取', () => {
  assert.equal(parseTemplateOrdinal('章节四', '章节{num}'), 4);
  assert.equal(parseTemplateOrdinal('章节十二', '章节{num}'), 12);
  assert.equal(parseTemplateOrdinal('章节零', '章节{num}'), null);
  assert.equal(parseTemplateOrdinal('Scene 3', 'Scene {n}'), 3);
  assert.equal(parseTemplateOrdinal('二·2', '{num}·{n}'), 2);
  assert.equal(parseTemplateOrdinal('二·3', '{num}·{n}'), null);
  assert.equal(matchesTemplate('第十二幕', '第{num}幕'), true);
  assert.equal(matchesTemplate('开场', '第{num}幕'), false);
});

test('检测编号顺序倒挂并按时间重排（保留用户自定义名与时刻点）', () => {
  const marks = [
    { id: 'm-head', start: 23.67, end: 854.69, title: '章节四' },
    { id: 'p-1', start: 100, end: null, title: '重要时刻点' },
    { id: 'm-1', start: 4854, end: 6652, title: '章节一' },
    { id: 'm-2', start: 6652, end: 8325, title: '章节二' },
    { id: 'm-3', start: 8325, end: 9600, title: '章节三' },
  ];
  assert.equal(hasOutOfOrderNumbers(marks, '章节{num}'), true);

  const renumbered = renumberMarksByTime(marks, '章节{num}', { onlyAuto: true });
  assert.deepEqual(
    renumbered.map((m) => [m.id, m.title]),
    [
      ['m-head', '章节一'],
      ['p-1', '重要时刻点'],
      ['m-1', '章节二'],
      ['m-2', '章节三'],
      ['m-3', '章节四'],
    ],
  );
  assert.equal(hasOutOfOrderNumbers(renumbered, '章节{num}'), false);

  const mixed = [
    { id: 'c1', start: 0, end: 60, title: '开场访谈' },
    { id: 'a1', start: 60, end: 120, title: '章节三' },
    { id: 'c2', start: 120, end: 180, title: '高潮段' },
    { id: 'a2', start: 180, end: 240, title: '章节一' },
  ];
  assert.deepEqual(
    renumberMarksByTime(mixed, '章节{num}', { onlyAuto: true }).map((m) => m.title),
    ['开场访谈', '章节一', '高潮段', '章节二'],
  );
  assert.deepEqual(
    renumberMarksByTime(mixed, '章节{num}', { onlyAuto: false }).map((m) => m.title),
    ['章节一', '章节二', '章节三', '章节四'],
  );
});

test('未覆盖空白段检测与后端同口径', () => {
  const marks = [
    { id: 'c1', start: 100, end: 200, title: '章节一' },
    { id: 'c2', start: 210, end: 300, title: '章节二' },
    { id: 'p1', start: 150, end: null, title: '时刻点' },
  ];
  assert.deepEqual(findUncoveredGaps(marks, 400, 30), [
    { start: 0, end: 100, duration: 100 },
    { start: 300, end: 400, duration: 100 },
  ]);
});

test('序号只数区间章节，按起点排序', () => {
  const marks = [
    { id: 'a', start: 10, end: 20 },
    { id: 'p', start: 15, end: null }, // 时刻点不算章节
    { id: 'b', start: 40, end: 50 },
  ];
  assert.equal(chapterOrdinal(marks, { start: 5, end: 8 }), 1);
  assert.equal(chapterOrdinal(marks, { start: 25, end: 30 }), 2);
  assert.equal(chapterOrdinal(marks, { start: 60, end: 70 }), 3);
  // 自己不算自己
  assert.equal(chapterOrdinal(marks, { id: 'b', start: 40, end: 50 }), 2);
});

test('中间插一章时不与已有标题重名', () => {
  const marks = [
    { id: 'a', start: 10, end: 20, title: '开场' },
    { id: 'b', start: 30, end: 40, title: '章节二' },
  ];
  // 位置算出来是第 2 个（10–20 在它前面），但「章节二」已被占用 → 顺延到三
  assert.equal(autoChapterName('章节{num}', marks, { id: 'c', start: 22, end: 28 }), '章节三');
});

test('自动命名：补完起点后按位置取名', () => {
  const marks = [{ id: 'a', start: 10, end: 20 }];
  const candidate = { id: 'b', start: 30, end: 40 };
  assert.equal(autoChapterName('章节{num}', marks, candidate), '章节二');
  assert.equal(autoChapterName('场景{num}', marks, candidate), '场景二');
  assert.equal(autoChapterName(undefined, marks, candidate), '章节二');
});
