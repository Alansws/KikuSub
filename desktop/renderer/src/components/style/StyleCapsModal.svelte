<script lang="ts">
  import Icon from '../Icon.svelte';
  import { CheckBox, MacButton, ModalSheet, SelectControl } from '../ui';
  import { closeStyleEdit, saveStyleEdit, styleMemory } from '../../lib/styleMemory.svelte';
  import { nearDuplicates } from '../../lib/styleList';

  const profiles = $derived(styleMemory.profiles);
  const editDuplicates = $derived(
    nearDuplicates(
      styleMemory.examples.filter(
        (row) => row.profile === (styleMemory.edit.profile || 'default'),
      ),
      {
        jp: styleMemory.edit.jp,
        good_zh: styleMemory.edit.good_zh,
        id: styleMemory.edit.id,
      },
    ),
  );
</script>

<ModalSheet
  bind:open={styleMemory.editOpen}
  title="编辑这条对比样本"
  subtitle="改完保存仍是同一条 · 同内容不会多出一条"
  width={640}
  onclose={closeStyleEdit}
>
  <div class="caps">
    <label class="f">
      <span class="lb">日语原文</span>
      <textarea class="in jp" rows="2" data-sty-edit-jp bind:value={styleMemory.edit.jp}></textarea>
    </label>
    <div class="cols">
      <label class="f">
        <span class="lb">✕ AI 不理想（选填）</span>
        <textarea class="in bad" rows="2" data-sty-edit-bad bind:value={styleMemory.edit.bad_zh}></textarea>
      </label>
      <label class="f">
        <span class="lb">✓ 我的理想译文</span>
        <textarea class="in good" rows="2" data-sty-edit-good bind:value={styleMemory.edit.good_zh}></textarea>
      </label>
    </div>
    <div class="cols">
      <label class="f">
        <span class="lb">纠偏备注（选填）</span>
        <input class="in" bind:value={styleMemory.edit.reason} placeholder="为什么这么改" />
      </label>
      <label class="f">
        <span class="lb">词锚（选填，逗号分隔）</span>
        <input class="in" bind:value={styleMemory.edit.terms} placeholder="我慢汁, 立ってる" />
      </label>
    </div>
    <label class="f">
      <span class="lb">所属分组</span>
      <SelectControl
        class="sort-select"
        selectClass="edit-profile"
        size="md"
        value={styleMemory.edit.profile || 'default'}
        ariaLabel="所属分组"
        data-sty-edit-profile
        onchange={(e) => (styleMemory.edit.profile = e.currentTarget.value)}
      >
        {#each profiles as profile (profile.id)}
          <option value={profile.id}>{profile.name}</option>
        {/each}
      </SelectControl>
    </label>
    <label class="check">
      <CheckBox bind:checked={styleMemory.edit.pinned} ariaLabel="置顶这条样本" />
      置顶为黄金示范（每批固定带入，稳定全片语感）
    </label>
    {#if editDuplicates.length}
      <p class="dup" role="note">
        <Icon name="warn" size={10} />
        同原文已有 {editDuplicates.length} 条别的译法 · 保存后会并列
      </p>
    {/if}
  </div>

  {#snippet footer()}
    <div class="foot">
      <span class="hint">⌘↵ 保存</span>
      <div class="foot-acts">
        <MacButton size="sm" variant="ghost" onclick={closeStyleEdit}>取消</MacButton>
        <MacButton
          size="sm"
          variant="primary"
          data-sty-edit-save
          disabled={!styleMemory.edit.jp.trim() || !styleMemory.edit.good_zh.trim() || styleMemory.saving}
          onclick={() => void saveStyleEdit()}
        >
          保存
        </MacButton>
      </div>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .caps {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: 0;
  }
  .in {
    width: 100%;
    resize: vertical;
    padding: 7px 9px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    font: inherit;
    font-size: 12px;
    line-height: 1.6;
    color: var(--ink);
    outline: none;
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .in:hover {
    background: var(--input-bg-hover);
  }
  .in:focus {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .in.jp {
    font-family: var(--font-cue);
    font-size: 13.5px;
  }
  .in.bad {
    color: var(--ink);
  }
  .cols {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: var(--sp-2);
  }
  .f {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }
  .lb {
    font-size: var(--fs-label);
    color: var(--ink-3);
    letter-spacing: 0.02em;
  }
  .check {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .dup {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    margin: 0;
    font-size: var(--fs-label);
    line-height: 1.4;
    color: var(--warn);
  }
  .foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    width: 100%;
    gap: var(--sp-3);
  }
  .hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .foot-acts {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }
</style>
