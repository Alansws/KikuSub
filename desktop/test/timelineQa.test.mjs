import assert from 'node:assert/strict';
import test from 'node:test';

import {
  KIND_META,
  LANG_PROFILES,
  chooseSplitTime,
  detectLang,
  minGapMs,
  plainLength,
  planAllTimelineFixes,
  planTimelineFix,
  timelineQaCounts,
  timelineQaIssues,
  weightedLength,
} from '../renderer/src/lib/timelineQa.ts';
import {
  addDismissedId,
  clearMediaDismissed,
  parseDismissStore,
  removeDismissedId,
  serializeDismissStore,
} from '../renderer/src/lib/timelineQaDismiss.ts';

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

test('阈值：按原声转写与观影舒适度设定', () => {
  assert.equal(LANG_PROFILES.zh.cps, 12);
  assert.equal(LANG_PROFILES.zh.cpsHard, 16);
  assert.equal(LANG_PROFILES.ja.cps, 10);
  assert.equal(LANG_PROFILES.ja.cpsHard, 13);
  assert.equal(LANG_PROFILES.en.cps, 22);
  assert.equal(LANG_PROFILES.en.cpsHard, 28);
  assert.equal(LANG_PROFILES.zh.minDur, 0.7);
  assert.equal(LANG_PROFILES.ja.minDur, 0.35);
  assert.equal(LANG_PROFILES.ja.minDurHard, 0.2);
  assert.equal(LANG_PROFILES.zh.maxDur, 7);
  assert.equal(KIND_META.ghost.label, '单条超时（>7s）');
  assert.equal(KIND_META.newline.label, '句内硬换行');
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
  const zh17 = '哈'.repeat(17);
  // 中文 12 个字 / 1s = 12 cps，等于上限 → 不报（严格大于）
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, zh12)])), []);
  // 13 个字 / 1s = 13 cps > 12（warn），未到 16
  const zh = timelineQaIssues([cue(0, 1, zh13)]);
  assert.deepEqual(kinds(zh), ['cps']);
  assert.equal(zh[0].severity, 'warn');
  assert.match(zh[0].detail, /13\.0 字\/秒 · 中文上限 12/);
  // 17 个字 / 1s = 17 cps > 16 → 必须处理
  const hard = timelineQaIssues([cue(0, 1, zh17)]);
  assert.equal(hard[0].severity, 'error');
  // 日文 10 个字 / 1s = 10，等于上限 → 不报
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, 'あいうえおかきくけこ')])), []);
  // 日文 11 个字 / 1s = 11 > 10（warn）
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, 'あいうえおかきくけこさ')])), ['cps']);
  // 日文 14 个字 / 1s = 14 > 13 → error
  assert.equal(timelineQaIssues([cue(0, 1, 'あいうえおかきくけこさしすせ')])[0].severity, 'error');
  // 英文 22 个字符 / 1s = 22，等于上限 → 不报
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, 'abcdefghijklmnopqrstuv')])), []);
  // 23 个字符 / 1s = 23 > 22
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, 'abcdefghijklmnopqrstuvw')])), ['cps']);
  // 双语同区间：日文很短、中文超速 → 只报一条，文本取超速的那一行
  const both = timelineQaIssues([cue(0, 1, 'あ'), cue(0, 1, zh13)]);
  assert.deepEqual(kinds(both), ['cps']);
  assert.equal(both[0].indices.length, 2);
  assert.equal(both[0].text, zh13);
});

test('阅读速度：计数前剥掉 ASS 覆盖标签与 <i>，按可见文字算', () => {
  // 10 个假名 + 覆盖标签：标签不该被算成字
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, '{\\an8}あいうえおかきくけこ')])), []);
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, '<i>あいうえおかきくけこ</i>')])), []);
  // 剥完之后只剩 11 个字 → 才该报
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1, '{\\an8}あいうえおかきくけこさ')])), ['cps']);
});

test('阅读速度：0 时长按 1ms 保护，不抛 Infinity', () => {
  const issues = timelineQaIssues([cue(1, 1, 'あいうえおかきくけこさ')]);
  const cps = issues.find((issue) => issue.kind === 'cps');
  assert.ok(cps, '零时长 + 有字应当报');
  assert.match(cps.detail, /字\/秒/);
  assert.ok(Number.isFinite(Number(cps.detail.split(' ')[0])));
});

test('闪轴：不到语种最短时长才报，日文放宽至 0.35s 减少正常短回应误报', () => {
  // 中文最短 0.7s：0.3s → error；0.6s → warn
  assert.equal(timelineQaIssues([cue(0, 0.3, '好')])[0].severity, 'error');
  assert.equal(timelineQaIssues([cue(0, 0.6, '好')])[0].severity, 'warn');
  assert.deepEqual(timelineQaIssues([cue(0, 0.3, '')]), []);
  // 日文最短 0.35s（严重 0.2s）：0.45s 的正常短回应不误报
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 0.45, 'そう')])), []);
  const jaWarn = timelineQaIssues([cue(0, 0.3, 'は')]);
  assert.deepEqual(kinds(jaWarn), ['flash']);
  assert.equal(jaWarn[0].severity, 'warn');
  const jaErr = timelineQaIssues([cue(0, 0.18, 'は')]);
  assert.deepEqual(kinds(jaErr), ['flash']);
  assert.equal(jaErr[0].severity, 'error');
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

test('planAllTimelineFixes：一次性对齐多处碰撞与极短间隙，并处理双语块与链式重叠', () => {
  const cues = [
    cue(0, 1.5, 'a'), // 双语前块，与第 3 条重叠
    cue(0, 1.5, 'a_zh'),
    cue(1.2, 2.0, 'b'), // 与第 4 条间隙 40ms
    cue(2.04, 3.5, 'c'), // 与第 5 条重叠
    cue(3.1, 4.0, 'd'),
  ];
  const plan = planAllTimelineFixes(cues, { fps: 24 });
  assert.equal(plan.fixedOverlaps, 2);
  assert.equal(plan.fixedGaps, 1);
  assert.equal(plan.skipped, 0);

  const next = cues.map((c) => ({ ...c }));
  for (const ch of plan.changes) {
    next[ch.index] = { ...next[ch.index], start: ch.start, end: ch.end };
  }
  const remaining = timelineQaIssues(next, { fps: 24 }).filter(
    (item) => item.kind === 'overlap' || item.kind === 'gap',
  );
  assert.deepEqual(remaining, []);
});

test('planAllTimelineFixes：完全包住无法收拢时计入 skipped 而不破坏字幕', () => {
  const cues = [
    cue(1.0, 2.0, 'outer'),
    cue(1.05, 1.2, 'inner'),
  ];
  const plan = planAllTimelineFixes(cues, { fps: 24 });
  assert.equal(plan.skipped, 1);
  assert.equal(plan.changes.length, 0);
});

test('平行译文轨 CPS：日文原文合规但中文译文超速时准确报警并标明译文', () => {
  const cues = [cue(0, 1.0, 'あいうえお')]; // 5 字/秒（日文合规）
  const translations = ['一二三四五六七八九十十一十二十三']; // 16 字 > 12（warn）
  const issues = timelineQaIssues(cues, { translations, targetLang: 'zh-Hans' });
  assert.deepEqual(kinds(issues), ['cps']);
  assert.equal(issues[0].track, 'target');
  assert.equal(issues[0].severity, 'warn');
  assert.match(issues[0].detail, /^译文 · 16\.0 字\/秒 · 中文上限 12/);

  // 译文超 16 → error
  const hard = timelineQaIssues(cues, {
    translations: ['一二三四五六七八九十十一十二十三十四'],
    targetLang: 'zh-Hans',
  });
  assert.equal(hard[0].severity, 'error');
  assert.equal(hard[0].track, 'target');
});

test('句内硬换行（newline）：检测口语硬换行，默认跳过 >7s 静态画面提示卡', () => {
  const cues = [
    cue(0.14, 10.39, 'タイトルカード\n第二行'), // 10.25s 静态提示卡：只报 ghost，不重复报 newline
    cue(100.0, 103.5, 'ちんぽのことしか\n考えられなかったんじゃない？'), // 口语硬换行
    cue(105.0, 108.0, '気持ちいいよ'), // 原文单行，但译文含硬换行
  ];
  const translations = [
    '片头标题卡\n第二行',
    '满脑子是不是\n全都在想那种事啊？',
    '好舒服\n真的好舒服',
  ];
  const issues = timelineQaIssues(cues, { translations, targetLang: 'zh-Hans' });
  const nlIssues = issues.filter((it) => it.kind === 'newline');
  assert.equal(nlIssues.length, 2);
  assert.equal(nlIssues[0].cue_index, 1);
  assert.equal(nlIssues[0].track, 'both');
  assert.equal(nlIssues[0].fix, 'flatten');
  assert.equal(nlIssues[0].dismissible, true);
  assert.equal(nlIssues[1].cue_index, 2);
  assert.equal(nlIssues[1].track, 'target');

  // >7s 卡片走 ghost 且允许忽略；碰撞 overlap 不允许忽略
  const ghost = issues.find((it) => it.kind === 'ghost');
  assert.ok(ghost);
  assert.equal(ghost.dismissible, true);
  const overlap = timelineQaIssues([cue(0, 2, 'a'), cue(1, 3, 'b')]).find((it) => it.kind === 'overlap');
  assert.ok(overlap);
  assert.equal(overlap.dismissible, false);

  // 关闭 checkNewlines 时不报 newline
  const noNl = timelineQaIssues(cues, { translations, checkNewlines: false });
  assert.equal(noNl.filter((it) => it.kind === 'newline').length, 0);
});

test('chooseSplitTime：播放头在句内用播放头，句外自动回退中点，过短返回 null', () => {
  assert.equal(chooseSplitTime(10.0, 20.0, 14.321), 14.321);
  assert.equal(chooseSplitTime(10.0, 20.0, 5.0), 15.0);
  assert.equal(chooseSplitTime(10.0, 20.0, 10.02), 15.0);
  assert.equal(chooseSplitTime(10.0, 10.08, 10.04), null);
});

test('timelineQaDismiss：按媒体指纹持久化忽略、去重、单条恢复与清空', () => {
  let store = parseDismissStore(null);
  store = addDismissedId(store, '/movies/a.mp4', 'ghost:0.14:10.39');
  store = addDismissedId(store, '/movies/a.mp4', 'ghost:0.14:10.39'); // 去重
  store = addDismissedId(store, '/movies/a.mp4', 'ghost:32.77:46.14');
  store = addDismissedId(store, '/movies/b.mp4', 'cps:1:2');

  const roundtrip = parseDismissStore(serializeDismissStore(store));
  assert.deepEqual(roundtrip['/movies/a.mp4'], ['ghost:0.14:10.39', 'ghost:32.77:46.14']);
  assert.deepEqual(roundtrip['/movies/b.mp4'], ['cps:1:2']);

  const removed = removeDismissedId(roundtrip, '/movies/a.mp4', 'ghost:0.14:10.39');
  assert.deepEqual(removed['/movies/a.mp4'], ['ghost:32.77:46.14']);
  const cleared = clearMediaDismissed(removed, '/movies/a.mp4');
  assert.equal(cleared['/movies/a.mp4'], undefined);
  assert.deepEqual(cleared['/movies/b.mp4'], ['cps:1:2']);
});
