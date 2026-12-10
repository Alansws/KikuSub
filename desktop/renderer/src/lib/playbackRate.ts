/**
 * 核对台倍速的纯逻辑：连续区间 0.25×–4× + 对数刻度滑杆。
 *
 * 2026-12-11 用户报障「1.5 倍和 2 倍不够用」：原来的实现是四个写死在数组里的
 * 档位（`0.5 / 1 / 1.5 / 2`），`nextSpeed()` 只在数组里前后挪一格，到端点停住。
 * 上限 2× 是常量写死，不是底层限制——`<video>.playbackRate` 本来就接受任意浮点
 * （Chromium 支持 0.0625–16）。所以改成**连续值**，档位表整个删掉
 * （仓库口径：不留半套实现）。
 *
 * 三条口径，改动前请先想清楚：
 *
 * 1. **对数刻度**：滑杆位置按 `ln` 等比映射，`1×` 恰在正中（50%），`2×` 在 75%。
 *    线性映射会让 0.25–1 这一段吃掉 80% 行程，而用户真正要的是 1–3× 的细调。
 * 2. **不吸附格点**：滑杆拖动得到 1.13× 这种值就该能停住；只有键盘步进
 *    （`±0.1` / `±0.5`）与预设胶囊是整齐的数。
 * 3. **两位小数封顶**：`1.1000000000000001 - 0.1` 在浮点下是 `1.0000000000000002`，
 *    不归整的话读完再写入 `playbackRate` 会留下加速度滑杆这种脏值。
 *
 * 零运行时依赖：`node --test` 直接加载这份 `.ts`（`desktop/test/playbackRate.test.mjs`）。
 */

/** 下限：0.5× 以下的台词已经听不清辅音，但没有理由禁止慢速精听。 */
export const MIN_RATE = 0.25;
/** 上限：Chromium 支持到 16×，但变调后的可听性在 4× 以上没意义（一行可调）。 */
export const MAX_RATE = 4;
/** 键盘单步（`1` / `3`）。 */
export const KEY_STEP = 0.1;
/** 键盘粗调（`⇧1` / `⇧3`）。 */
export const COARSE_STEP = 0.5;
/** 浮层里的预设胶囊；`1×` 在正中，两边各四档。 */
export const PRESETS = [0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3, 4] as const;

/** 两位小数归整：既清掉浮点误差，也保证 `speedLabel` 不会印出 `1.1000000000000001`。 */
function round2(value: number): number {
  return Math.round(value * 100) / 100;
}

/** 夹到 `[MIN_RATE, MAX_RATE]` 并归整；非有限值（NaN / Infinity）回到 1×。 */
export function clampRate(rate: number): number {
  if (!Number.isFinite(rate)) return 1;
  return round2(Math.min(MAX_RATE, Math.max(MIN_RATE, rate)));
}

/** 加减一个步长；**先归整再夹**，所以 `stepRate(1.1, -0.1) === 1`。 */
export function stepRate(rate: number, delta: number): number {
  const base = clampRate(rate);
  return clampRate(base + delta);
}

/** 倍速标签，去尾零：`1×` / `1.5×` / `2.75×`。 */
export function speedLabel(rate: number): string {
  const value = Number.isFinite(rate) ? round2(rate) : 1;
  return `${value}×`;
}

/** 对数映射 → 滑杆位置 `0..100`；`1×` 恰好 50%，`2×` 恰好 75%。 */
export function rateToSlider(rate: number): number {
  const value = clampRate(rate);
  const span = Math.log(MAX_RATE) - Math.log(MIN_RATE);
  const pos = (100 * (Math.log(value) - Math.log(MIN_RATE))) / span;
  return round2(Math.min(100, Math.max(0, pos)));
}

/** 反函数：滑杆位置 `0..100` → 倍速（两位小数，不吸附格点）。 */
export function sliderToRate(pos: number): number {
  if (!Number.isFinite(pos)) return 1;
  const at = Math.min(100, Math.max(0, pos));
  const span = Math.log(MAX_RATE) - Math.log(MIN_RATE);
  return clampRate(Math.exp(Math.log(MIN_RATE) + (at / 100) * span));
}
