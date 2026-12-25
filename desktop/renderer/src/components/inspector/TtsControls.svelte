<script lang="ts">
  /**
   * 核对台当前句听觉对照坞（2026-12-25 全面重设计）：
   *
   * - 第一层并列放「▶ 原声」与「🔊 朗读」，彻底告别藏进二级菜单的反人类操作；
   * - 右侧紧跟「引擎 · 音色」速切胶囊（如 `极速 · 雪乃 ⌄` / `系统 · Kyoko ⌄`），
   *   一眼看清当前发声配置；
   * - 点开胶囊弹出轻量 `PopoverControl`：三档引擎（系统 / 极速 / 高保真）+ 共用音色选择
   *   + 语速分段 + 截取建音色 / 音色库管理入口。
   */
  import Icon from '../Icon.svelte';
  import {
    MacButton,
    PopoverControl,
    SegmentedControl,
    SelectControl,
    type SegmentOption,
  } from '../ui';
  import TtsManagerModal from '../tts/TtsManagerModal.svelte';
  import {
    app,
    previewRange,
    setTtsSpeed,
    setTtsVoiceId,
    speakCue,
    stopTts,
    tts,
  } from '../../lib/store.svelte';
  import {
    activeTtsSummary,
    cloneEngineInfo,
    cloneEngineReady,
    switchTtsMode,
    ttsDisplayName,
    type TtsMode,
  } from '../../lib/ttsStore.svelte';
  import { openSettings } from '../../lib/settings/nav.svelte';

  let {
    index,
  }: {
    index: number;
  } = $props();

  let popOpen = $state(false);
  let modalOpen = $state(false);
  let modalAction = $state<'library' | 'extract'>('library');

  const cue = $derived(app.cues[index] ?? null);
  const summary = $derived(activeTtsSummary());
  const playingThis = $derived(tts.playing && !tts.tag && tts.index === index);
  const loadingThis = $derived(tts.loading && !tts.tag && tts.index === index);
  const blocked = $derived(!cue || tts.loading || !summary.ready);

  const zonosInfo = $derived(cloneEngineInfo('zonos3'));
  const omniInfo = $derived(cloneEngineInfo('omnivoice'));

  const modeOptions: SegmentOption[] = [
    { value: 'system', label: '系统' },
    { value: 'zonos3', label: '极速' },
    { value: 'omnivoice', label: '高保真' },
  ];

  const speedOptions: SegmentOption[] = [
    { value: '0.8', label: '0.8×' },
    { value: '1', label: '1.0×' },
    { value: '1.2', label: '1.2×' },
  ];

  const modeIcon = $derived(
    summary.mode === 'zonos3' ? 'bolt' : summary.mode === 'omnivoice' ? 'sparkle' : 'speaker',
  );

  const speedHintBadge = $derived.by(() => {
    if (summary.mode === 'system') return '零显存 · 秒出';
    if (summary.mode === 'zonos3') {
      return cloneEngineReady('zonos3') ? 'MLX · ~1 秒/句' : '未下载 · 约 1.1 GB';
    }
    return cloneEngineReady('omnivoice')
      ? omniInfo?.device === 'mps'
        ? 'MPS · ~7 秒/句'
        : 'CPU · 较慢'
      : '未下载 · 约 3.3 GB';
  });

  const playTitle = $derived.by(() => {
    if (!cue) return '先选中一条字幕';
    if (!summary.ready) return summary.reason || '当前朗读引擎未就绪';
    if (playingThis) return '停止朗读';
    return `朗读当前句（${summary.engineFull} · ${summary.voiceLabel} · ${tts.speed}×）`;
  });

  // 换句关闭弹出层并停止上一句朗读
  $effect(() => {
    void index;
    popOpen = false;
    stopTts();
  });

  function onModeChange(next: string) {
    const mode = next as TtsMode;
    switchTtsMode(mode);
  }

  function openManager(action: 'library' | 'extract') {
    popOpen = false;
    modalAction = action;
    modalOpen = true;
  }

  function goVoiceSettings() {
    popOpen = false;
    openSettings('voice');
  }
</script>

<div class="audio-dock">
  <MacButton
    variant="secondary"
    size="sm"
    class="listen-orig"
    onclick={() => {
      popOpen = false;
      if (cue) previewRange(cue.start, cue.end);
    }}
    disabled={!cue}
    title="试听这一句的原片声音"
  >
    <Icon name="play" size={10} /><span>原声</span>
  </MacButton>

  <MacButton
    variant="secondary"
    size="sm"
    active={playingThis}
    class="tts-listen {playingThis ? 'playing' : ''}"
    onclick={() => {
      popOpen = false;
      if (playingThis || loadingThis) stopTts();
      else void speakCue(index);
    }}
    disabled={blocked}
    title={playTitle}
    ariaLabel={playingThis ? '停止朗读' : '朗读当前句'}
  >
    {#if loadingThis}
      <span class="spin"></span><span>生成中</span>
    {:else if playingThis}
      <Icon name="stop" size={10} /><span>停止</span>
    {:else}
      <Icon name="speaker" size={11} /><span>朗读</span>
    {/if}
  </MacButton>

  <div class="picker-wrap">
    <PopoverControl
      bind:open={popOpen}
      align="right"
      width={276}
      panelClass="tts-pop"
      ariaLabel="朗读引擎与音色设置"
    >
      {#snippet trigger({ open: isOpen, toggle })}
        <MacButton
          variant="ghost"
          size="sm"
          active={isOpen}
          class="tts-more tts-picker {isOpen ? 'on' : ''}"
          onclick={toggle}
          ariaExpanded={isOpen}
          title={`切换朗读引擎、音色与语速（当前：${summary.engineFull} · ${summary.voiceLabel}）`}
          ariaLabel="切换朗读引擎与音色"
        >
          <span class="picker-ico" class:warn={!summary.ready}>
            <Icon name={modeIcon} size={11} />
          </span>
          <span class="picker-text">
            <b>{summary.modeShort}</b>
            <span class="picker-dot" aria-hidden="true">·</span>
            <span class="picker-voice">{summary.voiceLabel}</span>
          </span>
          <Icon name="chevron-down" size={10} />
        </MacButton>
      {/snippet}

      {#snippet children()}
        <div class="tts-pop-head">
          <span class="tts-pop-title">朗读设置</span>
          <span class="tts-pop-engine" class:warn={!summary.ready}>{speedHintBadge}</span>
        </div>

        <div class="tts-pop-field">
          <span>引擎</span>
          <SegmentedControl
            size="sm"
            block
            options={modeOptions}
            value={summary.mode}
            ariaLabel="朗读引擎"
            onchange={onModeChange}
          />
          {#if summary.mode !== 'system' && !cloneEngineReady(summary.mode)}
            <div class="tts-pop-warn">
              <span>
                {summary.mode === 'zonos3'
                  ? zonosInfo?.package_installed === false
                    ? '当前环境不支持 MLX 极速引擎'
                    : 'ZONOS3-Mini 权重未下载（约 1.1 GB）'
                  : omniInfo?.package_installed === false
                    ? '当前构建缺少 OmniVoice 依赖'
                    : 'OmniVoice 权重未下载（约 3.3 GB）'}
              </span>
              <MacButton variant="link" size="sm" onclick={goVoiceSettings}>去下载</MacButton>
            </div>
          {/if}
        </div>

        <label class="tts-pop-field">
          <span>{summary.mode === 'system' ? '系统音色' : '共用克隆音色'}</span>
          {#if summary.mode === 'system'}
            <SelectControl
              class="tts-select-wrap"
              selectClass="tts-select"
              value={tts.voiceId}
              ariaLabel="系统朗读音色"
              onchange={(e) => setTtsVoiceId(e.currentTarget.value)}
            >
              {#each tts.system as voice (voice.id)}
                <option value={voice.id}>{ttsDisplayName(voice)}</option>
              {/each}
              {#if !tts.system.length}
                <option value="">{tts.loaded ? '无可用系统语音' : '读取中…'}</option>
              {/if}
            </SelectControl>
          {:else if tts.custom.length}
            <SelectControl
              class="tts-select-wrap"
              selectClass="tts-select"
              value={tts.voiceId}
              ariaLabel="克隆朗读音色"
              onchange={(e) => setTtsVoiceId(e.currentTarget.value)}
            >
              {#each tts.custom as voice (voice.id)}
                <option value={voice.id}>
                  {voice.name}{voice.duration ? ` · ${voice.duration.toFixed(1)}s` : ''}
                </option>
              {/each}
            </SelectControl>
          {:else}
            <div class="tts-pop-empty">
              <span>还没有克隆音色</span>
              <MacButton
                variant="secondary"
                size="sm"
                onclick={() => openManager('extract')}
                disabled={!cue || !app.media}
              >
                <Icon name="mic" size={11} /><span>截取当前句</span>
              </MacButton>
            </div>
          {/if}
        </label>

        <div class="tts-pop-field">
          <span>语速</span>
          <SegmentedControl
            size="sm"
            block
            options={speedOptions}
            value={String(tts.speed)}
            ariaLabel="朗读语速"
            onchange={(v) => setTtsSpeed(Number(v))}
          />
        </div>

        <div class="tts-pop-foot">
          <MacButton
            variant="ghost"
            size="sm"
            onclick={() => openManager('extract')}
            disabled={!cue || !app.media}
            title="截取当前句原声建立克隆音色"
          >
            <Icon name="mic" size={11} /><span>截取建音色</span>
          </MacButton>
          <MacButton
            variant="ghost"
            size="sm"
            class="tts-manage-btn"
            onclick={() => openManager('library')}
            title="打开完整音色库与双模型管理"
          >
            <Icon name="gear" size={11} /><span>管理音色</span>
          </MacButton>
        </div>
      {/snippet}
    </PopoverControl>
  </div>
</div>

<TtsManagerModal
  open={modalOpen}
  cueIndex={index}
  initialAction={modalAction}
  onclose={() => (modalOpen = false)}
/>

<style>
  .audio-dock {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .audio-dock :global(.listen-orig),
  .audio-dock :global(.tts-listen) {
    flex: 0 0 auto;
    height: 26px;
    padding: 0 var(--sp-2);
    gap: var(--sp-1);
    white-space: nowrap;
  }
  .audio-dock :global(.tts-listen.playing) {
    border-color: var(--accent-line);
    background: var(--accent-soft);
    color: var(--accent-text);
  }

  .picker-wrap {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
  }
  .picker-wrap > :global(.ui-pop-wrap) {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
  }
  .picker-wrap :global(.tts-picker) {
    flex: 1 1 auto;
    width: 100%;
    min-width: 0;
    height: 26px;
    padding: 0 6px;
    gap: var(--sp-1);
    justify-content: space-between;
    color: var(--ink-2);
    font-size: var(--fs-label);
  }
  .picker-ico {
    flex: 0 0 auto;
    display: inline-flex;
    color: var(--accent-text);
  }
  .picker-ico.warn {
    color: var(--warn);
  }
  .picker-text {
    flex: 1 1 auto;
    min-width: 0;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    overflow: hidden;
  }
  .picker-text b {
    flex: 0 0 auto;
    font-weight: 600;
    color: var(--ink);
  }
  .picker-dot {
    flex: 0 0 auto;
    color: var(--ink-3);
  }
  .picker-voice {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--ink-2);
  }

  .tts-pop-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    margin-bottom: var(--sp-2);
  }
  .tts-pop-title {
    font-size: var(--fs-sm);
    font-weight: 600;
    color: var(--ink);
  }
  .tts-pop-engine {
    font-size: var(--fs-label);
    color: var(--ink-3);
    padding: 1px 6px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    font-variant-numeric: tabular-nums;
  }
  .tts-pop-engine.warn {
    color: var(--warn);
    background: var(--warn-soft);
  }
  .tts-pop-field {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .tts-pop-field + .tts-pop-field,
  .tts-pop-head + .tts-pop-field {
    margin-top: var(--sp-2);
  }
  .tts-pop-field :global(.tts-select-wrap) {
    width: 100%;
  }
  .tts-pop-warn {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--warn-soft);
    color: var(--warn);
    font-size: var(--fs-label);
  }
  .tts-pop-empty {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--well);
    color: var(--ink-2);
    font-size: var(--fs-label);
  }
  .tts-pop-foot {
    margin-top: var(--sp-2);
    padding-top: var(--sp-2);
    border-top: 0.5px solid var(--line);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-1);
  }
  .tts-pop-foot :global(.tts-manage-btn) {
    color: var(--accent-text);
  }

  .spin {
    width: 10px;
    height: 10px;
    border-radius: 50%;
    border: 1.5px solid currentColor;
    border-top-color: transparent;
    animation: tts-spin 650ms linear infinite;
  }
  @keyframes tts-spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
