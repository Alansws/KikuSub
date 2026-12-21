import assert from 'node:assert/strict';
import test from 'node:test';

const {
  buildLexiconMatcher,
  composeHighlightRuns,
  foldForMatch,
  matchLexiconSpans,
} = await import('../renderer/src/lib/lexiconMatch.ts');
const { highlightSegments } = await import('../renderer/src/lib/findMatches.ts');

test('buildLexiconMatcher：空词库与空白词条返回 null', () => {
  assert.equal(buildLexiconMatcher([]), null);
  assert.equal(buildLexiconMatcher([{ id: '1', term: '   ' }]), null);
});

test('最小匹配护栏：屏蔽单假名/单ASCII，放行单汉字', () => {
  const matcher = buildLexiconMatcher([
    { id: 'hira', term: 'の' },
    { id: 'kata', term: 'ア' },
    { id: 'ascii', term: 'a' },
    { id: 'kanji', term: '夢' },
  ]);
  const text = 'あの夢aを見た';
  const spans = matchLexiconSpans(text, matcher);
  assert.deepEqual(
    spans.map((s) => ({ sub: text.slice(s.start, s.end), cardId: s.cardId })),
    [{ sub: '夢', cardId: 'kanji' }],
  );
});

test('片平假名与 ASCII 等长折叠互命，含 Emoji 代理对下标严格对齐', () => {
  const matcher = buildLexiconMatcher([
    { id: '1', term: 'だめ' },
    { id: '2', term: 'ok' },
  ]);
  const text = '😀ダメだよOK！';
  assert.equal(foldForMatch(text).length, text.length);
  const spans = matchLexiconSpans(text, matcher);
  assert.deepEqual(
    spans.map((s) => ({ sub: text.slice(s.start, s.end), cardId: s.cardId })),
    [
      { sub: 'ダメ', cardId: '1' },
      { sub: 'OK', cardId: '2' },
    ],
  );
});

test('片假名名词不误触发活用扩展', () => {
  const matcher = buildLexiconMatcher([{ id: '1', term: 'ビール' }]);
  assert.deepEqual(matchLexiconSpans('ビーって', matcher), []);
});

test('最长优先匹配：気持ちいい 压过 気持ち', () => {
  const matcher = buildLexiconMatcher([
    { id: 'short', term: '気持ち' },
    { id: 'long', term: '気持ちいい' },
  ]);
  const text = '今日は気持ちよかった';
  const spans = matchLexiconSpans(text, matcher);
  assert.deepEqual(
    spans.map((s) => ({ sub: text.slice(s.start, s.end), cardId: s.cardId })),
    [{ sub: '気持ちよかった', cardId: 'long' }],
  );
});

test('完整日语活用形扩展：一段 / 五段 / 〜する / 〜いい / 行く / 〜ていく / 来る / 〜てくる', () => {
  const matcher = buildLexiconMatcher([
    { id: 'eat', term: '食べる' },
    { id: 'know', term: '分かる' },
    { id: 'study', term: '勉強する' },
    { id: 'good', term: '気持ちいい' },
    { id: 'go', term: '行く' },
    { id: 'take', term: '持っていく' },
    { id: 'come', term: '来る' },
    { id: 'bring', term: '持ってくる' },
  ]);

  const cases = [
    ['朝ごはんを食べました', '食べました', 'eat'],
    ['さっき食べてたよ', '食べてた', 'eat'],
    ['意味が分かってきた', '分かって', 'know'],
    ['もう分かってる', '分かってる', 'know'],
    ['よく分かりました', '分かりました', 'know'],
    ['毎日勉強しました', '勉強しました', 'study'],
    ['今も勉強してる', '勉強してる', 'study'],
    ['風が気持ちよかった', '気持ちよかった', 'good'],
    ['昨日行ったよ', '行った', 'go'],
    ['今行ってる', '行ってる', 'go'],
    ['傘を持っていった', '持っていった', 'take'],
    ['友達が来た', '来た', 'come'],
    ['荷物を持ってきた', '持ってきた', 'bring'],
    ['持ってきてる', '持ってきてる', 'bring'],
  ];

  for (const [sentence, expectedSub, expectedId] of cases) {
    const spans = matchLexiconSpans(sentence, matcher);
    assert.ok(
      spans.some((s) => sentence.slice(s.start, s.end) === expectedSub && s.cardId === expectedId),
      `Expected ${expectedSub} (${expectedId}) in "${sentence}", got ${JSON.stringify(spans)}`,
    );
  }
});

test('composeHighlightRuns：与 查找高亮 交叉合成不丢字不偏移', () => {
  const matcher = buildLexiconMatcher([{ id: 'study', term: '勉強する' }]);
  const text = '今日勉強しましたね';
  const lexSpans = matchLexiconSpans(text, matcher);
  const findSegs = highlightSegments(text, 'source', 0, undefined, {
    open: true,
    query: '強しま',
    caseSensitive: false,
    tracks: ['source'],
  });
  const runs = composeHighlightRuns(text, findSegs, lexSpans);
  assert.equal(runs.map((r) => r.text).join(''), text);
  assert.deepEqual(
    runs.map((r) => ({ text: r.text, findHit: r.findHit, findCur: r.findCur, cardId: r.cardId })),
    [
      { text: '今日', findHit: false, findCur: false, cardId: null },
      { text: '勉', findHit: false, findCur: false, cardId: 'study' },
      { text: '強しま', findHit: true, findCur: true, cardId: 'study' },
      { text: 'した', findHit: false, findCur: false, cardId: 'study' },
      { text: 'ね', findHit: false, findCur: false, cardId: null },
    ],
  );
});
