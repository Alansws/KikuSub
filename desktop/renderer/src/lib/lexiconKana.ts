/**
 * 假名 ↔ 罗马音的同构 helper（收录面板的实时补全用）。
 *
 * 为什么前端要有一份：用户敲 `ぐちゅぐちゅ` 的那一刻就要看到 `guchuguchu`——
 * 一次 HTTP 往返 60~200ms，每敲一个键发一次是把本地输入变成网络输入。所以这里
 * 保留**与 `core/romaji_kana.py` 完全一致**的转换规则，只在本地算。
 *
 * 为什么这不违反「映射表只有后端一份」（契约 §3.4.32）：那条规则针对的是**落盘
 * 归一化**——CLI / Agent / 批量导入 / 编辑保存都走后端，前端算出来的只是**输入提示**，
 * 保存时服务端会用同一套规则再算一次，前端的值永远不会成为最终真源。
 * `tests/test_romaji_frontend_parity.py` 用同一批样例逐字比对两边的输出，
 * 任何一边改表都会红——这就是「第二份表」不至于漂开的唯一办法。
 *
 * 零依赖、无 DOM：`node --test` 直接加载（`desktop/test/lexiconKana.test.mjs`）。
 */

const ROWS: [string, string[]][] = [
  ['あいうえお', ['a', 'i', 'u', 'e', 'o']],
  ['かきくけこ', ['ka', 'ki', 'ku', 'ke', 'ko']],
  ['がぎぐげご', ['ga', 'gi', 'gu', 'ge', 'go']],
  ['さしすせそ', ['sa', 'shi', 'su', 'se', 'so']],
  ['ざじずぜぞ', ['za', 'ji', 'zu', 'ze', 'zo']],
  ['たちつてと', ['ta', 'chi', 'tsu', 'te', 'to']],
  ['だぢづでど', ['da', 'ji', 'zu', 'de', 'do']],
  ['なにぬねの', ['na', 'ni', 'nu', 'ne', 'no']],
  ['はひふへほ', ['ha', 'hi', 'fu', 'he', 'ho']],
  ['ばびぶべぼ', ['ba', 'bi', 'bu', 'be', 'bo']],
  ['ぱぴぷぺぽ', ['pa', 'pi', 'pu', 'pe', 'po']],
  ['まみむめも', ['ma', 'mi', 'mu', 'me', 'mo']],
  ['やゆよ', ['ya', 'yu', 'yo']],
  ['らりるれろ', ['ra', 'ri', 'ru', 're', 'ro']],
  ['わをん', ['wa', 'o', 'n']],
  ['ゐゑ', ['i', 'e']],
  ['ぁぃぅぇぉ', ['a', 'i', 'u', 'e', 'o']],
  ['ゎゕゖ', ['wa', 'ka', 'ke']],
];

const BASE: Record<string, string> = {};
for (const [chars, sounds] of ROWS) {
  for (let i = 0; i < chars.length; i += 1) {
    if (!(chars[i] in BASE)) BASE[chars[i]] = sounds[i];
  }
}

/** 两字符组合（拗音 + 外来音），与 `core/romaji_kana._COMBO_ROMAJI` 逐条对齐。 */
const COMBO: Record<string, string> = {
  きゃ: 'kya', きゅ: 'kyu', きょ: 'kyo',
  ぎゃ: 'gya', ぎゅ: 'gyu', ぎょ: 'gyo',
  しゃ: 'sha', しゅ: 'shu', しょ: 'sho',
  じゃ: 'ja', じゅ: 'ju', じょ: 'jo',
  ちゃ: 'cha', ちゅ: 'chu', ちょ: 'cho',
  ぢゃ: 'ja', ぢゅ: 'ju', ぢょ: 'jo',
  にゃ: 'nya', にゅ: 'nyu', にょ: 'nyo',
  ひゃ: 'hya', ひゅ: 'hyu', ひょ: 'hyo',
  びゃ: 'bya', びゅ: 'byu', びょ: 'byo',
  ぴゃ: 'pya', ぴゅ: 'pyu', ぴょ: 'pyo',
  みゃ: 'mya', みゅ: 'myu', みょ: 'myo',
  りゃ: 'rya', りゅ: 'ryu', りょ: 'ryo',
  ゔゃ: 'vya', ゔゅ: 'vyu', ゔょ: 'vyo',
  ふぁ: 'fa', ふぃ: 'fi', ふぇ: 'fe', ふぉ: 'fo', ふゅ: 'fyu',
  てぃ: 'ti', てゅ: 'tyu', でぃ: 'di', でゅ: 'dyu',
  うぃ: 'wi', うぇ: 'we', うぉ: 'wo',
  ゔぁ: 'va', ゔぃ: 'vi', ゔぇ: 've', ゔぉ: 'vo',
  しぇ: 'she', じぇ: 'je', ちぇ: 'che', いぇ: 'ye',
  きぇ: 'kye', ぎぇ: 'gye', にぇ: 'nye', ひぇ: 'hye',
  びぇ: 'bye', ぴぇ: 'pye', みぇ: 'mye', りぇ: 'rye',
  とぅ: 'tu', どぅ: 'du', すぃ: 'si', ずぃ: 'zi',
};

const VOWELS = 'aiueo';
const CHOON = 'ー';
const KEEP = new Set([...'・、。！？「」『』（）,.!?…〜~-']);

/** 能被确定性转写的全部假名字符（片假名会先折成平假名再判）。 */
const KANA_CHARS = new Set<string>([
  ...Object.keys(BASE),
  ...Object.keys(COMBO).flatMap((pair) => [...pair]),
  'っ',
  CHOON,
]);

/** 片假名 → 平假名（长音 `ー` 原样保留，与后端 `fold_script` 同口径）。 */
export function foldScript(text: string): string {
  let out = '';
  for (const ch of String(text ?? '')) {
    const code = ch.codePointAt(0) ?? 0;
    out += code >= 0x30a1 && code <= 0x30f6 ? String.fromCodePoint(code - 0x60) : ch;
  }
  return out;
}

function restRomaji(text: string, start: number): string {
  if (start >= text.length) return '';
  const pair = text.slice(start, start + 2);
  if (pair.length === 2 && COMBO[pair]) return COMBO[pair];
  return BASE[text[start]] ?? '';
}

function sokuon(rest: string): string {
  if (!rest) return '';
  if (rest.startsWith('ch')) return 't';
  if (VOWELS.includes(rest[0])) return "'";
  return rest[0];
}

/** 假名 → 赫本式罗马音；认不出的字符（汉字 / 拉丁）跳过，返回空串表示「算不出来」。 */
export function toRomaji(kana: string): { text: string; confidence: number } {
  const raw = String(kana ?? '').trim();
  if (!raw) return { text: '', confidence: 0 };
  const text = foldScript(raw);
  const out: string[] = [];
  let consumed = 0;
  let i = 0;

  while (i < text.length) {
    const ch = text[i];
    const rest = restRomaji(text, i + 1);
    if (ch === 'っ') {
      const extra = sokuon(rest);
      if (extra) {
        out.push(extra);
        consumed += 1;
      }
      i += 1;
      continue;
    }
    if (ch === CHOON) {
      if (rest && VOWELS.includes(rest[0])) {
        out.push(rest);
        consumed += 1;
        i += 1;
        continue;
      }
      let tail = '';
      for (const chunk of [...out].reverse()) {
        for (const c of [...chunk].reverse()) {
          if (VOWELS.includes(c)) {
            tail = c;
            break;
          }
        }
        if (tail) break;
      }
      if (tail) {
        out.push(tail);
        consumed += 1;
      }
      i += 1;
      continue;
    }
    const combo = COMBO[text.slice(i, i + 2)];
    if (combo) {
      out.push(combo);
      consumed += 2;
      i += 2;
      continue;
    }
    let base = BASE[ch];
    if (base) {
      if (base === 'n' && rest && (VOWELS.includes(rest[0]) || rest[0] === 'y')) base = "n'";
      out.push(base);
      consumed += 1;
      i += 1;
      continue;
    }
    if (/\s/.test(ch) || KEEP.has(ch)) out.push(ch);
    i += 1;
  }

  const result = out.join('').trim();
  if (!result) return { text: '', confidence: 0 };
  return { text: result, confidence: Math.min(1, consumed / text.length) };
}

/** 只要罗马音字符串（空串 = 算不出来）。 */
export function kanaToRomaji(kana: string): string {
  return toRomaji(kana).text;
}

/** 整串是不是纯假名（可含空格）——收录面板据此决定「够不够纯，值得实时补」。 */
export function isKanaOnly(kana: string): boolean {
  const text = foldScript(String(kana ?? '').trim());
  if (!text) return false;
  for (const ch of text) {
    if (KANA_CHARS.has(ch) || /\s/.test(ch)) continue;
    return false;
  }
  return true;
}

/* ------------------------------------------------------------------ 罗马音 → 假名 */

/**
 * 罗马音 → 假名（**只用于输入提示**，落盘仍由后端 `to_kana` 归一化）。
 *
 * 比后端那张表窄一档：这里只认赫本式与最常见的训令式写法。目的是「敲 `gingin`
 * 时把假名字段填出来给人看」，不是「把任何空耳都还原成日语」——后者要模型。
 */
const ROMAJI_TABLE: Record<string, string> = {
  a: 'あ', i: 'い', u: 'う', e: 'え', o: 'お',
  ka: 'か', ki: 'き', ku: 'く', ke: 'け', ko: 'こ',
  ga: 'が', gi: 'ぎ', gu: 'ぐ', ge: 'げ', go: 'ご',
  sa: 'さ', shi: 'し', si: 'し', su: 'す', se: 'せ', so: 'そ',
  za: 'ざ', ji: 'じ', zi: 'じ', zu: 'ず', ze: 'ぜ', zo: 'ぞ',
  ta: 'た', chi: 'ち', ti: 'ち', tsu: 'つ', tu: 'つ', te: 'て', to: 'と',
  da: 'だ', de: 'で', do: 'ど',
  na: 'な', ni: 'に', nu: 'ぬ', ne: 'ね', no: 'の',
  ha: 'は', hi: 'ひ', fu: 'ふ', hu: 'ふ', he: 'へ', ho: 'ほ',
  ba: 'ば', bi: 'び', bu: 'ぶ', be: 'べ', bo: 'ぼ',
  pa: 'ぱ', pi: 'ぴ', pu: 'ぷ', pe: 'ぺ', po: 'ぽ',
  ma: 'ま', mi: 'み', mu: 'む', me: 'め', mo: 'も',
  ya: 'や', yu: 'ゆ', yo: 'よ',
  ra: 'ら', ri: 'り', ru: 'る', re: 'れ', ro: 'ろ',
  wa: 'わ', wo: 'を', n: 'ん',
  kya: 'きゃ', kyu: 'きゅ', kyo: 'きょ',
  gya: 'ぎゃ', gyu: 'ぎゅ', gyo: 'ぎょ',
  sha: 'しゃ', shu: 'しゅ', sho: 'しょ', sya: 'しゃ', syu: 'しゅ', syo: 'しょ',
  ja: 'じゃ', ju: 'じゅ', jo: 'じょ', jya: 'じゃ', jyu: 'じゅ', jyo: 'じょ',
  cha: 'ちゃ', chu: 'ちゅ', cho: 'ちょ', tya: 'ちゃ', tyu: 'ちゅ', tyo: 'ちょ',
  nya: 'にゃ', nyu: 'にゅ', nyo: 'にょ',
  hya: 'ひゃ', hyu: 'ひゅ', hyo: 'ひょ',
  bya: 'びゃ', byu: 'びゅ', byo: 'びょ',
  pya: 'ぴゃ', pyu: 'ぴゅ', pyo: 'ぴょ',
  mya: 'みゃ', myu: 'みゅ', myo: 'みょ',
  rya: 'りゃ', ryu: 'りゅ', ryo: 'りょ',
  fa: 'ふぁ', fi: 'ふぃ', fe: 'ふぇ', fo: 'ふぉ',
};
const ROMAJI_MAX = Math.max(...Object.keys(ROMAJI_TABLE).map((key) => key.length));
const SOKUON_HEADS = new Set([...'kgsztdhbpmr']);

/** 罗马音 → 假名；认不全时返回空串（宁可不填，也不填半截）。 */
export function romajiToKana(romaji: string): string {
  const text = String(romaji ?? '').toLowerCase().replace(/[^a-z]/g, '');
  if (!text) return '';
  const out: string[] = [];
  let i = 0;
  while (i < text.length) {
    if (text[i] === 'n' && (i + 1 >= text.length || !'aiueoy'.includes(text[i + 1]))) {
      out.push('ん');
      i += 1;
      continue;
    }
    if (i + 1 < text.length && text[i] === text[i + 1] && SOKUON_HEADS.has(text[i])) {
      out.push('っ');
      i += 1;
      continue;
    }
    let matched = false;
    for (let size = Math.min(ROMAJI_MAX, text.length - i); size >= 1; size -= 1) {
      const kana = ROMAJI_TABLE[text.slice(i, i + size)];
      if (kana) {
        out.push(kana);
        i += size;
        matched = true;
        break;
      }
    }
    if (!matched) return '';
  }
  return out.join('');
}

/**
 * 一组互补全字段的「智能补全」结果（收录面板实时用）。
 *
 * 规则（与用户描述逐条对齐）：
 * - 词条是纯假名 → 补空的 `reading` / `romaji`；
 * - 词条是纯罗马音 → 补空的 `reading`（罗马音字段本来就是用户打的那串）；
 * - 任何字段**已经被用户手动改过**（`touched`）一律不覆盖。
 */
export interface KanaSuggestion {
  reading: string;
  romaji: string;
  /** 有建议字段时为 true——面板据此显示「已自动补全」而不是静默改写。 */
  filled: boolean;
}

export function suggestFromTerm(
  term: string,
  current: { reading: string; romaji: string },
  touched: { reading: boolean; romaji: boolean } = { reading: false, romaji: false },
): KanaSuggestion {
  const text = String(term ?? '').trim();
  if (!text) return { reading: '', romaji: '', filled: false };
  const next = { reading: '', romaji: '' };

  if (isKanaOnly(text)) {
    if (!current.reading && !touched.reading) next.reading = foldScript(text);
    if (!current.romaji && !touched.romaji) next.romaji = kanaToRomaji(text);
  } else if (/^[a-zA-Z\s'-]+$/.test(text)) {
    if (!current.reading && !touched.reading) next.reading = romajiToKana(text);
  }
  return { ...next, filled: Boolean(next.reading || next.romaji) };
}
