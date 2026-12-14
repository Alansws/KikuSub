/**
 * 「提炼风格规则 → 回写翻译模板」的纯文本工具（2026-12-14）。
 *
 * 闭环的那一步全是字符串活，而且是最容易错的一步：外部 AI 的回复里通常裹着
 * Markdown 标题、代码围栏、客套话，而回写的目标是一条**带占位符**的提示词模板。
 * 粘错一次，整条翻译轨就填不进字幕（`{{SRT}}` 被模型顺手改名成 `{{字幕}}` 是常态）。
 *
 * 所以这里只做三件确定性的事，零 runes、零运行时导入，`node --test` 直接驱动：
 * 1. `extractPromptFromReply()` —— 从回复里切出「正文」；
 * 2. `extractPlaceholders()` / `missingPlaceholders()` —— 校验占位符有没有丢；
 * 3. `suggestNextTemplateName()` —— 给新模板起一个不撞名的版本号。
 */

/** 元提示词里约定的第二段标题（外部 AI 必须原样输出，见 `build_distill_prompt`）。 */
export const PROMPT_SECTION_MARKER = '=== 新版翻译提示词全文 ===';
/** 第一段标题：只有规则摘要、没有模板时，回写应当被拦住。 */
export const RULES_SECTION_MARKER = '=== 风格规则摘要 ===';

export type ExtractSource = 'marker' | 'fence' | 'raw';

export interface ExtractedPrompt {
  content: string;
  /** 是否真的从回复里「切」出了正文（`false` 表示整段回复原样返回）。 */
  extracted: boolean;
  source: ExtractSource;
}

const FENCE = /^\s*(```|~~~)/;

/**
 * 剥掉包住正文的 Markdown 代码围栏（` ```markdown ... ``` `），以及围栏外的客套话。
 *
 * 取「第一条围栏行 → 最后一条围栏行」之间的内容，而不是「首行/末行必须是围栏」：
 * 外部 AI 几乎总会在代码块后面再补一句「上面这版可以直接用」，按首尾判断就永远剥不掉。
 * 只有一条围栏行（用户粘了半截）时原样返回，不去猜。
 */
export function stripOuterFence(text: string): string {
  const lines = String(text ?? '').replace(/\r\n?/g, '\n').split('\n');
  let first = -1;
  let last = -1;
  for (let i = 0; i < lines.length; i += 1) {
    if (!FENCE.test(lines[i])) continue;
    if (first < 0) first = i;
    last = i;
  }
  if (first < 0 || last <= first) return lines.join('\n').trim();
  const inner = lines.slice(first + 1, last);
  while (inner.length && !inner[0].trim()) inner.shift();
  while (inner.length && !inner[inner.length - 1].trim()) inner.pop();
  return inner.join('\n');
}

/** 数一下整段文本里有几处独立的代码围栏行（开 + 闭成对时为偶数）。 */
function fenceCount(text: string): number {
  return text
    .split('\n')
    .filter((line) => FENCE.test(line))
    .length;
}

/**
 * 从外部 AI 的回复里切出「新版翻译提示词全文」。
 *
 * 三级降级，顺序不能换：
 * 1. `marker`：回复里有 `=== 新版翻译提示词全文 ===` → 取它**之后**的全部内容
 *    （模型常在后面还补一段说明，所以再剥一次围栏，但不按别的标题截断——
 *    提示词正文里本来就可能有 `===` 分隔线）；
 * 2. `fence`：没有标记、但整段回复只有一对代码围栏 → 围栏里的就是正文；
 * 3. `raw`：都没有 → 去首尾空白的原文（用户可能自己就只粘了正文）。
 */
export function extractPromptFromReply(raw: string): ExtractedPrompt {
  const text = String(raw ?? '');
  if (!text.trim()) return { content: '', extracted: false, source: 'raw' };

  const markerAt = text.indexOf(PROMPT_SECTION_MARKER);
  if (markerAt >= 0) {
    const tail = text.slice(markerAt + PROMPT_SECTION_MARKER.length);
    // 标题后面常跟一句「如下：」之类的引导语，`stripOuterFence` 会连同围栏一起剥掉。
    return { content: stripOuterFence(tail), extracted: true, source: 'marker' };
  }

  if (fenceCount(text) >= 2) {
    return { content: stripOuterFence(text), extracted: true, source: 'fence' };
  }

  return { content: text.trim(), extracted: false, source: 'raw' };
}

/** 抽出文本里所有 `{{...}}` 占位符（按出现顺序去重）。 */
export function extractPlaceholders(text: string): string[] {
  const found = String(text ?? '').match(/\{\{\s*[A-Za-z0-9_]+\s*\}\}/g) ?? [];
  const seen = new Set<string>();
  const out: string[] = [];
  for (const item of found) {
    const key = item.replace(/\s+/g, '');
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(key);
  }
  return out;
}

/**
 * 基准模板里有、新版正文里漏掉的占位符。
 *
 * 这是回写前唯一的安全闸：`{{SRT}}` 丢了，翻译出来 0 条字幕，而界面上看起来
 * 一切正常（模板保存成功、翻译任务也跑完了）。
 */
export function missingPlaceholders(baseContent: string, nextContent: string): string[] {
  const next = new Set(extractPlaceholders(nextContent));
  return extractPlaceholders(baseContent).filter((item) => !next.has(item));
}

/** 把漏掉的占位符补到正文末尾（用户不想手改时的快捷出口）。 */
export function appendPlaceholders(content: string, missing: readonly string[]): string {
  const text = String(content ?? '').trimEnd();
  const rest = missing.filter((item) => item && !extractPlaceholders(text).includes(item));
  if (!rest.length) return text;
  return `${text}\n\n${rest.join('\n')}`;
}

/**
 * 给回写的新模板起名：`通用翻译 · 成人互动 V2`，已经是 `V2` 就升 `V3`。
 *
 * 版本号只在**末尾**递增：`通用翻译 V2（长句版）` 这种带后缀的不动，
 * 免得把用户自己写的说明吃掉。
 */
export function suggestNextTemplateName(baseName: string, profileName: string): string {
  const base = String(baseName ?? '').trim();
  const profile = String(profileName ?? '').trim();
  const versioned = base.match(/^(.*?)(?:\s*V(\d+))$/i);
  const stem = versioned ? versioned[1].trim() : base;
  const next = versioned ? Number(versioned[2]) + 1 : 2;
  const head = [stem, profile].filter(Boolean).join(' · ');
  if (!head) return `翻译模板 V${next}`;
  return `${head} V${next}`;
}
