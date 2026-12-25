<script lang="ts">
  /**
   * 朗读偏好：默认音色层级 + 默认克隆引擎（ZONOS3 极速 / OmniVoice 高保真）+ 共用克隆音色 + 音色目录。
   */
  import {
    InsetGroup,
    InsetRow,
    MacButton,
    PathDisplay,
    SegmentedControl,
    SelectControl,
  } from '../../ui';
  import { tts } from '../../../lib/store.svelte';
  import { cloneEngineReady, type CloneEngineKey } from '../../../lib/ttsStore.svelte';
  import {
    onTtsCloneEngine,
    onTtsDefault,
    onTtsDefaultVoice,
    ttsDefaultVoice,
  } from '../../../lib/settings/ttsPrefs.svelte';
  import { openPath } from '../../../lib/settings/paths.svelte';

  const defaultVoice = $derived(ttsDefaultVoice());
  const hasCustom = $derived(tts.custom.length > 0);
  const voiceSub = $derived(
    hasCustom
      ? defaultVoice
        ? `当前默认：${defaultVoice.name}`
        : '未指定时使用最近保存的音色'
      : '请先在核对台上传参考音频或切片建音色',
  );
  const kindOptions = $derived([
    { value: 'system', label: '系统语音' },
    {
      value: 'clone',
      label: '克隆音色',
      disabled: !hasCustom,
      title: hasCustom ? '' : '先在核对台上传参考音频，或选中一句「从当前句截取」',
    },
  ]);

  const z3Ready = $derived(cloneEngineReady('zonos3'));
  const omniReady = $derived(cloneEngineReady('omnivoice'));
  const cloneEngineSub = $derived(
    tts.cloneEngine === 'zonos3'
      ? z3Ready
        ? 'ZONOS3-Mini 已就绪（~1 秒/句，逐句快听）'
        : 'ZONOS3-Mini 权重未下载；可在上方下载，或切高保真'
      : omniReady
        ? 'OmniVoice 已就绪（~7–8 秒/句，音色更自然）'
        : 'OmniVoice 权重未下载；可在上方下载，或切极速',
  );
  const cloneEngineOptions = $derived([
    { value: 'zonos3', label: 'ZONOS3 极速' },
    { value: 'omnivoice', label: 'OmniVoice 高保真' },
  ]);
</script>

<InsetGroup description="参考音频建议 3–10 秒、单人干声、无背景音乐；建一次音色，两套克隆引擎直接复用。">
  <InsetRow label="默认朗读方式" sublabel="系统语音零显存秒出；克隆音色首次使用才按需加载">
    <SegmentedControl
      size="sm"
      value={tts.defaultKind}
      options={kindOptions}
      ariaLabel="默认朗读方式"
      onchange={(v) => onTtsDefault(v as 'system' | 'clone')}
    />
  </InsetRow>

  <InsetRow label="默认克隆引擎" sublabel={cloneEngineSub}>
    <SegmentedControl
      size="sm"
      value={tts.cloneEngine}
      options={cloneEngineOptions}
      ariaLabel="默认克隆引擎"
      onchange={(v) => onTtsCloneEngine(v as CloneEngineKey)}
    />
  </InsetRow>

  <InsetRow label="默认克隆音色" sublabel={voiceSub}>
    <SelectControl
      class="tts-select-wrap"
      selectClass="tts-select"
      value={tts.defaultVoiceId}
      disabled={!hasCustom}
      ariaLabel="默认克隆音色"
      onchange={onTtsDefaultVoice}
    >
      <option value="">最近保存的音色</option>
      {#each tts.custom as voice (voice.id)}
        <option value={voice.id}>{voice.name}</option>
      {/each}
    </SelectControl>
  </InsetRow>

  <InsetRow label="音色目录">
    <PathDisplay path={tts.voicesDir} variant="inline" mono={false} copyable />
    <MacButton
      variant="secondary"
      size="sm"
      onclick={() => openPath(tts.voicesDir)}
      disabled={!tts.voicesDir}
    >
      在访达中显示
    </MacButton>
  </InsetRow>
</InsetGroup>

<style>
  .tts-select-wrap :global(.tts-select) {
    max-width: 210px;
  }
</style>
