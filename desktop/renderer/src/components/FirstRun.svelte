<script lang="ts">
  import Icon from './Icon.svelte';
  import EngineSetup from './EngineSetup.svelte';
  import { InsetGroup, InsetRow, MacButton } from './ui';

  let {
    defaultDir,
    currentDir,
    dataDir,
    ffmpeg,
    ondone,
  }: {
    defaultDir: string;
    currentDir: string;
    dataDir: string;
    ffmpeg: string;
    ondone: () => void;
  } = $props();

  let picked = $state('');
  const chosen = $derived(picked || currentDir || defaultDir);
  let busy = $state(false);
  let error = $state('');
  let step = $state<'dir' | 'engines'>('dir');

  async function pick() {
    error = '';
    try {
      const dir = await window.kikusub.pickModelsDir();
      if (dir) picked = dir;
    } catch (err) {
      error = (err as Error).message;
    }
  }

  async function start() {
    if (busy) return;
    error = '';
    busy = true;
    try {
      await window.kikusub.completeSetup(chosen);
      step = 'engines';
    } catch (err) {
      error = (err as Error).message || '无法使用这个目录';
    } finally {
      busy = false;
    }
  }
</script>

{#if step === 'engines'}
  <EngineSetup ondone={ondone} />
{:else}
<div class="setup-overlay">
  <div class="setup-card">
    <div class="logo">KikuSub</div>
    <h1>欢迎使用 KikuSub</h1>
    <p class="lead">
      所有识别与压制均在本地完成。语音模型体积较大（0.2–4 GB，支持放在外置硬盘），请先选定保存目录；后续随时可在「偏好设置」里更改。
    </p>

    <InsetGroup title="存储位置">
      <InsetRow label="模型目录" sublabel={chosen}>
        <MacButton variant="secondary" size="sm" onclick={pick} disabled={busy}>
          选择其他位置
        </MacButton>
      </InsetRow>
      <InsetRow label="数据与输出" sublabel={dataDir} compact />
    </InsetGroup>

    {#if !ffmpeg}
      <div class="warn">
        <Icon name="warn" size={13} />
        <span>
          没有检测到 ffmpeg。导入视频前需要先安装它（推荐 <code>brew install ffmpeg</code>），否则抽取音轨会失败。
        </span>
      </div>
    {/if}

    {#if error}
      <div class="error">{error}</div>
    {/if}

    <div class="setup-actions">
      <MacButton variant="primary" size="lg" onclick={start} disabled={busy}>
        {busy ? '正在准备…' : '使用此位置并继续'}
      </MacButton>
    </div>

    <div class="fine">模型只在本机使用，不会上传。第一次转写前可在设置页按需下载。</div>
  </div>
</div>
{/if}

<style>
  .setup-overlay {
    position: fixed;
    inset: 0;
    z-index: 320;
    display: grid;
    place-items: center;
    padding: var(--sp-8);
    background: var(--canvas);
    -webkit-app-region: drag;
  }
  .setup-card {
    width: min(560px, 100%);
    background: var(--raise);
    border: 0.5px solid var(--line);
    border-radius: var(--rad-sheet);
    box-shadow: var(--shadow-pop);
    padding: var(--sp-6) var(--sp-6) var(--sp-5);
    -webkit-app-region: no-drag;
  }
  .logo {
    font-size: 11.5px;
    font-weight: 600;
    letter-spacing: 0.08em;
    color: var(--accent-text);
    text-transform: uppercase;
  }
  h1 {
    margin: var(--sp-2) 0 var(--sp-2);
    font-size: 20px;
    line-height: 28px;
    font-weight: 650;
    letter-spacing: -0.02em;
    color: var(--ink);
  }
  .lead {
    margin: 0 0 var(--sp-4);
    font-size: 12.5px;
    line-height: 1.6;
    color: var(--ink-2);
  }
  .warn,
  .error {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    margin-top: var(--sp-3);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    font-size: 12px;
    line-height: 1.5;
  }
  .warn {
    color: var(--warn);
    background: var(--warn-soft);
  }
  .error {
    color: var(--danger);
    background: var(--danger-soft);
  }
  code {
    font-family: var(--font-mono);
    background: var(--well);
    border-radius: var(--rad-xs);
    padding: 0 var(--sp-1);
  }
  .setup-actions {
    display: flex;
    justify-content: flex-end;
    gap: var(--sp-2);
    margin-top: var(--sp-5);
  }
  .fine {
    margin-top: var(--sp-3);
    font-size: 11px;
    color: var(--ink-3);
    text-align: right;
  }
</style>
