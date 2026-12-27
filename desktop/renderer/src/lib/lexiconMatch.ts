/**
 * 前端 0ms 共享 Trie 词库匹配与查找高亮区间合成引擎（纯 TS，零外部运行时依赖）。
 *
 * - 严格 1:1 UTF-16 等长字符折叠（不使用 NFKC 或无保护 toLowerCase），保证含 Emoji /
 *   生僻扩展汉字时 `LexiconSpan.start / end` 与原始字符串及 `FindSegment` 下标严格对齐；
 * - 支持完整日语活用形扩展（一段 / 五段 / 〜する / 〜いい / 行く / 〜ていく / 来る / 〜てくる
 *   及高频口语进行体），严禁半截断尾；
 * - 与 `FindSegment[]` 正交区间合成，不覆盖 `⌘F` 查找高亮。
 */

import type { FindSegment } from './findMatches';

export interface LexiconMatchCard {
  id: string;
  term: string;
}

export interface LexiconSpan {
  start: number;
  end: number;
  cardId: string;
  exact: boolean;
}

export interface ComposedRun {
  text: string;
  findHit: boolean;
  findCur: boolean;
  findSkipped: boolean;
  cardId: string | null;
  lexAdj?: boolean;
}

interface TrieNode {
  children: Map<number, TrieNode>;
  cardId: string | null;
  exact: boolean;
}

export interface LexiconMatcher {
  readonly root: TrieNode;
  readonly cardCount: number;
}

const RE_KANJI = /[\u4E00-\u9FFF]/;
const RE_HIRAGANA = /[\u3041-\u3096]/;
const RE_KANA_ONLY = /^[\u3041-\u3096\u30A1-\u30F6ー]+$/;

const jaSegmenter =
  typeof Intl !== 'undefined' && typeof Intl.Segmenter === 'function'
    ? new Intl.Segmenter('ja', { granularity: 'word' })
    : null;

// 语法尾缀词表：只收高频粘附在同一 ICU token 内的平假名助动词/助词/接尾辞。
// 严禁加入「も」(なんで→なんでも)、「り」(にわ→にわとり)、「し」(はな→はなし)、
// 「ら/さ」(かわ→かわら / いま→いまさら)、「よ」(なか→なかよし)、「たり」(もの→ものがたり)。
const GRAMMATICAL_TAIL_WORDS = [
  'だ', 'です', 'ます', 'た', 'ね', 'な', 'の', 'か', 'は', 'が', 'に', 'で', 'と',
  'ぞ', 'ぜ', 'して', 'した', 'する', 'いる', 'いて', 'いた',
  'けど', 'けれど', 'たち', 'なさい', 'いう', 'いえば', 'いい',
  'から', 'まで', 'だけ', 'ほど', 'など',
];
const TAIL_WORD_SET = new Set(GRAMMATICAL_TAIL_WORDS);
const MAX_TAIL_WORD = Math.max(...GRAMMATICAL_TAIL_WORDS.map((w) => w.length));
// 功能词：即使 token 后面只是语法尾缀，也不允许从功能词中间截出（防 から→からだ）。
const FUNCTION_TERMS = new Set([
  'から', 'まで', 'より', 'だけ', 'ほど', 'など', 'って', 'けど', 'けれど', 'ので', 'のに',
  'ても', 'でも', 'しか', 'ばかり', 'くらい', 'ぐらい',
  'は', 'が', 'を', 'に', 'で', 'と', 'も', 'の', 'へ', 'や', 'か', 'ね', 'よ', 'な', 'さ', 'わ', 'ぞ', 'ぜ',
]);

interface WordBoundaries {
  starts: Set<number>;
  ends: Set<number>;
  tokenStart: Int32Array;
  tokenEnd: Int32Array;
}

const boundaryCache = new Map<string, WordBoundaries>();
const MAX_BOUNDARY_CACHE = 512;

function computeBoundaries(text: string): WordBoundaries | null {
  if (!jaSegmenter) return null;
  const cached = boundaryCache.get(text);
  if (cached) return cached;

  const starts = new Set<number>();
  const ends = new Set<number>();
  const len = text.length;
  const tokenStart = new Int32Array(len);
  const tokenEnd = new Int32Array(len);

  for (const seg of jaSegmenter.segment(text)) {
    const a = seg.index;
    const b = a + seg.segment.length;
    starts.add(a);
    ends.add(b);
    for (let k = a; k < b && k < len; k += 1) {
      tokenStart[k] = a;
      tokenEnd[k] = b;
    }
  }

  const out: WordBoundaries = { starts, ends, tokenStart, tokenEnd };
  if (boundaryCache.size >= MAX_BOUNDARY_CACHE) boundaryCache.clear();
  boundaryCache.set(text, out);
  return out;
}

function isGrammaticalTailSequence(rem: string): boolean {
  const n = rem.length;
  if (n === 0) return false;
  const dp = new Uint8Array(n + 1);
  dp[0] = 1;
  for (let i = 0; i < n; i += 1) {
    if (!dp[i]) continue;
    const limit = Math.min(n, i + MAX_TAIL_WORD);
    for (let j = i + 1; j <= limit; j += 1) {
      if (TAIL_WORD_SET.has(rem.slice(i, j))) dp[j] = 1;
    }
  }
  return dp[n] === 1;
}

/**
 * 严格 1:1 UTF-16 等长折叠：
 * - 全角片假名 `0x30A1..0x30F6` → 对应平假名 (`code - 0x60`)
 * - ASCII 大写 `0x41..0x5A` → 小写 (`code + 0x20`)
 * 其余码元（含代理对）原样保留，数学上保证 `foldForMatch(s).length === s.length`。
 */
export function foldForMatch(text: string): string {
  let out = '';
  let dirty = false;
  for (let i = 0; i < text.length; i += 1) {
    const code = text.charCodeAt(i);
    if (code >= 0x30a1 && code <= 0x30f6) {
      if (!dirty) {
        out = text.slice(0, i);
        dirty = true;
      }
      out += String.fromCharCode(code - 0x60);
    } else if (code >= 0x41 && code <= 0x5a) {
      if (!dirty) {
        out = text.slice(0, i);
        dirty = true;
      }
      out += String.fromCharCode(code + 0x20);
    } else if (dirty) {
      out += text[i];
    }
  }
  return dirty ? out : text;
}

function createNode(): TrieNode {
  return { children: new Map(), cardId: null, exact: false };
}

function insertTerm(root: TrieNode, foldedTerm: string, cardId: string, exact: boolean): void {
  if (!foldedTerm) return;
  let node = root;
  for (let i = 0; i < foldedTerm.length; i += 1) {
    const code = foldedTerm.charCodeAt(i);
    let next = node.children.get(code);
    if (!next) {
      next = createNode();
      node.children.set(code, next);
    }
    node = next;
  }
  if (node.cardId === null) {
    node.cardId = cardId;
    node.exact = exact;
  } else if (exact && !node.exact) {
    // 同长度冲突时精确词条永远优先于衍生形
    node.cardId = cardId;
    node.exact = true;
  }
}

function isAllowedTerm(term: string): boolean {
  if (!term) return false;
  if (term.length === 1) return RE_KANJI.test(term);
  return true;
}

function canExpandConjugations(term: string): boolean {
  const lastChar = term[term.length - 1];
  if (!RE_HIRAGANA.test(lastChar)) return false;
  const hasKanji = RE_KANJI.test(term);
  if (hasKanji && term.length >= 2) return true;
  if (RE_KANA_ONLY.test(term) && term.length >= 3) return true;
  return false;
}

function expandConjugations(term: string): string[] {
  if (!canExpandConjugations(term)) return [];

  // 1. 〜する 结尾（长度 ≥ 3）
  if (term.endsWith('する') && term.length >= 3) {
    const stem = term.slice(0, -2);
    return [
      'して', 'した', 'している', 'してる', 'してた', 'してない',
      'しない', 'しなかった', 'します', 'しました', 'しません', 'しましょう',
      'しよう', 'された', 'されない', 'される', 'できる', 'できた', 'できない',
    ].map((s) => stem + s);
  }

  // 2. 〜いい 结尾
  if (term.endsWith('いい')) {
    const stem = `${term.slice(0, -2)}よ`;
    return ['い', 'く', 'くて', 'くない', 'くなかった', 'かった', 'ければ', 'さ', 'そう'].map(
      (s) => stem + s,
    );
  }

  // 3. 〜行く / 〜ていく / 〜でいく 结尾
  if (term.endsWith('行く') || term.endsWith('ていく') || term.endsWith('でいく')) {
    const stem = term.slice(0, -1);
    return [
      'って', 'った', 'っている', 'ってる', 'ってた', 'ってない',
      'かない', 'かなかった', 'きます', 'きました', 'きません', 'きましょう',
      'ける', 'けた',
    ].map((s) => stem + s);
  }

  // 4. 〜来る / 〜てくる / 〜でくる 结尾
  if (term.endsWith('来る')) {
    const stem = term.slice(0, -1);
    return [
      'て', 'た', 'ている', 'てる', 'てた', 'てない',
      'ない', 'なかった', 'ます', 'ました', 'ません', 'ましょう',
    ].map((s) => stem + s);
  }
  if (term.endsWith('てくる') || term.endsWith('でくる')) {
    const stem = term.slice(0, -2);
    return [
      'きて', 'きた', 'きている', 'きてる', 'きてた', 'きてない',
      'こない', 'こなかった', 'きます', 'きました', 'きません', 'きましょう',
    ].map((s) => stem + s);
  }

  // 5. 其余 い 结尾（形容词，干长 ≥ 2 或含汉字）
  if (term.endsWith('い')) {
    const stem = term.slice(0, -1);
    if (stem.length >= 2 || RE_KANJI.test(stem)) {
      return ['く', 'くて', 'くない', 'くなかった', 'かった', 'ければ', 'さ', 'そう'].map(
        (s) => stem + s,
      );
    }
    return [];
  }

  // 6. 其余 る 结尾（兼容一段与五段ラ行）
  if (term.endsWith('る')) {
    const stem = term.slice(0, -1);
    return [
      // 一段
      'て', 'た', 'ている', 'てる', 'てた', 'てない',
      'ない', 'なかった', 'ます', 'ました', 'ません', 'ましょう',
      'よう', 'られる', 'られた', 'れる', 'ず',
      // 五段ラ行
      'って', 'った', 'っている', 'ってる', 'ってた', 'ってない',
      'らない', 'らなかった', 'ります', 'りました', 'りません', 'りましょう', 'ろう',
    ].map((s) => stem + s);
  }

  // 7. 其余 く 结尾
  if (term.endsWith('く')) {
    const stem = term.slice(0, -1);
    return [
      'いて', 'いた', 'いている', 'いてる', 'いてた', 'いてない',
      'かない', 'かなかった', 'きます', 'きました', 'きません', 'きましょう', 'ける',
    ].map((s) => stem + s);
  }

  // 8. ぐ 结尾
  if (term.endsWith('ぐ')) {
    const stem = term.slice(0, -1);
    return [
      'いで', 'いだ', 'いでいる', 'いでる', 'いでた', 'いでない',
      'がない', 'がなかった', 'ぎます', 'ぎました', 'ぎません', 'ぎましょう',
    ].map((s) => stem + s);
  }

  // 9. す 结尾
  if (term.endsWith('す')) {
    const stem = term.slice(0, -1);
    return [
      'して', 'した', 'している', 'してる', 'してた', 'してない',
      'さない', 'さなかった', 'します', 'しました', 'しません', 'しましょう',
    ].map((s) => stem + s);
  }

  // 10. つ 结尾
  if (term.endsWith('つ')) {
    const stem = term.slice(0, -1);
    return [
      'って', 'った', 'っている', 'ってる', 'ってた', 'ってない',
      'たない', 'たなかった', 'ちます', 'ちました', 'ちません', 'ちましょう',
    ].map((s) => stem + s);
  }

  // 11. う 结尾
  if (term.endsWith('う')) {
    const stem = term.slice(0, -1);
    return [
      'って', 'った', 'っている', 'ってる', 'ってた', 'ってない',
      'わない', 'わなかった', 'います', 'いました', 'いません', 'いましょう', 'える',
    ].map((s) => stem + s);
  }

  // 12. む / ぶ / ぬ 结尾
  const last = term[term.length - 1];
  if (last === 'む' || last === 'ぶ' || last === 'ぬ') {
    const stem = term.slice(0, -1);
    const aRow = last === 'む' ? 'ま' : last === 'ぶ' ? 'ば' : 'な';
    const iRow = last === 'む' ? 'み' : last === 'ぶ' ? 'び' : 'に';
    return [
      'んで', 'んだ', 'んでいる', 'んでる', 'んでた', 'んでない',
      `${aRow}ない`,
      `${iRow}ます`,
      `${iRow}ました`,
      `${iRow}ません`,
      `${iRow}ましょう`,
    ].map((s) => stem + s);
  }

  return [];
}

/** 从词库卡片列表构建共享 Trie 匹配器。 */
export function buildLexiconMatcher(cards: readonly LexiconMatchCard[]): LexiconMatcher | null {
  const root = createNode();
  const validCards: { id: string; term: string }[] = [];

  for (const card of cards) {
    const term = String(card.term || '').trim();
    if (!isAllowedTerm(term)) continue;
    validCards.push({ id: card.id, term });
    insertTerm(root, foldForMatch(term), card.id, true);
  }

  if (validCards.length === 0) return null;

  for (const card of validCards) {
    const forms = expandConjugations(card.term);
    for (const form of forms) {
      insertTerm(root, foldForMatch(form), card.id, false);
    }
  }

  return { root, cardCount: validCards.length };
}

/** 最长优先、非重叠扫描；时间复杂度严格为 O(L)。 */
export function matchLexiconSpans(
  text: string,
  matcher: LexiconMatcher | null,
): LexiconSpan[] {
  if (!matcher || !text) return [];
  const folded = foldForMatch(text);
  const boundaries = computeBoundaries(text);
  const spans: LexiconSpan[] = [];
  const len = folded.length;
  let i = 0;

  while (i < len) {
    if (boundaries && !boundaries.starts.has(i)) {
      i += 1;
      continue;
    }
    let node: TrieNode | undefined = matcher.root;
    let best: LexiconSpan | null = null;
    for (let j = i; j < len; j += 1) {
      node = node.children.get(folded.charCodeAt(j));
      if (!node) break;
      if (node.cardId !== null) {
        const end = j + 1;
        let ok = true;
        if (boundaries && node.exact && !boundaries.ends.has(end)) {
          ok =
            boundaries.tokenStart[end] === i &&
            !FUNCTION_TERMS.has(folded.slice(i, end)) &&
            isGrammaticalTailSequence(text.slice(end, boundaries.tokenEnd[end]));
        }
        if (ok) {
          best = {
            start: i,
            end,
            cardId: node.cardId,
            exact: node.exact,
          };
        }
      }
    }
    if (best) {
      spans.push(best);
      i = best.end;
    } else {
      i += 1;
    }
  }
  return spans;
}

/**
 * 将 `FindSegment[]`（查找高亮）与 `LexiconSpan[]`（词库下划线）正交切分合成为原子片段，
 * 保证拼接所有片段严格等于原始 `text`。
 */
export function composeHighlightRuns(
  text: string,
  findSegments: readonly FindSegment[],
  lexSpans: readonly LexiconSpan[],
): ComposedRun[] {
  if (lexSpans.length === 0) {
    return findSegments.map((seg) => ({
      text: seg.text,
      findHit: seg.hit,
      findCur: seg.cur,
      findSkipped: seg.skipped,
      cardId: null,
    }));
  }

  const findRanges: { start: number; end: number; seg: FindSegment }[] = [];
  const points = new Set<number>([0, text.length]);
  let cursor = 0;
  for (const seg of findSegments) {
    const start = cursor;
    const end = cursor + seg.text.length;
    findRanges.push({ start, end, seg });
    points.add(start);
    points.add(end);
    cursor = end;
  }

  for (const span of lexSpans) {
    points.add(span.start);
    points.add(span.end);
  }

  const sorted = Array.from(points).sort((a, b) => a - b);
  const runs: ComposedRun[] = [];
  let fi = 0;
  let li = 0;
  let prevLexIdx: number | null = null;

  for (let k = 0; k < sorted.length - 1; k += 1) {
    const a = sorted[k];
    const b = sorted[k + 1];
    if (a >= b) continue;

    while (fi < findRanges.length && findRanges[fi].end <= a) fi += 1;
    while (li < lexSpans.length && lexSpans[li].end <= a) li += 1;

    const findSeg = findRanges[fi]?.seg;
    const lexSpan =
      li < lexSpans.length && lexSpans[li].start <= a && lexSpans[li].end >= b
        ? lexSpans[li]
        : null;
    const lexAdj = lexSpan !== null && prevLexIdx !== null && li !== prevLexIdx;

    runs.push({
      text: text.slice(a, b),
      findHit: findSeg?.hit ?? false,
      findCur: findSeg?.cur ?? false,
      findSkipped: findSeg?.skipped ?? false,
      cardId: lexSpan?.cardId ?? null,
      ...(lexAdj ? { lexAdj: true } : {}),
    });
    prevLexIdx = lexSpan ? li : null;
  }

  return runs;
}
