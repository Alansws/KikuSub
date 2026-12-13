/**
 * 收录面板「罗马音自动生成」的状态机（纯逻辑，`node --test` 直接加载）。
 *
 * 为什么单独一个模块（红线 11 + 用户实测）：旧实现用一个布尔 `romajiTouched`
 * 表示「用户手改过」，而**首次自动生成也会把 `draft.romaji` 填非空**，于是
 * `if (romajiTouched || draft.romaji.trim()) return` 在第一次生成之后就把整条
 * 自动补全钉死了——删掉词条重打、把「気持ちよく」改成「気持ちいい」都再也不刷新，
 * 必须关掉弹窗重开。三个具体后果（用户 2026-12-13 报障）：
 *
 * 1. 改词后罗马音还是上一个词的；
 * 2. 手动清空罗马音框也救不回来（清空那一刻同样被记为「用户改过」）；
 * 3. 日文 IME 敲出第一个假名时 `compositionstart` 期间的中间态就把锁抢走了。
 *
 * 正确的模型不是「有没有改过」，而是「**当前显示的值是不是系统自动写进去的**」：
 *
 * - 自动写入时把值记进 `lastAuto`；
 * - `romaji === lastAuto`（或为空）时，认为字段仍归系统管，词条一变就重算；
 * - 用户改成**别的非空值**才交出控制权（`manual = true`）；
 * - 用户把框**清空**等于「我还给系统」：`manual = false` 并立即重算。
 *
 * 这样既不会覆盖用户手写的 `karada（不读shintai）`，也不会再把自动值当成手写值。
 */

/** 一次「重算请求」：`debounce` 为真表示要等 150ms（带汉字走系统分词器）。 */
export interface RomajiPlan {
  /** 要不要重算；`false` 时调用方什么都不做。 */
  readonly compute: boolean;
  /** 重算前的防抖毫秒（纯假名 0，带汉字 150）。 */
  readonly debounce: number;
  /** 提交这次重算时的序号（回包按它丢弃过期结果）。 */
  readonly seq: number;
}

/** 面板上罗马音的自动生成状态。 */
export interface RomajiState {
  /** 上一次**系统自动**写进输入框的值（不是用户写的）。 */
  lastAuto: string;
  /** 用户是否已经把字段改成自己的值（`true` 时系统不再碰它）。 */
  manual: boolean;
  /** 纯假名本地立刻出（0ms），带汉字要等系统分词器（150ms）。 */
  debounce: number;
  /** 请求序号：防「先发后到」把新词的读音用旧回包覆盖。 */
  seq: number;
}

export const ROMAJI_DEBOUNCE_MS = 150;

/** 带汉字 / 混合文本要问系统分词器；纯假名在本地一步算完。 */
export const KANA_LOCAL_DEBOUNCE = 0;

export function createRomajiState(): RomajiState {
  return { lastAuto: '', manual: false, debounce: ROMAJI_DEBOUNCE_MS, seq: 0 };
}

/**
 * 词条变化后该不该重算罗马音。
 *
 * @param state  当前状态（会被就地更新 `seq`）
 * @param term   新的词条
 * @param romaji 输入框里当前显示的值
 * @param kanaOnly 这个词条是不是纯假名（决定要不要防抖）
 */
export function planRomajiForTerm(
  state: RomajiState,
  term: string,
  romaji: string,
  kanaOnly: boolean,
): RomajiPlan {
  const value = String(romaji ?? '').trim();
  const text = String(term ?? '').trim();
  const owned = !state.manual || !value || value === state.lastAuto;
  if (!text) {
    // 词条被删空：自动值跟着清空，手写值原样留着（用户可能正在重打）。
    state.lastAuto = '';
    if (!state.manual) {
      state.seq += 1;
      return { compute: false, debounce: 0, seq: state.seq };
    }
    return { compute: false, debounce: 0, seq: state.seq };
  }
  if (!owned) return { compute: false, debounce: 0, seq: state.seq };
  // 用户清空了框 = 明确要系统重新给（这条是旧实现最缺的一步）。
  if (!value) state.manual = false;
  state.debounce = kanaOnly ? KANA_LOCAL_DEBOUNCE : ROMAJI_DEBOUNCE_MS;
  state.seq += 1;
  return { compute: true, debounce: state.debounce, seq: state.seq };
}

/** 系统算完、真的写进输入框时调用：记住「这个值是自动的」。 */
export function acceptAutoRomaji(state: RomajiState, value: string): void {
  state.lastAuto = String(value ?? '').trim();
  // 自动值本身不等于「用户改过」：这正是旧实现把自己锁死的地方。
  state.manual = false;
}

/** 用户在罗马音框里手动输入。 */
export function applyManualRomaji(state: RomajiState, value: string): void {
  const text = String(value ?? '').trim();
  if (!text) {
    // 清空 = 交还给系统，下一次词条变化立刻重算。
    state.manual = false;
    state.lastAuto = '';
    return;
  }
  if (text === state.lastAuto) {
    // 手工敲回了自动值：仍视为系统管着，别把锁抢走。
    state.manual = false;
    return;
  }
  state.manual = true;
}

/** 这次回包还该不该写进输入框（序号过期 / 用户已接管 / 词条已变都算不该）。 */
export function shouldApplyRomaji(
  state: RomajiState,
  seq: number,
  term: string,
  currentTerm: string,
  romaji: string,
): boolean {
  if (seq !== state.seq) return false;
  if (String(term ?? '').trim() !== String(currentTerm ?? '').trim()) return false;
  const value = String(romaji ?? '').trim();
  return !state.manual && (!value || value === state.lastAuto);
}

/** 打开面板时预填词条：有词条、罗马音为空 → 立刻算一次（旧实现漏了这一步）。 */
export function shouldComputeOnOpen(term: string, romaji: string): boolean {
  return Boolean(String(term ?? '').trim()) && !String(romaji ?? '').trim();
}

/* ------------------------------------------------------------------ 重词预警 */

/** 已有的同词/近形命中（收录期 0ms 预警条用）。 */
export interface LexiconDuplicateHint {
  kind: 'exact' | 'near';
  /** 命中的那张卡的 id。 */
  id: string;
  term: string;
  /** 已遇见几次（≥2 时卡片上会显示 `×N` 角标）。 */
  encounters: number;
  /** 哪一侧更短（近形提示里用来决定「建议合并到谁」）。 */
  preferId: string;
}

/** 折叠键：NFKC + 片假名折平假名 + 小写（与后端 `_fold_key` 同口径的最小子集）。 */
export function foldTerm(text: string): string {
  return String(text ?? '')
    .normalize('NFKC')
    .trim()
    .toLowerCase()
    .replace(/[\u30a1-\u30f6]/g, (ch) => String.fromCharCode(ch.charCodeAt(0) - 0x60));
}

/**
 * 在**已加载的卡片**里找重词（0ms、纯本地，不打服务端）。
 *
 * 两种命中：
 * - `exact`：折叠后完全相同（`キンキン` 与 `きんきん` 算同一个词）；
 * - `near`：一个是另一个的前缀且长度差 ≤ 2（`ゆっくり` ↔ `ゆーっくり`、
 *   `くっぽり` ↔ `くっぽりと`）——这类不是重复，但值得在录入时提醒一句。
 */
export function findDuplicate(
  cards: { id: string; term: string; encounters?: number }[],
  term: string,
  excludeId = '',
): LexiconDuplicateHint | null {
  const needle = foldTerm(term);
  if (!needle) return null;
  const pool = (cards ?? []).filter((card) => card && card.id !== excludeId && card.term);
  for (const card of pool) {
    if (foldTerm(card.term) === needle) {
      return {
        kind: 'exact',
        id: card.id,
        term: card.term,
        encounters: Math.max(1, Number(card.encounters ?? 1)),
        preferId: card.id,
      };
    }
  }
  for (const card of pool) {
    const other = foldTerm(card.term);
    const shorter = other.length <= needle.length ? other : needle;
    const longer = other.length <= needle.length ? needle : other;
    if (longer.length - shorter.length > 2) continue;
    if (!longer.startsWith(shorter)) continue;
    const shorterId = other.length <= needle.length ? card.id : excludeId;
    return {
      kind: 'near',
      id: card.id,
      term: card.term,
      encounters: Math.max(1, Number(card.encounters ?? 1)),
      // 建议合并到更短/更标准那一条（用户实测偏好 `くっぽり` 而不是 `くっぽりと`）。
      preferId: shorterId || card.id,
    };
  }
  return null;
}

/** 预警条文案（一处生成，界面与单测共用）。 */
export function duplicateMessage(hint: LexiconDuplicateHint, term: string): string {
  const word = hint.term;
  if (hint.kind === 'exact') {
    const times = hint.encounters + 1;
    return `词库已有「${word}」（已遇见 ${hint.encounters} 次）— 保存将记为第 ${times} 次遇见并追加本句例句，不会覆盖旧记录`;
  }
  return `词库已有近形词「${word}」— 确认要作为独立词条保存，还是改回「${word}」？`;
}
