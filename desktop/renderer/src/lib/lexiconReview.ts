/**
 * 词卡朗读与闪卡复习的**纯逻辑**（零 runes、零 DOM 依赖，`node --test` 直接加载）。
 *
 * 两个能力：
 *
 * 1. :func:`speakJapanese` —— 用 macOS / 浏览器内置的 `speechSynthesis` 以
 *    `ja-JP` 朗读词条。**零外网请求、零模型下载**（KikuSub 自带的 TTS 要 3.3GB
 *    权重，敏感片源下也不该把词条发出去）。系统没有日语音色时静默失败——
 *    朗读是锦上添花，绝不该弹错误打断背诵。
 * 2. :func:`reviewOrder` —— 闪卡复习的出题顺序与「已记住 / 模糊 / 没记住」的调度。
 *
 * 复习调度的口径（刻意做成「轻量间隔」，不是 SM-2）：
 *
 * - `mastery` 0–3（没记住 → 模糊 → 记住了 → 熟练）；
 * - 选 `1`（没记住）→ mastery 降回 0，下次**立刻**再出现；
 * - 选 `2`（模糊）→ mastery 保持，下次间隔减半；
 * - 选 `3`（熟了）→ mastery +1，下次间隔按 1/2/4/7 天递增；
 * - **「高频遇见 × 未掌握」的词优先**——那是用户真正想复习的那一批。
 */

/** 掌握度档位对应的下次复习间隔（天）。 */
export const REVIEW_INTERVALS = [0, 1, 2, 4, 7] as const;

/** 一次复习的三个档位。 */
export type ReviewGrade = 1 | 2 | 3;

/** 闪卡复习用的一张卡（只需要这几个字段）。 */
export interface ReviewCard {
  id: string;
  term: string;
  meaning: string;
  romaji: string;
  /** 遇见过几次（≥2 的优先推）。 */
  encounters?: number;
  /** 当前掌握度 0–3。 */
  mastery?: number;
  /** 已复习过几次。 */
  review_count?: number;
}

/**
 * 复习顺序：高频遇见且没掌握的排前面，其余按最近最少复习排。
 *
 * 稳定排序（分数相同时按 id 排）——同一批卡每次打开顺序一样，用户能形成肌肉记忆。
 */
export function reviewOrder(cards: ReviewCard[]): ReviewCard[] {
  const scored = (cards || []).map((card) => {
    const encounters = Math.max(1, Number(card.encounters ?? 1));
    const mastery = Math.max(0, Math.min(3, Number(card.mastery ?? 0)));
    const reviews = Math.max(0, Number(card.review_count ?? 0));
    // 高频遇见 + 未掌握 = 最该复习的（-encounters 越大越靠前）
    let score = -encounters * 4 + mastery * 3 + reviews;
    if (encounters >= 2 && mastery <= 1) score -= 10;
    return { card, score };
  });
  scored.sort((a, b) => a.score - b.score || a.card.id.localeCompare(b.card.id));
  return scored.map((row) => row.card);
}

/** 按档位算出「这一张的下次间隔（天）」。 */
export function nextIntervalDays(mastery: number, grade: ReviewGrade): number {
  const current = Math.max(0, Math.min(3, Number(mastery ?? 0)));
  if (grade === 1) return 0; // 没记住：立刻再来
  if (grade === 2) {
    // 模糊：间隔减半（至少 0），掌握度不涨
    return Math.floor((REVIEW_INTERVALS[current] ?? 0) / 2);
  }
  // 熟了：掌握度 +1，间隔按 1/2/4/7 递增
  const next = Math.min(3, current + 1);
  return REVIEW_INTERVALS[next] ?? 1;
}

/** 按档位算出「这一张的新掌握度」。 */
export function nextMastery(mastery: number, grade: ReviewGrade): number {
  const current = Math.max(0, Math.min(3, Number(mastery ?? 0)));
  if (grade === 1) return 0;
  if (grade === 2) return Math.max(0, current - 1 > 0 ? current - 1 : 0);
  return Math.min(3, current + 1);
}

/** 下次复习时间（秒级时间戳）。 */
export function nextReviewAt(mastery: number, grade: ReviewGrade, now: number): number {
  const days = nextIntervalDays(mastery, grade);
  return Math.floor(now) + days * 86400;
}

/**
 * 把 `next_review_at`（秒级时间戳）格式化成抽屉里的「下次复习」日期。
 *
 * 0 / 缺失 / 早于 2000 年的值（旧数据里出现过 epoch 0，直接渲染成 1970/1/1）
 * 都视为「未安排」——这是「还没排期」，不是 1970 年 1 月 1 日。
 */
export function formatNextReviewLabel(value: unknown): string {
  const ts = Number(value ?? 0);
  if (!Number.isFinite(ts) || ts <= 0) return '未安排';
  const date = new Date(ts * 1000);
  if (Number.isNaN(date.getTime()) || date.getFullYear() < 2000) return '未安排';
  return date.toLocaleDateString('zh-CN');
}

/* ---------------------------------------------------------------- 朗读 */

/** 系统里有没有可用的日语音色。 */
export function hasJapaneseVoice(synth: SpeechSynthesis | null | undefined): boolean {
  if (!synth) return false;
  const voices = synth.getVoices?.() ?? [];
  return voices.some((voice) => /^ja(-|_)/i.test(voice.lang || ''));
}

/**
 * 用系统 `speechSynthesis` 以 `ja-JP` 朗读一段日语文本。
 *
 * 系统没有日语音色、或环境根本没有 `speechSynthesis`（非浏览器 / Node 单测）时
 * **静默返回 false**：朗读是辅助功能，不该弹错打断背诵。
 */
export function speakJapanese(text: string, synth?: SpeechSynthesis | null): boolean {
  const content = String(text ?? '').trim();
  if (!content) return false;
  const target =
    synth ?? (typeof window !== 'undefined' ? window.speechSynthesis : undefined) ?? null;
  if (!target) return false;
  try {
    // `SpeechSynthesisUtterance` 在浏览器里是全局构造器；Node（单测）里没有，
    // 退化成普通对象——`speak()` 只读 `lang` / `rate` / `voice` 三个字段。
    const utterance = makeUtterance(content);
    utterance.lang = 'ja-JP';
    utterance.rate = 0.9; // 词条要慢一点，才听得清假名
    const voice = (target.getVoices?.() ?? []).find((item) => /^ja(-|_)/i.test(item.lang || ''));
    if (voice) utterance.voice = voice;
    target.speak(utterance);
    return true;
  } catch {
    return false;
  }
}

/** 造一个 `SpeechSynthesisUtterance`（浏览器用真构造器，其它环境用等价普通对象）。 */
function makeUtterance(text: string): SpeechSynthesisUtterance {
  const Ctor = (globalThis as { SpeechSynthesisUtterance?: new (text: string) => SpeechSynthesisUtterance })
    .SpeechSynthesisUtterance;
  if (Ctor) return new Ctor(text);
  return { text, lang: '', rate: 1, pitch: 1, volume: 1 } as SpeechSynthesisUtterance;
}

/* ---------------------------------------------------------------- 快捷标签 */

/** 预置的四个轻标签（接住用户手写的 `【拟态词】`/`【语法】`）。 */
export const QUICK_TAGS = ['拟声拟态', '语法句式', '高频语块', '口语俗语'] as const;

/** 从释义里抠出手写标签：`【拟态词】` → `拟态词`（用于一键转正为正式标签）。 */
export function extractBracketTags(meaning: string): string[] {
  const out: string[] = [];
  const re = /【([^】]{1,16})】/g;
  let match = re.exec(String(meaning ?? ''));
  while (match) {
    const tag = match[1].trim();
    if (tag) out.push(tag);
    match = re.exec(String(meaning ?? ''));
  }
  return out;
}

/** 把释义里的手写标签去掉（转正成正式 `tags` 后，释义里就不该留重复的括号）。 */
export function stripBracketTags(meaning: string): string {
  return String(meaning ?? '').replace(/【[^】]{1,16}】/g, '').trim();
}
