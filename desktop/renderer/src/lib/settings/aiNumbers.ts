/**
 * AI 分块参数的「空输入」兜底（C-2，2026-12-11）。
 *
 * 设置页三个数字框是 `type="number"` + `bind:value`：用户清空后拿到的是空串
 * （Svelte 的 number 绑定在无法解析时会保留字符串），`Number('')` 是 `0`。
 * 之前写的是 `Number(x) || fallback`，于是：
 *
 * - 空输入 → 0（对 `context_cues` 来说是「不带上下文」，与后端默认 5 不一致，
 *   用户什么都没改却被静默改了语义）；
 * - 显式输入 `0` → 也被 `||` 吞成 fallback（`context_cues = 0` 是**合法值**：
 *   `CONTEXT_RANGE(0, 30)`，意思是「不带上下文」）。
 *
 * 正确口径：**只有空串 / 非数字才回退**，显式 `0` 必须保留。
 *
 * 为什么 fallback 是硬编码而不是读后端：`/api/ai/config` 只返回当前值，不返回
 * `defaults`（`core/settings.py::DEFAULTS` 是唯一真源，但没暴露到接口上）。
 * 所以这里的数字必须与 `core/settings.py` 的 `ai_max_chunk_cues=200` /
 * `ai_translate_chunk_cues=120` / `ai_context_cues=5` 保持一致——
 * 漂移由 `tests/test_server_settings.py::test_frontend_ai_defaults_match_backend` 拦。
 */

/**
 * 空串（含纯空格）/ null / undefined / 非有限数 → fallback；其余按数字原样返回（含 0）。
 *
 * 纯空格必须单独判：`Number('   ') === 0`，不 trim 的话「只敲了个空格」会被当成
 * 用户明确要 0，`context_cues` 就从 5 变成「不带上下文」。
 */
export function numberOrFallback(raw: unknown, fallback: number): number {
  if (raw === null || raw === undefined) return fallback;
  if (typeof raw === 'string' && raw.trim() === '') return fallback;
  const value = Number(raw);
  return Number.isFinite(value) ? value : fallback;
}

/** 与 `core/settings.py::DEFAULTS` 对齐的三个默认值。 */
export const AI_DEFAULTS = {
  maxChunkCues: 200,
  translateChunkCues: 120,
  contextCues: 5,
} as const;
