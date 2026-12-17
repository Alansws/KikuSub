/**
 * 专名词表 v2 的接口与类型（2026-12-13 · Q1-S3）。
 *
 * 为什么单独一个文件：`lib/api.ts` 有行数预算（红线 11），而 v2 的
 * 发现 / 巡检 / 批量替换三个请求体 + 四个响应体形状加起来不小。
 * 这里只声明**形状**并复用 `api.ts` 的 `req()` 传输层——不另写一份 fetch，
 * 也不在渲染层自己算 digest / 校验（红线 2 同理）。
 */

import type {
  GlossaryApplyRequest,
  GlossaryDiscoverRequest,
  GlossaryEntityPayload,
  GlossaryRequest,
  GlossaryScanRequest,
} from './api.gen';
import { req } from './api';

export type { GlossaryEntityPayload };

/** 一张实体卡（后端读出来的形状：`id` 一定有，其余字段一定在）。 */
export interface GlossaryEntity {
  id: string;
  kind: 'person' | 'term' | 'place' | 'other';
  canonical: string;
  reading: string;
  target: string;
  aliases: string[];
  note: string;
  asr_hint: boolean;
}

/** v1 形状（CLI / 旧消费方还在用）。 */
export interface GlossaryEntry {
  src: string;
  dst: string;
  note: string;
}

export interface GlossaryListResponse {
  entities: GlossaryEntity[];
  /** 同一份数据的 `aliases → canonical` 视图（提示词法条口径）。 */
  legacy_entries: GlossaryEntry[];
  entries: GlossaryEntry[];
  count: number;
  scope: 'series' | 'media';
  group: string;
  media_path: string;
}

/** 冷启动发现的一条锚点。 */
export interface GlossaryAnchor {
  text: string;
  kind: 'person' | 'low_priority';
  reason: string;
  cue_index: number;
  start: number;
  line: string;
  alt_line: string;
  honorific: string;
  reading: string;
  suggested: GlossaryEntityPayload;
}

export interface GlossaryDiscoverResponse {
  anchors: GlossaryAnchor[];
  count: number;
  cues: number;
  alt_cues: number;
}

/** 巡检命中的一条（`exact` 可一键替换，`phonetic` 只供听审）。 */
export interface GlossaryHit {
  entity_id: string;
  canonical: string;
  target: string;
  cue_index: number;
  start: number;
  text: string;
  span: string;
  tier: 'exact' | 'phonetic' | 'dual';
  reason: string;
  similarity: number;
  alt_text: string;
}

export interface GlossaryScanResponse {
  exact: GlossaryHit[];
  phonetic: GlossaryHit[];
  summary: {
    cues: number;
    entities: number;
    exact: number;
    phonetic: number;
    candidates: number;
    ratio: number;
  };
  cues: { index: number; start: number; end: number; text: string }[];
  translations: string[];
}

export interface GlossaryApplyResponse {
  ok: boolean;
  detail?: string;
  label: string;
  replaced_source: number;
  replaced_target: number;
  touched: number[];
  unmatched: string[];
  cues: { start: number; end: number; text: string; id: string }[];
  count: number;
  can_undo: boolean;
}

export interface GlobalGlossaryResponse {
  entities: GlossaryEntity[];
  count: number;
  path: string;
  starter_count: number;
}

export interface GlobalPromoteResponse {
  added: number;
  updated: number;
  total: number;
  entities: GlossaryEntity[];
}

export interface GlobalMatchItem {
  entity: GlossaryEntity;
  hit_count: number;
  samples: string[];
}

export interface GlobalMatchResponse {
  matches: GlobalMatchItem[];
  count: number;
}

export interface GlossaryExtractPromptResponse {
  prompt: string;
  cue_count: number;
  truncated: boolean;
}

export interface GlossaryExtractCandidate {
  canonical: string;
  reading: string;
  target: string;
  aliases: string[];
  kind: GlossaryEntity['kind'];
  note: string;
  already_exists: boolean;
}

export interface GlossaryExtractResponse {
  candidates: GlossaryExtractCandidate[];
  count: number;
}

export const glossaryApi = {
  list: () => req<GlossaryListResponse>('/api/glossary'),
  save: (body: GlossaryRequest) =>
    req<GlossaryListResponse>('/api/glossary', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  discover: (body: GlossaryDiscoverRequest = {}) =>
    req<GlossaryDiscoverResponse>('/api/glossary/discover', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  scan: (body: GlossaryScanRequest = {}) =>
    req<GlossaryScanResponse>('/api/glossary/scan', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  apply: (body: GlossaryApplyRequest) =>
    req<GlossaryApplyResponse>('/api/glossary/apply', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  listGlobal: () => req<GlobalGlossaryResponse>('/api/glossary/global'),
  saveGlobal: (entities: GlossaryEntityPayload[], seedStarter = false) =>
    req<GlobalGlossaryResponse>('/api/glossary/global', {
      method: 'POST',
      body: JSON.stringify({ entities, seed_starter: seedStarter }),
    }),
  promoteToGlobal: (entities: GlossaryEntityPayload[]) =>
    req<GlobalPromoteResponse>('/api/glossary/global/promote', {
      method: 'POST',
      body: JSON.stringify({ entities }),
    }),
  matchGlobal: () =>
    req<GlobalMatchResponse>('/api/glossary/global/match', {
      method: 'POST',
      body: JSON.stringify({}),
    }),
  buildExtractPrompt: (maxChars = 18000) =>
    req<GlossaryExtractPromptResponse>('/api/glossary/extract-prompt', {
      method: 'POST',
      body: JSON.stringify({ max_chars: maxChars }),
    }),
  parseExtractReply: (rawText: string) =>
    req<GlossaryExtractResponse>('/api/glossary/extract-parse', {
      method: 'POST',
      body: JSON.stringify({ raw_text: rawText }),
    }),
  extractViaApi: (aiKey = '') =>
    req<GlossaryExtractResponse>('/api/glossary/extract', {
      method: 'POST',
      headers: aiKey ? { 'X-AI-Key': aiKey } : {},
      body: JSON.stringify({}),
    }),
};
