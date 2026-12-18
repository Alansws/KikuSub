export const TAG_TONE_COUNT = 6;

const FNV_OFFSET_BASIS = 0x811c9dc5;
const FNV_PRIME = 0x01000193;

/**
 * 将任意标签文本确定性地映射到 0..TAG_TONE_COUNT-1 的色相索引。
 * 使用 FNV-1a 32-bit 哈希，保证跨会话、跨页面同词同色且零落盘。
 */
export function tagToneIndex(tag: string): number {
  const normalized = String(tag ?? '').trim().toLowerCase();
  if (!normalized) return 0;

  let hash = FNV_OFFSET_BASIS;
  for (let i = 0; i < normalized.length; i += 1) {
    hash ^= normalized.charCodeAt(i);
    hash = Math.imul(hash, FNV_PRIME) >>> 0;
  }
  return hash % TAG_TONE_COUNT;
}
