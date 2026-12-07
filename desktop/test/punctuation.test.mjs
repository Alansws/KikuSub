import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  cleanCueText,
  cleanLine,
  flattenNewlines,
  markedSpans,
  planClean,
} from '../renderer/src/lib/punctuation.ts';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const GOLDEN_PATH = path.resolve(__dirname, '../../tests/fixtures/punctuation_golden.json');

function toTsOpts(raw = {}) {
  const opts = {};
  if (raw.flavor) opts.flavor = raw.flavor;
  if (raw.lang) opts.lang = raw.lang;
  if (raw.mid) opts.mid = raw.mid;
  if (raw.ellipsis) opts.ellipsis = raw.ellipsis;
  if (
    raw.target_ellipsis !== undefined ||
    raw.target_collapse !== undefined ||
    raw.target_pause !== undefined
  ) {
    opts.target = {};
    if (raw.target_ellipsis !== undefined) opts.target.ellipsis = raw.target_ellipsis;
    if (raw.target_collapse !== undefined) opts.target.collapse = raw.target_collapse;
    if (raw.target_pause !== undefined) opts.target.pause = raw.target_pause;
  }
  return opts;
}

test('跨前后端黄金测试集（与 core/punctuation_clean.py 逐项一致且幂等）', () => {
  const golden = JSON.parse(fs.readFileSync(GOLDEN_PATH, 'utf8'));
  assert.ok(Array.isArray(golden.cases) && golden.cases.length >= 25);
  for (const c of golden.cases) {
    const opts = toTsOpts(c.opts);
    const res = cleanLine(c.input, opts);
    assert.equal(res.text, c.expected, `[text] ${c.name}`);
    assert.equal(res.end, c.end, `[end] ${c.name}`);
    assert.equal(res.mid, c.mid, `[mid] ${c.name}`);
    assert.equal(res.reverted, c.reverted, `[reverted] ${c.name}`);
    const twice = cleanLine(res.text, opts);
    assert.equal(twice.text, res.text, `[idempotent] ${c.name}`);
  }
});

/** 只看文本，省得每个断言都写 `.text`。 */
function clean(text, opts) {
  return cleanLine(text, opts).text;
}

test('行尾的顿号句号省略号按默认清掉，不留尾空格', () => {
  assert.equal(clean('凍えたままで、'), '凍えたままで');
  assert.equal(clean('人前では優しく生きていた。'), '人前では優しく生きていた');
  assert.equal(clean('しわ寄せで、。'), 'しわ寄せで');
  // 省略号在行尾默认就清（字幕条尾的 … 基本是断句噪音），紧贴的顿号也删
  assert.equal(clean('そうか、…'), 'そうか');
  assert.equal(clean('大きく深呼吸してみましょうか。 吸って…'), '大きく深呼吸してみましょうか吸って');
});

test('句中的顿号句号默认直接删掉，不补空格', () => {
  assert.equal(clean('こういうことを、二ヶ月前'), 'こういうことを二ヶ月前');
  assert.equal(clean('ただいま。おかえり。'), 'ただいまおかえり');
  assert.equal(clean('あ、、、い'), 'あい');
  assert.equal(clean('吐いて、もう一回'), '吐いてもう一回');
});

test('标记后面跟着的空格一起吃掉，不留孤零零的空格', () => {
  assert.equal(clean('吐いて、 もう一回'), '吐いてもう一回');
  assert.equal(clean('吐いて、　もう一回'), '吐いてもう一回');
  assert.equal(clean('吐いて 、もう一回'), '吐いてもう一回');
});

test('紧邻英文 / 数字时补一个半角空格，别把两个词粘成一个', () => {
  assert.equal(clean('Thank you、またね'), 'Thank you またね');
  assert.equal(clean('はい、OK'), 'はい OK');
  assert.equal(clean('100、200'), '100 200');
});

test('旧口径仍可选：句中换成半角 / 全角空格', () => {
  assert.equal(clean('吐いて、もう一回', { mid: 'half' }), '吐いて もう一回');
  assert.equal(clean('吐いて、もう一回', { mid: 'full' }), '吐いて　もう一回');
  // 台词里原本的英文单词间半角空格不许被压成全角
  assert.equal(clean('Thank you、またね', { mid: 'full' }), 'Thank you　またね');
  assert.equal(clean('Thank you、またね', { mid: 'half' }), 'Thank you またね');
});

test('省略号默认只清行尾，句中（语气）保留', () => {
  assert.equal(clean('大きく深呼吸して…'), '大きく深呼吸して');
  assert.equal(clean('そうか...'), 'そうか');
  assert.equal(clean('そうか……'), 'そうか');
  // 收尾括号里的省略号也算行尾
  assert.equal(clean('「吸って…」'), '「吸って」');
  // 省略号后面只剩同样要清掉的句号，一样算行尾
  assert.equal(clean('吸って…。'), '吸って');
  // 句中的不动
  assert.equal(clean('あの…そう'), 'あの…そう');
  assert.equal(clean('でもこの人、どこかで…'), 'でもこの人どこかで');
});

test('省略号口径：全部删 / 全部保留', () => {
  assert.equal(clean('あの…そう', { ellipsis: 'all' }), 'あのそう');
  assert.equal(clean('あの…、そう', { ellipsis: 'all' }), 'あのそう');
  assert.equal(clean('そうか…', { ellipsis: 'all' }), 'そうか');
  assert.equal(clean('そうか...', { ellipsis: 'all' }), 'そうか');
  assert.equal(clean('「吸って…」', { ellipsis: 'keep' }), '「吸って…」');
  assert.equal(clean('でもこの人、どこかで…', { ellipsis: 'keep' }), 'でもこの人どこかで…');
});

test('半角 ｡ ､ 与全角等价处理', () => {
  assert.equal(clean('吐いて､もう一回'), '吐いてもう一回');
  assert.equal(clean('吐いて､もう一回｡'), '吐いてもう一回');
  assert.equal(clean('､あの'), 'あの');
});

test('数字与英文上下文里的 . 和 , 不动', () => {
  for (const text of ['3.14', '1,000', '1,000.50', 'No.1', 'v2.0', 'A.I', '2.5倍', 'v1.2.3']) {
    assert.equal(clean(text), text, text);
  }
  // 行尾规则优先：`A.I.` 结尾那一点是句末，会被删掉（`A.I.` → `A.I`）。
  // 这是「行尾必须干净」与「缩写点保护」冲突时的取舍，写在这里当契约。
  assert.equal(clean('A.I.'), 'A.I');
  assert.equal(clean('3.14円、あと'), '3.14円あと');
  assert.equal(clean('1,000円、高い'), '1,000円高い');
});

test('问号与感叹号保持原样', () => {
  for (const text of ['え?', 'やった!', 'マジ？', '本当に!?', 'んっ!']) {
    assert.equal(clean(text), text, text);
  }
  assert.equal(clean('あの、どこかでお会いしましたっけ?'), 'あのどこかでお会いしましたっけ?');
});

test('行首多余标点删掉', () => {
  assert.equal(clean('、あの'), 'あの');
  assert.equal(clean('。そう'), 'そう');
  assert.equal(clean('、。あの'), 'あの');
});

test('收尾括号前的标点直接删，不补空格', () => {
  assert.equal(clean('「行く。」'), '「行く」');
  assert.equal(clean('（笑）、'), '（笑）');
  assert.equal(clean('「そう、そう」'), '「そうそう」');
});

test('多行字幕逐行清理并保留换行', () => {
  const out = cleanCueText('あ、\nい。');
  assert.equal(out.text, 'あ\nい');
  // 两行各自的句尾都被删：合计 2 处行尾、0 处句中
  assert.equal(out.end, 2);
  assert.equal(out.mid, 0);
});

test('清完是空的就回退原文，绝不产出空字幕', () => {
  const one = cleanLine('、。');
  assert.equal(one.text, '、。');
  assert.equal(one.reverted, true);
  assert.equal(cleanLine('…', { ellipsis: 'all' }).reverted, true);
});

test('空行与纯空白原样返回', () => {
  assert.deepEqual(cleanLine(''), { text: '', end: 0, mid: 0, reverted: false });
  assert.deepEqual(cleanLine('   '), { text: '   ', end: 0, mid: 0, reverted: false });
});

test('统计口径：行尾删掉的（含行尾省略号）记 end，句中处理掉的记 mid', () => {
  const one = cleanLine('大きく深呼吸してみましょうか。 吸って…');
  assert.equal(one.end, 1);
  assert.equal(one.mid, 1);
});

test('幂等：清两次结果一样', () => {
  for (const text of [
    'あの、どこかで…お会いしました?',
    'Thank you、またね',
    '吐いて、 もう一回',
    '「吸って…」',
  ]) {
    const once = clean(text);
    assert.equal(clean(once), once, text);
  }
});

test('planClean 逐条对齐并给出统计与跳过项', () => {
  const texts = ['こういうことを、二ヶ月前', 'え?', '、。', 'ただいま。おかえり。'];
  const plan = planClean(texts);
  assert.equal(plan.texts.length, texts.length);
  assert.deepEqual(plan.changed, [0, 3]);
  assert.deepEqual(plan.skipped, [2]);
  assert.equal(plan.texts[1], 'え?');
  assert.equal(plan.texts[2], '、。');
  assert.equal(plan.texts[3], 'ただいまおかえり');
  assert.equal(plan.endMarks, 1);
  assert.equal(plan.midMarks, 2);
});

test('planClean 把只以行尾省略号结尾的条目算进 changed', () => {
  const plan = planClean(['吸って…', 'あの…そう', 'しぶい。']);
  assert.deepEqual(plan.changed, [0, 2]);
  assert.equal(plan.texts[0], '吸って');
  assert.equal(plan.texts[1], 'あの…そう');
  assert.equal(plan.texts[2], 'しぶい');
  assert.equal(plan.endMarks, 2);
});

test('planClean 统计行尾与句中的处数', () => {
  const plan = planClean(['あ、', 'い。', 'う、え']);
  assert.deepEqual(plan.changed, [0, 1, 2]);
  assert.equal(plan.endMarks, 2);
  assert.equal(plan.midMarks, 1);
});

test('markedSpans 只标这次真要删的字符', () => {
  const tail = markedSpans('吸って…', {});
  assert.deepEqual(
    tail.filter((s) => s.hit).map((s) => s.text),
    ['…'],
  );
  // 句中的省略号保留 → 不标
  const mid = markedSpans('あの…そう', {});
  assert.deepEqual(
    mid.filter((s) => s.hit).map((s) => s.text),
    [],
  );
  // 小数点的点受保护 → 只标顿号
  const num = markedSpans('3.14円、あと', {});
  assert.deepEqual(
    num.filter((s) => s.hit).map((s) => s.text),
    ['、'],
  );
  // 口径改成全删时，句中的省略号要标出来
  const all = markedSpans('あの…そう', { ellipsis: 'all' });
  assert.deepEqual(
    all.filter((s) => s.hit).map((s) => s.text),
    ['…'],
  );
});

// ---------------------------------------------------------------------------
// 译文轨（target）：2026-11-25 用户要求「译文标点也要能清，但规则要适配」
//
// 关键差别：中文的句中逗号 / 顿号 / 省略号都是语义，删掉会把句子黏死，
// 所以 target 档只做行首行尾 + 折叠重复 + 收空白。
// ---------------------------------------------------------------------------

/** 译文轨清理的简写。 */
function tclean(text, extras) {
  return cleanLine(text, { flavor: 'target', ...(extras || {}) }).text;
}

test('译文轨：行尾句读清掉，句中停顿逗号默认单半角空格（half/wide/keep 三档可选）', () => {
  // 句中孤立单省略号规范为中文双省略号 ……
  assert.equal(tclean('呼…刚刚好舒服。'), '呼……刚刚好舒服');
  assert.equal(tclean('呼……刚刚好舒服'), '呼……刚刚好舒服');
  // 2026-12-07 第四轮拍板：中文字幕句中逗号默认单半角空格（对齐官方 SRT）
  assert.equal(tclean('今天，下雨了。'), '今天 下雨了');
  assert.equal(tclean('来，乖乖把手指含进嘴里'), '来 乖乖把手指含进嘴里');
  // 宽空格档位仍可选
  assert.equal(tclean('今天，下雨了。', { target: { pause: 'wide' } }), '今天\u3000\u3000下雨了');
  assert.equal(tclean('来，乖乖把手指含进嘴里', { target: { pause: 'wide' } }), '来\u3000\u3000乖乖把手指含进嘴里');
  // 冒号 / 顿号 / 问号感叹号仍然保留（半角 ?/! 在中文行规范为全角 ？/！）
  assert.equal(tclean('他说：走吧。'), '他说：走吧');
  assert.equal(tclean('别碰我！'), '别碰我！');
  assert.equal(tclean('真的吗？'), '真的吗？');
  assert.equal(tclean('太爽了…!'), '太爽了！');
  assert.equal(tclean('真的吗……？'), '真的吗？');
  // 行尾省略号默认清（与原文口径一致），句中保留并规范为 ……
  assert.equal(tclean('啊…'), '啊');
  assert.equal(tclean('好……'), '好');
  assert.equal(tclean('等等...'), '等等');
});

test('译文轨：行首多余标点删掉，不补空格', () => {
  assert.equal(tclean('，你好'), '你好');
  assert.equal(tclean('。今天下雨'), '今天下雨');
  assert.equal(tclean('、。 走吧'), '走吧');
});

test('译文轨：连续重复的语义标点折叠成一个', () => {
  // 折叠之后再做「逗号 → 单半角空格」，所以两个逗号只留一处停顿
  assert.equal(tclean('啊，，别'), '啊 别');
  assert.equal(tclean('啊，，别', { target: { pause: 'wide' } }), '啊\u3000\u3000别');
  assert.equal(tclean('等等、、我说'), '等等、我说');
  assert.equal(tclean('好；；算了'), '好；算了');
  // 问号感叹号是强调，不折叠
  assert.equal(tclean('真的？？'), '真的？？');
  assert.equal(tclean('走吧！！'), '走吧！！');
  // 英文三点省略号不是「重复的点」，不能被折叠成一个点
  assert.equal(tclean('Well... maybe'), 'Well... maybe');
});

test('译文轨：省略号口径可切「保留」', () => {
  assert.equal(tclean('啊…', { target: { ellipsis: false } }), '啊…');
  assert.equal(tclean('呼…刚刚好舒服。', { target: { ellipsis: false } }), '呼…刚刚好舒服');
  assert.equal(tclean('等等...', { target: { ellipsis: false } }), '等等...');
  // 省略号后面还跟着句号：句号要清，省略号要留
  assert.equal(tclean('等等...。', { target: { ellipsis: false } }), '等等...');
  assert.equal(tclean('啊…。', { target: { ellipsis: false } }), '啊…');
  // 默认「清」时两轮都清掉
  assert.equal(tclean('啊…。'), '啊');
});

test('译文轨：数字与英文缩写点受保护', () => {
  assert.equal(tclean('价格是 3.14。'), '价格是 3.14');
  assert.equal(tclean('1,000 日元'), '1,000 日元');
  // 英文缩写点：`U.S.` 的句点保留（只在 lang=en 时保护）
  assert.equal(tclean('It is U.S.', { lang: 'en' }), 'It is U.S.');
  assert.equal(tclean('Hello, world.', { lang: 'en' }), 'Hello, world');
  assert.equal(tclean('Are you  ok?', { lang: 'en' }), 'Are you ok?');
});

test('译文轨：多行逐行处理，清空回退原文', () => {
  const out = cleanCueText('啊…\n呼……刚刚好舒服。', { flavor: 'target' });
  assert.equal(out.text, '啊\n呼……刚刚好舒服');
  assert.equal(out.end, 2);
  // 只由标点组成的一行不能清成空译文
  assert.equal(tclean('。'), '。');
  assert.equal(cleanLine('……', { flavor: 'target' }).reverted, true);
});

test('译文轨：markedSpans 只标这次真要处理的字符', () => {
  const hits = (text, extras) =>
    markedSpans(text, { flavor: 'target', ...(extras || {}) })
      .filter((seg) => seg.hit)
      .map((seg) => seg.text);

  assert.deepEqual(hits('呼……刚刚好舒服。'), ['。']);
  // 孤立单 … 规范为 …… 时也精确标出，不误标后续正文
  assert.deepEqual(hits('呼…刚刚好舒服。'), ['…', '。']);
  assert.deepEqual(hits('太爽了…!'), ['…!']);
  assert.deepEqual(hits('真的吗……？'), ['……']);
  assert.deepEqual(hits('啊…'), ['…']);
  assert.deepEqual(hits('呼……刚刚好舒服'), []);
  // 两个逗号都被这次清理处理掉了（第一个换成空格，第二个被折叠掉）
  assert.deepEqual(hits('啊，，别'), ['，，']);
  assert.deepEqual(hits('，你好'), ['，']);
  assert.deepEqual(hits('别碰我！'), []);
});

test('译文轨：句首省略号与句尾破折号一起清（不误伤对话标识 / 成对引号）', () => {
  assert.equal(tclean('…就让你'), '就让你');
  assert.equal(tclean('，…就让你'), '就让你');
  assert.equal(tclean('……可是，为什么'), '可是 为什么');
  assert.equal(tclean('就这样吧——'), '就这样吧');
  assert.equal(tclean('就这样吧————'), '就这样吧');
  assert.equal(tclean('他说——「走吧」'), '他说——「走吧」');
  // 行首双人对话标识 `- ` 是半角连字符 + 空格，不能被当成句尾破折号
  assert.equal(tclean('- 你好——'), '- 你好');
  assert.equal(tclean('「……そう」'), '「……そう」');
  assert.equal(tclean('（……）'), '（……）');
});

test('译文轨：停顿逗号替换保护数字 / 英文格式', () => {
  assert.equal(tclean('1,000 日元'), '1,000 日元');
  assert.equal(tclean('1，000 日元'), '1，000 日元');
  assert.equal(tclean('价格 3,14 欧'), '价格 3,14 欧');
  assert.equal(tclean('Hello, world.', { lang: 'en' }), 'Hello, world');
  // 含汉字但夹着英文逗号：两侧是字母，属于英文格式，不换
  assert.equal(tclean('他说 OK, bye 了。'), '他说 OK, bye 了');
  // 中文里写半角逗号也按停顿处理
  assert.equal(tclean('来,乖乖'), '来 乖乖');
  assert.equal(tclean('来,乖乖', { target: { pause: 'wide' } }), '来\u3000\u3000乖乖');
  // 首尾不留多余空格
  assert.equal(tclean('，来，乖乖，'), '来 乖乖');
});

test('译文轨：句中逗号可切回「保留」', () => {
  assert.equal(tclean('今天，下雨了', { target: { pause: 'keep' } }), '今天，下雨了');
  assert.equal(tclean('今天，下雨了', { target: { pause: false } }), '今天，下雨了');
});

test('原文轨：句首省略号 / 句尾破折号与行尾感叹问号前省略号清理', () => {
  assert.equal(clean('…そうだ'), 'そうだ');
  assert.equal(clean('……でもね'), 'でもね');
  assert.equal(clean('そうか——'), 'そうか');
  assert.equal(clean('「……そう」'), '「……そう」');
  assert.equal(clean('- 行くぞ。'), '- 行くぞ');
  assert.equal(clean('あの…そう'), 'あの…そう');
  assert.equal(clean('燃えちゃうぅぅ…!'), '燃えちゃうぅぅ!');
  assert.equal(clean('本当に……？'), '本当に？');
});

test('译文轨：planClean 对齐条数与统计', () => {
  const plan = planClean(['啊…', '呼……刚刚好舒服', '别碰我！', '。'], {
    flavor: 'target',
  });
  assert.deepEqual(plan.changed, [0]);
  assert.deepEqual(plan.skipped, [3]);
  assert.equal(plan.texts[1], '呼……刚刚好舒服');
  assert.equal(plan.texts[3], '。');
});

test('开引号内的省略号是语气：两条轨都保留（中文档单 … 规范为 ……）', () => {
  assert.equal(tclean('「……就让你慢下来」'), '「……就让你慢下来」');
  assert.equal(tclean('「…就让你慢下来」'), '「……就让你慢下来」');
  for (const text of ['「…就让你慢下来」', '「…就让你', '「……就让你慢下来」', '（…就让你）']) {
    assert.equal(clean(text), text, `原文轨不该动 ${text}`);
  }
  // 真·行首的省略号照旧清掉：引号在它后面，不算「内侧」
  assert.equal(tclean('…「就让你」'), '「就让你」');
  assert.equal(clean('…「就让你」'), '「就让你」');
  assert.equal(tclean('……就让你'), '就让你');
  assert.equal(clean('……就让你'), '就让你');
});

test('只剩一对空引号的行回退原文（不许产出 `「」`）', () => {
  // 原缺陷：`」` 是收尾括号，绕过了「清完是否为空」的判断，
  // 于是 `「…」` 被清成 `「」` —— 两个字幕里都没有的字符，观众看到一对空引号。
  const line = cleanLine('「…」', {});
  assert.equal(line.text, '「…」');
  assert.equal(line.reverted, true);
  // 有内容的行不受影响：只清省略号
  assert.equal(clean('「吸って…」'), '「吸って」');
  assert.equal(clean('「吸って…」', { ellipsis: 'keep' }), '「吸って…」');
  // 数据里的极端情形也不会产出空引号
  for (const text of ['「。」', '「、」', '『…』']) {
    assert.notEqual(clean(text), text.replace(/[、。…]/g, ''));
    assert.equal(clean(text).length >= text.replace(/[、。……]/g, '').length, true);
  }
});

test('markedSpans：引号内省略号不该被标成「这次要删」', () => {
  const hits = (text, extras) =>
    markedSpans(text, { ...(extras || {}) })
      .filter((seg) => seg.hit)
      .map((seg) => seg.text);
  assert.deepEqual(hits('「…就让你」'), []);
  // 真·行首的省略号才标红
  assert.deepEqual(hits('…「就让你」'), ['…']);
});

test('跨前后端 flattenNewlines 黄金测试集（与 core/punctuation_clean.py 逐项一致且幂等）', () => {
  const golden = JSON.parse(fs.readFileSync(GOLDEN_PATH, 'utf8'));
  assert.ok(Array.isArray(golden.flatten_cases) && golden.flatten_cases.length >= 6);
  for (const c of golden.flatten_cases) {
    const res = flattenNewlines(c.input);
    assert.equal(res.text, c.expected, `[flatten text] ${c.name}`);
    assert.equal(res.newlines, c.newlines, `[flatten count] ${c.name}`);
    const twice = flattenNewlines(res.text);
    assert.equal(twice.text, res.text, `[flatten idempotent] ${c.name}`);
    assert.equal(twice.newlines, 0);
  }
});

test('cleanCueText + planClean 支持 flattenNewlines 与跳过长驻提示卡', () => {
  const ja = cleanCueText('あの…\n吐いて、\nもう一回。', { flattenNewlines: true });
  assert.equal(ja.text, 'あの…吐いてもう一回');
  assert.equal(ja.newlines, 2);

  const zh = cleanCueText('来，\n乖乖听话。', {
    flavor: 'target',
    lang: 'zh-Hans',
    flattenNewlines: true,
  });
  assert.equal(zh.text, '来 乖乖听话');
  assert.equal(zh.newlines, 1);

  // 第 0 条是 >7s 视觉提示卡（放入 skipFlattenIndices），第 1 条是口语换行
  const plan = planClean(
    ['片头标题\n双声道录音', '我要让你\n变得更舒服哦'],
    { flavor: 'target', lang: 'zh-Hans', flattenNewlines: true },
    { skipFlattenIndices: new Set([0]) },
  );
  assert.deepEqual(plan.texts, ['片头标题\n双声道录音', '我要让你变得更舒服哦']);
  assert.deepEqual(plan.changed, [1]);
  assert.equal(plan.newlines, 1);

  // 预览着色会把被折掉的换行标为可见的 ↵
  const spansJa = markedSpans('脳みそが\n求め出してる', { flattenNewlines: true });
  assert.deepEqual(
    spansJa.filter((s) => s.hit).map((s) => s.text),
    ['↵'],
  );
  const spansZh = markedSpans('我要让你\n变得更舒服哦', {
    flavor: 'target',
    lang: 'zh-Hans',
    flattenNewlines: true,
  });
  assert.deepEqual(
    spansZh.filter((s) => s.hit).map((s) => s.text),
    ['↵'],
  );
});
