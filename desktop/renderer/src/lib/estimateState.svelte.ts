/**
 * 「试算体积」的瞬时状态（画质优先下没有公式，只能采样试编）。
 *
 * 独立成模块而不是塞进 `store.svelte.ts`：它不是导出设置的一部分（不进历史、
 * 不同步服务端），而且 store 已贴大文件预算（红线 #11）。这里不 import 任何东西，
 * 所以 store、`exportEstimate`、组件三方都能安全引用，不会成环。
 */

export const estimateState = $state({
  /** 试算出的体积（字节）；0 = 还没算或已作废。 */
  bytes: 0,
  /** `sample` = 采样试编，`bitrate` = 平均码率公式，`failed` = 试编失败。 */
  method: '' as '' | 'sample' | 'bitrate' | 'failed',
  /** 实际参与外推的样片总秒数。 */
  seconds: 0,
  /** 请求在飞。 */
  busy: false,
});

/** 影响体积的选项一变就作废，否则界面会拿旧数字骗人。 */
export function invalidateEstimate() {
  if (estimateState.bytes || estimateState.method) {
    estimateState.bytes = 0;
    estimateState.method = '';
    estimateState.seconds = 0;
  }
}
