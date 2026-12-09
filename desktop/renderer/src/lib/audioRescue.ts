/**
 * 「音频急救」的纯计算层（无 runes、无 IO，可被 `node --test` 直接加载）。
 *
 * 与 Python 侧同一套口径的只有三件事，其余全部由服务端决定：
 *
 * 1. **候选顺序固定**（`L` / `R` / `M_lvl` / `M`）——不排序、不推荐。理由见
 *    `core/rescue/__init__.py`：S354 实测 CER 最优与耳朵最优不一致，程序推荐会
 *    制造第二个真源；
 * 2. **多条字幕的折叠规则**：「最多前 3 条 + …共 N 条」（方案 §4），让候选条在
 *    多句选区下不会把浮动条撑破；
 * 3. **采纳时写哪几条**：整轨候选的全部字幕，一条不少——不做「这轨的第 1 句配
 *    另轨的第 2 句」这种混搭。
 */

/** 一条候选字幕（原片绝对时间）。 */
export interface RescueCue {
  start: number;
  end: number;
  text: string;
}

/** 服务端给的一条候选轨。 */
export interface RescueCandidate {
  id: string;
  label: string;
  recipe: string;
  text: string;
  cues: RescueCue[];
  quality: {
    flag?: string;
    blank?: boolean;
    nonverbal?: boolean;
    repetitive?: boolean;
    sfx_moan_count?: number;
    cue_count?: number;
  };
  audio_url: string;
}

/** `job.result.rescue` 的完整形状。 */
export interface RescuePayload {
  kind: string;
  range: { start: number; end: number };
  elapsed: number;
  channels: number;
  candidates: RescueCandidate[];
  baseline: { text: string; audio_url: string };
}

/** 服务端固定顺序；这里的常量只用于校验 / 展示，不重新排序。 */
export const CANDIDATE_ORDER = ['L', 'R', 'M_lvl', 'M'] as const;

/** 候选条里一条文本最多显示几行（超出的折叠成「…共 N 条」）。 */
export const MAX_PREVIEW_LINES = 3;

/** 字母序号：候选条左侧的 A / B / C / D。 */
export function candidateLetter(index: number): string {
  return String.fromCharCode(65 + Math.max(0, Math.min(25, Math.floor(index))));
}

/**
 * 该轨要显示的行集合与折叠提示。
 *
 * `lines` 是真正渲染的前 `MAX_PREVIEW_LINES` 条；`more` 是还有几条没显示。
 * 空文本的条目跳过（服务端在采纳前会拒绝空字幕，但候选阶段允许整轨为空——
 * 那本身就是有用信息：「这条也不行」）。
 */
export function candidatePreview(
  candidate: Pick<RescueCandidate, 'cues' | 'text'>,
  maxLines = MAX_PREVIEW_LINES,
): { lines: string[]; more: number; empty: boolean } {
  const lines = (candidate.cues ?? [])
    .map((cue) => String(cue.text ?? '').trim())
    .filter((text) => text.length > 0);
  if (!lines.length) {
    const fallback = String(candidate.text ?? '').trim();
    if (!fallback) return { lines: [], more: 0, empty: true };
    return { lines: [fallback], more: 0, empty: false };
  }
  const shown = lines.slice(0, Math.max(1, maxLines));
  return { lines: shown, more: Math.max(0, lines.length - shown.length), empty: false };
}

/** 折叠提示文案；没有更多时返回空串（调用方据此不渲染那一行）。 */
export function candidateMoreLabel(more: number): string {
  return more > 0 ? `…共 ${more} 条` : '';
}

/** 质量标签 → 一句人话（放进候选条的次行）。空串 = 不显示。 */
export function qualityHint(candidate: RescueCandidate): string {
  const flag = String(candidate.quality?.flag ?? '');
  if (!flag || flag === 'empty' || flag === 'clean') return '';
  if (flag === 'noisy_sfx') return '听起来像喘息 / 拟声';
  if (flag === 'repetitive') return '有复读';
  if (flag === 'weak') return '字太少，可能是残句';
  return '';
}

/** 该轨能不能被采纳：一条都没转出来时按钮要禁用，而不是写一份空字幕。 */
export function canAdopt(candidate: RescueCandidate | null | undefined): boolean {
  if (!candidate) return false;
  return (candidate.cues ?? []).some((cue) => String(cue.text ?? '').trim().length > 0);
}

/**
 * 候选里是否有「明显不一样」的轨（供标题提示用）：
 * 四条全一样时告诉用户「四条都一样，这句到此为止」，这本身就是有用信息（方案 §10 风险 3）。
 */
export function allCandidatesIdentical(payload: RescuePayload | null | undefined): boolean {
  const texts = (payload?.candidates ?? [])
    .map((item) => normalizeText(item.text))
    .filter((text) => text.length > 0);
  if (texts.length < 2) return false;
  return texts.every((text) => text === texts[0]);
}

/** 归一化文本用于「是不是同一句话」的比较：只去空白，保留标点（标点差异用户能看见）。 */
export function normalizeText(text: unknown): string {
  return String(text ?? '')
    .replace(/\s+/g, '')
    .trim();
}

/**
 * 候选条的句号前缀：由**选区与现有字幕**算出来，不依赖转写任务的 `jobMeta`。
 *
 * 为什么不能读 `app.jobMeta`：急救走的是 `dry_run` 试探，没有「转写任务」这个
 * 上下文；`jobMeta` 可能是上一次整片转写留下的（甚至是 null）。读它会让标题
 * 时有时无——2026-12-09 无窗口截图里就只剩「音频急救候选（4 条）」。
 *
 * 规则（与界面上的「第 N 句」同一口径，1 基）：
 * - 选区只盖住一条 → `第 N 句`；
 * - 盖住多条 → `第 N–M 句`；
 * - 一条都对不上 → `选区`（不编造句号）。
 */
export function rescueLead(
  cues: Array<{ start: number; end: number }>,
  start: number,
  end: number,
): string {
  const hits: number[] = [];
  cues.forEach((cue, index) => {
    const overlap = Math.min(Number(cue.end), end) - Math.max(Number(cue.start), start);
    if (overlap > 0) hits.push(index + 1);
  });
  if (!hits.length) return '选区';
  const first = hits[0];
  const last = hits[hits.length - 1];
  return first === last ? `第 ${first} 句` : `第 ${first}–${last} 句`;
}

/** 候选条标题：`第 128 句 · 音频急救候选（4 条）`。 */
export function rescueTitle(lead: string, count: number): string {
  const head = String(lead ?? '').trim();
  const tail = `音频急救候选（${count} 条）`;
  return head ? `${head} · ${tail}` : tail;
}

/**
 * 采纳请求体：把整轨候选的全部字幕写进 `[start, end]`。
 *
 * 空文本条目必须过滤掉——服务端会 422 拒绝，而用户看到的是「点了没反应」。
 * 区间取**候选实际覆盖的**范围（而不是用户框选的范围）：多句选区时两者通常相同，
 * 但如果候选因为夹边少覆盖了半句，用候选自己的范围才不会把邻句一起换掉。
 */
export function adoptPayload(
  candidate: RescueCandidate,
  payload: RescuePayload,
  label?: string,
): { start: number; end: number; cues: RescueCue[]; label: string } {
  const cues = (candidate.cues ?? [])
    .map((cue) => ({
      start: Number(cue.start),
      end: Number(cue.end),
      text: String(cue.text ?? '').trim(),
    }))
    .filter((cue) => cue.text.length > 0 && cue.end > cue.start);
  const start = cues.length ? Math.min(...cues.map((cue) => cue.start)) : payload.range.start;
  const end = cues.length ? Math.max(...cues.map((cue) => cue.end)) : payload.range.end;
  return {
    start,
    end,
    cues,
    label: (label || '').trim() || `音频急救：采纳 ${candidate.id}`,
  };
}

/** `↑` / `↓` 在候选列表里环形移动（停在首尾也不回绕到空）。 */
export function stepCandidate(current: number, delta: number, count: number): number {
  if (count <= 0) return -1;
  const base = Number.isFinite(current) && current >= 0 ? Math.floor(current) : 0;
  const next = base + Math.sign(delta || 0);
  return ((next % count) + count) % count;
}

/**
 * 候选条打开期间的快捷键判定（纯函数，返回动作名或 `null`）。
 *
 * **为什么候选条的键要走全局分派**：候选条是浮层，用户焦点通常还在页面上
 * （body / 字幕表），按 Space 会被全局的「播放 / 暂停」先吃掉——候选条自己的
 * `keydown` 永远收不到。所以这套快捷键必须由 `App.svelte` 的 `onKey` 在**最前面**
 * 分派一次（见 `lib/audioRescue.svelte.ts` 的 `handleRescueKey`）。
 *
 * 只有候选条**打开**时这些键才改语义；关掉之后 Space 立刻回到播放。
 */
export type RescueKeyAction = 'next' | 'prev' | 'audition' | 'adopt' | 'close';

export function rescueShortcut(
  event: Pick<KeyboardEvent, 'key' | 'code' | 'metaKey' | 'ctrlKey' | 'altKey' | 'shiftKey' | 'isComposing'>,
  open: boolean,
): RescueKeyAction | null {
  if (!open) return null;
  // 输入法组合中不抢键（与 App.svelte 的同一条规矩）。
  if (event.isComposing) return null;
  // 带修饰键的一律放行：⌘Z / ⌘F / ⇧⌘B 这些不属于候选条。
  if (event.metaKey || event.ctrlKey || event.altKey) return null;
  if (event.key === 'Escape' || event.code === 'Escape') return 'close';
  if (event.key === 'ArrowDown') return 'next';
  if (event.key === 'ArrowUp') return 'prev';
  if (event.key === ' ' || event.code === 'Space') return 'audition';
  // Shift+Enter 也是采纳：与「⏎」同义，方便在部分键盘布局上使用。
  if (event.key === 'Enter') return 'adopt';
  return null;
}
