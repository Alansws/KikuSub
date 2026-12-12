/**
 * 「加速状态」三态判定（内存生命周期专项 P2 的显示修正）。
 *
 * 为什么需要单独一层：内核改成**按需预热**后（P1），`device` 在第一次跑片之前
 * 只是零开销预估（`device_pending`）；旧 sidecar / 预热失败时则是
 * `unknown` / `unavailable`。这三种值以前都被渲染成「无加速」，而 `unknown`
 * **不等于**「没有硬件加速」——2026-12-12 现场就因此误判成「MPS 坏了」。
 *
 * 三态语义：
 * - `mps`      —— 真的有 MPS 加速（或 Apple Silicon 上的预估，界面同时给「待检测」入口）；
 * - `cpu`      —— 明确是 CPU 推理（Intel / 显式禁用）；
 * - `unknown`  —— 还不知道（未预热 / 旧后端），界面必须显示中性文案 + 自愈入口。
 *
 * 纯函数，`node --test` 直接覆盖。
 */

export type DeviceState = 'mps' | 'cpu' | 'unknown';

/** 把后端给的 `device` 字符串归一成三态。 */
export function deviceState(device: string | null | undefined): DeviceState {
  const value = String(device ?? '').trim().toLowerCase();
  if (value === 'mps') return 'mps';
  if (!value || value === 'unknown' || value === 'unavailable' || value === 'lazy') return 'unknown';
  return 'cpu';
}

/** 徽章上的短标签（`MPS` / `CPU` / `待检测`）。 */
export function deviceChipLabel(device: string | null | undefined): string {
  const state = deviceState(device);
  if (state === 'mps') return 'MPS';
  if (state === 'cpu') return 'CPU';
  return '待检测';
}

/** 徽章右侧的说明（`可用` / `无加速` / `点此检测`）。 */
export function deviceChipHint(device: string | null | undefined): string {
  const state = deviceState(device);
  if (state === 'mps') return '可用';
  if (state === 'cpu') return '无加速';
  return '点此检测';
}

/** 引擎页顶部那句状态（`本机推理就绪` / `CPU 模式运行` / `内核按需加载`）。 */
export function deviceHeadline(device: string | null | undefined): string {
  const state = deviceState(device);
  if (state === 'mps') return '本机推理就绪';
  if (state === 'cpu') return 'CPU 模式运行';
  return '内核按需加载';
}
