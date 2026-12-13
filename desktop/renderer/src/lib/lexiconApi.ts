/**
 * 个人词库的请求/响应类型（2026-12-13 从 `api.ts` 抽出，红线 11）。
 *
 * `lib/api.ts` 顶在预算上，而词库这一域的类型这两轮一直在长（遇见次数、
 * 词族指针、复习调度）。抽出来之后 `api.ts` 只再导出 `LexiconCard` /
 * `LexiconPayload` 两个兼容名，新增字段一律写在这里。
 */

/** 一条例句：原文 + 译文 + 出处（`片名 00:12:34`）。 */
export interface LexiconExample {
  jp: string;
  zh: string;
  source: string;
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
  /** 复习掌握度 0–3（0 = 没记过）。 */
  mastery?: number;
  review_count?: number;
  next_review_at?: number;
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
}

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
