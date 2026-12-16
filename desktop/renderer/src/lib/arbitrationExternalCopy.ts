/**
 * 纠偏助手「复制到外部 AI」纯逻辑（零 Svelte runes、零后端/store 依赖）。
 *
 * 把当前待推测句的上下文（前后各最多 N 句原文）、当前 A/B 识别现状与用户线索
 * 拼成结构清晰的纯文本提示词，方便用户直接粘贴到 ChatGPT / Claude / Gemini。
 */

export const EXTERNAL_COPY_CONTEXT_KEY = 'kikusub.arbitrationExternalContextCues';
export const DEFAULT_EXTERNAL_COPY_CONTEXT_CUES = 10;
export const MIN_EXTERNAL_COPY_CONTEXT_CUES = 0;
export const MAX_EXTERNAL_COPY_CONTEXT_CUES = 30;

export interface ExternalCopyCue {
  start: number;
  end: number;
  text: string;
}

export interface ExternalInferencePromptOptions {
  cues: ExternalCopyCue[];
  index: number;
  contextRadius?: number;
  textA?: string;
  textB?: string;
  hint?: string;
  lang?: string;
}

/** 把任意输入夹在 [0, 30] 的整数范围内；非有限数回退默认值 10。 */
export function clampExternalCopyContext(value: unknown): number {
  const num = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(num)) return DEFAULT_EXTERNAL_COPY_CONTEXT_CUES;
  const rounded = Math.round(num);
  return Math.min(
    MAX_EXTERNAL_COPY_CONTEXT_CUES,
    Math.max(MIN_EXTERNAL_COPY_CONTEXT_CUES, rounded),
  );
}

export function readExternalCopyContext(): number {
  try {
    const raw = localStorage.getItem(EXTERNAL_COPY_CONTEXT_KEY);
    if (raw === null || raw === '') return DEFAULT_EXTERNAL_COPY_CONTEXT_CUES;
    return clampExternalCopyContext(raw);
  } catch {
    return DEFAULT_EXTERNAL_COPY_CONTEXT_CUES;
  }
}

export function writeExternalCopyContext(value: number): number {
  const clamped = clampExternalCopyContext(value);
  try {
    localStorage.setItem(EXTERNAL_COPY_CONTEXT_KEY, String(clamped));
  } catch {
    /* 隐私模式 / 存储不可用时忽略 */
  }
  return clamped;
}

function langDisplayName(lang?: string): string {
  const code = String(lang || '').trim().toLowerCase();
  if (code.startsWith('zh') || code.startsWith('中文') || code.startsWith('汉语')) {
    return '中文';
  }
  if (!code || code.startsWith('ja') || code.startsWith('日语')) {
    return '日语';
  }
  return lang!.trim();
}

function sliceContextLines(
  cues: ExternalCopyCue[],
  index: number,
  radius: number,
): { before: string[]; after: string[] } {
  const current = cues[index];
  if (!current || radius <= 0) return { before: [], after: [] };
  const ordered = cues
    .map((cue, i) => ({ cue, i }))
    .sort((a, b) => a.cue.start - b.cue.start || a.i - b.i);
  const pos = ordered.findIndex((entry) => entry.i === index);
  if (pos < 0) return { before: [], after: [] };
  const clean = (items: Array<{ cue: ExternalCopyCue }>) =>
    items.map((entry) => entry.cue.text.trim()).filter(Boolean);
  return {
    before: clean(ordered.slice(Math.max(0, pos - radius), pos)),
    after: clean(ordered.slice(pos + 1, pos + 1 + radius)),
  };
}

/** 组装可直接粘贴到外部大模型的单句听写推测提示词。 */
export function buildExternalInferencePrompt(opts: ExternalInferencePromptOptions): string {
  const radius = clampExternalCopyContext(
    opts.contextRadius ?? DEFAULT_EXTERNAL_COPY_CONTEXT_CUES,
  );
  const targetLang = langDisplayName(opts.lang);
  const { before, after } = sliceContextLines(opts.cues, opts.index, radius);

  const a = String(opts.textA ?? opts.cues[opts.index]?.text ?? '').trim();
  const b = String(opts.textB ?? '').trim();
  const hint = String(opts.hint ?? '').trim();

  const currentLines: string[] = [];
  if (a || b) {
    currentLines.push(`当前识别（A 版）：${a || '（空 / 未识别）'}`);
    if (b) currentLines.push(`另一引擎（B 版）：${b}`);
  } else {
    currentLines.push('（空 / 未识别）');
  }

  const sections: string[] = [
    [
      `你正在帮我做${targetLang}音频字幕的听写推测与纠偏。`,
      '原 ASR 识别稿可能存在同音误听、漏字、严重幻听，甚至完全为空。',
      `请结合上下文语境与我提供的线索，先给出 1 个最推荐的${targetLang}原文，再按需补充 1–2 个可能备选及简短中文解释。`,
    ].join('\n'),
    `【上文（前 ${before.length} 句原文）】\n${before.length ? before.join('\n') : '（无上文）'}`,
    `>>>【待推测的当前句】<<<\n${currentLines.join('\n')}`,
    `【下文（后 ${after.length} 句原文）】\n${after.length ? after.join('\n') : '（无下文）'}`,
    `【我的线索 / 补充说明】\n${hint || '（未填线索，请结合上下语境直接推测）'}`,
  ];

  return sections.join('\n\n');
}
