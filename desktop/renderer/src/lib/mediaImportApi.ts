/**
 * 受管媒体入库与整理入库（Consolidate）前端 API（红线 11：不撑大 api.ts）。
 */
import { req, type MediaInfo } from './api';

export type MediaImportMode = 'leave' | 'copy' | 'ask';

export interface ConsolidateResult {
  ok: boolean;
  old_path: string;
  new_path: string;
  migrated: string[];
  managed: boolean;
}

export function importMediaWithMode(path: string, importMode: 'leave' | 'copy') {
  return req<MediaInfo & { managed?: boolean; source_path?: string }>('/api/media', {
    method: 'POST',
    body: JSON.stringify({ path, import_mode: importMode }),
  });
}

export function consolidateMedia(path: string) {
  return req<ConsolidateResult>('/api/media/consolidate', {
    method: 'POST',
    body: JSON.stringify({ path }),
  });
}
