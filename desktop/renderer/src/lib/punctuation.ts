/**
 * 标点清理：把转写稿 / 译文里多出来的句读收拾干净。
 *
 * 为什么需要它：Whisper / Qwen 这类模型很爱在每句末尾补一个 `、` `。` `…`，
 * 有时还补在句子中间。字幕的读法和正文不一样——一行字幕末尾的顿号只会让画面
 * 显得脏，句中多出来的逗号会把一句话切碎。这份规则只做「减法与规范化」，不改字、
 * 不改条数、不改时间轴，所以它永远是可逆的（整批替换在 KikuSub 里只压一步历史）。
 *
 * 与 Python 纯内核 `core/punctuation_clean.py` 共用同一份语义规则与黄金测试集
 * （`tests/fixtures/punctuation_golden.json`）。
 *
 * **两种语种档，规则不同（2026-11-25，2026-12-07 第四轮增强）**：
 *
 * - `ja`（原文，默认）：句中 `、，。` 直接删，行首 / 行尾省略号（含行尾 `！？!?`
 *   前冗余省略号）清掉，保留日语原感叹/问号风格。
 * - `target`（译文，中文 / 英文）：行首 / 行尾清理（含行尾 `！？!?` 前省略号）、
 *   中文档半角 `?`/`!` 转全角 `？`/`！`、句中孤立单字符 `…` 规范为 `……`、
 *   句中停顿逗号按 `half`（默认单半角空格，对齐官方 SRT）/ `wide`（双全角空格）/
 *   `keep`（保留）三档处理、折叠连续重复标点、收空白。
 *
 * 四条设计约束：
 *
 * 1. **纯函数、零依赖**：`node --test` 要能直接 import 这个 `.ts`（Node 的类型擦除
 *    不支持带扩展名的相对 import 之外的解析），所以这里不许 import 任何东西。
 * 2. **只动标点**：除了删标点 / 落空格 / 规范全半角与省略号 / 折叠重复，任何字符
 *    都按原样保留——包括假名、汉字、英文大小写、数字写法。
 * 3. **保守到底**：拿不准就不动。数字与英文的 `.` `,`（`3.14` / `1,000` / `No.1` /
 *    `A.I.`）、以及清完无实义字母/数字/假名/汉字的行，全部原样保留。
 * 4. **日语不补空格**：句中标记默认**直接删掉**，不落空格（`吐いて、もう一回` →
 *    `吐いてもう一回`）。只有紧邻英文 / 数字时才补一个半角空格——否则
 *    `Thank you、またね` 会粘成 `Thank youまたね`。
 *
 * 规则表见 `docs/contracts/review-console.md`「批量清理标点」。
 */

/**
 * 句中标记（`、，。．` 与半角 `,` `.`）怎么落地。
 * - `delete`：直接删掉（默认，日语字幕不补空格）；
 * - `half` / `full`：换成一个半角 / 全角空格（旧口径，仍可选）。
 */
export type MidStyle = 'delete' | 'half' | 'full';

/**
 * 省略号怎么办。
 * - `trailing`：只清**行首 / 行尾**的（含行尾 `！？!?` 与收尾括号前；中文档句中单 `…` 规范为 `……`）；
 * - `all`：连句中一起清；
 * - `keep`：全部保留。
 */
export type EllipsisMode = 'trailing' | 'all' | 'keep';

/**
 * 清理哪一套规则。
 * - `ja`：原文轨（日语）；
 * - `target`：译文轨（中文 / 英文）。
 */
export type Flavor = 'ja' | 'target';

/**
 * 中文译文句中停顿逗号的替换风格（2026-12-07 第四轮用户拍板默认 `half`）。
 * - `half`：单半角空格 `' '`（默认，对齐官方 SRT 风格）；
 * - `wide`：双全角空格 `'\u3000\u3000'`（2026-11-27 宽间隔风格）；
 * - `keep`：保留逗号不动。
 */
export type PauseStyle = 'half' | 'wide' | 'keep';

/** 译文轨的口径（与原文轨分开，默认值就是「字幕里最常见的干净写法」）。 */
export interface TargetOptions {
  /**
   * 省略号怎么处理（默认 `'trailing'`，兼容旧布尔 `true`→`'trailing'`、`false`→`'keep'`）：
   * - `'trailing'`：清行首/行尾及行尾 `！？!?` 前省略号，中文档句中孤立 `…` 规范为 `……`；
   * - `'all'`：连句中省略号一起清；
   * - `'keep'`：省略号全部保留。
   */
  ellipsis?: EllipsisMode | boolean;
  /** 连续重复的语义标点是否折叠成一个（默认 `true`：`，，`→`，`、`。。`→`。`）。 */
  collapse?: boolean;
  /**
   * 句中停顿逗号替换风格（默认 `'half'` 单半角空格；兼容旧布尔 `true`→`'half'`、`false`→`'keep'`）。
   * 千分位 `1,000`、小数 `3.14`、英文 `Hello, world` 一律不动；英文行整行不换。
   */
  pause?: PauseStyle | boolean;
}

export interface CleanOptions {
  /** 句中标记怎么落地（只对 `ja` 生效）。默认 `delete`。 */
  mid?: MidStyle;
  /** 省略号怎么处理（只对 `ja` 生效）。默认 `trailing`（只清行首/行尾）。 */
  ellipsis?: EllipsisMode;
  /** 规则档。默认 `ja`（保持历史调用方行为不变）。 */
  flavor?: Flavor;
  /** `target` 档的语种提示：中文（默认）保留全角标点、英文保护缩写点。 */
  lang?: string;
  /** `target` 档的细分口径。 */
  target?: TargetOptions;
  /** 是否把单条字幕内的硬换行合为单行（默认 `false`，保持历史多行逐行清理行为）。 */
  flattenNewlines?: boolean;
}

export interface CleanedLine {
  text: string;
  /** 行首 / 行尾删掉或规范化的标点个数（含行尾省略号，统计用）。 */
  end: number;
  /** 句中处理掉的标点个数（统计用）。 */
  mid: number;
  /** 清完无实义内容，已回退成原文。 */
  reverted: boolean;
  /** 被合并的句内硬换行数（仅开启 `flattenNewlines` 且命中换行时大于 0）。 */
  newlines?: number;
}

export interface CleanPlan {
  /** 与入参等长、逐条对齐的新文本。 */
  texts: string[];
  /** 有变化的条目下标（0 基）。 */
  changed: number[];
  /** 清完无实义内容、被回退成原文的条目下标（0 基）。 */
  skipped: number[];
  /** 行首 / 行尾一共处理多少处（面板上的「行尾 N 处」）。 */
  endMarks: number;
  /** 句中处理多少处（面板上的「句中 N 处」）。 */
  midMarks: number;
  /** 合并的句内硬换行总处数。 */
  newlines: number;
}

/** 超过该秒数的多行字幕视为静态画面提示卡（如片头标题/双声道提示），批量清理默认跳过合行。 */
export const LONG_CARD_DURATION = 7.0;

const HALF = ' ';
const FULL = '\u3000';

/** 单半角空格：中文字幕句中停顿的默认风格（对齐官方 SRT）。 */
export const HALF_PAUSE = ' ';
/** 双全角空格：中文字幕里「更宽换气停顿」的视觉间隔。 */
export const WIDE_PAUSE = '\u3000\u3000';

/**
 * 会被当作「多余句读」处理的符号：全角 `、，。．` 加上半角异体 `｡､`
 * （U+FF61 / U+FF64，某些转写模型会吐这两个，宽度是半角但语义完全相同）。
 * `；` `：` 不在其中，它们带语义。
 */
const FULL_MARKS = '、，。．｡､';
const FULL_MARK_CLASS = `[${FULL_MARKS}]`;

/**
 * 省略号：`…` `……` `⋯` `‥`，以及半角三点 `...`。
 * 必须整体识别，否则 `...` 会被当成三个句点各处理一次。
 */
const ELLIPSIS_RUN = /(?:…+|⋯+|‥+|\.{3,})/gu;
const ELLIPSIS_AT = /^(?:…+|⋯+|‥+|\.{3,})/u;

/**
 * 内部占位符（Unicode 私用区）。先把「不许动的」和「要变成空格的」都换成单个
 * 字符再跑正则，就不会出现「保护规则和替换规则互相踩」的问题。
 */
const S_ELL = '\uE000'; // 省略号 + 序号 + S_ELL_END
const S_ELL_END = '\uE001';
const S_DOT = '\uE002'; // 受保护的点：数字 / 英文上下文里的 `.`
const S_COMMA = '\uE003'; // 受保护的逗号：`1,000` 里的 `,`
const S_SPACE = '\uE004'; // 待落成空格的标点

/** 收尾符号：标点落在它们前面时直接删，不补空格（否则会出现 `「…␣」`）。 */
const CLOSERS = '」』）】》〉】';
const CLOSER_CLASS = `[${CLOSERS}]`;

/**
 * 「后面只剩会被清掉的东西或行尾感叹/问号」——行尾省略号的判定：
 * 后面可以有空白、收尾括号、待清句读以及行尾 `！？!?`（`燃えちゃうぅぅ…!` /
 * `本当に……？` / `「本当…？」` 都算行尾省略号）。句中的 `あの…そう` 不算。
 */
const TAIL_ONLY = /^[ \u3000]*(?:[」』）】》〉、，。．｡､,.…⋯‥！？!?])*[ \u3000]*$/u;

/**
 * 「这一行还有没有真正的内容」：字母 / 数字 / 假名 / 汉字任意一个即可。
 *
 * 用来兜「只剩标点与成对引号」的行（`「」` / `？` 不是空串，但同样不该出现在字幕里）。
 */
const HAS_CONTENT = /[\p{L}\p{N}]/u;

/** 紧邻英文 / 数字时不能硬删，否则两个词会粘成一个（`Thank youまたね`）。 */
const ALNUM = /[0-9A-Za-z]/;
const JA_KANA = /[\u3041-\u3096\u30A1-\u30FA]/;
const JA_CHAR = /[\u3041-\u3096\u30A1-\u30FA\u4E00-\u9FFF]/;
const JA_STUTTER_PREV = new Set([' ', '\u3000', '「', '『', '（', '(', '【', '[']);

/** 句中标记两侧可以顺手吃掉的空白：`吐いて、 もう一回` 不许留下孤零零的空格。 */
const SPACES = '[ \\u3000]*';

/** 匹配「一串空白 + 标记 + 一串空白」，两个空白组用来判断真正的左右邻居。 */
const MID_FULL = new RegExp(`([ \\u3000]*)(?:${FULL_MARK_CLASS})+([ \\u3000]*)`, 'g');
const MID_HALF = new RegExp(`([ \\u3000]*)[,.]([ \\u3000]*)`, 'g');

/**
 * 会被保护起来的半角 `,` `.`：两侧都是英文字母或数字。
 * 覆盖 `3.14`、`1,000`、`1,000.50`、`No.1`、`v2.0`、`A.I.`。
 */
const ALNUM_DOT = /(?<=[0-9A-Za-z])[,.]|[,.](?=[0-9A-Za-z])/g;

function needsJoinSpace(left: string, right: string): boolean {
  if (!left || !right) return false;
  const lc = left[left.length - 1];
  const rc = right[0];
  if (ALNUM.test(lc) || ALNUM.test(rc)) return true;
  if (lc.charCodeAt(0) < 0x80 && rc.charCodeAt(0) < 0x80) return true;
  if (right.startsWith('- ')) return true;
  return false;
}

/**
 * 把单条字幕内的硬换行合并为单行（与 Python `core/punctuation_clean.py::flatten_newlines` 逐字一致）。
 *
 * CJK / 假名 / 汉字 / 全角标点之间直接拼接不留怪异空格；紧邻英文字母、数字、
 * 双侧 ASCII 符号或双人对话破折号 `- ` 时补单个半角空格。
 */
export function flattenNewlines(text: string): { text: string; newlines: number } {
  const raw = String(text ?? '');
  if (!raw.includes('\n') && !raw.includes('\r')) return { text: raw, newlines: 0 };
  const normalized = raw.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  let breaks = 0;
  for (const ch of normalized) if (ch === '\n') breaks += 1;
  if (breaks <= 0) return { text: raw, newlines: 0 };
  const nonEmpty = normalized
    .split('\n')
    .map((part) => part.replace(/^[ \t\u3000]+|[ \t\u3000]+$/gu, ''))
    .filter((part) => part.length > 0);
  if (!nonEmpty.length) return { text: raw, newlines: 0 };
  let acc = nonEmpty[0];
  for (let i = 1; i < nonEmpty.length; i += 1) {
    const part = nonEmpty[i];
    acc = needsJoinSpace(acc, part) ? `${acc} ${part}` : `${acc}${part}`;
  }
  return { text: acc, newlines: breaks };
}

/** 数一段文本里「算被删掉的标点」有几个：全角标记、半角 `,` `.`、以及待落空格。 */
function countMarks(chunk: string): number {
  let n = 0;
  for (const ch of chunk) {
    if (FULL_MARKS.includes(ch) || ch === ',' || ch === '.' || ch === S_SPACE) n += 1;
  }
  return n;
}

// ---------------------------------------------------------------------------
// 译文轨（target）规则
// ---------------------------------------------------------------------------

/** `target` 档会清掉的行首 / 行尾标点（**不含** `！？!?`，它们带情绪）。 */
const TARGET_EDGE = '。，、；：,.;:';
const TARGET_EDGE_CLASS = `[${TARGET_EDGE}]`;

/** 行首：标点与空白整段删掉。 */
const TARGET_LEAD = new RegExp(`^[ \\u3000]*(?:${TARGET_EDGE_CLASS}+[ \\u3000]*)+`, 'u');

/** 行尾：标点（可夹空白）整段删掉。 */
const TARGET_TAIL = new RegExp(`(?:[ \\u3000]*${TARGET_EDGE_CLASS})+[ \\u3000]*$`, 'u');

/** 行尾省略号（含紧贴行尾 `！？!?` 与收尾括号之前）：`…` `……` `⋯` `‥` `...`。 */
const TARGET_ELL_TAIL =
  /[ \u3000]*(?:…+|⋯+|‥+|\.{3,})[ \u3000]*(?=(?:[！？!?」』）】》〉][ \u3000]*)*$)/u;

/** 连续重复的语义标点（同一字符重复）：折叠成一个。 */
const TARGET_DUP = new RegExp(`(${TARGET_EDGE_CLASS})\\1+`, 'gu');

/** 英文缩写点 `A.I.` / `U.S.` 的行尾保护（只在 `lang=en` 时生效）。 */
const TARGET_ACRONYM_TAIL = /(?:[A-Za-z]\.){2,}$/u;

/**
 * 行首省略号：`…就让你` / `……可是`。**只认真正在行首的**：`「…そう」` 里省略号在
 * 引号内侧，不当行首处理（成对引号 / 括号不误伤）。
 */
const TARGET_ELL_LEAD = /^[ \u3000]*(?:(?:…+|⋯+|‥+|\.{3,})[ \u3000]*)+/u;

/** 行尾破折号：`——` / `—` / `―` / `–`（可带尾部空白）。只清句尾那一截。 */
const TARGET_DASH_TAIL = /(?:[ \u3000]*[—―–]+[ \u3000]*)+$/u;

/** 是不是中文 / 日文行：只有含汉字或假名时才按中文口径规范全角标点与停顿逗号。 */
const TARGET_CJK = /[\u3040-\u30ff\u3400-\u9fff]/u;

/** 中文译文半角 `?`/`!` 规范化（排除 URL 查询串 `?x=1`）。 */
const TARGET_HALF_EXCLAIM_Q = /[?!](?![A-Za-z0-9_=])/gu;
const TARGET_TAIL_AFTER_EXCLAIM = /^[ \u3000！？!?」』）】》〉。，、；：,.;:…⋯‥]*$/u;
const TARGET_CJK_ELLIPSIS = /(?:…+|⋯+|‥+)/gu;

/** 千分位保护占位（`1,000` / `1，000`）。 */
const T_PAUSE = '\uE020';
const T_PAUSE_END = '\uE021';
/** 已有的双全角空格占位：它是有意的「停顿」，不能被空白归一压成一个。 */
const T_WIDE = '\uE022';
const T_WIDE_END = '\uE023';

export function normalizeTargetEllipsis(value: EllipsisMode | boolean | undefined): EllipsisMode {
  if (value === undefined || value === true) return 'trailing';
  if (value === false) return 'keep';
  if (value === 'trailing' || value === 'all' || value === 'keep') return value;
  return 'trailing';
}

export function normalizePauseStyle(value: PauseStyle | boolean | undefined): PauseStyle {
  if (value === undefined || value === true) return 'half';
  if (value === false) return 'keep';
  if (value === 'half' || value === 'wide' || value === 'keep') return value;
  return 'half';
}

/**
 * 句中停顿逗号 → 指定间隔（单半角空格 / 双全角空格）。
 *
 * 全角 `，` 无条件换；半角 `,` 只在**两侧都不是英文 / 数字**时换——`1,000`、
 * `3,14`、`Hello, world` 里的逗号必须原样留着。返回转换了几处（统计用）。
 */
function pauseCommas(text: string, sep: string): { text: string; count: number } {
  const saved: string[] = [];
  let s = text.replace(/(?<=\d)[,，](?=\d{3}(?:\D|$))/gu, (mark: string) => {
    saved.push(mark);
    return `${T_PAUSE}${saved.length - 1}${T_PAUSE_END}`;
  });
  let count = 0;
  s = s.replace(/[ \u3000]*，[ \u3000]*/gu, () => {
    count += 1;
    return sep;
  });
  s = s.replace(/(?<![0-9A-Za-z])[ \u3000]*,[ \u3000]*(?![0-9A-Za-z])/gu, () => {
    count += 1;
    return sep;
  });
  if (sep === HALF_PAUSE) {
    s = s.replace(/ {2,}/g, HALF_PAUSE);
  }
  if (saved.length) {
    s = s.replace(
      new RegExp(`${T_PAUSE}(\\d+)${T_PAUSE_END}`, 'gu'),
      (_: string, index: string) => saved[Number(index)],
    );
  }
  return { text: s, count };
}

/** 内部占位符：受保护的英文缩写点 / 句中英文省略号。 */
const T_ACRONYM = '\uE010';
const T_DOTS = '\uE011';
const T_DOTS_END = '\uE012';

function countTargetMarks(chunk: string): number {
  let n = 0;
  for (const ch of chunk) if (TARGET_EDGE.includes(ch)) n += 1;
  return n;
}

/**
 * 清行尾：省略号 + 语义标点可以交替出现（`啊…。` / `啊。…` / `太爽了…！`），
 * 所以要跑到稳定；英文缩写点先换成占位符，避免 `A.I.` 被削成 `A.I`。
 */
function stripTargetTail(
  line: string,
  opts: { ellMode: EllipsisMode; english: boolean },
): { text: string; removed: number } {
  let s = line;
  let removed = 0;
  for (let pass = 0; pass < 3; pass += 1) {
    const before = s;
    const keptDots: string[] = [];
    if (opts.ellMode !== 'keep') {
      s = s.replace(TARGET_ELL_TAIL, () => {
        removed += 1;
        return '';
      });
    } else {
      s = s.replace(/\.{3,}/gu, (run: string) => {
        keptDots.push(run);
        return `${T_DOTS}${keptDots.length - 1}${T_DOTS_END}`;
      });
    }
    let guard = '';
    if (opts.english) {
      const match = s.match(TARGET_ACRONYM_TAIL);
      if (match) {
        guard = match[0];
        s = `${s.slice(0, s.length - guard.length)}${T_ACRONYM}`;
      }
    }
    s = s.replace(TARGET_TAIL, (chunk: string) => {
      removed += countTargetMarks(chunk);
      return '';
    });
    s = s.replace(TARGET_DASH_TAIL, () => {
      removed += 1;
      return '';
    });
    if (guard) s = s.split(T_ACRONYM).join(guard);
    if (keptDots.length) {
      s = s.replace(
        new RegExp(`${T_DOTS}(\\d+)${T_DOTS_END}`, 'gu'),
        (_: string, index: string) => keptDots[Number(index)],
      );
    }
    if (s === before) break;
  }
  return { text: s, removed };
}

/** 译文轨清理：行首 / 行尾清理、中文档半角问叹规范、句中省略号规范、重复折叠与停顿逗号。 */
function cleanTargetLine(line: string, opts: CleanOptions): CleanedLine {
  const original = line;
  if (!line.trim()) return { text: line, end: 0, mid: 0, reverted: false };
  const lang = String(opts.lang ?? '').toLowerCase();
  const english = lang.startsWith('en');
  const ellMode = normalizeTargetEllipsis(opts.target?.ellipsis);
  const collapse = opts.target?.collapse !== false;
  const pauseStyle = normalizePauseStyle(opts.target?.pause);

  let s = line;
  let end = 0;
  let mid = 0;

  // 1. 行首省略号 + 行首标点（跑两轮防交错）
  for (let pass = 0; pass < 2; pass += 1) {
    const before = s;
    if (ellMode !== 'keep') {
      s = s.replace(TARGET_ELL_LEAD, () => {
        end += 1;
        return '';
      });
    }
    s = s.replace(TARGET_LEAD, (chunk: string) => {
      end += countTargetMarks(chunk);
      return '';
    });
    if (s === before) break;
  }

  // 2. 中文译文半角 ?/! 规范化为全角 ？/！
  if (!english && TARGET_CJK.test(s)) {
    const whole = s;
    s = s.replace(TARGET_HALF_EXCLAIM_Q, (ch: string, offset: number) => {
      const after = whole.slice(offset + ch.length);
      if (TARGET_TAIL_AFTER_EXCLAIM.test(after)) end += 1;
      else mid += 1;
      return ch === '?' ? '？' : '！';
    });
  }

  // 3. 行尾清理（含行尾 ！？!? 与收尾括号前省略号）
  const tail = stripTargetTail(s, { ellMode, english });
  s = tail.text;
  end += tail.removed;

  // 4. 句中省略号：all 全清；trailing 在中文档将单字符 … / ⋯ / ‥ 规范为标准 ……
  if (ellMode === 'all') {
    s = s.replace(ELLIPSIS_RUN, () => {
      mid += 1;
      return '';
    });
  } else if (ellMode === 'trailing' && !english && TARGET_CJK.test(s)) {
    s = s.replace(TARGET_CJK_ELLIPSIS, (run: string) => {
      if (run === '……') return run;
      mid += 1;
      return '……';
    });
  }

  // 5. 连续重复语义标点折叠
  if (collapse) {
    const dots: string[] = [];
    s = s.replace(/\.{3,}/gu, (run: string) => {
      dots.push(run);
      return `${T_DOTS}${dots.length - 1}${T_DOTS_END}`;
    });
    s = s.replace(TARGET_DUP, (run: string, ch: string) => {
      mid += run.length - 1;
      return ch;
    });
    if (dots.length) {
      s = s.replace(
        new RegExp(`${T_DOTS}(\\d+)${T_DOTS_END}`, 'gu'),
        (_: string, index: string) => dots[Number(index)],
      );
    }
  }

  // 6. 空白归一（保留已存在的双全角空格以保证幂等）
  const wideRuns: string[] = [];
  s = s.replace(/\u3000{2,}/gu, () => {
    wideRuns.push(WIDE_PAUSE);
    return `${T_WIDE}${wideRuns.length - 1}${T_WIDE_END}`;
  });
  s = s.replace(/[ \u3000]{2,}/gu, () => {
    mid += 1;
    return ' ';
  });
  s = s.replace(/^[ \u3000]+|[ \u3000]+$/gu, '');
  if (wideRuns.length) {
    s = s.replace(
      new RegExp(`${T_WIDE}(\\d+)${T_WIDE_END}`, 'gu'),
      (_: string, index: string) => wideRuns[Number(index)],
    );
  }

  // 7. 句中停顿逗号替换（half 单半角空格 / wide 双全角空格 / keep 保留）
  if (pauseStyle !== 'keep' && !english && TARGET_CJK.test(s)) {
    const sep = pauseStyle === 'wide' ? WIDE_PAUSE : HALF_PAUSE;
    const paused = pauseCommas(s, sep);
    s = paused.text.replace(/^[ \u3000]+|[ \u3000]+$/gu, '');
    mid += paused.count;
  }

  // 8. 兜底铁律：清完无任何字母 / 数字 / 假名 / 汉字则回退原文
  if (!s.trim() || !HAS_CONTENT.test(s)) {
    const reverted = s !== original || end > 0 || mid > 0;
    return { text: original, end: 0, mid: 0, reverted };
  }
  return { text: s, end, mid, reverted: false };
}

/**
 * 译文轨的预览着色：比对原文与清理结果，精确标出被删、替换成空格、规范全半角
 * 或规范成双省略号的字符，避免规则分叉。
 */
function markBySubsequence(original: string, cleaned: string): { text: string; hit: boolean }[] {
  const out: { text: string; hit: boolean }[] = [];
  const push = (chunk: string, hit: boolean) => {
    if (!chunk) return;
    const last = out[out.length - 1];
    if (last && last.hit === hit) last.text += chunk;
    else out.push({ text: chunk, hit });
  };
  let cursor = 0;
  for (let i = 0; i < original.length; i += 1) {
    const ch = original[i];
    const cur = cursor < cleaned.length ? cleaned[cursor] : '';
    if (ch === '\n') {
      if (cur === '\n') {
        push(ch, false);
        cursor += 1;
      } else {
        // 句内硬换行被折叠为单行：用可见 `↵` 标红
        push('↵', true);
        if (cur === ' ' && original[i + 1] !== ' ') cursor += 1;
      }
    } else if (
      ch === '…' &&
      original[i + 1] !== '…' &&
      original[i - 1] !== '…' &&
      cleaned.slice(cursor, cursor + 2) === '……'
    ) {
      // 句中孤立单字符 `…` 被规范为中文 `……`
      push(ch, true);
      cursor += 2;
    } else if ((ch === '⋯' || ch === '‥') && cleaned.slice(cursor, cursor + 2) === '……') {
      push(ch, true);
      cursor += 2;
    } else if (cur && ch === cur) {
      push(ch, false);
      cursor += 1;
    } else if ((ch === '?' && cur === '？') || (ch === '!' && cur === '！')) {
      // 半角问叹号被规范化为全角
      push(ch, true);
      cursor += 1;
    } else if (cur && (ch === '，' || ch === ',') && /[ \u3000]/u.test(cur)) {
      // 句中逗号被换成空格：原逗号点红，对应空格游标跳过
      push(ch, true);
      while (cursor < cleaned.length && /[ \u3000]/u.test(cleaned[cursor])) cursor += 1;
    } else if (cur && ch !== cur && /\s/u.test(ch) && /\s/u.test(cur)) {
      push(ch, false);
      cursor += 1;
    } else {
      push(ch, true);
    }
  }
  return out;
}

/**
 * 清理一行。
 *
 * 顺序不是随便排的：省略号先摘出来（否则被当成句点拆散），再处理首尾，
 * 然后是括号前的、受数字保护的、剩下的句中标记，最后才统一收空白。
 */
export function cleanLine(line: string, opts: CleanOptions = {}): CleanedLine {
  if ((opts.flavor ?? 'ja') === 'target') return cleanTargetLine(line, opts);
  const midStyle: MidStyle = opts.mid ?? 'delete';
  const ellMode: EllipsisMode = opts.ellipsis ?? 'trailing';
  const original = line;
  let end = 0;
  let mid = 0;

  if (!line.trim()) return { text: line, end: 0, mid: 0, reverted: false };

  let s = line;

  // 1. 省略号：行首 / 行尾（含行尾 `！？!?` 与收尾括号前）清掉，句中保留。
  const kept: string[] = [];
  s = s.replace(ELLIPSIS_RUN, (m: string, offset: number, whole: string) => {
    const atTail = TAIL_ONLY.test(whole.slice(offset + m.length));
    const atHead = /^[ \u3000]*$/u.test(whole.slice(0, offset));
    if (ellMode === 'all' || (ellMode === 'trailing' && (atTail || atHead))) {
      if (atTail || atHead) end += 1;
      else mid += 1;
      return '';
    }
    kept.push(m);
    return `${S_ELL}${kept.length - 1}${S_ELL_END}`;
  });

  // 2. 省略号紧贴的 、。 直接删：`の、…` → `の…`
  if (ellMode !== 'all') {
    s = s.replace(
      new RegExp(`(?:${FULL_MARK_CLASS})+${SPACES}(?=${S_ELL}\\d+${S_ELL_END})`, 'g'),
      (m: string) => {
        mid += countMarks(m);
        return '';
      },
    );
  }

  // 3. 行首 / 行尾：整段删掉，连同残留空白。
  const edge = `(?:${FULL_MARK_CLASS}|[,.]|${S_SPACE}|[ \\u3000])`;
  s = s.replace(new RegExp(`^(?:${edge})+`, 'g'), (m: string) => {
    end += countMarks(m);
    return '';
  });
  s = s.replace(new RegExp(`(?:${edge})+$`, 'g'), (m: string) => {
    end += countMarks(m);
    return '';
  });

  // 3.5 行尾破折号：`——` / `—` 是转写拖出来的尾巴，不是语气。
  s = s.replace(/(?:[ \u3000]*[—―–]+)+[ \u3000]*$/gu, () => {
    end += 1;
    return '';
  });

  // 4. 收尾括号前的标点：删掉但不补空格。
  s = s.replace(
    new RegExp(`(?:${FULL_MARK_CLASS}|${S_SPACE})[ \\u3000]*(?=${CLOSER_CLASS})`, 'g'),
    (m: string) => {
      mid += countMarks(m);
      return '';
    },
  );

  // 5. 数字 / 英文上下文里的半角 . 和 , 先保护起来。
  s = s.replace(ALNUM_DOT, (m) => (m === '.' ? S_DOT : S_COMMA));

  // 6. 句中标记：`delete` 直接删掉（顺带吃掉两侧空白），否则落成一个待定宽度的空格。
  const dropOrJoin = (whole: string, offset: number, lead: number, marks: string, tail: number) => {
    mid += marks.length;
    if (midStyle !== 'delete') return S_SPACE;
    const before = whole[offset - 1] ?? '';
    const after = whole[offset + lead + marks.length + tail] ?? '';
    if (ALNUM.test(before) || ALNUM.test(after)) return S_SPACE;
    // 句首或引号/空白后的单假名停顿（如「た、助けて!」「や、やめて」「「い、勇者？」」），
    // 改用半角空格分隔，避免硬删单个顿号后粘连成错字。
    if (
      (marks === '、' || marks === '､' || marks === '，') &&
      before &&
      after &&
      JA_KANA.test(before) &&
      JA_CHAR.test(after) &&
      (offset === 1 || JA_STUTTER_PREV.has(whole[offset - 2] ?? ''))
    ) {
      return S_SPACE;
    }
    return '';
  };

  s = s.replace(MID_FULL, (m: string, lead: string, tail: string, offset: number, whole: string) =>
    dropOrJoin(whole, offset, lead.length, m.trim(), tail.length),
  );
  s = s.replace(MID_HALF, (m: string, lead: string, tail: string, offset: number, whole: string) =>
    dropOrJoin(whole, offset, lead.length, m.trim(), tail.length),
  );

  // 7. 空白归一：只合并、不换宽度。
  const joinWith = midStyle === 'full' ? FULL : HALF;
  s = s.replace(new RegExp(`(?:${S_SPACE}|[ \\u3000])+`, 'g'), (run: string) =>
    run.includes(S_SPACE) ? joinWith : run.startsWith(FULL) ? FULL : HALF,
  );
  s = s.replace(new RegExp(`^[ \\u3000]+|[ \\u3000]+$`, 'g'), '');

  // 8. 还原占位符。
  s = s.replace(new RegExp(`${S_ELL}(\\d+)${S_ELL_END}`, 'g'), (_, i: string) => kept[Number(i)]);
  s = s.split(S_DOT).join('.').split(S_COMMA).join(',');

  // 9. 保底：清完无任何字母 / 数字 / 假名 / 汉字则回退原文。
  if (!s.trim() || !HAS_CONTENT.test(s)) {
    const reverted = s !== original || end > 0 || mid > 0;
    return { text: original, end: 0, mid: 0, reverted };
  }
  return { text: s, end, mid, reverted: false };
}

/** 清理一条字幕（默认逐行处理并保留 `\n`；`opts.flattenNewlines` 为真时先合为单行再清理）。 */
export function cleanCueText(text: string, opts: CleanOptions = {}): CleanedLine {
  if (opts.flattenNewlines && (text.includes('\n') || text.includes('\r'))) {
    const flat = flattenNewlines(text);
    const one = cleanLine(flat.text, opts);
    if (one.reverted) return { text, end: 0, mid: 0, reverted: true, newlines: 0 };
    return {
      text: one.text,
      end: one.end,
      mid: one.mid,
      reverted: false,
      newlines: flat.newlines,
    };
  }
  if (!text.includes('\n')) return cleanLine(text, opts);
  const parts = text.split('\n');
  const out: string[] = [];
  let end = 0;
  let mid = 0;
  let reverted = false;
  for (const part of parts) {
    const one = cleanLine(part, opts);
    out.push(one.text);
    end += one.end;
    mid += one.mid;
    if (one.reverted) reverted = true;
  }
  return { text: out.join('\n'), end, mid, reverted };
}

/**
 * 整轨预演：算好每一条会变成什么，以及统计数字。
 *
 * `extra.skipFlattenIndices` 用于在开启 `flattenNewlines` 时跳过长驻多行画面提示卡。
 */
export function planClean(
  texts: string[],
  opts: CleanOptions = {},
  extra?: { skipFlattenIndices?: ReadonlySet<number> },
): CleanPlan {
  const out: string[] = [];
  const changed: number[] = [];
  const skipped: number[] = [];
  let endMarks = 0;
  let midMarks = 0;
  let newlines = 0;

  texts.forEach((text, index) => {
    const lineOpts =
      opts.flattenNewlines && extra?.skipFlattenIndices?.has(index)
        ? { ...opts, flattenNewlines: false }
        : opts;
    const one = cleanCueText(text, lineOpts);
    out.push(one.text);
    endMarks += one.end;
    midMarks += one.mid;
    newlines += one.newlines ?? 0;
    if (one.reverted) skipped.push(index);
    else if (one.text !== text) changed.push(index);
  });

  return { texts: out, changed, skipped, endMarks, midMarks, newlines };
}

/**
 * 面板「原文 / 译文」行的着色：把**这次真要处理**的字符标出来。
 */
export function markedSpans(
  text: string,
  opts: CleanOptions = {},
): { text: string; hit: boolean }[] {
  if ((opts.flavor ?? 'ja') === 'target') {
    const normalized = text.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
    return markBySubsequence(normalized, cleanCueText(normalized, opts).text);
  }
  const ellMode: EllipsisMode = opts.ellipsis ?? 'trailing';
  const flatten = Boolean(opts.flattenNewlines);
  const src = text.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  const out: { text: string; hit: boolean }[] = [];
  const push = (chunk: string, hit: boolean) => {
    if (!chunk) return;
    const last = out[out.length - 1];
    if (last && last.hit === hit) last.text += chunk;
    else out.push({ text: chunk, hit });
  };

  let i = 0;
  while (i < src.length) {
    if (src[i] === '\n') {
      push(flatten ? '↵' : '\n', flatten);
      i += 1;
      continue;
    }
    const rest = src.slice(i);
    const ell = ELLIPSIS_AT.exec(rest);
    if (ell) {
      const afterSlice = flatten
        ? src.slice(i + ell[0].length).replace(/\n/g, '')
        : src.slice(i + ell[0].length);
      const beforeSlice = flatten ? src.slice(0, i).replace(/\n/g, '') : src.slice(0, i);
      const atTail = TAIL_ONLY.test(afterSlice);
      const atHead = /^[ \u3000]*$/u.test(beforeSlice);
      push(ell[0], ellMode === 'all' || (ellMode === 'trailing' && (atTail || atHead)));
      i += ell[0].length;
      continue;
    }
    const dash = /^[—―–]+/u.exec(src.slice(i));
    if (dash) {
      const after = flatten
        ? src.slice(i + dash[0].length).replace(/\n/g, '')
        : src.slice(i + dash[0].length);
      push(dash[0], /^[ \u3000]*$/u.test(after));
      i += dash[0].length;
      continue;
    }
    const ch = src[i];
    const protectedHalf =
      (ch === ',' || ch === '.') &&
      !/^[ \u3000]*$/.test(src.slice(i + 1)) &&
      (ALNUM.test(src[i - 1] ?? '') || ALNUM.test(src[i + 1] ?? ''));
    push(ch, !protectedHalf && (FULL_MARKS.includes(ch) || ch === ',' || ch === '.'));
    i += 1;
  }
  return out;
}
