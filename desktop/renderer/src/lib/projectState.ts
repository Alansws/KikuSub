/**
 * 工程视口指针（零依赖，供 `api.ts` 与 `projectApi.ts` 共享，避免循环引用）。
 */

let activeProjectId = '';

export function getActiveProjectId(): string {
  return activeProjectId;
}

export function setActiveProjectId(id: string): void {
  activeProjectId = String(id || '').trim();
}
