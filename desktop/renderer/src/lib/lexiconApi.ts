/**
 * 个人词库的请求/响应类型（2026-12-13 从 `api.ts` 抽出，红线 11）。
 *
 * `lib/api.ts` 顶在预算上，而词库这一域的类型这两轮一直在长（遇见次数、
 * 词族指针、复习调度）。抽出来之后 `api.ts` 只再导出 `LexiconCard` /
 * `LexiconPayload` 两个兼容名，新增字段一律写在这里。
 */

import type { AnkiPushRequest, AnkiPushResponse, AnkiStatusResponse } from './api.gen';

export type { AnkiPushRequest, AnkiPushResponse, AnkiStatusResponse };

/** 一次匹配命中的一条（`match` 接口的返回项）。 */
export interface LexiconMatchItem {
  id: string;
  term: string;
  matched: string;
  kind: LexiconCard['kind'];
  count: number;
  /** sensitive 模式下服务端会去掉这个字段。 */
  preferred_zh?: string;
}

/** 一条例句：原文 + 译文 + 出处（`片名 00:12:34`）；后几个字段为 P0 增量。 */
export interface LexiconExample {
  jp: string;
  zh: string;
  source: string;
  seen_at?: number;
  cue_start?: number;
  cue_end?: number;
  audio_clip?: string;
}

/**
 * 一张词卡。
 *
 * 主流程只认 `term` / `romaji` / `meaning`（2026-12-11 的三要素口径）；
 * 其余字段都是**兼容或可选增强**，老 `lexicon.json` 里没有也照样能读。
 */
export interface LexiconCard {
  id: string;
  /** 正确写法。 */
  term: string;
  /** 假名；空时由后端用罗马音自动补。 */
  reading: string;
  romaji: string;
  meaning: string;
  /** 惯用译法（「提示」不是「法条」，与本片词表的 dst 不是一回事）。 */
  preferred_zh: string;
  /** 错写形态数组；匹配时每一项都做假名折叠。 */
  wrong_forms: string[];
  kind: 'mishearing' | 'chunk' | 'term';
  tags: string[];
  examples: LexiconExample[];
  note: string;
  created_at: number;
  updated_at: number;
  /** 速查 / 匹配命中次数（只在内存累加，随下一次真实写盘合并）。 */
  hits: number;
  /** 遇见过几次（2026-12-13；老卡回落 `max(1, examples.length)`）。 */
  encounters?: number;
  /** 最近一次遇见（老卡回落 `updated_at`）。 */
  last_seen_at?: number;
  /** 衍生词块的母卡 id；空串 = 独立词条。 */
  parent_id?: string;
  /** 横向近形关联（`ゆっくり ↔ ゆーっくり`）。 */
  related_ids?: string[];
  /** 可选自由关系备注（对方 cardId → 自定义说明文本，最多 80 字）。 */
  relation_notes?: Record<string, string>;
  /** 复习掌握度 0–3（0 = 没记过）。 */
  mastery?: number;
  review_count?: number;
  next_review_at?: number;
  /** 自适应 SRS（2026-12-15；老卡由 mastery 折算）。 */
  stability_days?: number;
  difficulty?: number;
  lapses?: number;
  last_review_at?: number;
  /** 评分响应附带的四档间隔文案。 */
  preview?: Record<string, string>;
  /** 落盘动作说明（只出现在保存响应里，不写进词典文件）。 */
  action?: 'created' | 'updated' | 'encountered';
  /** 这次追加了几条例句（`action === 'encountered'` 时有意义）。 */
  added_examples?: number;
}

/** 词库统计（页头统计条与 `GET /api/lexicon` 共用一份口径）。 */
export interface LexiconStats {
  total: number;
  with_meaning: number;
  missing_meaning: number;
  added_7d: number;
  added_30d: number;
  sources_count: number;
  top_sources: { source: string; count: number }[];
  /** 全库累计遇见次数（2026-12-13）。 */
  encounters_total?: number;
  /** 遇见 ≥2 次的词条数。 */
  repeated?: number;
}

export interface LexiconPayload {
  cards: LexiconCard[];
  count: number;
  stats?: LexiconStats;
  fillers: { extra: string[]; muted: string[] };
  limits: { max_cards: number; max_prompt_hits: number; min_match_len: number };
  sensitive: boolean;
  redacted: boolean;
  history?: LexiconHistory;
}

/** 个人词库独立撤销栈的状态。 */
export interface LexiconHistory {
  can_undo: boolean;
  can_redo: boolean;
  undo_label: string;
  redo_label: string;
}

/** 重复遇见时的释义合并策略（仅作为请求动作参数，不落盘）。 */
export type LexiconMeaningMode = 'keep' | 'append' | 'replace';

/** 保存一张卡的响应（`card` 里带 `action` / `added_examples`）。 */
export interface LexiconSaveResult {
  ok: boolean;
  card: LexiconCard;
  count: number;
}

/** 词族的只读聚合（列表页「衍生 N」角标与折叠视图用）。 */
export interface LexiconFamily {
  parent_id: string;
  children: string[];
  related: string[];
}

/** 近形重复候选（纯本地比对，不联网）。 */
export interface LexiconNearForm {
  left_id: string;
  left_term: string;
  right_id: string;
  right_term: string;
  similarity: number;
  /** true = 前缀关系（派生），建议设为关联词而不是合并。 */
  prefix: boolean;
}

/**
 * 个人词库的接口方法（`req` 由 `api.ts` 注入）。
 *
 * 与 `styleMemoryApi.ts` 同一形状：`api.ts` 用 `...lexiconApi(req)` 展开，
 * 本模块自己声明 `req` 的最小类型（反向 import `api.ts` 会成环）。
 */
export type LexiconReq = <T>(path: string, init?: RequestInit) => Promise<T>;

export function lexiconApi(req: LexiconReq) {
  return {
    /** 全量卡片（≤5000，不分页）+ 句首词表两段 + 位置上限。 */
    lexicon: () => req<LexiconPayload>('/api/lexicon'),

    /** 个人词库独立 50 步撤销 / 重做（Q0-4）。 */
    undoLexicon: () => req<{ ok: boolean; label: string; history: LexiconHistory }>('/api/lexicon/undo', { method: 'POST' }),
    redoLexicon: () => req<{ ok: boolean; label: string; history: LexiconHistory }>('/api/lexicon/redo', { method: 'POST' }),

    /** 原子合并（例句 / 遇见 / 释义 / 标签 / 子卡 / 关联全部迁移，一步撤销）。 */
    mergeLexicon: (keep_id: string, drop_id: string) =>
      req<{ ok: boolean; card: LexiconCard; count: number; history?: LexiconHistory }>('/api/lexicon/merge', {
        method: 'POST',
        body: JSON.stringify({ keep_id, drop_id }),
      }),

    batchDeleteLexicon: (ids: string[]) =>
      req<{ ok: boolean; deleted: string[]; count: number; history?: LexiconHistory }>('/api/lexicon/batch-delete', {
        method: 'POST',
        body: JSON.stringify({ ids }),
      }),

    batchTagLexicon: (body: { ids: string[]; add_tags?: string[]; remove_tags?: string[] }) =>
      req<{ ok: boolean; changed: string[]; count: number; history?: LexiconHistory }>('/api/lexicon/batch-tag', {
        method: 'POST',
        body: JSON.stringify(body),
      }),

    /** 标签重命名 / 合并（目标已存在即自动合并去重）与全局删除：单次落盘 + 一步撤销。 */
    renameLexiconTag: (old_tag: string, new_tag: string) =>
      req<{ ok: boolean; changed: string[]; count: number; history?: LexiconHistory }>(
        '/api/lexicon/tags/rename',
        { method: 'POST', body: JSON.stringify({ old_tag, new_tag }) },
      ),

    deleteLexiconTag: (tag: string) =>
      req<{ ok: boolean; changed: string[]; count: number; history?: LexiconHistory }>(
        '/api/lexicon/tags/delete',
        { method: 'POST', body: JSON.stringify({ tag }) },
      ),

    migrateBracketTags: () =>
      req<{ ok: boolean; changed: string[]; count: number; history?: LexiconHistory }>(
        '/api/lexicon/migrate-bracket-tags',
        { method: 'POST' },
      ),

    /** 新增或按 `id` / 同 `term` 更新一张卡（`reading` 空时后端用罗马音自动补）。 */
    saveLexiconCard: (card: Partial<LexiconCard> & { meaning_mode?: LexiconMeaningMode }) =>
      req<{ ok: boolean; card: LexiconCard; count: number }>('/api/lexicon/cards', {
        method: 'POST',
        body: JSON.stringify({ card }),
      }),

    /** 批量 upsert（走一次读写；返回张数，不回卡片）。 */
    saveLexiconCards: (cards: Partial<LexiconCard>[]) =>
      req<{ ok: boolean; count: number; written: number }>('/api/lexicon/cards', {
        method: 'POST',
        body: JSON.stringify({ cards }),
      }),

    deleteLexiconCard: (id: string) =>
      req<{ ok: boolean; deleted: string; count: number; history?: LexiconHistory }>(
        `/api/lexicon/cards/${encodeURIComponent(id)}`,
        { method: 'DELETE' },
      ),

    /**
     * 导入：`payload`（JSON 数组 / `{cards}`）或 `text`（Tab 分隔纯文本）。
     *
     * `mode` 两档：`merge`（界面默认，并入现有词库）/ `replace`（整表替换，恢复备份）。
     */
    importLexicon: (body: {
      payload?: unknown;
      text?: string;
      mode?: 'merge' | 'replace';
    }) =>
      req<{ imported: number; skipped: number; count: number; mode: string }>('/api/lexicon/import', {
        method: 'POST',
        body: JSON.stringify(body),
      }),

    /**
     * 导出到**文件**：响应里只有路径 / 条数 / 字节数，没有词条正文。
     * `out` 必须是绝对路径（原生保存对话框给的那个）。
     */
    exportLexiconPost: (body: {
      format: string;
      out: string;
      card_ids?: string[] | null;
      html_theme?: 'washi' | 'midnight' | 'studio';
      embed_audio?: boolean;
    }) =>
      req<{
        path: string;
        format: string;
        count: number;
        bytes: number;
        audio_count?: number;
        audio_missing?: number;
        theme?: string;
        sensitive: boolean;
        redacted: boolean;
      }>('/api/lexicon/export', { method: 'POST', body: JSON.stringify(body) }),

    exportLexicon: (body: { format: 'json' | 'csv' | 'md'; out: string }) => {
      const params = new URLSearchParams({ format: body.format, out: body.out });
      return req<{
        path: string;
        format: string;
        count: number;
        bytes: number;
        sensitive: boolean;
        redacted: boolean;
      }>(`/api/lexicon/export?${params.toString()}`);
    },

    /** 人用的搜索（多字段子串、长尾）：规则只在 `core/lexicon.py`。 */
    searchLexicon: (body: {
      query: string;
      kind?: string;
      tags?: string[];
      limit?: number;
      sort?: 'updated_desc' | 'created_desc' | 'romaji_asc' | 'missing_meaning_first';
    }) =>
      req<{ items: LexiconCard[]; total: number; query: string; sort?: string }>(
        '/api/lexicon/search',
        { method: 'POST', body: JSON.stringify(body) },
      ),

    /** 词条 → 罗马音（纯本地、无状态、不写盘；带汉字走 macOS 系统分词器）。 */
    /** 近形重复候选体检（`くっぽり` vs `くっぽりと`）。 */
    lexiconNearForms: (body: { limit?: number }) =>
      req<{
        items: LexiconNearForm[];
        count: number;
        profile: string;
        sensitive: boolean;
        redacted: boolean;
      }>('/api/lexicon/near-forms', { method: 'POST', body: JSON.stringify(body) }),

    lexiconRomaji: (term: string) =>
      req<{ term: string; romaji: string; source: string }>('/api/lexicon/romaji', {
        method: 'POST',
        body: JSON.stringify({ term }),
      }),

    /** 一键补齐历史词条的空白罗马音（只补空字段）。 */
    lexiconBackfillRomaji: () =>
      req<{ ok: boolean; updated: number; total: number; missing: number }>(
        '/api/lexicon/backfill-romaji',
        { method: 'POST' },
      ),

    /**
     * AI 补全：给一个词条，回建议的读音 / 罗马音 / 释义（**只回建议，不落盘**）。
     *
     * 三条口径：①敏感模式下服务端只许发往本机回环地址，云端会被 422 `remote_blocked`
     * 挡在发请求之前；②失败回 `{code, message}` 的结构化 detail，界面按 `code` 给
     * 文案；③返回里的 `saved` 恒为 false —— 填进表单等用户核对。
     */
    autofillLexicon: (body: { term: string; example_jp?: string; kind?: string; key?: string }) =>
      req<{
        ok: boolean;
        reading: string;
        romaji: string;
        meaning: string;
        term: string;
        sensitive: boolean;
        saved: boolean;
      }>('/api/lexicon/autofill', {
        method: 'POST',
        body: JSON.stringify({ term: body.term, example_jp: body.example_jp ?? '', kind: body.kind ?? 'mishearing' }),
        headers: body.key ? { 'X-AI-Key': body.key } : {},
      }),

    /** 词族发现 / 关系 / 忽略（P2）。 */
    lexiconFamilySuggestions: () =>
      req<{
        ok: boolean;
        clusters: LexiconFamilyCluster[];
        pairs: LexiconFamilySuggestion[];
        count: number;
        sensitive: boolean;
      }>('/api/lexicon/family-suggestions', { method: 'POST' }),

    lexiconFamilyTree: () =>
      req<{ ok: boolean; roots: LexiconFamilyRoot[]; ungrouped: string[] }>(
        '/api/lexicon/family-tree',
      ),

    lexiconFamilyLink: (body: {
      action: string;
      a_id?: string;
      b_id?: string;
      parent_id?: string;
      child_ids?: string[];
      note?: string;
    }) =>
      req<{ ok: boolean; cards?: LexiconCard[]; history?: LexiconHistory }>(
        '/api/lexicon/family-link',
        { method: 'POST', body: JSON.stringify(body) },
      ),

    lexiconFamilyIgnore: (left_id: string, right_id: string) =>
      req<{ ok: boolean; history?: LexiconHistory }>('/api/lexicon/family-ignore', {
        method: 'POST',
        body: JSON.stringify({ left_id, right_id }),
      }),

    lexiconFamilyIgnoreAll: () =>
      req<{ ok: boolean; ignored: number; history?: LexiconHistory }>(
        '/api/lexicon/family-ignore-all',
        { method: 'POST' },
      ),

    /** 复习队列 / 评分 / 撤回（P3）。 */
    lexiconReviewQueue: (body: {
      scope?: string;
      limit?: number;
      tag?: string;
      source?: string;
      family_id?: string;
    }) =>
      req<{
        ok: boolean;
        items: (LexiconCard & { preview?: Record<string, string>; srs?: Record<string, unknown> })[];
        count: number;
        scope: string;
        due_count: number;
        history?: LexiconHistory;
      }>('/api/lexicon/review/queue', { method: 'POST', body: JSON.stringify(body) }),

    lexiconReviewGrade: (body: { card_id: string; grade: 1 | 2 | 3 | 4; previous_state?: unknown }) =>
      req<{
        ok: boolean;
        card: LexiconCard;
        stats: LexiconStats;
        history?: LexiconHistory;
      }>('/api/lexicon/review/grade', { method: 'POST', body: JSON.stringify(body) }),

    lexiconReviewRestore: (body: { card_id: string; previous_state: Record<string, unknown> }) =>
      req<{ ok: boolean; card: LexiconCard; history?: LexiconHistory }>(
        '/api/lexicon/review/restore',
        { method: 'POST', body: JSON.stringify(body) },
      ),

    /** 裁剪当前句的原片原声切片（P4）：只回文件名，不返回音频正文。 */
    captureLexiconClip: (body: { card_id?: string; start: number; end: number }) =>
      req<{ ok: boolean; audio_clip: string; start: number; end: number; duration: number; bytes: number }>(
        '/api/lexicon/capture-clip',
        { method: 'POST', body: JSON.stringify(body) },
      ),

    lexiconAudioStats: () =>
      req<{ ok: boolean; clips: number; total_bytes: number; referenced: number; orphans: number }>(
        '/api/lexicon/audio-stats',
      ),

    sweepLexiconAudio: () =>
      req<{ ok: boolean; marked: number; removed: number; kept: number; clips: number; total_bytes: number; referenced: number; orphans: number }>(
        '/api/lexicon/audio-sweep',
        { method: 'POST' },
      ),

    /** 导入离线 HTML 复习进度（P5）：传原生对话框拾取的 JSON 路径。 */
    importLexiconProgress: (body: { path?: string; records?: Record<string, unknown>[] }) =>
      req<{ ok: boolean; matched: number; updated: number; skipped: number; history?: LexiconHistory }>(
        '/api/lexicon/review/import-progress',
        { method: 'POST', body: JSON.stringify(body) },
      ),

    /** 按当前批次字幕预匹配（只认 `term` 与 `wrong_forms`）。 */
    matchLexicon: (body: { texts: string[]; limit?: number }) =>
      req<{ items: LexiconMatchItem[]; count: number; total: number; sensitive?: boolean }>(
        '/api/lexicon/match',
        { method: 'POST', body: JSON.stringify(body) },
      ),

    /** 探测本机 AnkiConnect 连通性与牌组/模板列表。 */
    ankiStatus: (url?: string) =>
      req<AnkiStatusResponse>(
        url ? `/api/anki/status?url=${encodeURIComponent(url)}` : '/api/anki/status',
      ),

    /** 将词库卡片推送到本机 AnkiConnect。 */
    ankiPush: (body: AnkiPushRequest) =>
      req<AnkiPushResponse>('/api/anki/push', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
  };
}


/** 词族建议（含聚合簇）。 */
export interface LexiconFamilySuggestion {
  kind: string;
  parent_id: string;
  parent_term: string;
  child_id: string;
  child_term: string;
  score: number;
  action: string;
  reason: string;
  key: string;
}

export interface LexiconFamilyCluster {
  parent_id: string;
  parent_term: string;
  kind: string;
  children: LexiconFamilySuggestion[];
  score: number;
}

export interface LexiconFamilyRoot {
  id: string;
  term: string;
  romaji: string;
  meaning: string;
  encounters: number;
  children: {
    id: string;
    term: string;
    romaji: string;
    meaning: string;
    encounters: number;
    related?: { id: string; term: string; romaji: string; note?: string }[];
  }[];
  related: { id: string; term: string; romaji: string; note?: string }[];
}

/** 词族新建类型：按需要扩展（P2）。 */
export type FamilyScope = 'all' | 'due' | 'repeated' | 'source' | 'family' | 'tag' | 'unmastered';
