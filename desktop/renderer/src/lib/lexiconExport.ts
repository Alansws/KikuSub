/**
 * 个人词库导出范围计算、HTML 体积估算与离线进度 JSON 校验（P5，纯函数，零 runes）。
 *
 * 与 `core/lexicon_html_export.py` 口径一致；`node --test` 可直接执行。
 */
import { filmNames } from './filmName.ts';
import { isDue } from './lexiconSrs.ts';
import type { LexiconCard } from './lexiconApi';

export type ExportScope = 'all' | 'filtered' | 'selected' | 'due' | 'film' | 'family';
export type ExportFormat = 'html' | 'anki_tsv' | 'json' | 'csv' | 'md';
export type HtmlTheme = 'washi' | 'midnight' | 'studio';

/** 超过 20 MB 时在导出弹窗提示可关闭「内嵌原声」以防手机浏览器加载慢。 */
export const HTML_SIZE_WARN_BYTES = 20 * 1024 * 1024;
export const SYNC_KIND = 'kikusub_review_sync';

export interface ExportScopeInput {
  scope: ExportScope;
  filteredIds: string[];
  selectedIds: string[];
  film?: string;
  familyId?: string;
  now?: number;
}

/** 收集一个词族根卡下的全部卡 id（母卡 + 递归子卡 + 横向关联，防环去重）。 */
export function collectFamilyIds(cards: LexiconCard[], rootId: string): string[] {
  const target = String(rootId || '').trim();
  if (!target) return [];
  const byId = new Map(cards.map((card) => [card.id, card]));
  const root = byId.get(target);
  if (!root) return [];

  const children = new Map<string, string[]>();
  for (const card of cards) {
    const parent = String(card.parent_id ?? '').trim();
    if (parent && parent !== card.id && byId.has(parent)) {
      (children.get(parent) ?? children.set(parent, []).get(parent)!).push(card.id);
    }
  }

  const seen = new Set<string>();
  const out: string[] = [];
  const visit = (id: string) => {
    if (seen.has(id) || !byId.has(id)) return;
    seen.add(id);
    out.push(id);
    for (const childId of children.get(id) ?? []) visit(childId);
  };

  visit(root.id);
  for (const relId of root.related_ids ?? []) visit(relId);
  return out;
}

/** 根据导出范围算出要传给 `/api/lexicon/export` 的 `card_ids`（`null` 表示全量）。 */
export function resolveExportCardIds(cards: LexiconCard[], input: ExportScopeInput): string[] | null {
  switch (input.scope) {
    case 'all':
      return null;
    case 'filtered':
      return [...input.filteredIds];
    case 'selected':
      return [...input.selectedIds];
    case 'due': {
      const now = input.now ?? Date.now() / 1000;
      return cards.filter((card) => isDue(card, now)).map((card) => card.id);
    }
    case 'film': {
      const film = String(input.film ?? '').trim();
      if (!film) return [];
      return cards
        .filter((card) => filmNames((card.examples ?? []).map((ex) => ex?.source)).includes(film))
        .map((card) => card.id);
    }
    case 'family':
      return collectFamilyIds(cards, input.familyId ?? '');
    default:
      return null;
  }
}

/** 按 `resolveExportCardIds` 过滤出目标卡片列表。 */
export function selectExportCards(cards: LexiconCard[], ids: string[] | null): LexiconCard[] {
  if (ids === null) return cards;
  const keep = new Set(ids);
  return cards.filter((card) => keep.has(card.id));
}

/** 估算单文件 HTML 体积与唯一原声切片数。 */
export function estimateHtmlPackageBytes(
  cards: LexiconCard[],
  embedAudio: boolean,
): { bytes: number; audioClips: number; overWarnLimit: boolean } {
  const uniqueClips = new Set<string>();
  for (const card of cards) {
    for (const example of card.examples ?? []) {
      const clip = String(example?.audio_clip ?? '').trim();
      if (clip) uniqueClips.add(clip);
    }
  }
  const baseBytes = 28 * 1024 + cards.length * 1600;
  const audioBytes = embedAudio ? uniqueClips.size * 24 * 1024 : 0;
  const bytes = baseBytes + audioBytes;
  return {
    bytes,
    audioClips: uniqueClips.size,
    overWarnLimit: bytes > HTML_SIZE_WARN_BYTES,
  };
}

export function formatExportBytes(bytes: number): string {
  const n = Math.max(0, Number(bytes) || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

/** 原生保存对话框的默认文件名与扩展名过滤器。 */
export function exportSavePlan(format: ExportFormat): {
  defaultName: string;
  filters: { name: string; extensions: string[] }[];
} {
  switch (format) {
    case 'html':
      return {
        defaultName: 'lexicon-review.html',
        filters: [{ name: '交互式 HTML 复习包', extensions: ['html'] }],
      };
    case 'anki_tsv':
      return {
        defaultName: 'lexicon-anki.txt',
        filters: [{ name: 'Anki 制表符文本', extensions: ['txt', 'tsv'] }],
      };
    case 'csv':
      return {
        defaultName: 'lexicon.csv',
        filters: [{ name: 'CSV 表格', extensions: ['csv'] }],
      };
    case 'md':
      return {
        defaultName: 'lexicon.md',
        filters: [{ name: 'Markdown 表格', extensions: ['md'] }],
      };
    default:
      return {
        defaultName: 'lexicon.json',
        filters: [{ name: 'JSON 词库', extensions: ['json'] }],
      };
  }
}

/** 校验离线 HTML 导出的复习进度 JSON。 */
export function parseReviewSyncPayload(
  rawText: string,
): { ok: true; records: Record<string, unknown>[] } | { ok: false; error: string } {
  let parsed: unknown;
  try {
    parsed = JSON.parse(String(rawText ?? ''));
  } catch {
    return { ok: false, error: '不是有效的 JSON 文件' };
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return { ok: false, error: '进度文件结构不正确' };
  }
  const doc = parsed as Record<string, unknown>;
  if (doc.kind !== SYNC_KIND || !Array.isArray(doc.records)) {
    return { ok: false, error: '不是 KikuSub 离线 HTML 导出的复习进度文件' };
  }
  const records = doc.records.filter(
    (item): item is Record<string, unknown> => Boolean(item && typeof item === 'object' && !Array.isArray(item)),
  );
  return { ok: true, records };
}
