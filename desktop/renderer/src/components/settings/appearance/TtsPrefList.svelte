<script lang="ts">
  /**
   * 朗读偏好：InsetGroup + InsetRow + SegmentedControl + MacButton。
   */
  import Icon from '../../Icon.svelte';
  import { InsetGroup, InsetRow, MacButton, SegmentedControl } from '../../ui';
  import { tts } from '../../../lib/store.svelte';
  import {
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
</script>

<InsetGroup description="参考音频建议 3–10 秒、单人干声、无背景音乐；会自动去首尾静音，超长只保留前 10 秒。">
  <InsetRow
    label="默认朗读音色"
    info="系统语音零显存、秒出；克隆音色按角色声线朗读，首次合成要加载模型。"
  >
    <SegmentedControl
      size="sm"
      value={tts.defaultKind}
      options={kindOptions}
      ariaLabel="默认朗读音色"
      onchange={(v) => onTtsDefault(v as 'system' | 'clone')}
    />
  </InsetRow>

  <InsetRow label="默认克隆音色" sublabel={voiceSub}>
    <span class="select-wrap">
      <select
        class="tts-select"
        value={tts.defaultVoiceId}
        onchange={onTtsDefaultVoice}
        disabled={!hasCustom}
        aria-label="默认克隆音色"
      >
        <option value="">最近保存的音色</option>
        {#each tts.custom as voice (voice.id)}
          <option value={voice.id}>{voice.name}</option>
        {/each}
      </select>
      <span class="select-chev"><Icon name="chevron-down" size={11} /></span>
    </span>
  </InsetRow>

  <InsetRow label="音色目录" info="参考音频与克隆资产都放在这里。">
    <span class="set-path" title={tts.voicesDir}>{tts.voicesDir || '—'}</span>
    <MacButton variant="secondary" size="sm" onclick={() => openPath(tts.voicesDir)} disabled={!tts.voicesDir}>
      在访达中显示
    </MacButton>
  </InsetRow>
</InsetGroup>

<style>
  .tts-select {
    appearance: none;
    height: 26px;
    max-width: 210px;
    padding: 0 24px 0 var(--sp-2);
    border: 1px solid var(--well-line);
    border-radius: var(--rad-control);
    background: var(--well);
    color: var(--ink);
    font: inherit;
    font-size: 12px;
  }
  .tts-select:disabled {
    opacity: 0.5;
  }
  .select-wrap {
    position: relative;
    display: inline-flex;
    align-items: center;
  }
  .select-chev {
    position: absolute;
    right: 7px;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    pointer-events: none;
  }
</style>
