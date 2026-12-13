<script lang="ts">
  /**
   * 冷启动「发现本片人名」面板（2026-12-13 · Q1-S3）。
   *
   * 解决的是用户的第一句抱怨：**面对未知影片根本不知道片里有几个角色**。
   *
   * 这一屏的全部价值在于「把 200 条压成几条」并且**同一行里摊开两台引擎的写法**：
   * 主稿写 `甘夏`、副稿写 `栞菜`，用户不用翻台本就能一眼看穿 ASR 听错了。
   * 所以卡片第二条永远显示副稿原文，且当两台引擎不一致时高亮。
   *
   * 纯本地 0 token（`core/glossary_scan.discover_anchors`）：不发任何网络请求。
   */
  import Icon from '../Icon.svelte';
  import { IconButton, MacButton } from '../ui';
  import type { GlossaryAnchor } from '../../lib/glossaryApi';

  let {
    anchors = null,
    busy = false,
    ondiscover,
    onadopt,
    onaudition,
  }: {
    anchors?: GlossaryAnchor[] | null;
    busy?: boolean;
    ondiscover: () => void;
    onadopt: (anchor: GlossaryAnchor) => void;
    onaudition?: (anchor: GlossaryAnchor) => void;
  } = $props();

  const primary = $derived((anchors ?? []).filter((item) => item.kind === 'person'));
  const low = $derived((anchors ?? []).filter((item) => item.kind !== 'person'));
  let showLow = $state(false);
</script>

<div class="dg">
  <div class="dg-head">
    <span class="dg-title">
      发现本片人名
      <span class="dg-hint">纯本地 · 0 token</span>
    </span>
    <MacButton variant="secondary" size="sm" disabled={busy} onclick={ondiscover}>
      <Icon name="search" size={11} />
      <span>{busy ? '扫描中…' : anchors ? '重新发现' : '开始发现'}</span>
    </MacButton>
  </div>

  {#if anchors === null}
    <p class="dg-empty">
      点「开始发现」，会按<b>自我介绍句式</b>与<b>敬称呼告</b>把全片压成几条候选，
      并把两台引擎在同一句里的不同写法并排摊开——名字一旦确认，切到别的音轨也照样生效。
    </p>
  {:else if !anchors.length}
    <p class="dg-empty">没有找到人名锚点。可以回到「角色」分区手动添加。</p>
  {:else}
    {#if primary.length}
      <div class="dg-list">
        {#each primary as anchor (anchor.cue_index + '|' + anchor.text)}
          <div class="dg-card">
            <div class="dg-main">
              <b class="dg-name">{anchor.text}</b>
              <span class="dg-reason">{anchor.reason}</span>
              <MacButton
                variant="ghost"
                size="sm"
                class="dg-tc"
                title="跳到这一句试听"
                onclick={() => onaudition?.(anchor)}
              >
                <Icon name="play" size={9} />
                #{anchor.cue_index}
              </MacButton>
            </div>
            <div class="dg-lines">
              <span class="dg-line"><i>主</i>{anchor.line}</span>
              {#if anchor.alt_line && anchor.alt_line !== anchor.line}
                <span class="dg-line alt"><i>副</i>{anchor.alt_line}</span>
              {/if}
            </div>
            <div class="dg-actions">
              {#if anchor.suggested?.aliases?.length}
                <span class="dg-alias">将一并收为别名：{anchor.suggested.aliases.join('、')}</span>
              {/if}
              <MacButton variant="primary" size="sm" onclick={() => onadopt(anchor)}>
                建为角色
              </MacButton>
            </div>
          </div>
        {/each}
      </div>
    {:else}
      <p class="dg-empty">没有高优先级的人名锚点，只有下面这些低优先级候选。</p>
    {/if}

    {#if low.length}
      <MacButton variant="ghost" size="sm" class="dg-low-toggle" onclick={() => (showLow = !showLow)}>
        {showLow ? '收起' : '还有'} {low.length} 条低优先级（敬称非人名称谓 / 高频片假名）
      </MacButton>
      {#if showLow}
        <div class="dg-low">
          {#each low as anchor (anchor.cue_index + '|' + anchor.text)}
            <div class="dg-low-row">
              <span class="dg-low-name">{anchor.text}</span>
              <span class="dg-reason">{anchor.reason}</span>
              <IconButton
                label={`试听 ${anchor.text}`}
                onclick={() => onaudition?.(anchor)}
                size="sm"
              >
                <Icon name="play" size={10} />
              </IconButton>
              <MacButton variant="ghost" size="sm" onclick={() => onadopt(anchor)}>
                建为角色
              </MacButton>
            </div>
          {/each}
        </div>
      {/if}
    {/if}
  {/if}
</div>

<style>
  .dg {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .dg-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .dg-title {
    display: inline-flex;
    align-items: baseline;
    gap: 6px;
    color: var(--ink);
    font-size: var(--fs-body);
    font-weight: 600;
  }
  .dg-hint {
    color: var(--ink-3);
    font-size: var(--fs-label);
    font-weight: 400;
  }
  .dg-empty {
    margin: 0;
    padding: var(--sp-3);
    border: 1px dashed var(--line);
    border-radius: var(--rad-card);
    color: var(--ink-3);
    font-size: var(--fs-sm);
    line-height: var(--lh-sm);
  }
  .dg-list {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .dg-card {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: var(--sp-2) var(--sp-3);
    border: 1px solid var(--line);
    border-radius: var(--rad-card);
    background: var(--surface);
  }
  .dg-main {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .dg-name {
    color: var(--ink);
    font-size: var(--fs-ui);
  }
  .dg-reason {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--ink-3);
    font-size: var(--fs-label);
  }
  .dg-tc {
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: 2px;
    border: 1px solid var(--line);
    border-radius: var(--rad-pill);
    padding: 0 5px;
    background: transparent;
    color: var(--ink-3);
    font-size: var(--fs-mono);
    font-family: var(--font-mono);
    cursor: pointer;
  }
  .dg-tc:hover {
    border-color: var(--accent-line);
    color: var(--accent-text);
  }
  .dg-lines {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .dg-line {
    display: flex;
    gap: 5px;
    color: var(--ink-2);
    font-size: var(--fs-sm);
    line-height: var(--lh-sm);
    word-break: break-all;
  }
  .dg-line i {
    flex: none;
    width: 12px;
    color: var(--ink-3);
    font-style: normal;
    font-size: var(--fs-mono);
  }
  .dg-line.alt {
    color: var(--warn);
  }
  .dg-actions {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .dg-alias {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--ink-3);
    font-size: var(--fs-label);
  }
  .dg-low-toggle {
    align-self: flex-start;
    border: 0;
    padding: 0;
    background: transparent;
    color: var(--ink-3);
    font-size: var(--fs-label);
    cursor: pointer;
  }
  .dg-low-toggle:hover {
    color: var(--accent-text);
  }
  .dg-low {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .dg-low-row {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 2px var(--sp-2);
    border-radius: var(--rad-control);
  }
  .dg-low-row:hover {
    background: var(--line-2);
  }
  .dg-low-name {
    flex: none;
    max-width: 45%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
</style>
