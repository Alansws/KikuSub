import assert from 'node:assert/strict';
import test from 'node:test';

import {
  LANG_PROFILES,
  detectLang,
  minGapMs,
  plainLength,
  planTimelineFix,
  timelineQaCounts,
  timelineQaIssues,
  weightedLength,
} from '../renderer/src/lib/timelineQa.ts';

function cue(start, end, text = '') {
  return { start, end, text };
}

const kinds = (issues) => issues.map((issue) => issue.kind).sort();

test('weightedLength：汉字 / 假名 1，拉丁词 2.5，数字 0.5，标点与空白不计', () => {
  assert.equal(weightedLength('今天，下雨了'), 5);
  assert.equal(weightedLength('あの…そう'), 4);
  assert.equal(weightedLength('Thank you'), 5);
  assert.equal(weightedLength('1,000'), 2);
  assert.equal(weightedLength('「はい」'), 2);
  assert.equal(weightedLength(''), 0);
});

test('weightedLength：非 ASCII 标点不计权（与官方 isNonAsciiAlnum 同口径）', () => {
  // `…` 是 U+2026、`「」` 是 U+300C/U+300D：都不是字母数字 → 0，不是 1
  assert.equal(weightedLength('……'), 0);
  assert.equal(weightedLength('——'), 0);
  assert.equal(weightedLength('哈哈……'), 2);
  // 全角字母数字算 1 个字（官方 isNonAsciiAlnum 认 \p{L}\p{N}）
  assert.equal(weightedLength('ＡＢ'), 2);
});

test('weightedLength：词内撇号黏住一个词，句尾撇号不算词内', () => {
  // don't = 1 个词 = 2.5（撇号后紧跟字母）
  assert.equal(weightedLength("don't"), 2.5);
  // 弯撇号 U+2019 同口径
  assert.equal(weightedLength('don\u2019t'), 2.5);
  // 撇号后面是空格：`hi '` 只有 hi 是一个词
  assert.equal(weightedLength("hi '"), 2.5);
});

test('weightedLength：按码点计数，增补面字符不会算成两半', () => {
  // U+1F600 在 UTF-16 里是 2 个 code unit；官方 `isNonAsciiAlnum` 不认表情
  // （\p{L}\p{N} 之外的符号），所以它计 0 而不是 2。
  assert.equal(weightedLength('😀'), 0);
  assert.equal(weightedLength('好的😀'), 2);
  // 增补面汉字（U+20000 起，扩展 B 区）是 \p{L} → 算 1 个码点，不是两个
  assert.equal(weightedLength('𠀀'), 1);
});

test('plainLength：英文口径按码点数（官方 codePointLength）', () => {
  assert.equal(plainLength('abcdefghijklmnopqrstu'), 21);
  assert.equal(plainLength('Thank you'), 9);
  assert.equal(plainLength('😀ab'), 3);
  assert.equal(plainLength(''), 0);
});

test('阈值定死为 MontageSubs 官方数字', () => {
  // 中文 12–15：subtitle-infra README「12-15 字符/秒」
  assert.equal(LANG_PROFILES.zh.cps, 12);
  assert.equal(LANG_PROFILES.zh.cpsHard, 15);
  // 日文 4 / 英文 20：subtitle-translator readingProfiles.ts
  assert.equal(LANG_PROFILES.ja.cps, 4);
  assert.equal(LANG_PROFILES.en.cps, 20);
  // error 档 = round(cps * 1.25)
  for (const key of ['zh', 'ja', 'en']) {
    assert.equal(
      LANG_PROFILES[key].cpsHard,
      Math.round(LANG_PROFILES[key].cps * 1.25),
      `${key} 的 error 档必须与 warn 档保持同一比例`,
    );
  }
  assert.equal(LANG_PROFILES.zh.minDur, 0.7);
  assert.equal(LANG_PROFILES.ja.minDur, 0.5);
  assert.equal(LANG_PROFILES.zh.maxDur, 7);
});

test('detectLang：假名优先日文，纯汉字中文，其余英文', () => {
  assert.equal(detectLang('これはテスト'), 'ja');
  assert.equal(detectLang('今天下雨'), 'zh');
  assert.equal(detectLang('Hello there'), 'en');
  assert.equal(detectLang(''), 'en');
});

test('minGapMs：2 帧，24/25/30fps 分别 83/80/67；未知按 24fps', () => {
  assert.equal(minGapMs(24), 83);
  assert.equal(minGapMs(25), 80);
  assert.equal(minGapMs(30), 67);
  assert.equal(minGapMs(0), 83);
  assert.equal(minGapMs(null), 83);
  assert.equal(minGapMs(23.976), 83);
});

test('阅读速度：超过对应语种上限才报，双语取最紧的那一行', () => {
  const zh12 = '哈'.repeat(12);
  const zh13 = '哈'.repeat(13);
  const zh16 = '哈'.repeat(16);
  // 中文 12 个字 / 1s = 12 cps，等于上限 → 不报（官方是严格大于）
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, zh12)])), []);
  // 13 个字 / 1s = 13 cps > 12（warn），未到 15
  const zh = timelineQaIssues([cue(0, 1, zh13)]);
  assert.deepEqual(kinds(zh), ['cps']);
  assert.equal(zh[0].severity, 'warn');
  assert.match(zh[0].detail, /13\.0 字\/秒 · 中文上限 12/);
  // 16 个字 / 1s = 16 cps > 15 → 必须处理
  const hard = timelineQaIssues([cue(0, 1, zh16)]);
  assert.equal(hard[0].severity, 'error');
  // 日文 4 个字 / 1s = 4，等于官方上限 → 不报
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, 'あいうえ')])), []);
  // 日文 5 个字 / 1s = 5 > 4（warn）
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, 'あいうえお')])), ['cps']);
  // 日文 6 个字 / 1s = 6 > 5 → error
  assert.equal(timelineQaIssues([cue(0, 1, 'あいうえおか')])[0].severity, 'error');
  // 英文 20 个字符 / 1s = 20，等于上限 → 不报
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, 'abcdefghijklmnopqrst')])), []);
  // 21 个字符 / 1s = 21 > 20
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, 'abcdefghijklmnopqrstu')])), ['cps']);
  // 双语同区间：日文很短、中文超速 → 只报一条，文本取超速的那一行
  const both = timelineQaIssues([cue(0, 1, 'あ'), cue(0, 1, zh13)]);
  assert.deepEqual(kinds(both), ['cps']);
  assert.equal(both[0].indices.length, 2);
  assert.equal(both[0].text, zh13);
});

test('阅读速度：计数前剥掉 ASS 覆盖标签与 <i>，按可见文字算', () => {
  // 4 个假名 + 覆盖标签：标签不该被算成字，否则每条都会超速
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, '{\\an8}あいうえ')])), []);
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, '<i>あいうえ</i>')])), []);
  // 剥完之后只剩 5 个字 → 才该报
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, '{\\an8}あいうえお')])), ['cps']);
});

test('阅读速度：0 时长按 1ms 保护，不抛 Infinity', () => {
  const issues = timelineQaIssues([cue(1, 1, 'あいうえお')]);
  const cps = issues.find((issue) => issue.kind === 'cps');
  assert.ok(cps, '零时长 + 有字应当报');
  assert.match(cps.detail, /字\/秒/);
  assert.ok(Number.isFinite(Number(cps.detail.split(' ')[0])));
});

test('闪轴：不到语种最短时长才报，空字幕不报', () => {
  // 中文最短 0.7s：0.3s → error；0.6s → warn
  assert.equal(timelineQaIssues([cue(0, 0.3, '好')])[0].severity, 'error');
  assert.equal(timelineQaIssues([cue(0, 0.6, '好')])[0].severity, 'warn');
  assert.deepEqual(timelineQaIssues([cue(0, 0.3, '')]), []);
  // 日文最短 0.5s：0.45s 才报（只用 1 个字，免得同时超出 4 cps 的阅读上限）
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 0.45, 'は')])), ['flash']);
});

test('死轴：单条空挂超过 7 秒报「该切了」', () => {
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 7.2, '慢慢来')])), ['ghost']);
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 7, '慢慢来')])), []);
});

test('碰撞 / 极短间隙：重叠报 error，40ms 间隙报 warn，0ms 无缝不报', () => {
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1), cue(0.9, 2)])), ['overlap']);
  assert.deepEqual(
    kinds(timelineQaIssues([cue(0, 1), cue(1.04, 2)], { fps: 24 })),
    ['gap'],
  );
  // 0ms 贴齐是允许的（用户要求「最紧贴到无缝衔接」）
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1), cue(1, 2)], { fps: 24 })), []);
  // 25fps 下 80ms 正好 2 帧，合规
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1), cue(1.08, 2)], { fps: 25 })), []);
  assert.deepEqual(
    kinds(timelineQaIssues([cue(0, 1), cue(1.07, 2)], { fps: 25 })),
    ['gap'],
  );
});

test('问题按时间排序，计数按类别汇总', () => {
  const issues = timelineQaIssues([
    cue(0, 0.3, '好'),
    cue(0.9, 2, '一二三四五六七八九十十一十二十三'),
    cue(2.02, 3, '啊'),
  ]);
  const counts = timelineQaCounts(issues);
  assert.equal(counts.total, issues.length);
  assert.equal(counts.flash, 1);
  assert.equal(counts.cps, 1);
  assert.equal(counts.gap, 1);
  assert.ok(issues[0].start <= issues[issues.length - 1].start);
});

test('planTimelineFix：间隙把前一条的 out 点贴到后一条 in 点', () => {
  const cues = [cue(0, 1), cue(1.04, 2)];
  const issue = timelineQaIssues(cues, { fps: 24 }).find((item) => item.kind === 'gap');
  assert.deepEqual(planTimelineFix(issue, cues), [{ index: 0, start: 0, end: 1.04 }]);
});

test('planTimelineFix：碰撞优先收前一条的 out 点（双语两行一起改）', () => {
  const cues = [cue(0, 1.5), cue(0, 1.5), cue(1.2, 2)];
  const issue = timelineQaIssues(cues).find((item) => item.kind === 'overlap');
  assert.deepEqual(planTimelineFix(issue, cues), [
    { index: 0, start: 0, end: 1.2 },
    { index: 1, start: 0, end: 1.2 },
  ]);
});

test('planTimelineFix：收前一条会让它短到不可用时，改为推后一条的 in 点', () => {
  const cues = [cue(1.0, 1.08), cue(1.05, 2)];
  const issue = timelineQaIssues(cues).find((item) => item.kind === 'overlap');
  assert.deepEqual(planTimelineFix(issue, cues), [{ index: 1, start: 1.08, end: 2 }]);
});

test('planTimelineFix：只处理碰撞 / 间隙，阅读速度类返回 null', () => {
  const cues = [cue(0, 0.8, '一二三四五六七八九十')];
  const issue = timelineQaIssues(cues)[0];
  assert.equal(issue.kind, 'cps');
  assert.equal(planTimelineFix(issue, cues), null);
});
