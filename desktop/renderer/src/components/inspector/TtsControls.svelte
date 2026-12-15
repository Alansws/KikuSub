<script lang="ts">
  /**
   * 核对台当前条目的轻量朗读触发器（Phase 4 瘦身版：1195 行 → ~220 行）：
   *
   * - 操作行内只占一枚紧凑组合键 `[ 🔊 | ▾ ]`，退居配角、不挤占高频编辑按钮；
   * - 点 `🔊` 直接朗读 / 停止当前句；点 `▾` 弹出轻量音色 + 语速浮层；
   * - 重型音色库 CRUD、上传参考音、截取建音色、3.3GB 模型下载已迁入
   *   `TtsVoiceManager`（同时常驻「设置 → 外观与朗读」，也可从此处一键弹独立小窗）。
   *
   * ## 2026-12-10：弹层改走 `PopoverControl`（portal + 视口夹紧）
   *
   * 旧实现是 `position: absolute; right: 0` 挂在 `.tts-split` 上。B4 把 TTS 按钮挪到
   * 操作行第 2 位后，弹层向左展开，被 `aside.inspector` 的 `overflow: hidden` 与
   * `.ins-scroll` 的 `overflow-y: auto` 一起切掉了左半边——真机上只剩半个下拉框和
   * `x | 1.2x`、`管理音色`。边距再怎么调都治不了根：**弹层挂在会被裁的容器里**。
   *
   * 现在挂到 `body`（`lib/portal.ts`）并由 `computePopoverPosition()` 做上下翻转与
   * 视口夹紧。无窗口回归：`tools/shots/verify_popover_clip.mjs`。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl, SegmentedControl, SelectControl, type SegmentOption } from '../ui';
  import TtsManagerModal from '../tts/TtsManagerModal.svelte';
  import {
    app,
    cloneEngineReady,
    setTtsSpeed,
    previewRange,
    setTtsVoiceId,
    speakCue,
    stopTts,
    tts,
    ttsVoice,
  } from '../../lib/store.svelte';

  let { index }: { index: number } = $props();

  let popOpen = $state(false);
  let modalOpen = $state(false);
  let modalAction = $state<'library' | 'extract'>('library');

  const cue = $derived(app.cues[index] ?? null);
  const selectedTts = $derived(ttsVoice());
  const playingThis = $derived(tts.playing && tts.index === index);
  const loadingThis = $derived(tts.loading && tts.index === index);
  const blocked = $derived(
    tts.loading || (selectedTts?.kind === 'clone' && !cloneEngineReady()),
  );

  const engineLabel = $derived.by(() => {
    if (selectedTts?.kind === 'clone') {
      if (!tts.engine?.installed) return '克隆模型未就绪';
      return tts.engine.device === 'mps' ? 'OmniVoice · GPU' : 'OmniVoice · CPU';
    }
    return tts.engine ? '系统语音' : '读取中…';
  });

  const playTitle = $derived.by(() => {
    if (!cue) return '先选中一条字幕';
    if (selectedTts?.kind === 'clone' && !cloneEngineReady()) {
      return '克隆模型还没下载：点右侧箭头进入音色管理下载，或改用系统语音';
    }
    if (playingThis) return '停止朗读';
    // P3-2：一眼看到**当前音色名 · 引擎 · 速度**，不用点开弹层才知道用的是什么。
    const voiceName = selectedTts ? ttsDisplayName(selectedTts) : '系统语音';
    return `TTS 朗读当前句（${voiceName} · ${engineLabel} · ${tts.speed}×）`;
  });

  /** P3-2：弹层标题直接写**音色名**（不再是「朗读对照」这种泛称）。 */
  const voiceLabel = $derived(selectedTts ? ttsDisplayName(selectedTts) : '系统语音');

  const speedOptions: SegmentOption[] = [
    { value: '0.8', label: '0.8×' },
    { value: '1', label: '1.0×' },
    { value: '1.2', label: '1.2×' },
  ];

  // 换句关闭弹出层并停止上一句朗读
  $effect(() => {
    void index;
    popOpen = false;
    stopTts();
  });

  function ttsDisplayName(voice: { name: string; kind: string }): string {
    if (voice.kind !== 'system') return voice.name;
    return voice.name.replace(/\s*[（(].*[）)]\s*$/, '').trim() || voice.name;
  }

  function openManager(action: 'library' | 'extract') {
    popOpen = false;
    modalAction = action;
    modalOpen = true;
  }
</script>

<PopoverControl
  bind:open={popOpen}
  align="left"
  width={248}
  panelClass="tts-pop"
  ariaLabel="试听与朗读选项"
>
  {#snippet trigger({ open: isOpen, toggle })}
    <!-- Stage 5：`试听 ▾` 合并 Split Button。主按钮试听原声；▾ 弹层锚定在试听下方（左对齐）
         且宽度 248 落在 368px 检查器列内，不再跨栏压住舞台/走带。 -->
    <div class="tts-split listen-split">
      <MacButton
        variant="secondary"
        size="sm"
        class="listen-orig"
        onclick={() => {
          popOpen = false;
          if (cue) previewRange(cue.start, cue.end);
        }}
        title="试听这一句的原声（右侧 ▾ 选择 TTS 朗读与音色）"
      >
        <Icon name="play" size={11} /><span>试听</span>
      </MacButton>
      <MacButton
        variant="secondary"
        size="sm"
        icon
        active={isOpen}
        class="tts-more {isOpen ? 'on' : ''}"
        onclick={toggle}
        ariaExpanded={isOpen}
        title="TTS 朗读当前句 / 切换音色与语速"
        ariaLabel="朗读选项"
      >
        <Icon name="chevron-down" size={10} />
      </MacButton>
    </div>
  {/snippet}

  {#snippet children()}
    <!-- P3-2：标题直接写音色名 + 引擎，点开就知道现在用的是谁。 -->
    <div class="tts-pop-head">
      <span class="tts-pop-title">{voiceLabel}</span>
      <span class="tts-pop-engine">{engineLabel}</span>
    </div>

    <MacButton
      variant="secondary"
      size="sm"
      class="tts-listen {playingThis ? 'playing' : ''}"
      onclick={() => speakCue(index)}
      disabled={!cue || blocked}
      title={playTitle}
      ariaLabel={playingThis ? '停止朗读' : '朗读当前句'}
    >
      {#if loadingThis}
        <span class="spin"></span><span>生成中…</span>
      {:else if playingThis}
        <Icon name="stop" size={10} /><span>停止朗读</span>
      {:else}
        <Icon name="speaker" size={12} /><span>朗读当前句</span>
      {/if}
    </MacButton>

    <label class="tts-pop-field">
      <span>音色</span>
      <!-- 2026-12：裸 `<select>` → `SelectControl`（`selectClass` 保住 `.tts-select` 钩子）。 -->
      <SelectControl
        class="tts-select-wrap"
        selectClass="tts-select"
        value={tts.voiceId}
        ariaLabel="朗读音色"
        onchange={(e) => setTtsVoiceId(e.currentTarget.value)}
      >
        {#if tts.custom.length}
          <optgroup label="克隆音色">
            {#each tts.custom as voice (voice.id)}
              <option value={voice.id}>{voice.name}</option>
            {/each}
          </optgroup>
        {/if}
        <optgroup label="系统音色 · 零显存">
          {#each tts.system as voice (voice.id)}
            <option value={voice.id}>{ttsDisplayName(voice)}</option>
          {/each}
        </optgroup>
        {#if !tts.system.length && !tts.custom.length}
          <option value="">{tts.loaded ? '无可用语音' : '读取中…'}</option>
        {/if}
      </SelectControl>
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
        title="打开完整音色库管理、上传参考音与克隆模型下载"
      >
        <Icon name="gear" size={11} /><span>管理音色</span>
      </MacButton>
    </div>
  {/snippet}
</PopoverControl>

<TtsManagerModal
  open={modalOpen}
  cueIndex={index}
  initialAction={modalAction}
  onclose={() => (modalOpen = false)}
/>

<style>
  /* Split Button：两段贴合（中间一条发丝线），整体圆角。 */
  .tts-split {
    display: inline-flex;
    align-items: center;
    gap: 0;
  }
  .tts-split :global(.listen-orig) {
    height: 26px;
    padding: 0 var(--sp-2);
    gap: var(--sp-1);
    border-top-right-radius: 0;
    border-bottom-right-radius: 0;
    border-right-width: 0;
    white-space: nowrap;
  }
  .tts-split :global(.tts-more) {
    width: 22px;
    height: 26px;
    padding: 0;
    border-top-left-radius: 0;
    border-bottom-left-radius: 0;
    color: var(--ink-2);
  }
  /* 弹层里的主朗读动作：整行宽、左对齐图标 + 文案。 */
  :global(.tts-pop .tts-listen) {
    width: 100%;
    height: 28px;
    margin-bottom: var(--sp-2);
    justify-content: flex-start;
    gap: 6px;
    font-size: 12px;
    font-weight: 550;
  }
  :global(.tts-pop .tts-listen.playing) {
    border-color: var(--accent-line);
    background: var(--accent-soft);
    color: var(--accent-text);
  }

  /* 弹层本体（.tts-pop）的外框、阴影、z-index 由 `PopoverControl` 统一给，
     这里只留内容排版——它已经不在检查器的裁切范围内了。
     注意这些子节点来自本组件的 snippet，因此能吃到本组件的作用域哈希；
     外层 `.ui-pop` 属于 `PopoverControl`，不要试图从这边给它写样式。 */
  .tts-pop-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    margin-bottom: var(--sp-2);
  }
  .tts-pop-title {
    font-size: 12px;
    font-weight: 600;
    color: var(--ink);
  }
  .tts-pop-engine {
    font-size: var(--fs-label);
    color: var(--ink-3);
    padding: 1px 6px;
    border-radius: var(--rad-pill);
    background: var(--fill);
  }
  .tts-pop-field {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    font-size: 11px;
    color: var(--ink-3);
  }
  .tts-pop-field + .tts-pop-field,
  .tts-pop-head + .tts-pop-field {
    margin-top: var(--sp-2);
  }
  /* 皮肤由 SelectControl 提供，这里只让它撑满浮层宽度。 */
  .tts-pop-field :global(.tts-select-wrap) {
    width: 100%;
  }
  .tts-pop-foot {
    margin-top: var(--sp-2);
    padding-top: 6px;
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
