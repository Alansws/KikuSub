/**
 * 复习题型纯逻辑（P3）：目标词高亮 / 例句挖空切分、题型回落。
 * 目标词按显示文本匹配（折叠假名后的简单口径），挖空用整词遮蔽。
 */
export interface TextPart {
  text: string;
  /** true = 这里是目标词（Highlight 用）或空白（Cloze 用） */
  hit: boolean;
}

/** 片假名 → 平假名折叠（与后端 fold_kana 同口径的简化版）。 */
function foldKana(text: string): string {
  return Array.from(String(text ?? ''), (ch) => {
    const code = ch.charCodeAt(0);
    if (code >= 0x30a1 && code <= 0x30f6) return String.fromCharCode(code - 0x60);
    return ch;
  }).join('');
}

function norm(text: string): string {
  return foldKana(String(text ?? '').normalize('NFKC').toLowerCase()).replace(/\s+/g, '');
}

/** 把 `jp` 按 `term` 切成 命中 / 未命中 片段（不改变原文）。 */
export function highlightTermParts(jp: string, term: string): TextPart[] {
  const text = String(jp ?? '');
  const needle = String(term ?? '').trim();
  if (!needle) return [{ text, hit: false }];
  const foldedNeedle = norm(needle);
  if (!foldedNeedle) return [{ text, hit: false }];
  // 逐字符建立折叠后位置映射，命中位置映射回原始下标
  const map: number[] = [];
  const chars: string[] = [];
  for (let i = 0; i < text.length; i += 1) {
    const piece = norm(text[i]);
    for (let k = 0; k < piece.length; k += 1) {
      chars.push(piece[k]);
      map.push(i);
    }
  }
  const hay = chars.join('');
  const out: TextPart[] = [];
  let cursor = 0;
  let index = hay.indexOf(foldedNeedle);
  while (index >= 0) {
    const start = map[index];
    const end = map[index + foldedNeedle.length - 1] + 1;
    if (start > cursor) out.push({ text: text.slice(cursor, start), hit: false });
    out.push({ text: text.slice(start, end), hit: true });
    cursor = end;
    index = hay.indexOf(foldedNeedle, index + foldedNeedle.length);
  }
  if (cursor < text.length) out.push({ text: text.slice(cursor), hit: false });
  return out.length ? out : [{ text, hit: false }];
}

/** 例句挖空：目标词替换成「____」空白（可重复）。 */
export function clozeParts(jp: string, term: string): TextPart[] {
  return highlightTermParts(jp, term).map((part) => ({ ...part, text: part.hit ? '____' : part.text }));
}

/** 题型回落：Cloze / 回忆 / 听音没有可用例句或听音无文本时回退认读。 */
export type QuestionType = 'recognize' | 'recall' | 'listening' | 'cloze';

export function resolveQuestionType(
  requested: QuestionType,
  card: { term?: string; meaning?: string; examples?: { jp?: string }[] },
  hasSpeech = true,
): QuestionType {
  const examples = (card.examples ?? []).filter((item) => String(item?.jp ?? '').trim());
  if (requested === 'cloze') {
    const term = String(card.term ?? '').trim();
    if (!examples.length || !term) return 'recognize';
    const hasHit = examples.some((item) =>
      highlightTermParts(String(item.jp ?? ''), term).some((part) => part.hit),
    );
    return hasHit ? 'cloze' : 'recognize';
  }
  if (requested === 'listening' && !hasSpeech) return 'recognize';
  if (requested === 'recall' && !String(card.meaning ?? '').trim()) return 'recognize';
  return requested;
}

/** 正面显示哪些内容：front 永远保留词条（挖空 / 回忆除外，翻面后保词条）。 */
export function shouldShowTermOnFront(type: QuestionType): boolean {
  return type !== 'cloze';
}
