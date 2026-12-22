/**
 * 作品集 / 文件夹 API（与 `api.ts` 隔离，严守 `api.ts` 大文件预算）。
 */

import { req } from './api';

export interface CollectionMember {
  project_id: string;
  media_path: string;
  name: string;
  exists: boolean;
  is_audio: boolean;
  mode: string;
  cue_count: number;
  translation_langs: string[];
  translations: Record<string, number>;
  chapter_count: number;
  saved_at: number;
  is_current: boolean;
  running_job_kind: string;
  running_jobs: Array<{
    id: string;
    kind: string;
    slot: string;
    percent: number;
  }>;
}

export interface CollectionItem {
  collection_id: string;
  name: string;
  root_dir: string;
  project_ids: string[];
  style_profile_id: string;
  style_profile_name: string;
  notes: string;
  created_at: number;
  updated_at: number;
  track_count: number;
  transcribed_count: number;
  translated_count: number;
  total_cues: number;
  glossary_count: number;
  cover_media_path: string;
  members: CollectionMember[];
}

export interface CollectionListResponse {
  total: number;
  items: CollectionItem[];
}

export interface CreateCollectionPayload {
  name: string;
  root_dir?: string;
  media_paths?: string[];
  project_ids?: string[];
  style_profile_id?: string;
  create_style_profile?: {
    name: string;
    inherit_default?: boolean;
    description?: string;
  };
  notes?: string;
}

export interface UpdateCollectionPayload {
  name?: string;
  root_dir?: string;
  style_profile_id?: string;
  notes?: string;
  project_ids?: string[];
}

export interface AddMembersPayload {
  media_paths?: string[];
  project_ids?: string[];
}

export const collectionApi = {
  listCollections: () => req<CollectionListResponse>('/api/collections'),
  getCollection: (collectionId: string) =>
    req<{ collection: CollectionItem }>(`/api/collections/${encodeURIComponent(collectionId)}`),
  createCollection: (payload: CreateCollectionPayload) =>
    req<{
      collection: CollectionItem;
      style_profile: Record<string, unknown> | null;
      style_profile_created: boolean;
      created_count: number;
      members: CollectionMember[];
    }>('/api/collections', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateCollection: (collectionId: string, payload: UpdateCollectionPayload) =>
    req<{ collection: CollectionItem }>(`/api/collections/${encodeURIComponent(collectionId)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  addMembers: (collectionId: string, payload: AddMembersPayload) =>
    req<{ collection: CollectionItem; added_count: number }>(
      `/api/collections/${encodeURIComponent(collectionId)}/members`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    ),
  removeMember: (collectionId: string, projectId: string) =>
    req<{ ok: boolean; collection: CollectionItem | null }>(
      `/api/collections/${encodeURIComponent(collectionId)}/members/${encodeURIComponent(projectId)}`,
      { method: 'DELETE' },
    ),
  deleteCollection: (collectionId: string) =>
    req<{ ok: boolean; collection_id: string; removed_members: number }>(
      `/api/collections/${encodeURIComponent(collectionId)}`,
      { method: 'DELETE' },
    ),
};
