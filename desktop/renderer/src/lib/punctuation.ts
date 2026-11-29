/**
 * 标点清理：把转写稿 / 译文里多出来的句读收拾干净。
 *
 * 为什么需要它：Whisper / Qwen 这类模型很爱在每句末尾补一个 `、` `。` `…`，
 * 有时还补在句子中间。字幕的读法和正文不一样——一行字幕末尾的顿号只会让画面
 * 显得脏，句中多出来的逗号会把一句话切碎。这份规则只做「减法」，不改字、不改条数、
 * 不改时间轴，所以它永远是可逆的（整批替换在 KikuSub 里只压一步历史）。
 *
 * **两种语种档，规则不同（2026-11-25）**：
 *
 * - `ja`（原文，默认）：句中 `、，。` 直接删，行尾省略号也清。
 * - `target`（译文，中文 / 英文）：**句中语义标点一律保留**，只清行首 / 行尾、
 *   折叠连续重复标点、收空白。把日语档套到中文上会变成「今 天 的 雨」，
 *   所以这里必须是两套规则，不是同一个函数多一个开关。
 *
 * 四条设计约束：
 *
 * 1. **纯函数、零依赖**：`node --test` 要能直接 import 这个 `.ts`（Node 的类型擦除
 *    不支持带扩展名的相对 import 之外的解析），所以这里不许 import 任何东西。
 * 2. **只动标点**：除了删标点 / 落一个空格 / 折叠重复，任何字符都按原样保留——
 *    包括假名、汉字、英文大小写、数字写法。
 * 3. **保守到底**：拿不准就不动。数字与英文的 `.` `,`（`3.14` / `1,000` / `No.1` /
 *    `A.I.`）、问号感叹号、以及清完会变空的行，全部原样保留。
 * 4. **日语不补空格**：句中标记默认**直接删掉**，不落空格（`吐いて、もう一回` →
 *    `吐いてもう一回`）。只有紧邻英文 / 数字时才补一个半角空格——否则
 *    `Thank you、またね` 会粘成 `Thank youまたね`。想要「句中留缝」的旧口径，
 *    面板的「半角空格 / 全角空格」还在。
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
 * - `trailing`：只清**行尾**的（默认）——字幕条尾的 `…` 基本是断句产生的噪音；
 *   句中的 `…`（`あの…そう`）是语气，保留；
 * - `all`：连句中一起清；
 * - `keep`：全部保留。
 */
export type EllipsisMode = 'trailing' | 'all' | 'keep';

/**
 * 清理哪一套规则。
 * - `ja`：原文轨（日语）——现状，一个字节都不改；
 * - `target`：译文轨（中文 / 英文）——只清行首行尾、折叠重复、收空白。
 */
export type Flavor = 'ja' | 'target';

/** 译文轨的口径（与原文轨分开，默认值就是「字幕里最常见的干净写法」）。 */
export interface TargetOptions {
  /** 行尾省略号是否一起清（默认 `true`，与原文轨口径一致；句中省略号永远保留）。 */
  ellipsis?: boolean;
  /** 连续重复的语义标点是否折叠成一个（默认 `true`：`，，`→`，`、`。。`→`。`）。 */
  collapse?: boolean;
  /**
   * 句中停顿逗号是否换成双全角空格（默认 `true`，2026-11-27 用户口径）。
   *
   * 中文字幕里 `来，乖乖把手指含进嘴里` 的逗号像书面文章；排到画面里更要紧的是
   * 「停一下」的**视觉间隔**，所以换成 `\u3000\u3000`（两个全角空格）。单半角 /
   * 单全角在多数字体下仍然偏窄，这是用户明确要求「更宽裕」的那一档。
   * 千分位 `1,000`、小数 `3.14`、英文 `Hello, world` 一律不动；英文行整行不换。
   */
  pause?: boolean;
}

export interface CleanOptions {
  /** 句中标记怎么落地（只对 `ja` 生效）。默认 `delete`。 */
  mid?: MidStyle;
  /** 省略号怎么处理（只对 `ja` 生效）。默认 `trailing`（只清行尾）。 */
  ellipsis?: EllipsisMode;
  /** 规则档。默认 `ja`（保持历史调用方行为不变）。 */
  flavor?: Flavor;
  /** `target` 档的语种提示：中文（默认）保留全角标点、英文保护缩写点。 */
  lang?: string;
  /** `target` 档的细分口径。 */
  target?: TargetOptions;
}

export interface CleanedLine {
  text: string;
  /** 行首 / 行尾删掉的标点个数（含行尾省略号，统计用）。 */
  end: number;
  /** 句中处理掉的标点个数（统计用）。 */
  mid: number;
  /** 清完会变空，已回退成原文。 */
  reverted: boolean;
}

export interface CleanPlan {
  /** 与入参等长、逐条对齐的新文本。 */
  texts: string[];
  /** 有变化的条目下标（0 基）。 */
  changed: number[];
  /** 清完会变空、被回退成原文的条目下标（0 基）。 */
  skipped: number[];
  /** 行首 / 行尾一共删掉多少处（面板上的「行尾 N 处」）。 */
  endMarks: number;
  /** 句中去掉 / 换成空格多少处（面板上的「句中 N 处」）。 */
  midMarks: number;
}

const HALF = ' ';
const FULL = '\u3000';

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
 * 「后面只剩会被清掉的东西」——行尾省略号的判定：后面可以有空白、收尾括号，
 * 以及同样会被删掉的句读（`あ…。` 也算行尾）。句中的 `あの…そう` 不算。
 */
const TAIL_ONLY = /^[ \u3000]*(?:[」』）】》〉、，。．｡､,.…⋯‥])*[ \u3000]*$/u;

/**
 * 「这一行还有没有真正的内容」：字母 / 数字 / 假名 / 汉字任意一个即可。
 *
 * 用来兜「只剩标点与成对引号」的行（`「」` 不是空串，但同样不该出现在字幕里）。
 */
const HAS_CONTENT = /[\p{L}\p{N}]/u;

/** 紧邻英文 / 数字时不能硬删，否则两个词会粘成一个（`Thank youまたね`）。 */
const ALNUM = /[0-9A-Za-z]/;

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
//
// 与日语档的关键差别：**句中不删任何语义标点**。中文的「今天，下雨了」删掉逗号
// 会变成「今天下雨了」（语感变了），所以这里只在行首 / 行尾做减法，外加折叠
// 模型常吐的连续重复标点。省略号在句中（`呼…刚刚好舒服`）永远保留——那是语气。
// ---------------------------------------------------------------------------

/** `target` 档会清掉的行首 / 行尾标点（**不含** `！？!?`，它们带情绪）。 */
const TARGET_EDGE = '。，、；：,.;:';
const TARGET_EDGE_CLASS = `[${TARGET_EDGE}]`;

/** 行首：标点与空白整段删掉。 */
const TARGET_LEAD = new RegExp(`^[ \\u3000]*(?:${TARGET_EDGE_CLASS}+[ \\u3000]*)+`, 'u');

/** 行尾：标点（可夹空白）整段删掉。 */
const TARGET_TAIL = new RegExp(`(?:[ \\u3000]*${TARGET_EDGE_CLASS})+[ \\u3000]*$`, 'u');

/** 行尾省略号：`…` `……` `⋯` `‥` `...`。 */
const TARGET_ELL_TAIL = /(?:…+|⋯+|‥+|\.{3,})[ \u3000]*$/u;

/** 连续重复的语义标点（同一字符重复）：折叠成一个。 */
const TARGET_DUP = new RegExp(`(${TARGET_EDGE_CLASS})\\1+`, 'gu');

/** 英文缩写点 `A.I.` / `U.S.` 的行尾保护（只在 `lang=en` 时生效）。 */
const TARGET_ACRONYM_TAIL = /(?:[A-Za-z]\.){2,}$/u;

/**
 * 行首省略号：`…就让你` / `……可是`。日语转写与中文译文都常这么起句，字幕里
 * 开头挂一串点只会让画面显脏。**只认真正在行首的**：`「…そう」` 里省略号在
 * 引号内侧，不当行首处理（成对引号 / 括号不误伤）。
 */
const TARGET_ELL_LEAD = /^[ \u3000]*(?:(?:…+|⋯+|‥+|\.{3,})[ \u3000]*)+/u;

/** 行尾破折号：`——` / `—` / `―` / `–`（可带尾部空白）。只清句尾那一截。 */
const TARGET_DASH_TAIL = /(?:[ \u3000]*[—―–]+[ \u3000]*)+$/u;

/** 是不是中文 / 日文行：只有含汉字或假名时才把句中逗号当「停顿」。 */
const TARGET_CJK = /[\u3040-\u30ff\u3400-\u9fff]/u;

/** 双全角空格：中文字幕里「换气停顿」的视觉间隔。 */
export const WIDE_PAUSE = '\u3000\u3000';

/** 千分位保护占位（`1,000` / `1，000`）。 */
const T_PAUSE = '\uE020';
const T_PAUSE_END = '\uE021';
/** 已有的双全角空格占位：它是有意的「停顿」，不能被空白归一压成一个。 */
const T_WIDE = '\uE022';
const T_WIDE_END = '\uE023';

/**
 * 句中停顿逗号 → 双全角空格。
 *
 * 全角 `，` 无条件换；半角 `,` 只在**两侧都不是英文 / 数字**时换——`1,000`、
 * `3,14`、`Hello, world` 里的逗号必须原样留着。返回转换了几处（统计用）。
 */
function widePauseCommas(text: string): { text: string; count: number } {
  const saved: string[] = [];
  let s = text.replace(/(?<=\d)[,，](?=\d{3}(?:\D|$))/gu, (mark: string) => {
    saved.push(mark);
    return `${T_PAUSE}${saved.length - 1}${T_PAUSE_END}`;
  });
  let count = 0;
  s = s.replace(/[ \u3000]*，[ \u3000]*/gu, () => {
    count += 1;
    return WIDE_PAUSE;
  });
  s = s.replace(/(?<![0-9A-Za-z])[ \u3000]*,[ \u3000]*(?![0-9A-Za-z])/gu, () => {
    count += 1;
    return WIDE_PAUSE;
  });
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
 * 清行尾：省略号 + 语义标点可以交替出现（`啊…。` / `啊。…`），所以要跑到稳定；
 * 英文缩写点先换成占位符，避免 `A.I.` 被削成 `A.I`。
 */
function stripTargetTail(
  line: string,
  opts: { ellipsis: boolean; english: boolean },
): { text: string; removed: number } {
  let s = line;
  let removed = 0;
  // `啊…。` / `啊。…` 这类交替出现的句尾要跑到稳定（最多 3 轮）。
  for (let pass = 0; pass < 3; pass += 1) {
    const before = s;
    // 「保留行尾省略号」时，半角 `...` 也是省略号：换成占位符，
    // 免得它被当成「一串重复的句点」清掉（`等等...。` 只该清句号）。
    const keptDots: string[] = [];
    if (opts.ellipsis) {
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
    // 句尾遗留的破折号（`——` / `—`）也是脏字符：它只是转写 / 翻译时拖出来的
    // 尾巴，不是语气。行首的双人对话标识 `- ` 是半角连字符 + 空格，不受影响。
    s = s.replace(TARGET_DASH_TAIL, (chunk: string) => {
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

/** 译文轨清理：行首 / 行尾做减法，句中保留语义标点，只折叠重复与空白。 */
function cleanTargetLine(line: string, opts: CleanOptions): CleanedLine {
  const original = line;
  if (!line.trim()) return { text: line, end: 0, mid: 0, reverted: false };
  const lang = String(opts.lang ?? '').toLowerCase();
  const english = lang.startsWith('en');
  const stripEllipsis = opts.target?.ellipsis !== false;
  const collapse = opts.target?.collapse !== false;

  let s = line;
  let end = 0;
  let mid = 0;

  // 行首省略号 + 行首标点：`…就让你` / `，…就让你` 都清干净。
  // 跑两轮是因为顺序可能互换（先有逗号再有省略号），一轮会留下其中一个。
  for (let pass = 0; pass < 2; pass += 1) {
    const before = s;
    s = s.replace(TARGET_ELL_LEAD, () => {
      end += 1;
      return '';
    });
    s = s.replace(TARGET_LEAD, (chunk: string) => {
      end += countTargetMarks(chunk);
      return '';
    });
    if (s === before) break;
  }
  const tail = stripTargetTail(s, { ellipsis: stripEllipsis, english });
  s = tail.text;
  end += tail.removed;

  if (collapse) {
    // 英文三点省略号先摘出来，否则 `...` 会被当成重复的 `.` 折叠成一个点。
    const dots: string[] = [];
    s = s.replace(/\.{3,}/gu, (run: string) => {
      dots.push(run);
      return `${T_DOTS}${dots.length - 1}${T_DOTS_END}`;
    });
    s = s.replace(TARGET_DUP, (run: string, ch: string) => {
      mid += run.length - 1;
      return ch;
    });
    s = s.replace(
      new RegExp(`${T_DOTS}(\\d+)${T_DOTS_END}`, 'gu'),
      (_: string, index: string) => dots[Number(index)],
    );
  }

  // 空白：连续 2 个以上压成一个（中文不加空格，英文单词之间的单个空格保留）。
  // **双全角空格是例外**：它是上一轮清理落下的「停顿」，压成一个会让
  // 「清理两次」把间距吞掉（幂等性）。先摘成占位符，收完空白再放回去。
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

  // 句中停顿逗号 → 双全角空格。必须放在空白归一之后：否则 `\u3000\u3000`
  // 会被「连续空白压成一个」那条规则吃掉，用户点了看起来毫无变化。
  const pause = opts.target?.pause !== false;
  if (pause && !english && TARGET_CJK.test(s)) {
    const wide = widePauseCommas(s);
    s = wide.text.replace(/^[ \u3000]+|[ \u3000]+$/gu, '');
    mid += wide.count;
  }

  if (!s.trim()) return { text: original, end: 0, mid: 0, reverted: true };
  return { text: s, end, mid, reverted: false };
}

/**
 * 译文轨的预览着色：清理只会**删**字符，所以用子序列匹配就能精确标出被删的字符，
 * 不必把规则再写一遍（两处口径一分叉，预览就会和结果对不上）。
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
    if (cursor < cleaned.length && original[i] === cleaned[cursor]) {
      push(original[i], false);
      cursor += 1;
    } else if (
      cursor < cleaned.length &&
      (original[i] === '，' || original[i] === ',') &&
      /[ \u3000]/u.test(cleaned[cursor])
    ) {
      // 句中逗号被换成「双全角空格」：原字符标成这次被处理掉的（预览里点红），
      // 两个全角空格在「清理后」那一行按空白上色（`newSegments`）。
      push(original[i], true);
      while (cursor < cleaned.length && /[ \u3000]/u.test(cleaned[cursor])) cursor += 1;
    } else if (
      cursor < cleaned.length &&
      original[i] !== cleaned[cursor] &&
      /\s/u.test(original[i]) &&
      /\s/u.test(cleaned[cursor])
    ) {
      // 空白被换成半角空格：不算删，按「保留」标
      push(original[i], false);
      cursor += 1;
    } else {
      push(original[i], true);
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

  // 1. 省略号：行首 / 行尾的清掉（默认口径），句中的摘成占位符留着。
  //    行首的 `…就让你` 与行尾的 `そうか…` 一样是断句噪音；句中（`あの…そう`）
  //    是语气，保留。`「…そう」` 里的省略号在引号内侧，不算行首。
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
  //     行首的 `- ` 双人对话标识是半角连字符，不在这条规则里。
  s = s.replace(/(?:[ \u3000]*[—―–]+)+[ \u3000]*$/gu, (m: string) => {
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
  //    只有紧邻英文 / 数字时才补空格，避免 `Thank you` 和 `またね` 粘在一起。
  const dropOrJoin = (whole: string, offset: number, lead: number, marks: string, tail: number) => {
    mid += marks.length;
    if (midStyle !== 'delete') return S_SPACE;
    const before = whole[offset - 1] ?? '';
    const after = whole[offset + lead + marks.length + tail] ?? '';
    return ALNUM.test(before) || ALNUM.test(after) ? S_SPACE : '';
  };

  s = s.replace(MID_FULL, (m: string, lead: string, tail: string, offset: number, whole: string) =>
    dropOrJoin(whole, offset, lead.length, m.trim(), tail.length),
  );
  s = s.replace(MID_HALF, (m: string, lead: string, tail: string, offset: number, whole: string) =>
    dropOrJoin(whole, offset, lead.length, m.trim(), tail.length),
  );

  // 7. 空白归一：只合并、不换宽度。台词里原本的半角空格（`Thank you`）保持原样，
  //    全角空格也不会被压成半角——只有「本次替换出来的」那一段才用选定的宽度。
  const joinWith = midStyle === 'full' ? FULL : HALF;
  s = s.replace(new RegExp(`(?:${S_SPACE}|[ \\u3000])+`, 'g'), (run: string) =>
    run.includes(S_SPACE) ? joinWith : run.startsWith(FULL) ? FULL : HALF,
  );
  s = s.replace(new RegExp(`^[ \\u3000]+|[ \\u3000]+$`, 'g'), '');

  // 8. 还原占位符。
  s = s.replace(new RegExp(`${S_ELL}(\\d+)${S_ELL_END}`, 'g'), (_, i: string) => kept[Number(i)]);
  s = s.split(S_DOT).join('.').split(S_COMMA).join(',');

  // 9. 保底：清完只剩标点 / 成对引号，说明这一行本来就只有符号。
  //    保留原文，绝不产出空字幕或一对空引号——`「…」` 清掉省略号后会变成
  //    `「」`（`」` 是收尾括号，绕过了「空行」判断），观众看到的是两个空引号。
  //    2026-11-27 复核修正：判据从「trim 后为空」放宽到「没有任何字母 / 数字 /
  //    假名 / 汉字」，`「吸って…」` 这类有内容的行照旧只清省略号。
  if (!s.trim() || !HAS_CONTENT.test(s)) {
    return { text: original, end: 0, mid: 0, reverted: true };
  }
  return { text: s, end, mid, reverted: false };
}

/** 清理一条字幕（可能有多行，逐行处理并保留原有 `\n`）。 */
export function cleanCueText(text: string, opts: CleanOptions = {}): CleanedLine {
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
 * 面板要靠它在**动手之前**报出「影响 278 条 / 行尾 84 处 · 句中 256 处」，
 * 所以这里只做纯计算，不碰网络、不碰状态。
 */
export function planClean(texts: string[], opts: CleanOptions = {}): CleanPlan {
  const out: string[] = [];
  const changed: number[] = [];
  const skipped: number[] = [];
  let endMarks = 0;
  let midMarks = 0;

  texts.forEach((text, index) => {
    const one = cleanCueText(text, opts);
    out.push(one.text);
    endMarks += one.end;
    midMarks += one.mid;
    if (one.reverted) skipped.push(index);
    else if (one.text !== text) changed.push(index);
  });

  return { texts: out, changed, skipped, endMarks, midMarks };
}

/**
 * 面板「原文」行的着色：把**这次真要删掉**的字符标出来。
 *
 * 为什么放在这里：省略号要不要算命中，取决于 `ellipsis` 口径与它是否落在行尾
 * （`吸って…` 该标红，`あの…そう` 不该）。这是规则的一部分，不该在组件里再写一份
 * 正则——两处口径一分叉，预览就会和实际结果对不上。
 */
export function markedSpans(
  text: string,
  opts: CleanOptions = {},
): { text: string; hit: boolean }[] {
  if ((opts.flavor ?? 'ja') === 'target') {
    return markBySubsequence(text, cleanTargetLine(text, opts).text);
  }
  const ellMode: EllipsisMode = opts.ellipsis ?? 'trailing';
  const out: { text: string; hit: boolean }[] = [];
  const push = (chunk: string, hit: boolean) => {
    if (!chunk) return;
    const last = out[out.length - 1];
    if (last && last.hit === hit) last.text += chunk;
    else out.push({ text: chunk, hit });
  };

  let i = 0;
  while (i < text.length) {
    const rest = text.slice(i);
    const ell = ELLIPSIS_AT.exec(rest);
    if (ell) {
      const atTail = TAIL_ONLY.test(text.slice(i + ell[0].length));
      const atHead = /^[ \u3000]*$/u.test(text.slice(0, i));
      push(ell[0], ellMode === 'all' || (ellMode === 'trailing' && (atTail || atHead)));
      i += ell[0].length;
      continue;
    }
    // 行尾破折号：整段连续破折号一起标（`——` 不能只标前一个）。
    const dash = /^[—―–]+/u.exec(text.slice(i));
    if (dash) {
      const after = text.slice(i + dash[0].length);
      push(dash[0], /^[ \u3000]*$/u.test(after));
      i += dash[0].length;
      continue;
    }
    const ch = text[i];
    // `3.14` / `1,000` / `A.I.` 里的半角点被 ALNUM_DOT 保护，不该标成「要删」；
    // 例外是行尾那一个（`A.I.` → `A.I`），那里行尾优先。
    const protectedHalf =
      (ch === ',' || ch === '.') &&
      !/^[ \u3000]*$/.test(text.slice(i + 1)) &&
      (ALNUM.test(text[i - 1] ?? '') || ALNUM.test(text[i + 1] ?? ''));
    push(ch, !protectedHalf && (FULL_MARKS.includes(ch) || ch === ',' || ch === '.'));
    i += 1;
  }
  return out;
}
