<script lang="ts">
  import Icon from './Icon.svelte';
  import { MacButton } from './ui';
  import { app, relinkOfflineSession, toast } from '../lib/store.svelte';
  import { offlineSessionLabel } from '../lib/sessionResume';

  let relinking = $state(false);

  async function relink() {
    if (relinking) return;
    const path = await window.kikusub.pickMedia();
    if (!path) return;
    relinking = true;
    try {
      await relinkOfflineSession(path);
      if (!app.media) toast('没有打开媒体，请重新选择文件', 'error');
    } catch (err) {
      toast(`重新关联失败：${(err as Error).message}`, 'error');
    } finally {
      relinking = false;
    }
  }
</script>

{#if app.lastSessionOffline && !app.media}
  <section class="offline-card" aria-label="上次工程离线">
    <span class="offline-icon"><Icon name="film" size={18} /></span>
    <div class="offline-copy">
      <strong>上次工程离线</strong>
      <span title={app.lastSessionOffline.path}>{offlineSessionLabel(app.lastSessionOffline)}</span>
      <small>字幕、译文与进度都还在。接回硬盘后可继续，也可以重新定位文件。</small>
    </div>
    <div class="offline-actions">
      <MacButton variant="secondary" size="sm" disabled={relinking} onclick={relink}>
        {relinking ? '正在重新定位…' : '重新定位文件'}
      </MacButton>
      <MacButton variant="primary" size="sm" onclick={() => (app.lastSessionOffline = null)}>
        稍后再说
      </MacButton>
    </div>
  </section>
{/if}

<style>
  .offline-card {
    display: flex;
    align-items: center;
    gap: var(--sp-4);
    padding: var(--sp-4);
    margin-bottom: var(--sp-5);
    border: 1px solid var(--accent-line);
    border-radius: var(--rad-card);
    background: var(--accent-soft);
  }
  .offline-icon {
    display: grid;
    place-items: center;
    flex: 0 0 36px;
    height: 36px;
    border-radius: var(--rad-sheet);
    background: var(--raise);
    color: var(--accent-text);
  }
  .offline-copy {
    display: flex;
    flex: 1;
    min-width: 0;
    flex-direction: column;
    gap: 3px;
  }
  .offline-copy strong { font-size: 13px; font-weight: 600; }
  .offline-copy > span {
    overflow: hidden;
    color: var(--ink-2);
    font-size: 12px;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .offline-copy small { color: var(--ink-3); font-size: 11.5px; }
  .offline-actions { display: flex; flex: 0 0 auto; gap: var(--sp-2); }
  @media (max-width: 760px) {
    .offline-card { flex-wrap: wrap; }
    .offline-actions { width: 100%; justify-content: flex-end; }
  }
</style>
