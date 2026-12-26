import assert from 'node:assert/strict';
import test from 'node:test';

import {
  DLSITE_LANG_PROFILES,
  KIND_META,
  LANG_PROFILES,
  chooseSplitTime,
  detectCharsetIssues,
  detectLang,
  detectOmissionPlaceholder,
  isMultiSpeakerNewline,
  minGapMs,
  plainLength,
  planAllTimelineFixes,
  planCharsetFix,
  planTimelineFix,
  sanitizeCueText,
  timelineKindLabel,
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
  assert.equal(KIND_META.ghost.label, '单条超时（>12s）');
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
  const cpsOnly = (cues) => timelineQaIssues(cues).filter((it) => it.kind === 'cps');
  // 10 个假名 + 覆盖标签：标签不该被算成字（但默认 DLsite 规范下会同时报 charset）
  assert.deepEqual(cpsOnly([cue(0, 1, '{\\an8}あいうえおかきくけこ')]), []);
  assert.deepEqual(cpsOnly([cue(0, 1, '<i>あいうえおかきくけこ</i>')]), []);
  // 剥完之后只剩 11 个字 → 才该报 cps
  assert.equal(cpsOnly([cue(0, 1, '{\\an8}あいうえおかきくけこさ')]).length, 1);
});

test('阅读速度：0 时长按 1ms 保护，不抛 Infinity', () => {
  const issues = timelineQaIssues([cue(1, 1, 'あいうえおかきくけこさ')]);
  const cps = issues.find((issue) => issue.kind === 'cps');
  assert.ok(cps, '零时长 + 有字应当报');
  assert.match(cps.detail, /字\/秒/);
  assert.ok(Number.isFinite(Number(cps.detail.split(' ')[0])));
});

test('闪轴：默认采用 DLsite 规范（三语种统一 1.0s warn / 0.25s error）', () => {
  // 0.24s < 0.25s → error；0.3s / 0.4s / 0.8s < 1.0s → warn；空文本不报
  assert.equal(timelineQaIssues([cue(0, 0.2, '好')])[0].severity, 'error');
  assert.equal(timelineQaIssues([cue(0, 0.24, '好')])[0].severity, 'error');
  assert.equal(timelineQaIssues([cue(0, 0.3, '好')])[0].severity, 'warn');
  assert.equal(timelineQaIssues([cue(0, 0.8, '好')])[0].severity, 'warn');
  assert.deepEqual(timelineQaIssues([cue(0, 0.2, '')]), []);
  // 日文同样按 1.0s / 0.25s：1.0s 通过，0.32s / 0.4s / 0.8s warn，0.24s error
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 1.0, 'そう')])), []);
  const jaWarn = timelineQaIssues([cue(0, 0.8, 'そう')]);
  assert.deepEqual(kinds(jaWarn), ['flash']);
  assert.equal(jaWarn[0].severity, 'warn');
  const jaWarnShort = timelineQaIssues([cue(0, 0.4, 'は')]);
  assert.deepEqual(kinds(jaWarnShort), ['flash']);
  assert.equal(jaWarnShort[0].severity, 'warn');
  const jaErr = timelineQaIssues([cue(0, 0.24, 'は')]);
  assert.deepEqual(kinds(jaErr), ['flash']);
  assert.equal(jaErr[0].severity, 'error');
});

test('死轴：默认采用 DLsite 规范，单条空挂超过 12 秒报超时', () => {
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 12.2, '慢慢来')])), ['ghost']);
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 12, '慢慢来')])), []);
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
    cue(2.02, 3.2, '啊'),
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

test('句内硬换行（newline）：检测口语硬换行，默认跳过 >12s 静态画面提示卡', () => {
  const cues = [
    cue(0.14, 13.0, 'タイトルカード\n第二行'), // 12.86s 静态提示卡：只报 ghost，不重复报 newline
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

  // >12s 卡片走 ghost 且允许忽略；碰撞 overlap 不允许忽略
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

// ---------------------------------------------------------------------------
// DLsite 音声规范预设（preset: 'dlsite'）
// ---------------------------------------------------------------------------

const DL = { preset: 'dlsite' };
const dlKinds = (cues, extra = {}) =>
  kinds(timelineQaIssues(cues, { preset: 'dlsite', ...extra }));

test('dlsite 阈值：三语种统一 1s–12s（0.25s 硬下限），CPS 沿用温和阈值', () => {
  for (const lang of ['zh', 'ja', 'en']) {
    assert.equal(DLSITE_LANG_PROFILES[lang].minDur, 1.0);
    assert.equal(DLSITE_LANG_PROFILES[lang].minDurHard, 0.25);
    assert.equal(DLSITE_LANG_PROFILES[lang].maxDur, 12);
  }
  assert.equal(DLSITE_LANG_PROFILES.zh.cps, 12);
  assert.equal(DLSITE_LANG_PROFILES.zh.cpsHard, 16);
  assert.equal(DLSITE_LANG_PROFILES.ja.cps, 10);
  assert.equal(DLSITE_LANG_PROFILES.ja.cpsHard, 13);
  assert.equal(DLSITE_LANG_PROFILES.en.cps, 22);
  assert.equal(DLSITE_LANG_PROFILES.en.cpsHard, 28);
  // 兼容常量保留，标签统一为 DLsite >12s
  assert.equal(LANG_PROFILES.ja.minDur, 0.35);
  assert.equal(LANG_PROFILES.zh.maxDur, 7);
  assert.equal(KIND_META.ghost.label, '单条超时（>12s）');
  assert.equal(timelineKindLabel('ghost'), '单条超时（>12s）');
  assert.equal(timelineKindLabel('ghost', 'standard'), '单条超时（>12s）');
  assert.equal(timelineKindLabel('ghost', 'dlsite'), '单条超时（>12s）');
  assert.ok(KIND_META.charset.label.includes('乱码'));
  assert.ok(KIND_META.omit.label.includes('省略'));
});

test('dlsite 闪轴：默认与旧 standard 入参均按 1.0s/0.25s 报 flash', () => {
  const defWarn = timelineQaIssues([cue(0, 0.8, 'そう')]);
  const stdWarn = timelineQaIssues([cue(0, 0.8, 'そう')], { preset: 'standard' });
  const warn = timelineQaIssues([cue(0, 0.8, 'そう')], DL);
  assert.deepEqual(defWarn, warn);
  assert.deepEqual(stdWarn, warn);
  assert.deepEqual(kinds(warn), ['flash']);
  assert.equal(warn[0].severity, 'warn');
  assert.match(warn[0].detail, /DLsite 规范建议 ≥ 1000ms/);

  const shortWarn = timelineQaIssues([cue(0, 0.32, 'そう')], DL);
  assert.deepEqual(kinds(shortWarn), ['flash']);
  assert.equal(shortWarn[0].severity, 'warn');

  const shortWarn400 = timelineQaIssues([cue(0, 0.4, 'そう')], DL);
  assert.deepEqual(kinds(shortWarn400), ['flash']);
  assert.equal(shortWarn400[0].severity, 'warn');

  const hard = timelineQaIssues([cue(0, 0.24, 'そう')], DL);
  assert.deepEqual(kinds(hard), ['flash']);
  assert.equal(hard[0].severity, 'error');

  const hard200 = timelineQaIssues([cue(0, 0.2, 'そう')], DL);
  assert.deepEqual(kinds(hard200), ['flash']);
  assert.equal(hard200[0].severity, 'error');

  // 正好 1.0s 达到下限 → 不报
  assert.deepEqual(dlKinds([cue(0, 1.0, 'そう')]), []);
});

test('dlsite 超时：10.5s 默认与旧 standard 均通过；12.5s 报 ghost 且标明 DLsite 上限', () => {
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 10.5, 'ゆっくり')])), []);
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 10.5, 'ゆっくり')], { preset: 'standard' })), []);
  assert.deepEqual(dlKinds([cue(0, 10.5, 'ゆっくり')]), []);
  assert.deepEqual(dlKinds([cue(0, 12.0, 'ゆっくり')]), []);

  const ghost = timelineQaIssues([cue(0, 12.5, 'ゆっくり')], DL);
  assert.deepEqual(kinds(ghost), ['ghost']);
  assert.equal(ghost[0].severity, 'warn');
  assert.match(ghost[0].detail, /超过 12s（DLsite 规范上限）/);
});

test('dlsite 多人对白 - 换行豁免：每行都以 - / ー 空格 开头才豁免', () => {
  assert.equal(isMultiSpeakerNewline('-私の名前は太郎\n-私は花子'), true);
  assert.equal(isMultiSpeakerNewline('- 你好\n- 你好'), true);
  assert.equal(isMultiSpeakerNewline('－甲\n—乙'), true);
  assert.equal(isMultiSpeakerNewline('ー あ\nー い'), true);
  assert.equal(isMultiSpeakerNewline('- 甲\n乙'), false);
  assert.equal(isMultiSpeakerNewline('- 甲'), false);
  assert.equal(isMultiSpeakerNewline('甲\n\n乙'), false);
  assert.equal(isMultiSpeakerNewline(''), false);

  // 多人对白换行在 dlsite 下豁免
  assert.deepEqual(dlKinds([cue(0, 2, '- 甲\n- 乙')]), []);
  assert.deepEqual(dlKinds([cue(0, 2, '-私の名前は太郎\n-私は花子')]), []);
  // 译文轨同样豁免
  assert.deepEqual(
    dlKinds([cue(0, 2, 'あいう')], { translations: ['- 甲\n- 乙'], targetLang: 'zh-Hans' }),
    [],
  );

  // 普通两行仍报 newline，提示 DLsite 规则
  const nl = timelineQaIssues([cue(0, 2, '甲\n乙')], DL);
  assert.deepEqual(kinds(nl), ['newline']);
  assert.match(nl[0].detail, /DLsite 规范原则禁止换行（仅多人同条对话以 "- " 开头时允许）/);
  assert.equal(nl[0].fix, 'flatten');

  // 原文豁免但译文普通两行 → 仍报译文换行
  const trNl = timelineQaIssues([cue(0, 2, '- 甲\n- 乙')], {
    preset: 'dlsite',
    translations: ['甲\n乙'],
    targetLang: 'zh-Hans',
  });
  assert.deepEqual(kinds(trNl), ['newline']);
  assert.equal(trNl[0].track, 'target');

  // 默认与旧 standard 入参同样享受多人对白豁免（单一 DLsite 口径）
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 2, '- 甲\n- 乙')])), []);
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 2, '- 甲\n- 乙')], { preset: 'standard' })), []);
});

test('dlsite 字符合规：中文 / 日文常规全角标点零误报', () => {
  assert.deepEqual(detectCharsetIssues('「你好……真的吗？——是的，没错！」'), []);
  assert.deepEqual(detectCharsetIssues('「あ、い。」『う』（え）【お】《か》……——・～ー？'), []);
  assert.deepEqual(dlKinds([cue(0, 2, '「你好……真的吗？——是的，没错！」')]), []);
  assert.deepEqual(dlKinds([cue(0, 3, '「あ、い。」『う』（え）【お】《か》……——・～ー？')]), []);
  assert.deepEqual(
    dlKinds([cue(0, 2, 'あいう')], {
      translations: ['你好，世界！……（真的）？'],
      targetLang: 'zh-Hans',
    }),
    [],
  );
  // 中文行里的弯引号不按「英文行」误报
  assert.deepEqual(detectCharsetIssues('“你好”'), []);
});

test('dlsite 字符合规：命中乱码 / 控制符 / 残留标签 / 署名 / 英文弯引号，并给出净化结果', () => {
  const codes = (text, lang) => detectCharsetIssues(text, lang).map((f) => f.code);

  assert.deepEqual(codes('你好\uFFFD'), ['replacement']);
  assert.deepEqual(codes('あ\u0007い'), ['control']);
  assert.deepEqual(codes('{\\an8}あいう'), ['tag']);
  assert.deepEqual(codes('<font color="red">x</font>'), ['tag']);
  assert.deepEqual(codes('<i>text</i>'), ['tag']);
  assert.deepEqual(codes('Translated by XX'), ['signature']);
  assert.deepEqual(codes('译者：某某'), ['signature']);
  assert.deepEqual(codes('翻訳：某人'), ['signature']);
  assert.deepEqual(codes('Hello “world”', 'en'), ['en-punct']);
  assert.deepEqual(codes('Hello，world', 'en'), ['en-punct']);
  assert.deepEqual(codes('Hello, world', 'en'), []);
  // 署名不可自动净化
  assert.equal(detectCharsetIssues('Translated by XX')[0].fixable, false);

  assert.equal(sanitizeCueText('Hello “world”', 'en'), 'Hello "world"');
  assert.equal(sanitizeCueText('Hello ‘world’', 'en'), "Hello 'world'");
  assert.equal(sanitizeCueText('Hello，world！', 'en'), 'Hello,world!');
  assert.equal(sanitizeCueText('{\\an8}あいう', 'ja'), 'あいう');
  assert.equal(sanitizeCueText('你好\uFFFD\u0007', 'zh'), '你好');
  assert.equal(sanitizeCueText('<i>text</i>', 'en'), 'text');
  assert.equal(sanitizeCueText('你好，世界！', 'zh-Hans'), '你好，世界！');
  // 署名不静默删正文
  assert.equal(sanitizeCueText('Translated by XX', 'en'), 'Translated by XX');

  // 卡片命中 charset 并带一键净化动作
  const hit = timelineQaIssues([cue(0, 2, '{\\an8}你好\uFFFD')], DL);
  assert.deepEqual(kinds(hit), ['charset']);
  assert.equal(hit[0].fix, 'sanitize');
  assert.equal(hit[0].severity, 'warn');
  assert.equal(hit[0].dismissible, true);
  assert.match(hit[0].detail, /原文：.*残留样式标签/);

  // 仅署名泄露：只提示人工删改，不给自动净化
  const sig = timelineQaIssues([cue(0, 2, 'Translated by XX')], DL);
  assert.deepEqual(kinds(sig), ['charset']);
  assert.equal(sig[0].fix, null);
  assert.match(sig[0].detail, /需人工删改/);

  // 译文轨同样检查
  const tr = timelineQaIssues([cue(0, 2, 'あいう')], {
    preset: 'dlsite',
    translations: ['Hello “world”'],
    targetLang: 'en',
  });
  assert.deepEqual(kinds(tr), ['charset']);
  assert.equal(tr[0].track, 'target');
  assert.equal(tr[0].fix, 'sanitize');

  // 默认与旧 standard 入参同样启用字符合规（单一 DLsite 口径）
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 2, '{\\an8}你好\uFFFD')])), ['charset']);
  assert.deepEqual(
    kinds(timelineQaIssues([cue(0, 2, '{\\an8}你好\uFFFD')], { preset: 'standard' })),
    ['charset'],
  );
});

test('dlsite 省略占位词：以下略 / 同上 / ditto 默认即命中 omit', () => {
  assert.equal(detectOmissionPlaceholder('（以下略）'), true);
  assert.equal(detectOmissionPlaceholder('同上'), true);
  assert.equal(detectOmissionPlaceholder('略'), true);
  assert.equal(detectOmissionPlaceholder('ditto'), true);
  assert.equal(detectOmissionPlaceholder('Same as above'), true);
  assert.equal(detectOmissionPlaceholder('你好（以下略）'), true);
  assert.equal(detectOmissionPlaceholder('你好（同上）'), true);
  assert.equal(detectOmissionPlaceholder('省略'), true);
  assert.equal(detectOmissionPlaceholder('你好'), false);
  assert.equal(detectOmissionPlaceholder('……'), false);
  assert.equal(detectOmissionPlaceholder(''), false);

  const hit = timelineQaIssues([cue(0, 2, '（以下略）')], DL);
  assert.deepEqual(kinds(hit), ['omit']);
  assert.equal(hit[0].severity, 'warn');
  assert.equal(hit[0].dismissible, true);
  assert.equal(hit[0].fix, null);
  assert.match(hit[0].detail, /疑似省略占位词/);

  const tr = timelineQaIssues([cue(0, 2, 'あいう')], {
    preset: 'dlsite',
    translations: ['同上'],
    targetLang: 'zh-Hans',
  });
  assert.deepEqual(kinds(tr), ['omit']);
  assert.equal(tr[0].track, 'target');

  assert.deepEqual(kinds(timelineQaIssues([cue(0, 2, '（以下略）')])), ['omit']);
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 2, '（以下略）')], { preset: 'standard' })), ['omit']);

  // counts 包含新类别
  const counts = timelineQaCounts(timelineQaIssues([cue(0, 2, '（以下略）')], DL));
  assert.equal(counts.omit, 1);
  assert.equal(counts.charset, 0);
});

test('dlsite 间隙文案弱化帧率表述，碰撞仍为不可忽略 error', () => {
  const gap = timelineQaIssues([cue(0, 2, 'あいう'), cue(2.04, 4, 'えお')], DL);
  assert.deepEqual(kinds(gap), ['gap']);
  assert.equal(gap[0].detail, '间隙仅 40ms · 建议贴齐为 0ms 无缝衔接');

  const overlap = timelineQaIssues([cue(0, 2, 'あいう'), cue(1.5, 3.5, 'えお')], DL);
  assert.deepEqual(kinds(overlap), ['overlap']);
  assert.equal(overlap[0].severity, 'error');
  assert.equal(overlap[0].dismissible, false);

  // 默认与旧 standard 入参统一采用 DLsite 0ms 贴齐文案
  const stdGap = timelineQaIssues([cue(0, 1, 'あいう'), cue(1.04, 2, 'えお')], { fps: 24 });
  assert.equal(stdGap[0].detail, '间隙仅 40ms · 建议贴齐为 0ms 无缝衔接');
});

test('planCharsetFix：一键净化只改命中行，原文译文同步，署名不静默删', () => {
  const cues = [cue(0, 2, '{\\an8}你好\uFFFD'), cue(3, 5, '正常')];
  const translations = ['Hello “world”', 'ok'];
  const issues = timelineQaIssues(cues, {
    preset: 'dlsite',
    translations,
    targetLang: 'en',
  });
  const issue = issues.find((it) => it.kind === 'charset');
  assert.ok(issue);
  assert.deepEqual(issue.indices, [0]);
  assert.equal(issue.track, 'both');

  const plan = planCharsetFix(issue, cues, { translations, targetLang: 'en' });
  assert.deepEqual(plan, [
    { index: 0, track: 'source', text: '你好' },
    { index: 0, track: 'target', text: 'Hello "world"' },
  ]);

  // 仅署名泄露：没有可自动净化的变化
  const sigCues = [cue(0, 2, 'Translated by XX')];
  const sigIssue = timelineQaIssues(sigCues, DL).find((it) => it.kind === 'charset');
  assert.ok(sigIssue);
  assert.deepEqual(planCharsetFix(sigIssue, sigCues), []);

  // 非 charset 问题返回空
  const cpsIssue = timelineQaIssues([cue(0, 1, '一二三四五六七八九十十一十二十三')], DL)[0];
  assert.notEqual(cpsIssue.kind, 'charset');
  assert.deepEqual(planCharsetFix(cpsIssue, cues), []);
});

test('glossary：专名表为空零触发', () => {
  const cues = [cue(0, 2, 'みさきちゃん、おはよう')];
  assert.deepEqual(kinds(timelineQaIssues(cues, { glossaryEntities: [] })), []);
  assert.deepEqual(kinds(timelineQaIssues(cues)), []);
});

test('glossary：原文命中错写 alias 报警且为可忽略 warn', () => {
  const entities = [{ canonical: '美咲', target: '美咲', aliases: ['みさき', '美沙紀'] }];
  const issues = timelineQaIssues([cue(0, 2, 'みさきちゃん、おはよう')], {
    glossaryEntities: entities,
  });
  const gl = issues.find((it) => it.kind === 'glossary');
  assert.ok(gl);
  assert.equal(gl.severity, 'warn');
  assert.equal(gl.dismissible, true);
  assert.equal(gl.fix, null);
  assert.equal(gl.track, 'source');
  assert.match(gl.detail, /みさき/);
  assert.match(gl.detail, /美咲/);
});

test('glossary：alias 为 canonical 子串与多实体长短重叠时不误报；纯 ASCII 走词边界', () => {
  const entities = [
    { canonical: '百合', target: '百合', aliases: ['ゆり'] },
    { canonical: '小百合', target: '小百合', aliases: ['百合', 'さゆり'] },
    { canonical: 'KikuSub', target: 'KikuSub', aliases: ['sub'] },
  ];
  // 正确句含 "小百合"，不应触发 alias="百合" 误报
  assert.deepEqual(
    kinds(timelineQaIssues([cue(0, 2, '小百合さん、おはよう')], { glossaryEntities: entities })),
    [],
  );
  // 纯 ASCII alias "sub" 不应误伤 "subtitle"
  assert.deepEqual(
    kinds(timelineQaIssues([cue(0, 2, 'subtitle file')], { glossaryEntities: entities })),
    [],
  );
  // 独立词 "sub" 命中报警
  const hit = timelineQaIssues([cue(0, 2, 'load sub file')], { glossaryEntities: entities });
  assert.deepEqual(kinds(hit), ['glossary']);
});

test('glossary：译文漏用固定译名报警，命中通过，空译或仅 ASS 标签时不重复报 glossary', () => {
  const entities = [{ canonical: 'カンナ', target: '环奈', aliases: ['甘夏'] }];
  const cues = [cue(0, 2, 'カンナちゃん、来て')];

  const missed = timelineQaIssues(cues, {
    translations: ['甘奈，过来吧'],
    targetLang: 'zh-Hans',
    glossaryEntities: entities,
  });
  const gl = missed.find((it) => it.kind === 'glossary');
  assert.ok(gl);
  assert.equal(gl.track, 'target');
  assert.match(gl.detail, /环奈/);

  // 译文命中固定译名 → 零告警
  assert.deepEqual(
    kinds(
      timelineQaIssues(cues, {
        translations: ['环奈，过来吧'],
        targetLang: 'zh-Hans',
        glossaryEntities: entities,
      }),
    ),
    [],
  );

  // 译文为空或仅 ASS 标签 → 报 untranslated（与残留标签 charset），不重复报 glossary
  const emptyTr = timelineQaIssues(cues, {
    translations: ['{\\an8}  '],
    targetLang: 'zh-Hans',
    glossaryEntities: entities,
  });
  assert.deepEqual(kinds(emptyTr), ['charset', 'untranslated']);
});

test('glossary：双轨同时违规时合并 detail 并标 track=both', () => {
  const entities = [
    { canonical: '美咲', target: '美咲', aliases: ['みさき'] },
    { canonical: 'カンナ', target: '环奈', aliases: [] },
  ];
  const issues = timelineQaIssues([cue(0, 3, 'みさきとカンナ')], {
    translations: ['美咲和甘奈'],
    targetLang: 'zh-Hans',
    glossaryEntities: entities,
  });
  const gl = issues.find((it) => it.kind === 'glossary');
  assert.ok(gl);
  assert.equal(gl.track, 'both');
  assert.match(gl.detail, /みさき/);
  assert.match(gl.detail, /环奈/);
});

test('untranslated：漏翻空译报警，无译文轨/纯标点原文不误报，仅 ASS 标签空译能检出', () => {
  // 无译文轨 → 不报
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 2, 'おはよう')])), []);

  // 有效原文 + 空译 → 报 untranslated
  const miss = timelineQaIssues([cue(0, 2, 'おはよう')], {
    translations: [''],
    targetLang: 'zh-Hans',
  });
  assert.deepEqual(kinds(miss), ['untranslated']);
  assert.equal(miss[0].track, 'target');
  assert.match(miss[0].detail, /译文为空/);

  // 纯标点原文 + 空译 → 不误报
  assert.deepEqual(
    kinds(
      timelineQaIssues([cue(0, 2, '……♪')], {
        translations: [''],
        targetLang: 'zh-Hans',
      }),
    ),
    [],
  );

  // 译文仅含 ASS 标签 → 视为漏翻（默认 DLsite 规范下同时报 charset）
  const tagOnly = timelineQaIssues([cue(0, 2, 'おはよう')], {
    translations: ['{\\an8}'],
    targetLang: 'zh-Hans',
  });
  assert.deepEqual(kinds(tagOnly), ['charset', 'untranslated']);
});

test('untranslated：中文译文残留连续 ≥2 假名字母报警，单假名/纯中文/ーー/・・不误报', () => {
  const cues = [cue(0, 2, 'おはようございます')];
  const kanaLeak = timelineQaIssues(cues, {
    translations: ['早上好おはよう'],
    targetLang: 'zh-Hans',
  });
  assert.deepEqual(kinds(kanaLeak), ['untranslated']);
  assert.match(kanaLeak[0].detail, /残留假名/);

  // 单个假名、纯中文、日文中点/长音符符号不误报
  for (const okTr of ['早上好の', '早上好', '爱丽丝・・莉洁', '唔ーー嗯']) {
    assert.deepEqual(
      kinds(timelineQaIssues(cues, { translations: [okTr], targetLang: 'zh-Hans' })),
      [],
      `unexpected untranslated for: ${okTr}`,
    );
  }
});

test('cpl：中文>26 / 日文>28 / 英文>52 报单行过长，整数可见字数与 ASS 标签剥离', () => {
  const zh27 = '这是一句非常长非常长非常长非常长非常长非常长的中文字幕';
  assert.equal(zh27.length, 27);
  const zhHit = timelineQaIssues([cue(0, 5, zh27)]);
  const zhCpl = zhHit.find((it) => it.kind === 'cpl');
  assert.ok(zhCpl);
  assert.equal(zhCpl.track, 'source');
  assert.match(zhCpl.detail, /27 字 · 上限 26/);

  const ja29 = 'あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへ';
  assert.equal(ja29.length, 29);
  const jaCpl = timelineQaIssues([cue(0, 5, ja29)]).find((it) => it.kind === 'cpl');
  assert.ok(jaCpl);
  assert.match(jaCpl.detail, /29 字 · 上限 28/);

  const en53 = 'a'.repeat(53);
  const enCpl = timelineQaIssues([cue(0, 5, en53)]).find((it) => it.kind === 'cpl');
  assert.ok(enCpl);
  assert.match(enCpl.detail, /53 字 · 上限 52/);

  // 20 字正常长句与带 ASS 标签短句不误报 cpl
  assert.deepEqual(kinds(timelineQaIssues([cue(0, 5, '这是一句长度二十字的正常中文长句字幕测试')])), []);
  assert.deepEqual(
    timelineQaIssues([cue(0, 5, '{\\an8\\pos(640,100)}这是一句带标签的短句')]).filter(
      (it) => it.kind === 'cpl',
    ),
    [],
  );

  // 译文超长标 track=target 且 detail 带「译文 · 」前缀
  const trHit = timelineQaIssues([cue(0, 5, '短い原文')], {
    translations: [zh27],
    targetLang: 'zh-Hans',
  });
  const trCpl = trHit.find((it) => it.kind === 'cpl');
  assert.ok(trCpl);
  assert.equal(trCpl.track, 'target');
  assert.match(trCpl.detail, /^译文 · 单行过长（27 字 · 上限 26/);
});

test('timelineQaCounts 与 KIND_META 覆盖全部 11 类且 dlsite 预设兼容', () => {
  const counts = timelineQaCounts([]);
  assert.deepEqual(Object.keys(counts).sort(), [
    'charset',
    'cpl',
    'cps',
    'flash',
    'gap',
    'ghost',
    'glossary',
    'newline',
    'omit',
    'overlap',
    'total',
    'untranslated',
  ]);
  assert.equal(KIND_META.glossary.short, '专名');
  assert.equal(KIND_META.untranslated.short, '漏翻');
  assert.equal(KIND_META.cpl.short, '过长');

  // dlsite 预设下 glossary 同样生效
  const dlGl = timelineQaIssues([cue(0, 2, 'みさき')], {
    preset: 'dlsite',
    glossaryEntities: [{ canonical: '美咲', aliases: ['みさき'] }],
  });
  assert.deepEqual(kinds(dlGl), ['glossary']);
});

test('尾部连续未译 >= 10 条折叠为 1 条汇总告警且不漏检中间空漏与假名残留', () => {
  const cues = Array.from({ length: 30 }, (_, i) => cue(i * 2, i * 2 + 1.5, `台詞${i + 1}`));

  // 1. 前 10 条已翻、后 20 条为空 -> 1 条汇总告警
  const tr20 = cues.map((_, i) => (i < 10 ? `译文${i + 1}` : ''));
  const ut20 = timelineQaIssues(cues, { translations: tr20, targetLang: 'zh-Hans' }).filter(
    (it) => it.kind === 'untranslated',
  );
  assert.equal(ut20.length, 1);
  assert.equal(ut20[0].cue_index, 10);
  assert.match(ut20[0].detail, /尾部连续 20 条尚未翻译/);

  // 2. 中间第 5 条空漏 + 尾部 20 条为空 -> 2 条告警
  const trHole = cues.map((_, i) => (i < 10 && i !== 4 ? `译文${i + 1}` : ''));
  const utHole = timelineQaIssues(cues, { translations: trHole, targetLang: 'zh-Hans' }).filter(
    (it) => it.kind === 'untranslated',
  );
  assert.deepEqual(
    utHole.map((it) => it.cue_index).sort((a, b) => a - b),
    [4, 10],
  );

  // 3. 仅末尾 5 条为空 (< 10) -> 照常逐条报 5 条
  const tr5 = cues.map((_, i) => (i < 25 ? `译文${i + 1}` : ''));
  const ut5 = timelineQaIssues(cues, { translations: tr5, targetLang: 'zh-Hans' }).filter(
    (it) => it.kind === 'untranslated',
  );
  assert.equal(ut5.length, 5);

  // 4. 尾部位置残留假名 -> 照常逐条报警
  const trKana = cues.map((_, i) => (i < 10 ? `译文${i + 1}` : ''));
  trKana[20] = '你好あいうえお';
  const utKana = timelineQaIssues(cues, { translations: trKana, targetLang: 'zh-Hans' }).filter(
    (it) => it.kind === 'untranslated',
  );
  assert.ok(utKana.some((it) => it.cue_index === 20));
});

