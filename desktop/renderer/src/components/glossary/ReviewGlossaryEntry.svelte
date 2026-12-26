<script lang="ts">
  /**
   * 核对台顶栏的「专名词表」主入口（2026-12-13 · Q1-S3）。
   *
   * 调研 Q1 病根 3：精校主战场（核对台）**完全没有** Glossary 入口，用户只能在
   * 润色 / 翻译页里改词表，改完还要切回来手动查找替换。这里把入口放回核对台，
   * 并带两枚徽标：
   *
   * - 词表张数（`3`）——「这片定过几个角色」；
   * - 待巡检圆点——巡检跑过且还有命中时亮起，点它直接进巡检分区。
   *
   * 只写 `glossary.open` / `glossary.tab` 两个布尔与枚举；抽屉本体由
   * `App.svelte` 顶层挂载一次（非模态，不挡画面）。整块拆成独立组件，
   * 因为 `ReviewTransport.svelte` 有自己的行数预算（红线 11）。
   */
  import Icon from '../Icon.svelte';
  import { untrack } from 'svelte';
  import { MacButton } from '../ui';
  import { app } from '../../lib/store.svelte';
  import { glossary, loadGlossary, toggleGlossary } from '../../lib/glossary.svelte';

  const pending = $derived(
    (glossary.scan?.exact?.length ?? 0) + (glossary.scan?.phonetic?.length ?? 0),
  );

  // 进核对台就把词表拉起来：徽标必须是真数字，不能等用户点了才加载。
  // 只显式读 `app.media?.id` 当依赖，函数内部状态读取全在 untrack 里（T1 防乒乓）。
  $effect(() => {
    void app.media?.id;
    untrack(() => void loadGlossary());
  });
</script>

<MacButton
  variant="toolbar"
  size="sm"
  active={glossary.open}
  ariaExpanded={glossary.open}
  ariaPressed={glossary.open}
  onclick={() => toggleGlossary('entities')}
  title={glossary.open ? '收起当前工程专名速览' : '当前工程专名速览'}
>
  <Icon name="layers" size={11} />
  <span>专名</span>
  {#if glossary.entries.length > 0}
    <span class="rg-count">{glossary.entries.length}</span>
  {/if}
  {#if pending > 0}
    <span class="rg-dot" aria-label={`还有 ${pending} 处待巡检`}></span>
  {/if}
</MacButton>

<style>
  .rg-count {
    color: var(--ink-3);
    font-size: var(--fs-mono);
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
  }
  .rg-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--warn);
  }
</style>
