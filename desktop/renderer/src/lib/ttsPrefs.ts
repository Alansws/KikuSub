/**
 * 朗读（TTS）偏好的初始化与迁移：纯函数 + 一个窄的存储接口。
 *
 * 从 `lib/store.svelte.ts` 抽出来，是因为它们是「读 localStorage → 算初始值」的
 * 纯逻辑（那份文件有只许变短的预算），而且**必须在 `node --test` 里能脱离浏览器测**：
 * 旧版本存的是 `say` 的 100–260 语速与音色名，迁移算错一次，用户会发现朗读突然
 * 变快一倍或者哑掉。`storage` 参数让测试塞一个内存实现即可。
 *
 * 键名是历史包袱，**不能改**：改了等于把用户已经调好的偏好清零。
 */

export type TtsDefaultKind = 'system' | 'clone';

/** 朗读偏好可读写的存储面（`localStorage` 与测试替身都满足）。 */
export interface PrefStorage {
  getItem(key: string): string | null;
}

export const TTS_KEYS = {
  speed: 'kikusub.ttsSpeed',
  legacyRate: 'kikusub.ttsRate',
  voiceId: 'kikusub.ttsVoiceId',
  legacyVoice: 'kikusub.ttsVoice',
  defaultKind: 'kikusub.ttsDefaultKind',
  defaultVoiceId: 'kikusub.ttsDefaultVoiceId',
} as const;

/** 倍速夹紧：0.5×–2.0×，保留一位小数。非有限值退回 1.0。 */
export function clampSpeed(value: number): number {
  return Number.isFinite(value) ? Math.max(0.5, Math.min(2.0, Math.round(value * 10) / 10)) : 1.0;
}

/**
 * 初始倍速：先读新键；没有就把旧的 `say` 语速按 175 wpm 折算成倍速。
 *
 * 175 是 macOS `say` 的默认语速，所以「没调过」的用户迁移后仍然是 1.0×。
 */
export function initialTtsSpeed(storage: PrefStorage): number {
  const saved = Number(storage.getItem(TTS_KEYS.speed) || 0);
  if (saved) return clampSpeed(saved);
  const legacyRate = Number(storage.getItem(TTS_KEYS.legacyRate) || 0);
  if (legacyRate) return clampSpeed(legacyRate / 175);
  return 1.0;
}

/** 初始音色：旧版本存的是裸 `say` 音色名，补 `system:` 前缀。 */
export function initialTtsVoiceId(storage: PrefStorage): string {
  const saved = storage.getItem(TTS_KEYS.voiceId) || '';
  if (saved) return saved;
  const legacy = storage.getItem(TTS_KEYS.legacyVoice) || '';
  return legacy ? `system:${legacy}` : '';
}

/** 默认朗读方式：只有明确选过 `clone` 才是克隆音色（默认系统语音，零显存）。 */
export function initialTtsDefaultKind(storage: PrefStorage): TtsDefaultKind {
  return storage.getItem(TTS_KEYS.defaultKind) === 'clone' ? 'clone' : 'system';
}

export function initialTtsDefaultVoiceId(storage: PrefStorage): string {
  return storage.getItem(TTS_KEYS.defaultVoiceId) || '';
}
