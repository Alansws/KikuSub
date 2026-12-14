/**
 * 音频急救的渲染层纯计算（`lib/audioRescue.ts`）。
 *
 * 与 `core/rescue/__init__.py` 同一套口径的三件事必须对齐：候选顺序固定、
 * 多句折叠规则、采纳时写哪几条。
 */
import assert from 'node:assert/strict';
import test from 'node:test';

import {
  CANDIDATE_ORDER,
  MAX_PREVIEW_LINES,
  adoptPayload,
  allCandidatesIdentical,
  canAdopt,
  candidateLetter,
  candidateMoreLabel,
  candidatePreview,
  candidateSpan,
  normalizeText,
  qualityHint,
  rescueEngineOptions,
  rescueExportName,
  rescueLead,
  rescueTitle,
  stepCandidate,
  tokenFromUrl,
} from '../renderer/src/lib/audioRescue.ts';

const cue = (start, end, text) => ({ start, end, text });

const candidate = (id, cues, extra = {}) => ({
  id,
  label: `label-${id}`,
  recipe: `recipe-${id}`,
  text: cues.map((item) => item.text).join('\n'),
  cues,
  quality: { flag: 'clean', blank: false, nonverbal: false, repetitive: false, cue_count: cues.length },
  audio_url: `/media/rescue/${id.toLowerCase()}.wav`,
  ...extra,
});

const payload = (candidates) => ({
  kind: 'audio_rescue',
  range: { start: 1.0, end: 3.0 },
  elapsed: 2.4,
  channels: 2,
  candidates,
  baseline: { text: '当前稿', audio_url: '/media/rescue/base.wav' },
});

test('候选顺序与 Python 侧一致且固定', () => {
  assert.deepEqual([...CANDIDATE_ORDER], ['L', 'R', 'M_lvl', 'M']);
});

test('字母序号按位置给 A 起', () => {
  assert.equal(candidateLetter(0), 'A');
  assert.equal(candidateLetter(1), 'B');
  assert.equal(candidateLetter(3), 'D');
  // 越界不抛，夹到首尾
  assert.equal(candidateLetter(-5), 'A');
  assert.equal(candidateLetter(99), 'Z');
});

test('单条候选：一行文本，不折叠', () => {
  const preview = candidatePreview(candidate('L', [cue(1, 2, 'イッたばっかりなのに')]));
  assert.deepEqual(preview.lines, ['イッたばっかりなのに']);
  assert.equal(preview.more, 0);
  assert.equal(preview.empty, false);
});

test('多句候选：最多前 3 条 + 折叠提示', () => {
  const many = candidate('R', [
    cue(1, 2, '一句目'),
    cue(2, 3, '二句目'),
    cue(3, 4, '三句目'),
    cue(4, 5, '四句目'),
    cue(5, 6, '五句目'),
  ]);
  const preview = candidatePreview(many);
  assert.equal(preview.lines.length, MAX_PREVIEW_LINES);
  assert.deepEqual(preview.lines, ['一句目', '二句目', '三句目']);
  assert.equal(preview.more, 2);
  assert.equal(candidateMoreLabel(preview.more), '…共 2 条');
  assert.equal(candidateMoreLabel(0), '');
});

test('空轨：empty=true，没有行', () => {
  const blank = candidate('M', [], { text: '' });
  const preview = candidatePreview(blank);
  assert.deepEqual(preview.lines, []);
  assert.equal(preview.empty, true);
  assert.equal(canAdopt(blank), false);
});

test('text 有值但 cues 为空时退回整段文本', () => {
  const preview = candidatePreview({ cues: [], text: '只有整段' });
  assert.deepEqual(preview.lines, ['只有整段']);
  assert.equal(preview.empty, false);
});

test('空白条目被跳过，不算一行', () => {
  const preview = candidatePreview(candidate('L', [cue(1, 2, '  '), cue(2, 3, '有字')]));
  assert.deepEqual(preview.lines, ['有字']);
});

test('质量标签翻成人话；clean 不显示', () => {
  assert.equal(qualityHint(candidate('L', [cue(1, 2, 'x')])), '');
  assert.match(qualityHint({ quality: { flag: 'noisy_sfx' } }), /喘息/);
  assert.match(qualityHint({ quality: { flag: 'repetitive' } }), /复读/);
  assert.match(qualityHint({ quality: { flag: 'weak' } }), /残句/);
  assert.equal(qualityHint({ quality: { flag: 'empty' } }), '');
});

test('四条一致（含空白归一）判为相同；只有一条或空则不算', () => {
  const same = ['L', 'R', 'M_lvl', 'M'].map((id) => candidate(id, [cue(1, 2, '同 じ')]));
  assert.equal(allCandidatesIdentical(payload(same)), true);
  const mixed = [
    candidate('L', [cue(1, 2, 'A')]),
    candidate('R', [cue(1, 2, 'B')]),
  ];
  assert.equal(allCandidatesIdentical(payload(mixed)), false);
  assert.equal(allCandidatesIdentical(payload([candidate('L', [cue(1, 2, 'A')])])), false);
  assert.equal(allCandidatesIdentical(null), false);
});

test('归一化只去空白，保留标点', () => {
  assert.equal(normalizeText(' あ い\tう '), 'あいう');
  assert.equal(normalizeText('あ、い。'), 'あ、い。');
  assert.equal(normalizeText(null), '');
});

test('标题格式', () => {
  assert.equal(rescueTitle('第 128 句', 4), '第 128 句 · 音频急救候选（4 条）');
  assert.equal(rescueTitle('', 2), '音频急救候选（2 条）');
  assert.equal(rescueTitle('选区', 0), '选区 · 音频急救候选（0 条）');
});

test('采纳请求体：整轨全部字幕，条数与候选一致', () => {
  const item = candidate('L', [cue(1.0, 2.0, '一句目'), cue(2.1, 3.0, '二句目')]);
  const body = adoptPayload(item, payload([item]));
  assert.equal(body.cues.length, 2);
  assert.equal(body.start, 1.0);
  assert.equal(body.end, 3.0);
  assert.equal(body.label, '音频急救：采纳 L');
});

test('采纳请求体：过滤空文本与非法区间', () => {
  const item = candidate('M', [cue(1.0, 2.0, '  '), cue(2.0, 1.0, '倒置'), cue(2.2, 3.0, '有字')]);
  const body = adoptPayload(item, payload([item]));
  assert.equal(body.cues.length, 1);
  assert.equal(body.cues[0].text, '有字');
});

test('采纳请求体：整轨为空时退回选区范围（但按钮会禁用）', () => {
  const item = candidate('R', []);
  const body = adoptPayload(item, payload([item]));
  assert.equal(body.cues.length, 0);
  assert.equal(body.start, 1.0);
  assert.equal(body.end, 3.0);
  assert.equal(canAdopt(item), false);
});

test('采纳请求体：自定义 label 透传', () => {
  const item = candidate('L', [cue(1, 2, 'x')]);
  assert.equal(adoptPayload(item, payload([item]), '音频急救：采纳 A').label, '音频急救：采纳 A');
});

test('↑↓ 在候选列表里环形移动', () => {
  assert.equal(stepCandidate(0, 1, 4), 1);
  assert.equal(stepCandidate(3, 1, 4), 0);
  assert.equal(stepCandidate(0, -1, 4), 3);
  // 空列表 → -1
  assert.equal(stepCandidate(0, 1, 0), -1);
  // 起点非法时归到 0 再走
  assert.equal(stepCandidate(-1, 1, 4), 1);
});

// ---------------------------------------------------------------------------
// 句号前缀（从选区 + 字幕表算，不依赖 jobMeta）
// ---------------------------------------------------------------------------

const CUES = [
  { start: 0.0, end: 1.4 },
  { start: 1.5, end: 2.9 },
  { start: 3.0, end: 4.6 },
  { start: 4.7, end: 6.2 },
];

test('选区只盖一条时给「第 N 句」', () => {
  assert.equal(rescueLead(CUES, 1.5, 2.9), '第 2 句');
  assert.equal(rescueLead(CUES, 1.6, 2.5), '第 2 句');
});

test('选区盖多条时给「第 N–M 句」', () => {
  assert.equal(rescueLead(CUES, 1.5, 4.6), '第 2–3 句');
  assert.equal(rescueLead(CUES, 0, 6.2), '第 1–4 句');
});

test('选区对不上任何字幕时退回「选区」，不编句号', () => {
  assert.equal(rescueLead(CUES, 10, 12), '选区');
  assert.equal(rescueLead([], 1, 2), '选区');
});

test('只碰到边缘（重叠为 0）不算命中', () => {
  // 1.4 是第 1 条的终点：闭区间接触不算重叠
  assert.equal(rescueLead(CUES, 1.4, 1.5), '选区');
});

// ---------------------------------------------------------------------------
// 导出候选音频（2026-12-10）：令牌解析 + 默认文件名 + 区间
// ---------------------------------------------------------------------------

test('tokenFromUrl：从 /media/rescue/<token>.wav 取令牌', () => {
  assert.equal(tokenFromUrl('/media/rescue/0123456789abcdef.wav'), '0123456789abcdef');
  assert.equal(tokenFromUrl('/media/rescue/0123456789abcdef'), '0123456789abcdef');
  // 大写也认（服务端会先 lower()）；带查询串不影响
  assert.equal(tokenFromUrl('/media/rescue/ABCDEF0123456789.wav?token=t'), 'abcdef0123456789');
});

test('tokenFromUrl：形态不对时返回空串，绝不把路径当令牌', () => {
  for (const bad of ['', null, undefined, '/media/rescue/../../etc/passwd', '/media/rescue/abc.wav', 'http://x/y.wav']) {
    assert.equal(tokenFromUrl(bad), '', String(bad));
  }
});

test('rescueExportName：带片名、标签与时间码，口径和后端一致', () => {
  assert.equal(
    rescueExportName('候选L', '测试用_言叶之庭.mkv', 3.48, 5.12),
    '测试用_言叶之庭.mkv - 候选L 00m03.480s-00m05.120s.wav',
  );
  // 没有片名 / 区间时仍然给出可读名字，不给空文件名
  assert.equal(rescueExportName('原始'), '原始.wav');
  assert.equal(rescueExportName(''), '候选.wav');
});

test('rescueExportName：路径分隔符与控制字符被替换', () => {
  const name = rescueExportName('候选/A', 'x:y', 0, 1);
  assert.ok(!name.includes('/'));
  assert.ok(name.startsWith('x_y - '), name);
});

test('candidateSpan：取候选实际覆盖的区间，不看文本是否为空', () => {
  // 两条 cue 的文本都是空串（「整轨没转出字」），区间仍然要算出来：
  // 用户照样可能想导出来听「这条轨到底有没有声音」。
  const c = candidate('L', [cue(1.5, 2.9, ''), cue(3.0, 4.6, '')]);
  assert.deepEqual(candidateSpan(c, { start: 1.5, end: 4.6 }), { start: 1.5, end: 4.6 });
});

test('candidateSpan：没有可用 cue 时退回 fallback', () => {
  const empty = candidate('M', []);
  assert.deepEqual(candidateSpan(empty, { start: 2, end: 5 }), { start: 2, end: 5 });
  assert.deepEqual(candidateSpan(null, null), { start: 0, end: 0 });
});

// ---------------------------------------------------------------------------
// 就地切引擎（Q4-S2）：按注册表 reviewable 能力位 + 启用状态过滤
// ---------------------------------------------------------------------------

test('rescueEngineOptions：只保留 reviewable 且已启用的引擎，按注册表顺序给出', () => {
  const engines = [
    { key: 'whisper', label: 'Anime Whisper', short_label: 'Whisper', enabled: true, installed: true, reviewable: true },
    { key: 'qwen', label: 'Qwen3-ASR + CTC', short_label: 'Qwen3', enabled: true, installed: true, reviewable: true },
    { key: 'firered', label: 'FireRedASR2-AED', short_label: 'FireRed', enabled: false, installed: false, reviewable: true },
    { key: 'legacy', label: 'NoWindow', short_label: 'NW', enabled: true, installed: true, reviewable: false },
  ];
  assert.deepEqual(rescueEngineOptions(engines), [
    { key: 'whisper', label: 'Anime Whisper', shortLabel: 'Whisper', installed: true },
    { key: 'qwen', label: 'Qwen3-ASR + CTC', shortLabel: 'Qwen3', installed: true },
  ]);
  // settings.enabled_engines 存在时以其为准（覆盖 engine.enabled）
  assert.deepEqual(rescueEngineOptions(engines, ['qwen', 'firered']), [
    { key: 'qwen', label: 'Qwen3-ASR + CTC', shortLabel: 'Qwen3', installed: true },
    { key: 'firered', label: 'FireRedASR2-AED', shortLabel: 'FireRed', installed: false },
  ]);
});
