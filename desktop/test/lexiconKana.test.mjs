import assert from 'node:assert/strict';
import test from 'node:test';

const { foldScript, isKanaOnly, kanaToRomaji, romajiToKana, suggestFromTerm, toRomaji } =
  await import('../renderer/src/lib/lexiconKana.ts');

test('foldScript：片假名折平假名，长音原样', () => {
  assert.equal(foldScript('ギンギン'), 'ぎんぎん');
  assert.equal(foldScript('コーヒー'), 'こーひー');
  assert.equal(foldScript('abc'), 'abc');
});

test('kanaToRomaji：赫本式，与后端同一批样例逐字一致', () => {
  const cases = {
    ぐちゅぐちゅ: 'guchuguchu',
    ギンギン: 'gingin',
    ぎんぎん: 'gingin',
    しこしこ: 'shikoshiko',
    がっこう: 'gakkou',
    まっちゃ: 'matcha',
    きょう: 'kyou',
    しゃしん: 'shashin',
    じゃない: 'janai',
    ちいさい: 'chiisai',
    ふぁん: 'fan',
    'しんよう': "shin'you",
    おんな: 'onna',
    らーめん: 'raamen',
    コーヒー: 'koohii',
  };
  for (const [kana, romaji] of Object.entries(cases)) {
    assert.equal(kanaToRomaji(kana), romaji, kana);
  }
});

test('kanaToRomaji：汉字算不出来时返回空，不填半截', () => {
  assert.equal(kanaToRomaji('漢字'), '');
  assert.equal(kanaToRomaji(''), '');
  assert.equal(kanaToRomaji('abc'), '');
  assert.equal(toRomaji('気持ちよく').confidence < 1, true);
  assert.ok(toRomaji('気持ちよく').text.endsWith('yoku'));
});

test('isKanaOnly：只有纯假名（含空格 / 促音 / 长音）才算', () => {
  assert.equal(isKanaOnly('ぐちゅぐちゅ'), true);
  assert.equal(isKanaOnly('ギンギン'), true);
  assert.equal(isKanaOnly('きもち よく'), true);
  assert.equal(isKanaOnly('あっ'), true);
  assert.equal(isKanaOnly('気持ちよく'), false);
  assert.equal(isKanaOnly(''), false);
  assert.equal(isKanaOnly('gingin'), false);
});

test('romajiToKana：常见写法与训令式都认，认不全返回空', () => {
  assert.equal(romajiToKana('gingin'), 'ぎんぎん');
  assert.equal(romajiToKana('guchuguchu'), 'ぐちゅぐちゅ');
  assert.equal(romajiToKana('gakkou'), 'がっこう');
  assert.equal(romajiToKana('shikoshiko'), 'しこしこ');
  assert.equal(romajiToKana('sugoi'), 'すごい');
  assert.equal(romajiToKana('xyz'), '');
  assert.equal(romajiToKana(''), '');
});

test('suggestFromTerm：纯假名补两个字段，罗马音只补假名', () => {
  const empty = { reading: '', romaji: '' };
  const untouched = { reading: false, romaji: false };
  assert.deepEqual(suggestFromTerm('ぐちゅぐちゅ', empty, untouched), {
    reading: 'ぐちゅぐちゅ',
    romaji: 'guchuguchu',
    filled: true,
  });
  assert.deepEqual(suggestFromTerm('ギンギン', empty, untouched), {
    reading: 'ぎんぎん',
    romaji: 'gingin',
    filled: true,
  });
  assert.deepEqual(suggestFromTerm('gingin', empty, untouched), {
    reading: 'ぎんぎん',
    romaji: '',
    filled: true,
  });
  // 带汉字的短语：本地算不出来，交给「AI 补全」
  assert.deepEqual(suggestFromTerm('気持ちよくしてあげる', empty, untouched), {
    reading: '',
    romaji: '',
    filled: false,
  });
});

test('suggestFromTerm：用户手动改过的字段不被覆盖', () => {
  const current = { reading: 'てでかいた', romaji: '' };
  const touched = { reading: true, romaji: false };
  const result = suggestFromTerm('ギンギン', current, touched);
  assert.equal(result.reading, '');
  assert.equal(result.romaji, 'gingin');
});

test('suggestFromTerm：已填的字段不重复建议', () => {
  const result = suggestFromTerm('ギンギン', { reading: 'ぎんぎん', romaji: 'gingin' });
  assert.deepEqual(result, { reading: '', romaji: '', filled: false });
});

test('never throws on garbage input', () => {
  for (const junk of [undefined, null, 42, 'ｓｕｇｏｉ', 'ーー', 'っっ']) {
    assert.doesNotThrow(() => kanaToRomaji(junk));
    assert.doesNotThrow(() => romajiToKana(junk));
    assert.doesNotThrow(() => isKanaOnly(junk));
  }
});
