/**
 * 右侧检查器「自适应密度」与「唯一 primary 主按钮」纯逻辑裁决（议题二 · D2 / D6）。
 *
 * 零 Svelte 依赖、零运行时相对导入，可直接被 `node --test` 单测。
 * `ReviewAssistant`、`SecondOpinionCard`、`ArbitrationCard` 与 `CuePane` 共用同一份规则：
 * - 普通干净句 / 两版一致句默认收成紧凑单行条，不占满下半区；
 * - 只有真有 B 版分歧 / AI 判定结果 / 运行中 / 用户手动展开时才摊开详情；
 * - 全检查器任意时刻最多亮起 1 颗 `variant="primary"` 实心蓝主按钮。
 */

export type AssistantMode = 'running' | 'full' | 'diff' | 'match' | 'compact';

export interface AssistantModeInput {
  bRunning: boolean;
  arbRunning: boolean;
  hasB: boolean;
  diffEqual: boolean;
  hasArbResult: boolean;
  hasArbError: boolean;
  arbThreadStale: boolean;
  /** 用户在「一致」或「紧凑」态下显式点击了展开。 */
  manualExpand?: boolean;
}

/**
 * 计算「复核与判定」卡的自适应显示模式。
 *
 * 优先级：
 * 1. `running`：任一异步请求在跑（强制展开，防止错过进度）；
 * 2. `full`：有 AI 判定结果 / 错误 / 对话已过期；
 * 3. `diff`：有 B 版且与当前稿存在差异（或用户在 `match` 态点了展开）；
 * 4. `match`：有 B 版且两版完全一致；
 * 5. `compact`：其余情况（无 B、无 AI 结果，或 B 失败）。
 */
export function resolveAssistantMode(input: AssistantModeInput): AssistantMode {
  if (input.bRunning || input.arbRunning) return 'running';
  if (input.hasArbResult || input.hasArbError || input.arbThreadStale) return 'full';
  if (input.hasB && !input.diffEqual) return 'diff';
  if (input.hasB && input.diffEqual) {
    return input.manualExpand ? 'diff' : 'match';
  }
  return 'compact';
}

export type PrimaryAction = 'save' | 'adopt-ai' | 'adopt-b' | 'none';

export interface PrimaryActionInput {
  isDirty: boolean;
  canAdoptAi: boolean;
  hasAdoptableB: boolean;
}

/**
 * 全检查器唯一 `primary` 主按钮裁决链：
 * `编辑未保存（保存 ⌘↵）` > `可采纳的 AI 结论（采用 AI 版）` > `非空且不同的 B 版（采用 B 版）` > `无`。
 */
export function resolvePrimaryAction(input: PrimaryActionInput): PrimaryAction {
  if (input.isDirty) return 'save';
  if (input.canAdoptAi) return 'adopt-ai';
  if (input.hasAdoptableB) return 'adopt-b';
  return 'none';
}

/**
 * 疑难句内联备注条的短标与语义色调。
 * - `reviewed`：Agent 已复核 → 绿色
 * - `needs_human`：需人工拍板 → 红色
 * - `open`：待回听（仅在有备注时展示横条）→ 琥珀色
 */
export function flagBannerMeta(
  status: 'open' | 'reviewed' | 'needs_human',
  note: string,
  agentNote: string,
): { show: boolean; tone: 'ok' | 'warn' | 'bad'; label: string; text: string; actionLabel: string } {
  const cleanNote = String(note || '').trim();
  const cleanAgent = String(agentNote || '').trim();
  const summary = cleanAgent || cleanNote;
  if (status === 'reviewed') {
    return {
      show: true,
      tone: 'ok',
      label: 'Agent 已复核',
      text: summary || '已给出复核结论，点右侧可验收取消',
      actionLabel: '验收取消',
    };
  }
  if (status === 'needs_human') {
    return {
      show: true,
      tone: 'bad',
      label: '需人工拍板',
      text: summary || 'Agent 标记需要你亲耳听辨',
      actionLabel: '取消标记',
    };
  }
  if (summary) {
    return {
      show: true,
      tone: 'warn',
      label: '待回听',
      text: summary,
      actionLabel: '取消标记',
    };
  }
  return { show: false, tone: 'warn', label: '待回听', text: '', actionLabel: '取消标记' };
}
