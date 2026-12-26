/**
 * AI 执行通道有效态裁决（纯函数，无 DOM / 无 $state / 无网络）。
 *
 * 解决现网两处缺陷：
 * 1. **通道死锁 Bug**：用户曾在设置里开启过 API 并切到 `api`，后来关掉 API 设置后，
 *    旧逻辑因为 `channelTouched === true` 继续卡死在 `'api'` 态，且顶栏隐藏了切换器，
 *    导致用户既无法生成也无法切回外部手动；
 * 2. **重排页假开关**：`ReshapeView` 在 `apiReady` 时渲染一颗永远置灰的 `[ 自动 API | 外部手动 ]`。
 */

export type EffectiveChannel = 'local' | 'cloud' | 'manual';

export interface ChannelView {
  effective: EffectiveChannel;
  canSwitch: boolean;
  pillLabel: string;
  primaryActionLabel: string;
  isApi: boolean;
}

export function resolveChannelView(input: {
  apiReady: boolean;
  isLoopback: boolean;
  preferred: 'api' | 'manual';
  supportsApi: boolean;
}): ChannelView {
  if (!input.supportsApi || !input.apiReady) {
    return {
      effective: 'manual',
      canSwitch: false,
      pillLabel: '外部手动',
      primaryActionLabel: '复制提示词',
      isApi: false,
    };
  }
  if (input.preferred === 'manual') {
    return {
      effective: 'manual',
      canSwitch: true,
      pillLabel: '外部手动',
      primaryActionLabel: '复制提示词',
      isApi: false,
    };
  }
  if (input.isLoopback) {
    return {
      effective: 'local',
      canSwitch: true,
      pillLabel: '本机模型',
      primaryActionLabel: '本机生成',
      isApi: true,
    };
  }
  return {
    effective: 'cloud',
    canSwitch: true,
    pillLabel: '云端 API',
    primaryActionLabel: 'API 生成',
    isApi: true,
  };
}

/** 轻量判断地址是否为本机 loopback 服务（无 URL 依赖异常）。 */
export function isLoopbackBaseUrl(raw: string | null | undefined): boolean {
  const value = String(raw || '').trim().toLowerCase();
  if (!value) return false;
  try {
    const url = new URL(value.includes('://') ? value : `http://${value}`);
    const host = url.hostname.toLowerCase();
    return host === 'localhost' || host === '127.0.0.1' || host === '::1' || host === '[::1]';
  } catch {
    return false;
  }
}
