<script lang="ts">
  /**
   * 克隆音色库与模型管理（从旧 1195 行 TtsControls 拆出的重型管理界面）：
   *
   * 复用在两处：
   * 1. 「设置 → 外观与朗读」底部（`mode="settings"`）；
   * 2. 核对台 `🔊▾` 弹出层点击「管理音色 / 从当前句建音色」打开的独立小窗（`mode="modal"`）。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, SegmentedControl } from '../ui';
  import { confirmSheet } from '../../lib/confirmSheet.svelte';
  import {
    app,
    deleteTtsVoice,
    extractTtsVoiceFromCue,
    previewTtsVoice,
    renameTtsVoice,
    setTtsDefaultVoiceId,
    setTtsVoiceId,
    toast,
    tts,
    ttsVoice,
    updateTtsRefText,
    uploadTtsVoice,
    uploadTtsVoices,
  } from '../../lib/store.svelte';
  import {
    anyCloneEngineReady,
    cloneEngineFullLabel,
    cloneEngineInfo,
    cloneEngineReady,
    downloadTtsModel,
    setTtsCloneEngine,
    type CloneEngineKey,
  } from '../../lib/ttsStore.svelte';

  let {
    mode = 'settings',
    cueIndex = -1,
    initialAction = 'library',
  }: {
    mode?: 'settings' | 'modal';
    cueIndex?: number;
    initialAction?: 'library' | 'extract';
  } = $props();

  let managingId = $state('');
  let ttsName = $state('');
  let ttsRefText = $state('');
  let ttsSaving = $state(false);
  let uploadDraft = $state<{ path: string; name: string; refText: string } | null>(null);
  let extractDraft = $state<{ index: number; name: string; refText: string } | null>(null);
  let batch = $state<{ done: number; total: number; name: string } | null>(null);

  const cue = $derived(cueIndex >= 0 ? (app.cues[cueIndex] ?? null) : null);
  const activeKey = $derived<CloneEngineKey>(tts.cloneEngine);
  const activeDl = $derived(tts.downloads[activeKey] ?? cloneEngineInfo(activeKey)?.download ?? null);
  const downloading = $derived(activeDl?.status === 'running');
  const managingVoice = $derived(tts.custom.find((v) => v.id === managingId) ?? null);
  const selectedTts = $derived(ttsVoice());
  const readyNow = $derived(cloneEngineReady(activeKey));

  const engineLabel = $derived.by(() => {
    if (!tts.loaded) return '读取中…';
    if (!readyNow) return `${cloneEngineFullLabel(activeKey)} · 未下载`;
    return `${cloneEngineFullLabel(activeKey)} · 已就绪`;
  });

  const engineToggleOptions = [
    { value: 'zonos3', label: '极速' },
    { value: 'omnivoice', label: '高保真' },
  ];

  // 打开独立小窗且指定「从当前句建音色」时直接进入截取表单
  let appliedInitial = false;
  $effect(() => {
    if (appliedInitial) return;
    appliedInitial = true;
    if (initialAction === 'extract' && cue && app.media) {
      extractDraft = {
        index: cueIndex,
        name: `角色 ${tts.custom.length + 1}`,
        refText: cue.text,
      };
    }
  });

  function voiceSourceLabel(source: Record<string, unknown> | undefined): string {
    const kind = String(source?.kind || '');
    if (kind === 'cue') return '视频截取';
    if (kind === 'upload') return '上传';
    return '克隆';
  }

  function lastAudioDir(): string {
    try {
      const saved = localStorage.getItem('kikusub.lastAudioDir') || '';
      if (saved) return saved;
    } catch {
      /* 忽略 */
    }
    const mediaPath = app.media?.path || '';
    if (mediaPath.includes('/')) return mediaPath.slice(0, mediaPath.lastIndexOf('/'));
    return '';
  }

  function clearDrafts() {
    managingId = '';
    uploadDraft = null;
    extractDraft = null;
  }

  async function startModelDownload() {
    const key = activeKey;
    const label = cloneEngineFullLabel(key);
    const sizeText = cloneEngineInfo(key)?.approx_label ?? (key === 'zonos3' ? '约 1.1 GB' : '约 3.3 GB');
    if (
      !(await confirmSheet({
        title: `下载 ${label} 模型？`,
        message: `模型 ${sizeText}。\n\n下载后可离线使用；两套引擎共用音色库，系统语音兜底不受影响。`,
        confirmLabel: '下载',
      }))
    ) {
      return;
    }
    await downloadTtsModel(key);
  }

  async function chooseUpload() {
    const paths = await window.kikusub.pickAudio(lastAudioDir());
    if (!paths.length) return;
    try {
      const dir = paths[0].slice(0, paths[0].lastIndexOf('/'));
      if (dir) localStorage.setItem('kikusub.lastAudioDir', dir);
    } catch {
      /* 忽略 */
    }
    clearDrafts();
    if (paths.length === 1) {
      const base = paths[0].split('/').pop()?.replace(/\.[^.]+$/, '') || '新音色';
      uploadDraft = { path: paths[0], name: base, refText: '' };
      return;
    }
    const picked = paths.slice(0, 8);
    if (paths.length > 8) toast('一次最多处理 8 段音频，其余已忽略', 'warn');
    ttsSaving = true;
    batch = { done: 0, total: picked.length, name: '' };
    try {
      const created = await uploadTtsVoices(picked, (done, total, name) => {
        batch = { done, total, name };
      });
      toast(`已保存 ${created.length} 个克隆音色`, 'info');
    } catch (err) {
      toast(`上传参考音频失败：${(err as Error).message}`, 'error');
    } finally {
      ttsSaving = false;
      batch = null;
    }
  }

  function openExtract() {
    if (!app.media) {
      toast('还没有导入视频，无法截取音轨', 'warn');
      return;
    }
    if (!cue) {
      toast('先在字幕表里选中一句，再截取它的声音', 'warn');
      return;
    }
    clearDrafts();
    extractDraft = {
      index: cueIndex,
      name: `角色 ${tts.custom.length + 1}`,
      refText: cue.text,
    };
  }

  async function confirmUpload() {
    if (!uploadDraft) return;
    const draft = uploadDraft;
    if (!draft.name.trim()) {
      toast('先给音色起个名字', 'warn');
      return;
    }
    ttsSaving = true;
    try {
      await uploadTtsVoice(draft.name.trim(), draft.path, draft.refText.trim());
      uploadDraft = null;
    } catch (err) {
      toast(`上传参考音频失败：${(err as Error).message}`, 'error');
    } finally {
      ttsSaving = false;
    }
  }

  async function confirmExtract() {
    if (!extractDraft) return;
    const draft = extractDraft;
    if (!draft.name.trim()) {
      toast('先给音色起个名字', 'warn');
      return;
    }
    ttsSaving = true;
    try {
      await extractTtsVoiceFromCue(draft.index, draft.name.trim(), draft.refText.trim());
      extractDraft = null;
    } catch (err) {
      toast(`截取音色失败：${(err as Error).message}`, 'error');
    } finally {
      ttsSaving = false;
    }
  }

  function openManage(id: string) {
    const voice = tts.custom.find((v) => v.id === id);
    if (!voice) return;
    uploadDraft = null;
    extractDraft = null;
    managingId = id;
    ttsName = voice.name;
    ttsRefText = voice.ref_text || '';
    setTtsVoiceId(id);
  }

  async function saveManage() {
    if (!managingVoice) return;
    ttsSaving = true;
    try {
      if (ttsName.trim() && ttsName.trim() !== managingVoice.name) {
        await renameTtsVoice(managingVoice.id, ttsName.trim());
      }
      if (ttsRefText.trim() !== (managingVoice.ref_text || '').trim()) {
        await updateTtsRefText(managingVoice.id, ttsRefText.trim());
      }
      managingId = '';
    } catch (err) {
      toast(`保存音色失败：${(err as Error).message}`, 'error');
    } finally {
      ttsSaving = false;
    }
  }

  async function removeVoice(id: string, name: string) {
    if (
      !(await confirmSheet({
        title: '删除音色？',
        message: `删除音色「${name}」？参考音频会一起删掉。`,
        confirmLabel: '删除',
        destructive: true,
      }))
    ) return;
    try {
      await deleteTtsVoice(id);
      if (tts.defaultVoiceId === id) setTtsDefaultVoiceId('');
      if (managingId === id) managingId = '';
      toast('音色已删除', 'info');
    } catch (err) {
      toast(`删除音色失败：${(err as Error).message}`, 'error');
    }
  }

  async function previewVoice(id: string) {
    setTtsVoiceId(id);
    await previewTtsVoice();
  }

  function makeDefault(id: string, name: string) {
    setTtsDefaultVoiceId(id);
    toast(`默认朗读音色已设为「${name}」`);
  }

  function openVoicesDir() {
    if (!tts.voicesDir) {
      toast('还没有音色目录，先保存一个音色', 'warn');
      return;
    }
    void window.kikusub.openPath(tts.voicesDir);
  }
</script>

<div class="tvm" class:in-settings={mode === 'settings'}>
  <div class="tvm-top">
    <div class="tvm-top-left">
      <span class="tvm-engine" class:ready={readyNow} class:warn={!readyNow}>
        <i class="tvm-dot" aria-hidden="true"></i>{engineLabel}
      </span>
      {#if mode === 'modal'}
        <SegmentedControl
          size="sm"
          options={engineToggleOptions}
          value={activeKey}
          ariaLabel="试听克隆引擎"
          onchange={(v) => setTtsCloneEngine(v as CloneEngineKey)}
        />
      {/if}
    </div>
    <div class="tvm-top-acts">
      <MacButton
        variant="secondary"
        size="sm"
        onclick={chooseUpload}
        title="上传 3–10 秒参考音频（单人干声、无背景音乐）；支持多选批量建音色"
      >
        <Icon name="export" size={11} /><span>上传参考音</span>
      </MacButton>
      {#if mode === 'modal' || (cue && app.media)}
        <MacButton
          variant="secondary"
          size="sm"
          onclick={openExtract}
          disabled={!cue || !app.media}
          title="从当前选中的字幕原声精准切片建立克隆音色"
        >
          <Icon name="mic" size={11} /><span>从当前句截取</span>
        </MacButton>
      {/if}
      <MacButton
        variant="ghost"
        size="sm"
        onclick={openVoicesDir}
        disabled={!tts.voicesDir}
        title="在访达中打开音色目录"
      >
        <Icon name="folder" size={11} /><span>音色目录</span>
      </MacButton>
    </div>
  </div>

  {#if downloading}
    <div
      class="tvm-progress-card"
      role="progressbar"
      aria-label="克隆模型下载进度"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={activeDl?.percent ?? 0}
    >
      <div class="tvm-progress-head">
        <span>{activeDl?.stage || '正在下载…'}</span>
        <b>{activeDl?.percent ?? 0}%</b>
      </div>
      <div class="tvm-progress"><div style="width:{activeDl?.percent ?? 0}%"></div></div>
    </div>
  {:else if !readyNow && (mode === 'modal' || !anyCloneEngineReady())}
    <div class="tvm-dl-row">
      <span class="tvm-dl-note">
        下载 {cloneEngineFullLabel(activeKey)} 后即可按角色声线朗读（两套克隆引擎共用音色库）
      </span>
      <MacButton
        variant="primary"
        size="sm"
        onclick={startModelDownload}
        disabled={!cloneEngineInfo(activeKey)?.package_installed}
      >
        <Icon name="export" size={11} />
        <span>下载 · {cloneEngineInfo(activeKey)?.approx_label ?? (activeKey === 'zonos3' ? '约 1.1 GB' : '约 3.3 GB')}</span>
      </MacButton>
    </div>
  {/if}

  {#if batch}
    <div class="tvm-batch">
      正在创建音色 {batch.done}/{batch.total}{batch.name ? ` · ${batch.name}` : ''}
    </div>
  {/if}

  {#if uploadDraft}
    <div class="tvm-form">
      <div class="tvm-form-head">
        <span title={uploadDraft.path}>上传参考音：{uploadDraft.path.split('/').pop()}</span>
      </div>
      <label class="tvm-field">
        <span>音色名</span>
        <input bind:value={uploadDraft.name} maxlength="40" placeholder="角色名" />
      </label>
      <label class="tvm-field">
        <span>参考音频日文</span>
        <textarea
          bind:value={uploadDraft.refText}
          rows="2"
          placeholder="这段参考音频的台词，用于对齐声线（可留空）"
        ></textarea>
      </label>
      <p class="tvm-hint">单人干声效果最好；会自动去首尾静音并统一响度，超过 10 秒只保留前 10 秒。</p>
      <div class="tvm-form-acts">
        <MacButton variant="ghost" size="sm" onclick={() => (uploadDraft = null)}>取消</MacButton>
        <MacButton variant="primary" size="sm" onclick={confirmUpload} disabled={ttsSaving}>
          {ttsSaving ? '保存中…' : '保存音色'}
        </MacButton>
      </div>
    </div>
  {/if}

  {#if extractDraft}
    {@const ec = app.cues[extractDraft.index]}
    <div class="tvm-form">
      <div class="tvm-form-head">
        <span>从当前句截取：{ec ? `${ec.start.toFixed(1)}–${ec.end.toFixed(1)}s` : '当前句'}</span>
      </div>
      <label class="tvm-field">
        <span>音色名</span>
        <input bind:value={extractDraft.name} maxlength="40" placeholder="角色名" />
      </label>
      <label class="tvm-field">
        <span>参考音频日文</span>
        <textarea
          bind:value={extractDraft.refText}
          rows="2"
          placeholder="这段参考音频的台词，用于对齐声线（可留空）"
        ></textarea>
      </label>
      <p class="tvm-hint">从当前音轨精准切片，前后留 0.2 秒上下文并统一参考响度。</p>
      <div class="tvm-form-acts">
        <MacButton variant="ghost" size="sm" onclick={() => (extractDraft = null)}>取消</MacButton>
        <MacButton variant="primary" size="sm" onclick={confirmExtract} disabled={ttsSaving}>
          {ttsSaving ? '截取中…' : '建立音色'}
        </MacButton>
      </div>
    </div>
  {/if}

  {#if managingVoice}
    <div class="tvm-form">
      <div class="tvm-form-head">
        <span>
          编辑音色 · {managingVoice.duration ? `${managingVoice.duration.toFixed(1)}s 参考音频` : '参考音频'}
        </span>
        <button
          type="button"
          class="tvm-link"
          onclick={() => previewVoice(managingVoice.id)}
          disabled={tts.loading}
        >
          <Icon name="speaker" size={11} />{tts.loading && tts.index === -1 ? '生成中…' : '试听'}
        </button>
      </div>
      <label class="tvm-field">
        <span>音色名</span>
        <input bind:value={ttsName} maxlength="40" placeholder="角色名" />
      </label>
      <label class="tvm-field">
        <span>参考音频日文</span>
        <textarea
          bind:value={ttsRefText}
          rows="2"
          placeholder="这段参考音频的台词，用于对齐声线（可留空）"
        ></textarea>
      </label>
      <div class="tvm-form-acts">
        <MacButton
          variant="destructive"
          size="sm"
          onclick={() => removeVoice(managingVoice.id, managingVoice.name)}
        >
          删除
        </MacButton>
        <span class="tvm-spacer"></span>
        <MacButton variant="ghost" size="sm" onclick={() => (managingId = '')}>取消</MacButton>
        <MacButton variant="primary" size="sm" onclick={saveManage} disabled={ttsSaving}>
          {ttsSaving ? '保存中…' : '保存'}
        </MacButton>
      </div>
    </div>
  {/if}

  <div class="tvm-lib">
    <div class="tvm-lib-head">
      <span>克隆音色库（{tts.custom.length}）</span>
      {#if selectedTts}
        <span class="tvm-cur">当前：{selectedTts.name}</span>
      {/if}
    </div>
    {#if !tts.custom.length}
      <p class="tvm-hint">
        还没有保存的克隆音色。上传 3–10 秒单人干声，或在核对台选中一句后点「从当前句截取」即可建立。
      </p>
    {:else}
      <div class="tvm-list">
        {#each tts.custom as voice (voice.id)}
          <div class="tvm-row" class:active={voice.id === tts.voiceId}>
            <button
              type="button"
              class="tvm-pick"
              onclick={() => setTtsVoiceId(voice.id)}
              title="切换为当前朗读音色"
            >
              <span class="tvm-name">{voice.name}</span>
              <span class="tvm-meta">
                {voice.duration ? `${voice.duration.toFixed(1)}s` : '—'} · {voiceSourceLabel(voice.source)}
              </span>
            </button>
            <div class="tvm-row-acts">
              <button
                type="button"
                class="tvm-icon-btn"
                onclick={() => previewVoice(voice.id)}
                disabled={tts.loading}
                title="试听"
                aria-label={`试听「${voice.name}」`}
              >
                <Icon name="speaker" size={11} />
              </button>
              <button
                type="button"
                class="tvm-icon-btn star"
                class:on={tts.defaultVoiceId === voice.id}
                onclick={() => makeDefault(voice.id, voice.name)}
                title={tts.defaultVoiceId === voice.id ? '已是默认音色' : '设为默认音色'}
                aria-label={`把「${voice.name}」设为默认`}
              >
                <Icon name="star" size={11} />
              </button>
              <button
                type="button"
                class="tvm-icon-btn"
                onclick={() => openManage(voice.id)}
                title="重命名 / 参考文本 / 删除"
                aria-label={`编辑「${voice.name}」`}
              >
                <Icon name="pencil" size={11} />
              </button>
            </div>
          </div>
        {/each}
      </div>
    {/if}
  </div>
</div>

<style>
  .tvm {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    min-width: 0;
  }
  .tvm.in-settings {
    margin-top: var(--sp-3);
    padding: var(--sp-3);
    border-radius: var(--rad-card);
    background: var(--surface);
    border: 0.5px solid var(--line);
  }
  .tvm-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: var(--sp-2);
  }
  .tvm-top-left {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--sp-2);
  }
  .tvm-top-acts {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
  }
  .tvm-engine {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 22px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--fill);
    color: var(--ink-2);
    font-size: 11px;
    font-weight: 500;
  }
  .tvm-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--ink-3);
  }
  .tvm-engine.ready .tvm-dot {
    background: var(--success);
  }
  .tvm-engine.warn .tvm-dot {
    background: var(--warn);
  }

  .tvm-dl-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--well);
    border: 0.5px solid var(--line);
  }
  .tvm-dl-note {
    font-size: 11.5px;
    line-height: 16px;
    color: var(--ink-2);
    min-width: 0;
  }
  .tvm-progress-card {
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--well);
    border: 0.5px solid var(--line);
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .tvm-progress-head {
    display: flex;
    justify-content: space-between;
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .tvm-progress {
    height: 4px;
    border-radius: 2px;
    background: var(--line);
    overflow: hidden;
  }
  .tvm-progress > div {
    height: 100%;
    background: var(--accent);
    transition: width 150ms linear;
  }
  .tvm-batch {
    font-size: 11.5px;
    color: var(--accent-text);
  }

  .tvm-form {
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--well);
    border: 1px solid var(--well-line);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .tvm-form-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    font-size: 12px;
    font-weight: 600;
    color: var(--ink);
  }
  .tvm-link {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--accent-text);
    font: inherit;
    font-size: 11.5px;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    cursor: pointer;
  }
  .tvm-field {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .tvm-field input,
  .tvm-field textarea {
    width: 100%;
    padding: 5px var(--sp-2);
    border: 1px solid var(--well-line);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    font-size: 12px;
    resize: vertical;
  }
  .tvm-field input:focus,
  .tvm-field textarea:focus {
    outline: none;
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 2px var(--accent-soft);
  }
  .tvm-form-acts {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: var(--sp-2);
  }
  .tvm-spacer {
    flex: 1;
  }
  .tvm-hint {
    margin: 0;
    font-size: 11.5px;
    line-height: 17px;
    color: var(--ink-3);
  }

  .tvm-lib {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .tvm-lib-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 11.5px;
    font-weight: 600;
    color: var(--ink-2);
  }
  .tvm-cur {
    font-weight: 400;
    color: var(--ink-3);
  }
  .tvm-list {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    max-height: 220px;
    overflow-y: auto;
  }
  .tvm-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--well);
    border: 1px solid transparent;
  }
  .tvm-row.active {
    border-color: var(--accent-line);
    background: var(--accent-soft);
  }
  .tvm-pick {
    flex: 1 1 auto;
    min-width: 0;
    appearance: none;
    border: 0;
    background: transparent;
    text-align: left;
    display: flex;
    flex-direction: column;
    gap: 1px;
    cursor: pointer;
    padding: 2px 0;
  }
  .tvm-name {
    font-size: 12.5px;
    font-weight: 500;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .tvm-meta {
    font-size: 11px;
    color: var(--ink-3);
  }
  .tvm-row-acts {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 2px;
  }
  .tvm-icon-btn {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink-3);
    width: 24px;
    height: 24px;
    border-radius: 4px;
    display: grid;
    place-items: center;
    cursor: pointer;
  }
  .tvm-icon-btn:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .tvm-icon-btn.star.on {
    color: var(--warn);
  }
</style>
