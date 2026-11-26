import assert from 'node:assert/strict';
import test from 'node:test';

import {
  detectLang,
  minGapMs,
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
  // 中文 10 个字 / 0.8s = 12.5 cps > 11（warn），未到 13
  const zh = timelineQaIssues([cue(0, 0.8, '一二三四五六七八九十')]);
  assert.deepEqual(kinds(zh), ['cps']);
  assert.equal(zh[0].severity, 'warn');
  assert.match(zh[0].detail, /12\.5 字\/秒 · 中文上限 11/);
  // 中文 14 个字 / 1s = 14 cps > 13 → 必须处理
  const hard = timelineQaIssues([cue(0, 1, '一二三四五六七八九十十一十二十三十四')]);
  assert.equal(hard[0].severity, 'error');
  // 日文 7 个字 / 1s = 7 > 6（warn）
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, 'あいうえおかき')])), ['cps']);
  // 英文 21 个字符 / 1s = 21 > 20
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, 'abcdefghijklmnopqrstu')])), ['cps']);
  // 双语同区间：日文很短、中文超速 → 只报一条，文本取超速的那一行
  const both = timelineQaIssues([
    cue(0, 1, 'あ'),
    cue(0, 1, '一二三四五六七八九十十一十二'),
  ]);
  assert.deepEqual(kinds(both), ['cps']);
  assert.equal(both[0].indices.length, 2);
  assert.equal(both[0].text, '一二三四五六七八九十十一十二');
});

test('闪轴：不到语种最短时长才报，空字幕不报', () => {
  // 中文最短 0.7s：0.3s → error；0.6s → warn
  assert.equal(timelineQaIssues([cue(0, 0.3, '好')])[0].severity, 'error');
  assert.equal(timelineQaIssues([cue(0, 0.6, '好')])[0].severity, 'warn');
  assert.deepEqual(timelineQaIssues([cue(0, 0.3, '')]), []);
  // 日文最短 0.5s：0.4s 才报
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 0.45, 'はい')])), ['flash']);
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
    cue(0.9, 2, '一二三四五六七八九十十一十二'),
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
