/**
 * 质检待核三源汇总（纯函数，零 runes / 零 `.svelte.ts` 依赖）。
 * 供 `Inspector.svelte` 与 `StatusBar.svelte` 共用，保证两处计数、色调与提示完全一致。
 */
import type { Cue } from './api';
import {
  timelineQaIssues,
  type GlossaryQaEntity,
  type TimelineQaPreset,
} from './timelineQa.ts';

export interface QaSummaryInput {
  qaPayload: Record<string, any> | null;
  reviewSourceKind?: string | null;
  handoffPending: number;
  garbleErrorCount?: number;
  cues: readonly Cue[];
  videoFps?: number;
  translations?: readonly string[];
  targetLang?: string;
  timelinePreset?: TimelineQaPreset;
  glossaryEntities?: readonly GlossaryQaEntity[];
  dismissedTimelineIds?: ReadonlySet<string>;
}

export interface QaSummary {
  qaDetached: boolean;
  qaPending: number;
  handoffPending: number;
  garbleErrors: number;
  timelineCount: number;
  timelineErrors: number;
  mustPending: number;
  totalBadge: number;
  badgeTone: 'danger' | 'warn' | undefined;
  title: string;
}

/**
 * 汇总听写补漏、人耳交接、时间轴物理体检与客观乱码阻断待核数。
 */
export function summarizeQaState(input: QaSummaryInput): QaSummary {
  const qaDetached =
    input.qaPayload?.detached === true ||
    (input.qaPayload === null && input.reviewSourceKind === 'import');
  const qaPending = qaDetached ? 0 : Number(input.qaPayload?.counts?.pending ?? 0);
  const dismissed = input.dismissedTimelineIds;
  const timelineActive = timelineQaIssues(input.cues as Cue[], {
    fps: input.videoFps,
    translations: input.translations,
    targetLang: input.targetLang,
    preset: input.timelinePreset,
    glossaryEntities: input.glossaryEntities,
  }).filter((it) => !dismissed?.has(it.id));
  const timelineCount = timelineActive.length;
  const timelineErrors = timelineActive.filter((it) => it.severity === 'error').length;
  const handoffPending = Math.max(0, Number(input.handoffPending) || 0);
  const garbleErrors = Math.max(0, Number(input.garbleErrorCount) || 0);
  const mustPending = qaPending + handoffPending + garbleErrors;
  const totalBadge = mustPending + timelineCount;
  const badgeTone: 'danger' | 'warn' | undefined =
    qaPending || garbleErrors
      ? 'danger'
      : handoffPending || timelineErrors
        ? 'warn'
        : undefined;
  const title =
    garbleErrors > 0
      ? `质检待核队列（乱码 ${garbleErrors} · 人耳交接 ${handoffPending} · 时间轴 ${timelineCount} · 听写补漏 ${qaPending}）`
      : `质检待核队列（人耳交接 ${handoffPending} · 时间轴 ${timelineCount} · 听写补漏 ${qaPending}）`;

  return {
    qaDetached,
    qaPending,
    handoffPending,
    garbleErrors,
    timelineCount,
    timelineErrors,
    mustPending,
    totalBadge,
    badgeTone,
    title,
  };
}
