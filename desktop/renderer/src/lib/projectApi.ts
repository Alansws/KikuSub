/**
 * 工程视口状态与 Project API（Phase 4 · Step 4.1）。
 *
 * 将 `/api/projects/*` 请求从 `api.ts` 拆出，严守 `api.ts <= 1131` 行的大文件预算。
 */

import { req, type MediaInfo, type WorkspaceRestoreReport } from './api';
import { getActiveProjectId, setActiveProjectId } from './projectState';

export { getActiveProjectId, setActiveProjectId };

export function projectHeaders(): Record<string, string> {
  const pid = getActiveProjectId();
  return pid ? { 'X-Kikusub-Project': pid } : {};
}

export interface OpenProjectResponse {
  id: string;
  project_id: string;
  media: MediaInfo;
  review_cleared?: boolean;
  alt_review?: Record<string, any>;
  bookmark?: Record<string, any>;
  uncertain?: Record<string, any>;
  mode?: 'standard' | 'sensitive';
  sensitive?: boolean;
  workspace?: WorkspaceRestoreReport;
  export_ui?: Record<string, any>;
  ai_draft?: Record<string, any>;
  playhead?: number;
  restored_export_ui?: Record<string, any>;
  restored_ai_draft?: Record<string, any>;
  restored_mode?: 'standard' | 'sensitive';
}

export async function openProject(
  path: string,
  opts: { focus_gui?: boolean } = {},
): Promise<OpenProjectResponse> {
  return req<OpenProjectResponse>('/api/projects/open', {
    method: 'POST',
    body: JSON.stringify({
      path,
      focus_gui: opts.focus_gui ?? true,
    }),
  });
}

export async function flushProjects(reason = 'quit', stop = false) {
  return req<{
    ok: boolean;
    cues: number;
    translations: string[];
    path: string;
    flushed_projects?: number;
    flushed_sessions?: number;
  }>('/api/projects/flush', {
    method: 'POST',
    body: JSON.stringify({ reason, stop }),
  });
}
