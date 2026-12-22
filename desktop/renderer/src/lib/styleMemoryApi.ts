/**
 * 翻译风格记忆库的**类型与接口方法**（2026-12-13 从 `api.ts` 抽出，红线 11）。
 *
 * 抽出的理由和 `lexiconApi.ts` 一样：`lib/api.ts` 顶在预算上，而风格库这一域
 * 这两轮在长（分组强隔离 `inherit_default`、0-token 挖矿、批量迁移与去重）。
 * 新增字段一律写在这里，`api.ts` 只做再导出。
 *
 * `req` 由调用方注入（`api.ts` 的那个 `req` 带 token 与错误规范化），
 * 这样本模块零运行时依赖、可被 `node --test` 直接加载。
 */

/** `api.ts` 的 `req` 的最小形状（本模块自己声明，绝不反向 import `api.ts`：那会成环）。 */
export type StyleReq = <T>(path: string, init?: RequestInit) => Promise<T>;

export interface StylePreview {
  profile: string;
  count: number;
  pinned: number;
  dynamic: number;
  term_prefs: number;
  chars: number;
  items: { id: string; jp: string; pinned: boolean }[];
}

// ---- 翻译风格记忆库 --------------------------------------------------------

export interface StyleExample {
  id: string;
  profile: string;
  jp: string;
  bad_zh: string;
  good_zh: string;
  reason: string;
  terms: string[];
  pinned: boolean;
  source: string;
  used_count: number;
  created_at: number;
  updated_at: number;
}

export interface StyleProfile {
  id: string;
  name: string;
  description: string;
  max_inject: number;
  max_pinned: number;
  inherit_default?: boolean;
  banned_zh?: string[];
  forbid_mid_ellipsis?: boolean;
}

export interface StyleTermPref {
  id: string;
  profile: string;
  jp: string;
  prefer: string;
  avoid: string[];
  updated_at: number;
}

export interface StyleFilmMetric {
  media_key: string;
  media_name: string;
  profile: string;
  total_cues: number;
  ai_accepted_as_is: number;
  human_edited: number;
  pass_rate: number;
  recorded_at: number;
}

export interface StyleStats {
  examples: number;
  pinned: number;
  term_prefs: number;
  profiles: number;
  films: number;
  avg_pass_rate: number;
  recent_pass_rates: { media_name: string; pass_rate: number; recorded_at: number }[];
}

/** 撤销 / 重做状态（每个写接口都会附带）。 */
export interface StyleHistory {
  can_undo: boolean;
  can_redo: boolean;
  undo_label: string;
  redo_label: string;
}

export interface StyleMemoryPayload {
  version: number;
  active_profile: string;
  profiles: StyleProfile[];
  examples: StyleExample[];
  term_prefs: StyleTermPref[];
  film_metrics: StyleFilmMetric[];
  stats: StyleStats;
  history?: StyleHistory;
  sensitive: boolean;
  project_bound_profile?: string;
  project_bound_collection_name?: string;
}

export interface StyleCandidate {
  index: number;
  jp: string;
  bad_zh: string;
  good_zh: string;
  score: number;
}

export interface StyleCandidatesPayload {
  lang: string;
  /** 候选是按哪个分组去重的（空请求时后端回当前分组）。 */
  profile?: string;
  candidates: StyleCandidate[];
  total: number;
  with_ai: number;
  accepted: number;
  edited: number;
  pass_rate: number;
  media_key: string;
  media_name: string;
}

/** 把这些方法挂到 `api` 对象上（`api.ts` 里一行完成接线）。 */
export function styleMemoryApi(req: StyleReq) {
  return {
    styleMemory: () => req<StyleMemoryPayload>('/api/style-memory'),

    saveStyleExample: (card: Partial<StyleExample>) =>
      req<{ ok: boolean; action: 'created' | 'updated'; example: StyleExample | null; stats: StyleStats }>(
        '/api/style-memory/examples',
        { method: 'POST', body: JSON.stringify({ card }) },
      ),

    deleteStyleExample: (id: string) =>
      req<{ ok: boolean; deleted: string; stats: StyleStats }>(
        `/api/style-memory/examples/${encodeURIComponent(id)}`,
        { method: 'DELETE' },
      ),

    pinStyleExample: (id: string, pinned: boolean) =>
      req<{ ok: boolean; stats: StyleStats; count: number }>(
        `/api/style-memory/examples/${encodeURIComponent(id)}/pin`,
        { method: 'POST', body: JSON.stringify({ pinned }) },
      ),

    // 0-token 挖矿 / 批量迁移 / 去重（2026-12-13 / S-B5）。类型只写形状，避免再撑大本文件。
    styleMine: (body: { profile?: string }) =>
      req<{
        term_prefs: {
          jp: string;
          prefer: string;
          avoid: string[];
          support: number;
          example_ids: string[];
          requires_review: boolean;
        }[];
        punctuation: {
          total: number;
          bad_ellipsis: number;
          good_ellipsis: number;
          bad_ratio: number;
          good_ratio: number;
          removed_ratio: number;
          suggest_rule: boolean;
        };
        punctuation_rule: string;
        duplicates: {
          key: string;
          keep_id: string;
          remove_ids: string[];
          terms: string[];
          similarity: number;
        }[];
        suggested_pins: {
          id: string;
          jp: string;
          good_zh: string;
          bad_zh: string;
          reason: string;
          requires_review: boolean;
        }[];
        requires_review: boolean;
      }>('/api/style-memory/mine', { method: 'POST', body: JSON.stringify(body) }),

    batchMoveStyle: (body: { ids: string[]; profile: string; mode?: 'move' | 'copy' }) =>
      req<{
        ok: boolean;
        mode?: 'move' | 'copy';
        moved: number;
        copied?: number;
        skipped?: number;
        profile: string;
        stats: StyleStats;
        history: StyleHistory;
      }>('/api/style-memory/batch-move', {
        method: 'POST',
        body: JSON.stringify(body),
      }),

    /** 持久化「当前分组」偏好（不污染撤销栈）。 */
    setActiveStyleProfile: (profile: string) =>
      req<{ ok: boolean; active_profile: string }>('/api/style-memory/active-profile', {
        method: 'PUT',
        body: JSON.stringify({ profile }),
      }),

    /** 一次删除多条样本（一步撤销；前端批量条只发一次请求）。 */
    batchDeleteStyle: (body: { ids: string[] }) =>
      req<{ ok: boolean; deleted: number; stats: StyleStats; history: StyleHistory }>(
        '/api/style-memory/batch-delete',
        { method: 'POST', body: JSON.stringify(body) },
      ),

    /** 一次置顶 / 取消置顶多条样本（同样一步撤销）。 */
    batchPinStyle: (body: { ids: string[]; pinned: boolean }) =>
      req<{
        ok: boolean;
        pinned: boolean;
        count: number;
        stats: StyleStats;
        history: StyleHistory;
      }>('/api/style-memory/batch-pin', { method: 'POST', body: JSON.stringify(body) }),

    /** 撤销 / 重做一步风格库写操作（空栈后端回 409）。 */
    undoStyleMemory: () => req<StyleMemoryPayload & { undone: string }>('/api/style-memory/undo', {
      method: 'POST',
    }),
    redoStyleMemory: () => req<StyleMemoryPayload & { redone: string }>('/api/style-memory/redo', {
      method: 'POST',
    }),

    dedupeStyle: (body: { remove_ids: string[]; profile?: string }) =>
      req<{ ok: boolean; deleted: number }>('/api/style-memory/dedupe', {
        method: 'POST',
        body: JSON.stringify(body),
      }),

    styleDistillLocal: (body: { profile?: string; max_items?: number }) =>
      req<{
        ok: boolean;
        term_prefs: {
          jp: string;
          prefer: string;
          avoid: string[];
          requires_review: boolean;
        }[];
        rules: string[];
        requires_review: boolean;
        saved: boolean;
        sensitive: boolean;
      }>('/api/style-memory/distill-local', {
        method: 'POST',
        body: JSON.stringify(body),
      }),

    importStyleTriplets: (body: { text?: string; rows?: Record<string, unknown>[]; profile?: string }) =>
      req<{ imported: number; skipped: number; count: number; stats: StyleStats }>(
        '/api/style-memory/import',
        { method: 'POST', body: JSON.stringify(body) },
      ),

    saveStyleProfile: (body: {
      id?: string;
      name: string;
      description?: string;
      max_inject?: number;
      max_pinned?: number;
      inherit_default?: boolean;
      banned_zh?: string[];
      activate?: boolean;
    }) =>
      req<{
        ok: boolean;
        profiles: StyleProfile[];
        stats: StyleStats;
        /** 实际落库的那一条（同名分组被后端幂等复用时，它不是 `profiles[-1]`）。 */
        profile?: StyleProfile;
        active_profile?: string;
        history?: StyleHistory;
      }>('/api/style-memory/profiles', {
        method: 'POST',
        body: JSON.stringify(body),
      }),

    deleteStyleProfile: (id: string) =>
      req<{ ok: boolean; profiles: StyleProfile[]; stats: StyleStats }>(
        `/api/style-memory/profiles/${encodeURIComponent(id)}`,
        { method: 'DELETE' },
      ),

    saveStyleTermPref: (body: { id?: string; profile?: string; jp: string; prefer: string; avoid?: string[] }) =>
      req<{ ok: boolean; term_prefs: StyleTermPref[]; stats: StyleStats; item?: StyleTermPref; history?: StyleHistory }>(
        '/api/style-memory/term-prefs',
        { method: 'POST', body: JSON.stringify(body) },
      ),

    deleteStyleTermPref: (id: string) =>
      req<{ ok: boolean; term_prefs: StyleTermPref[]; stats: StyleStats; history?: StyleHistory }>(
        `/api/style-memory/term-prefs/${encodeURIComponent(id)}`,
        { method: 'DELETE' },
      ),

    /**
     * 收割候选（2026-12-14 / T3）。
     *
     * `profile` 决定「按哪个分组的已有样本去重」，`maxItems = 0` 表示**不截断**
     * （收割抽屉要本片全部差异句；旧实现固定 60 条，长片永远收不全）。
     */
    styleCandidates: (lang?: string, profile?: string, maxItems = 0) => {
      const params = new URLSearchParams();
      if (lang) params.set('lang', lang);
      if (profile) params.set('profile', profile);
      params.set('max_items', String(Math.max(0, Math.trunc(maxItems))));
      return req<StyleCandidatesPayload>(`/api/style-memory/candidates?${params.toString()}`);
    },

    stylePreviewMatch: (body: { profile?: string; from_index?: number; to_index?: number }) =>
      req<{ preview: StylePreview; block: string }>('/api/style-memory/preview-match', {
        method: 'POST',
        body: JSON.stringify(body),
      }),

    styleDistillPrompt: (body: {
      profile?: string;
      base_prompt?: string;
      template_id?: string;
      /** 是否把 `default`（通用默认）分组的样本一起打包（默认 false）。 */
      include_default?: boolean;
      /** 是否附上作为 V1 基准的翻译提示词全文（默认 true）。 */
      include_base_prompt?: boolean;
    }) =>
      req<{
        prompt: string;
        count: number;
        profile: string;
        /** 分组显示名（`profile` 是 id）。 */
        profile_name?: string;
        /** 本次打包进去的词偏好条数（前端据此显示「一条不丢」）。 */
        term_pref_count?: number;
        base_prompt_used?: boolean;
        template_id?: string;
        template_name?: string;
      }>('/api/style-memory/distill-prompt', {
        method: 'POST',
        body: JSON.stringify(body),
      }),

    styleFilmMetrics: (body: {
      media_key?: string;
      media_name?: string;
      profile?: string;
      total_cues: number;
      ai_accepted_as_is: number;
    }) =>
      req<{ ok: boolean; stats: StyleStats }>('/api/style-memory/film-metrics', {
        method: 'POST',
        body: JSON.stringify(body),
      }),

    exportStyleMemory: (body: { format: 'json' | 'tsv' | 'md'; out: string }) => {
      const params = new URLSearchParams({ format: body.format, out: body.out });
      return req<{ path: string; format: string; count: number; bytes: number }>(
        `/api/style-memory/export?${params.toString()}`,
      );
    },

  };
}
