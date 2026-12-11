/**
 * 转写请求体里「人声分离」两项的唯一来源（S5，2026-12-11）。
 *
 * 之前这段默认值在 `lib/api.ts::createTranscribeJob` 里读全局勾选——传输层依赖
 * 界面偏好，导致「我明明没勾人声分离，为什么这次跑的是分离」无法从调用栈看出来。
 * 现在默认值上移到 store 的两个调用点（整片转写 / 选区重转），`api.ts` 只负责传输。
 *
 * 这里单独成纯模块（零相对导入）是为了能被 `node --test` 直接加载：
 * `desktop/test/transcribe-defaults.test.mjs` 用它把**完整请求体**钉死。
 *
 * 语义细节（照抄重构前的行为，别「顺手优化」）：
 * - 全局关闭时 `separate_vocals` 是 `undefined` 而不是 `false`——JSON.stringify
 *   会把整个键省掉，服务端据此走「没要求分离」的老路径；
 * - 调用方显式给了 `separate_vocals` / `separate_mode` 时，一律以调用方为准。
 */

export type SeparateMode = 'vad_only' | 'to_asr';

export interface VocalSeparationPrefs {
  enabled: boolean;
  mode: SeparateMode;
}

export interface VocalSeparationFields {
  separate_vocals?: boolean;
  separate_mode?: SeparateMode;
}

/**
 * 全局勾选 → 请求体里的两个字段。
 *
 * 调用方用展开语法接在请求体**最前面**（后面的显式字段才会赢）：
 *
 * ```ts
 * api.createTranscribeJob({ ...vocalSeparationFields(vocalSeparation), ...显式字段 })
 * ```
 *
 * 关掉时 `separate_vocals` 是 `undefined`：JSON.stringify 会把键整个省掉，
 * 服务端据此走「没要求分离」的老路径——不要改成 `false`，那是另一种语义。
 */
export function vocalSeparationFields(prefs: VocalSeparationPrefs): VocalSeparationFields {
  return {
    separate_vocals: prefs.enabled || undefined,
    separate_mode: prefs.mode,
  };
}
