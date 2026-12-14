<script lang="ts">
  /**
   * 专名词表抽屉（2026-12-13 · Q1-S3 重构）。
   *
   * ## 为什么从 `ModalSheet` 换成右侧非模态抽屉
   *
   * v1 名义上叫 Drawer，实际是 `ModalSheet` 居中弹窗：**挡住字幕和播放器**，
   * 而这件事的全部用法就是「一边听原声一边改名字」。所以这一版：
   *
   * - 贴在 `StatusBar` 上方从右侧滑出，宽 420px，`position: fixed` + 半透明模糊；
   * - **不遮画面**：核对台的画面与字幕表在它左边继续可点、可播；
   * - 点空白处不关闭（非模态抽屉没有 scrim），只有 `Esc` 与右上角 `×` 关闭。
   *
   * ## 挂载点
   *
   * 由 `App.svelte` 顶层挂载一次（和 `AgentMonitorDrawer` 同位置），**不再**由
   * Polish / Translate / Reshape 三个视图各挂一份——那三份各自持有 DOM，
   * 打开时会出现三个一模一样的弹窗。
   *
   * ## 四个入口共用一个开关
   *
   * `glossary.open` 是唯一状态：核对台顶栏、转写页胶囊、润色 / 重排 / 翻译顶栏
   * 都只写这一个布尔值，所以「在哪个页面打开」不会影响内容。
   */
  import Icon from '../Icon.svelte';
  import { untrack } from 'svelte';
  import { IconButton, MacButton, SegmentedControl } from '../ui';
  import EntityCard from './EntityCard.svelte';
  import DiscoverPanel from './DiscoverPanel.svelte';
  import ScanQueuePanel from './ScanQueuePanel.svelte';
  import { confirmSheet } from '../../lib/confirmSheet.svelte';
  import { hitCountsByEntity } from '../../lib/glossaryQueue';
  import { jumpToCue, app, toast } from '../../lib/store.svelte';
  import {
    adoptAnchor,
    applyHits,
    blankEntity,
    clearScan,
    discoverAnchors,
    glossary,
    loadGlossary,
    rememberHitAsAlias,
    saveGlossaryEntries,
    scanFilm,
    togglePick,
    type GlossaryAnchor,
    type GlossaryEntity,
    type GlossaryHit,
  } from '../../lib/glossary.svelte';
  import type { GlossaryEntityPayload } from '../../lib/glossaryApi';

  let panelEl = $state<HTMLElement | null>(null);

  const TABS = [
    { value: 'entities', label: '角色' },
    { value: 'discover', label: '发现人名' },
    { value: 'scan', label: '全片巡检' },
  ];

  // 每个实体的「精确 / 疑似」计数：纯逻辑在 `lib/glossaryQueue.ts`（有单测）。
  const hitCounts = $derived(hitCountsByEntity(glossary.scan));

  // 打开时拉一次词表：作用域可能因为换片而变，缓存键由 loadGlossary 自己判。
  // 依赖只显式读 `glossary.open` / `app.media?.id`；函数内部的状态读取一律 untrack，
  // 否则「写 loadedKey」会把本 effect 重新唤醒（2026-12-14 T1 无限闪烁）。
  $effect(() => {
    if (!glossary.open) return;
    void app.media?.id;
    untrack(() => void loadGlossary());
  });

  // Esc 关闭（非模态抽屉不抢焦点，所以监听挂在 window 上）。
  $effect(() => {
    if (!glossary.open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        // 输入框里的 Esc 交给输入框自己处理（取消编辑），不关抽屉。
        const tag = (e.target as HTMLElement | null)?.tagName;
        if (tag === 'INPUT' || tag === 'TEXTAREA') return;
        glossary.open = false;
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  async function patchEntity(entity: GlossaryEntity, patch: Partial<GlossaryEntity>) {
    const next: GlossaryEntityPayload[] = glossary.entries.map((item) =>
      item.id === entity.id ? { ...item, ...patch } : item,
    );
    await saveGlossaryEntries(next);
  }

  async function removeEntity(entity: GlossaryEntity) {
    const ok = await confirmSheet({
      title: `删除「${entity.canonical || '这条'}」？`,
      message: '只删这张专名卡，已经改过的字幕不受影响。',
      confirmLabel: '删除',
      destructive: true,
    });
    if (!ok) return;
    await saveGlossaryEntries(glossary.entries.filter((item) => item.id !== entity.id));
  }

  async function addEntity() {
    const next: GlossaryEntityPayload[] = [...glossary.entries, blankEntity()];
    await saveGlossaryEntries(next);
  }

  async function switchScope(value: string) {
    if (value === glossary.scope) return;
    // 切作用域 = 把当前这份词表搬到新落点（服务端原子落盘），不是「换个空表」。
    const ok = await saveGlossaryEntries(
      glossary.entries.map((item) => ({ ...item })),
      value === 'media' ? 'media' : 'series',
    );
    if (ok) {
      toast(
        value === 'media'
          ? '已收窄为「仅本片」：别的音轨不再共享这份词表'
          : '已扩大为「本系列」：同目录下的其它音轨 / 分集共享这份词表',
      );
    }
  }

  /** 跳句试听：核对台外（转写 / 润色页）也能用——`jumpToCue` 只动播放状态。 */
  function audition(index: number) {
    jumpToCue(Math.max(0, index - 1), { seek: true });
  }

  function auditionHit(hit: GlossaryHit) {
    audition(hit.cue_index);
  }

  function auditionAnchor(anchor: GlossaryAnchor) {
    audition(anchor.cue_index);
  }

  async function clearAll() {
    if (!glossary.entries.length) return;
    const ok = await confirmSheet({
      title: '清空整份专名词表？',
      message: `将删除全部 ${glossary.entries.length} 张专名卡（含别名与译名）。已改过的字幕不受影响。`,
      confirmLabel: '清空词表',
      destructive: true,
    });
    if (!ok) return;
    await saveGlossaryEntries([]);
  }
</script>

{#if glossary.open}
  <aside class="gl-drawer" bind:this={panelEl} aria-label="专名词表" data-gl-drawer>
    <div class="gl-head">
      <div class="gl-head-main">
        <span class="gl-title">
          <Icon name="book" size={12} />
          专名词表
        </span>
        <SegmentedControl
          options={[
            { value: 'series', label: '本系列目录' },
            { value: 'media', label: '仅本片' },
          ]}
          value={glossary.scope}
          size="sm"
          onchange={(value) => void switchScope(value)}
        />
      </div>
      <IconButton label="关闭专名词表" size="sm" onclick={() => (glossary.open = false)}>
        <Icon name="close" size={12} />
      </IconButton>
    </div>

    <div class="gl-tabs">
      <SegmentedControl
        options={TABS}
        value={glossary.tab}
        size="sm"
        block
        onchange={(value) => (glossary.tab = value as typeof glossary.tab)}
      />
    </div>

    <div class="gl-body">
      {#if glossary.tab === 'entities'}
        <div class="gl-actions">
          <MacButton variant="secondary" size="sm" disabled={glossary.discovering} onclick={() => void discoverAnchors()}>
            <Icon name="search" size={11} />
            <span>发现人名</span>
          </MacButton>
          <MacButton
            variant="secondary"
            size="sm"
            disabled={glossary.scanning || !glossary.entries.length}
            onclick={() => void scanFilm()}
          >
            <Icon name="listcheck" size={11} />
            <span>全片巡检</span>
          </MacButton>
          <div class="gl-grow"></div>
          <MacButton variant="ghost" size="sm" disabled={glossary.saving} onclick={() => void addEntity()}>
            <Icon name="plus" size={11} />
            <span>新建</span>
          </MacButton>
        </div>

        {#if glossary.loading && !glossary.entries.length}
          <p class="gl-hint">读取中…</p>
        {:else if !glossary.entries.length}
          <p class="gl-hint">
            还没有专名卡。点「发现人名」让程序把全片压成几条候选，或直接「新建」一个角色。
            名字定下来之后，润色 / 重排 / 翻译都会按它统一，ASR 热词也只用规范写法。
          </p>
        {:else}
          <div class="gl-cards">
            {#each glossary.entries as entity (entity.id)}
              <EntityCard
                {entity}
                hits={hitCounts.get(entity.id) ?? { exact: 0, suspect: 0 }}
                onpatch={(patch) => void patchEntity(entity, patch)}
                onremove={() => void removeEntity(entity)}
                onscanhits={() => {
                  glossary.tab = 'scan';
                  if (!glossary.scan) void scanFilm();
                }}
              />
            {/each}
          </div>
        {/if}
      {:else if glossary.tab === 'discover'}
        <DiscoverPanel
          anchors={glossary.anchors}
          busy={glossary.discovering}
          ondiscover={() => void discoverAnchors()}
          onadopt={(anchor) => void adoptAnchor(anchor)}
          onaudition={auditionAnchor}
        />
      {:else}
        <ScanQueuePanel
          scan={glossary.scan}
          busy={glossary.scanning}
          applying={glossary.applying}
          picked={glossary.picked}
          onscan={() => void scanFilm()}
          onaudition={auditionHit}
          ontogglepick={togglePick}
          onapply={(mode) => void applyHits(mode)}
          onremember={(hit) => void rememberHitAsAlias(hit)}
          onclear={clearScan}
        />
      {/if}
    </div>

    <div class="gl-foot">
      <span class="gl-count">
        共 <b>{glossary.entries.length}</b> 张卡
        {#if glossary.saving}· 保存中…{/if}
      </span>
      <div class="gl-foot-actions">
        {#if glossary.entries.length}
          <MacButton variant="ghost" size="sm" disabled={glossary.saving} onclick={() => void clearAll()}>
            清空词表
          </MacButton>
        {/if}
        <span class="gl-scope-note">
          {glossary.scope === 'series' ? '同目录音轨 / 分集共享' : '仅当前影片'}
        </span>
      </div>
    </div>
  </aside>
{/if}

<style>
  /* 非模态右侧抽屉（2026-12-13 Q1-S3 第二版）。
     它是 `.workspace` 里 **flex 的一列**，不是 `position: fixed` 浮层：
     主舞台因此会真的让出 420px，画面 / 时间轴 / 字幕表一格都不被盖住。
     第一版写成 fixed 之后实测抽屉正好压在 348px 的检查器上（画面没事、
     但句子检查面板被盖），所以改成布局列——「不遮挡」必须是布局保证的，
     不能靠 z-index 与位置算出来的巧合。 */
  .gl-drawer {
    flex: 0 0 var(--glossary-w);
    width: var(--glossary-w);
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding-top: var(--sp-2);
    border-left: 0.5px solid var(--line);
    background: var(--bg-sidebar);
    backdrop-filter: saturate(180%) blur(24px);
    -webkit-backdrop-filter: saturate(180%) blur(24px);
    color: var(--ink);
    font-size: var(--fs-sm);
  }
  .gl-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3) 0;
  }
  .gl-head-main {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .gl-title {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    flex: none;
    color: var(--ink);
    font-size: var(--fs-body);
    font-weight: 600;
  }
  .gl-tabs {
    padding: 0 var(--sp-3);
  }
  .gl-body {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: 0 var(--sp-3);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .gl-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    position: sticky;
    top: 0;
    z-index: 1;
    padding-bottom: var(--sp-1);
    background: color-mix(in srgb, var(--surface) 92%, transparent);
  }
  .gl-grow {
    flex: 1 1 auto;
  }
  .gl-cards {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .gl-hint {
    margin: 0;
    padding: var(--sp-3);
    border: 1px dashed var(--line);
    border-radius: var(--rad-card);
    color: var(--ink-3);
    font-size: var(--fs-sm);
    line-height: var(--lh-sm);
  }
  .gl-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-top: 1px solid var(--line-2);
  }
  .gl-count {
    color: var(--ink-3);
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
  }
  .gl-count b {
    color: var(--ink-2);
  }
  .gl-foot-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .gl-scope-note {
    color: var(--ink-3);
    font-size: var(--fs-label);
  }
</style>
