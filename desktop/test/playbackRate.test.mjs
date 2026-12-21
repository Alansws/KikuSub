/**
 * 倍速纯逻辑的单测（`node --test` 直接加载 `.ts`）。
 *
 * 2026-12-11：档位表（`0.5 / 1 / 1.5 / 2`）改成连续区间 0.25×–4×，所以这份用例
 * 从「四个数 + 升降档」整份重写成「夹取 / 步进 / 浮点归整 / 对数滑杆往返」。
 *
 * 这些数背后都有真实报障：用户说「1.5 和 2 不够用」，是因为上限被前端常量写死；
 * 滑杆用对数刻度，是因为线性映射会让 0.25–1 吃掉 80% 行程。
 */
import assert from 'node:assert/strict';
import test from 'node:test';

import {
  COARSE_STEP,
  KEY_STEP,
  MAX_RATE,
  MIN_RATE,
  PRESETS,
  clampRate,
  rateToSlider,
  sliderToRate,
  speedLabel,
  stepRate,
} from '../renderer/src/lib/playbackRate.ts';

test('区间是 0.25×–4×（上限高于原来的 2×）', () => {
  assert.equal(MIN_RATE, 0.25);
  assert.equal(MAX_RATE, 4);
  assert.ok(MAX_RATE > 2, '上限必须高于报障时的 2×');
});

test('夹取端点：越界回到边界，非有限值回到 1×', () => {
  assert.equal(clampRate(0.1), 0.25);
  assert.equal(clampRate(9), 4);
  assert.equal(clampRate(Number.NaN), 1);
  assert.equal(clampRate(Number.POSITIVE_INFINITY), 1);
  assert.equal(clampRate(1.334), 1.33);
  assert.equal(clampRate(2), 2);
});

test('键盘单步 ±0.1 / 粗调 ±0.5，到端点停住不循环', () => {
  assert.equal(stepRate(1, KEY_STEP), 1.1);
  assert.equal(stepRate(1, -KEY_STEP), 0.9);
  assert.equal(stepRate(1, COARSE_STEP), 1.5);
  assert.equal(stepRate(1, -COARSE_STEP), 0.5);
  assert.equal(stepRate(MAX_RATE, KEY_STEP), MAX_RATE);
  assert.equal(stepRate(MIN_RATE, -KEY_STEP), MIN_RATE);
});

test('浮点归整：1.1 − 0.1 必须正好是 1（不是 1.0000000000000002）', () => {
  assert.equal(stepRate(1.1, -KEY_STEP), 1);
  assert.equal(stepRate(0.3, KEY_STEP), 0.4);
  assert.equal(stepRate(1.5, -KEY_STEP), 1.4);
});

test('标签去尾零：1× / 1.5× / 2.75× / 0.25×', () => {
  assert.equal(speedLabel(1), '1×');
  assert.equal(speedLabel(1.5), '1.5×');
  assert.equal(speedLabel(2.75), '2.75×');
  assert.equal(speedLabel(0.25), '0.25×');
  assert.equal(speedLabel(1.1000000000000001), '1.1×');
});

test('对数刻度：1× 恰在滑杆正中，2× 恰在 75%', () => {
  assert.equal(rateToSlider(1), 50);
  assert.equal(rateToSlider(2), 75);
  assert.equal(rateToSlider(MIN_RATE), 0);
  assert.equal(rateToSlider(MAX_RATE), 100);
  // 0.5× 恰在 25%：这正是线性刻度做不到的对称性
  assert.equal(rateToSlider(0.5), 25);
});

test('预设胶囊全部在区间内，且含 1×', () => {
  assert.ok(PRESETS.includes(1));
  assert.equal(PRESETS.length, 5);
  assert.deepEqual([...PRESETS], [0.5, 1, 1.5, 2, 4]);
  for (const rate of PRESETS) {
    assert.ok(rate >= MIN_RATE && rate <= MAX_RATE, `${rate} 越界`);
  }
  // 升序排列：浮层里按这个顺序铺一行
  assert.deepEqual([...PRESETS], [...PRESETS].sort((a, b) => a - b));
});

test('滑杆往返：每个预设与边界值的误差都在 0.01 以内', () => {
  for (const rate of [MIN_RATE, ...PRESETS, MAX_RATE]) {
    const back = sliderToRate(rateToSlider(rate));
    assert.ok(
      Math.abs(back - rate) <= 0.01,
      `${rate}× 往返得到 ${back}×（滑杆位置 ${rateToSlider(rate)}）`,
    );
  }
});

test('滑杆端点映射回区间边界，非有限位置回到 1×', () => {
  assert.equal(sliderToRate(0), MIN_RATE);
  assert.equal(sliderToRate(100), MAX_RATE);
  assert.equal(sliderToRate(-20), MIN_RATE);
  assert.equal(sliderToRate(180), MAX_RATE);
  assert.equal(sliderToRate(Number.NaN), 1);
  // 真无极：1.13× 这种值就该能停住，不吸附 0.05 格点
  assert.equal(sliderToRate(rateToSlider(1.13)), 1.13);
});
