/**
 * 存储盘点与清理的前端传输层（2026-12-12 · 问题四 C5）。
 *
 * 为什么不加进 `lib/api.ts`：那个文件贴着红线 11 的行数预算（3186 / 3214）。
 * 照 `lib/memoryApi.ts` 的先例单独成文件，只依赖 `api.ts` 导出的 `req`
 * （同一套 token / 会话头 / 错误翻译），没有第二套传输实现。
 *
 * 对应后端 `server/routes_storage.py` 的两条接口。
 */

import { req } from './api';

/** 一类可清理目录。`regenerable` 决定它是否出现在「全部可重建项清理」里。 */
export interface StorageCategory {
  key: string;
  label: string;
  path: string;
  bytes: number;
  files: number;
  regenerable: boolean;
  protected?: boolean;
  note: string;
}

export interface StorageUsage {
  total: number;
  categories: StorageCategory[];
  output_dir: string;
  disk_free: number;
  /** 当前正在跑的任务类型：命中时后端对相关分类返回 409。 */
  running: string[];
}

export interface StoragePruneResult {
  ok: boolean;
  key: string;
  removed: number;
  freed: number;
  usage: { total: number; categories: StorageCategory[] };
}

export interface ProjectPurgeRequest {
  media_path?: string;
  mode: 'reset' | 'delete';
  delete_exports?: boolean;
}

export interface ProjectPurgeResponse {
  ok: boolean;
  mode: 'reset' | 'delete';
  media_path: string;
  delete_exports: boolean;
  removed: number;
  freed: number;
  removed_by_group: Record<string, number>;
  removed_files: string[];
  errors: string[];
  affected_sessions: number;
  pruned_collections?: string[];
}

export const storageApi = {
  usage: () => req<StorageUsage>('/api/storage/usage'),
  /** `key='regenerable'` = 清全部可重建项（跳过诊断包与日志）。 */
  prune: (key: string) =>
    req<StoragePruneResult>('/api/storage/prune', {
      method: 'POST',
      body: JSON.stringify({ key }),
    }),
  /** 重置工程进度或彻底删除该工程在输出目录中的派生文件（绝不删原媒体）。 */
  purgeProject: (body: ProjectPurgeRequest) =>
    req<ProjectPurgeResponse>('/api/projects/purge', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
};
