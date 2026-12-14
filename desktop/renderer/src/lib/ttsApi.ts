/**
 * 本机 TTS 的接口形状与方法（2026-12-14 从 api.ts 抽出，红线 11）。
 *
 * `req` 由 `api.ts` 注入，保持零运行时依赖；`api.ts` 用 `...ttsApi(req)` 展开。
 */
export type TtsReq = <T>(path: string, init?: RequestInit) => Promise<T>;

export interface TtsVoiceInfo {
  id: string;
  name: string;
  engine: 'mac_say' | 'omnivoice' | string;
  kind: 'system' | 'clone' | string;
  locale: string;
  sample: string;
  duration: number;
  ref_text: string;
  created_at: number;
  source: Record<string, unknown>;
}

/** 兼容旧命名（Inspector/store 都从 TtsVoiceInfo 走）。 */
export interface TtsDownloadStatus {
  status: 'idle' | 'running' | 'done' | 'error' | string;
  percent: number;
  stage: string;
  error: string;
  bytes: number;
  total: number;
  installed: boolean;
  missing?: string[];
  model_dir: string;
  repo: string;
}

export interface TtsModelVerify {
  installed: boolean;
  missing: string[];
  model_dir: string;
  repo: string;
  bytes: number;
  package_installed?: boolean;
}

export interface TtsEngineInfo {
  key: string;
  label: string;
  repo: string;
  model_dir: string;
  approx_label: string;
  min_ram_gb: number;
  downloadable: boolean;
  package_installed: boolean;
  installed: boolean;
  loaded: boolean;
  device: string;
  steps: number;
  error: string;
  max_chars: number;
  download: TtsDownloadStatus;
}

export interface TtsVoicesPayload {
  available: boolean;
  platform: string;
  max_chars: number;
  say_max_chars: number;
  default: string;
  default_name: string;
  /** 克隆音色资产目录（outputs/voices）。 */
  voices_dir: string;
  system: TtsVoiceInfo[];
  custom: TtsVoiceInfo[];
  voices: TtsVoiceInfo[];
  speeds: number[];
  engine: TtsEngineInfo;
  say: { available: boolean; default: string; platform: string };
}

export interface TtsResult {
  filename: string;
  voice_id: string;
  voice_name: string;
  engine: string;
  cached: boolean;
  duration: number;
  elapsed: number;
}

/** 核对工作草稿（临时全量保存）的落盘状态。 */

export function ttsApi(req: TtsReq) {
  return {
  // ---- 本机 TTS（系统 say / OmniVoice 克隆）--------------------------------
  ttsVoices: () => req<TtsVoicesPayload>('/api/tts/voices'),

  ttsStatus: () => req<TtsEngineInfo>('/api/tts/status'),

  synthesizeTts: (body: { text: string; voice_id?: string; speed?: number }) =>
    req<TtsResult>('/api/tts/synthesize', { method: 'POST', body: JSON.stringify(body) }),

  /** 从视频指定区间切一句参考音频，建立克隆音色。 */
  extractTtsVoice: (body: {
    media_id?: string;
    path?: string;
    start: number;
    end: number;
    name: string;
    text?: string;
    pad?: number;
  }) =>
    req<TtsVoiceInfo>('/api/tts/voices/extract-from-media', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  uploadTtsVoice: (body: { path: string; name: string; ref_text?: string }) =>
    req<TtsVoiceInfo>('/api/tts/voices/upload', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  renameTtsVoice: (voiceId: string, name: string) =>
    req<TtsVoiceInfo>(`/api/tts/voices/${encodeURIComponent(voiceId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ name }),
    }),

  updateTtsRefText: (voiceId: string, refText: string) =>
    req<TtsVoiceInfo>(`/api/tts/voices/${encodeURIComponent(voiceId)}/ref-text`, {
      method: 'PUT',
      body: JSON.stringify({ ref_text: refText }),
    }),

  deleteTtsVoice: (voiceId: string) =>
    req<{ ok: boolean }>(`/api/tts/voices/${encodeURIComponent(voiceId)}`, {
      method: 'DELETE',
    }),

  downloadTtsModel: () =>
    req<TtsDownloadStatus>('/api/tts/model/download', { method: 'POST' }),

  ttsModelStatus: () => req<TtsDownloadStatus>('/api/tts/model/status'),

  /** 只读校验 OmniVoice 权重，不弹下载、不占任务槽。 */
  verifyTtsModel: () => req<TtsModelVerify>('/api/tts/model/verify'),

  };
}
