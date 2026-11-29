/**
 * 项目级专名词表状态（按当前媒体自动切换与保存）。
 *
 * 锁轴润色 / 重排润色 / 双语翻译共用这一份状态，不写进 `store.svelte.ts`，
 * 避免继续膨胀主状态文件。
 */
import { api, type GlossaryEntry } from './api';
import { toast } from './store.svelte';

export const glossary = $state<{
  entries: GlossaryEntry[];
  loading: boolean;
  saving: boolean;
  open: boolean;
  loadedKey: string;
}>({
  entries: [],
  loading: false,
  saving: false,
  open: false,
  loadedKey: '',
});

export async function loadGlossary(mediaPath = '', force = false): Promise<void> {
  const key = mediaPath || '__default__';
  if (!force && glossary.loadedKey === key) return;
  glossary.loading = true;
  try {
    const res = await api.glossary();
    glossary.entries = res.entries ?? [];
    glossary.loadedKey = key;
  } catch (err) {
    toast(err instanceof Error ? err.message : '读取专名词表失败', 'error');
  } finally {
    glossary.loading = false;
  }
}

export async function saveGlossaryEntries(next: GlossaryEntry[]): Promise<boolean> {
  glossary.saving = true;
  try {
    const res = await api.saveGlossary(next);
    glossary.entries = res.entries ?? [];
    return true;
  } catch (err) {
    toast(err instanceof Error ? err.message : '保存专名词表失败', 'error');
    return false;
  } finally {
    glossary.saving = false;
  }
}

export function parseBulkGlossary(raw: string): GlossaryEntry[] {
  const out: GlossaryEntry[] = [];
  const seen = new Map<string, number>();
  for (const rawLine of String(raw || '').split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith('#') || line.startsWith('//')) continue;
    let src = '';
    let dst = '';
    let note = '';
    if (line.includes('\t')) {
      const parts = line.split('\t').map((p) => p.trim()).filter(Boolean);
      if (parts.length < 2) continue;
      src = parts[0];
      dst = parts[1];
      note = parts.slice(2).join(' ');
    } else {
      const m = line.match(/^(.*?)\s*(?:->|→|：|:|=)\s*(.+)$/);
      if (!m) continue;
      src = m[1].trim();
      const rest = m[2].trim();
      const pipeIdx = rest.indexOf(' | ');
      const hashIdx = rest.indexOf(' #');
      if (pipeIdx >= 0) {
        dst = rest.slice(0, pipeIdx).trim();
        note = rest.slice(pipeIdx + 3).trim();
      } else if (hashIdx >= 0) {
        dst = rest.slice(0, hashIdx).trim();
        note = rest.slice(hashIdx + 2).trim();
      } else {
        dst = rest;
      }
    }
    if (!src || !dst) continue;
    const entry: GlossaryEntry = {
      src: src.slice(0, 60),
      dst: dst.slice(0, 60),
      note: note.slice(0, 120),
    };
    const idx = seen.get(entry.src);
    if (idx !== undefined) {
      out[idx] = entry;
    } else {
      seen.set(entry.src, out.length);
      out.push(entry);
    }
  }
  return out;
}
