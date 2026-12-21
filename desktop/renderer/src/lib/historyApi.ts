/**
 * 里程碑存档与增强版历史跳转 API（复用 api.ts 的 req，不增加 api.ts 行数）。
 */
import { ApiError, req } from './api';
import type { CueSnapshot } from './cuesApi';

export type MilestoneKind = 'manual' | 'auto';

export interface MilestoneItem {
  id: string;
  title: string;
  kind: MilestoneKind;
  actor: 'user' | 'agent' | 'system';
  category: string;
  at: number;
  cue_count: number;
  summary: string;
  source_seq?: number;
}

export interface MilestoneListResponse {
  items: MilestoneItem[];
  count: number;
}

export interface MilestoneCreateResponse {
  item: MilestoneItem;
  count: number;
}

export interface MilestoneRestoreResponse extends CueSnapshot {
  restored_milestone: MilestoneItem;
}

export async function listMilestones(): Promise<MilestoneListResponse> {
  return req<MilestoneListResponse>('/api/cues/milestones');
}

export async function createMilestone(body: {
  title: string;
  kind?: MilestoneKind;
  category?: string;
  silent_timeline?: boolean;
}): Promise<MilestoneCreateResponse> {
  return req<MilestoneCreateResponse>('/api/cues/milestones', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function restoreMilestone(milestoneId: string): Promise<MilestoneRestoreResponse> {
  return req<MilestoneRestoreResponse>(
    `/api/cues/milestones/${encodeURIComponent(milestoneId)}/restore`,
    { method: 'POST' },
  );
}

export async function deleteMilestone(
  milestoneId: string,
): Promise<{ ok: boolean; deleted_id: string; count: number }> {
  return req<{ ok: boolean; deleted_id: string; count: number }>(
    `/api/cues/milestones/${encodeURIComponent(milestoneId)}`,
    { method: 'DELETE' },
  );
}

export async function jumpCueHistoryBySeq(
  seq: number,
): Promise<CueSnapshot & { label: string; index: number; seq: number }> {
  return req<CueSnapshot & { label: string; index: number; seq: number }>(
    '/api/cues/history/jump',
    {
      method: 'POST',
      body: JSON.stringify({ seq }),
    },
  );
}

export function isHistorySeqExpiredError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 404 || err.status === 409);
}
