<script lang="ts">
  import { CheckBox, MacButton, ModalSheet } from './ui';

  let {
    open,
    mode,
    fileName,
    busy = false,
    onconfirm,
    oncancel,
  }: {
    open: boolean;
    mode: 'reset' | 'delete';
    fileName: string;
    busy?: boolean;
    onconfirm: (deleteExports: boolean) => void;
    oncancel: () => void;
  } = $props();

  // 默认不勾选，避免误删用户已经导出交付的字幕文件。
  let deleteExports = $state(false);
  $effect(() => {
    if (open) deleteExports = false;
  });

  const isDelete = $derived(mode === 'delete');
  const title = $derived(isDelete ? '删除工程' : '重置工程进度');
</script>

<ModalSheet
  {open}
  {title}
  subtitle={fileName}
  width={460}
  onclose={() => {
    if (!busy) oncancel();
  }}
>
  <div class="pp-body">
    {#if isDelete}
      <p class="pp-desc">
        将从「最近打开」移除此工程，并清理 KikuSub 在输出目录中为它生成的字幕草稿、译文快照、
        章节/断点/质检边车、音频封面指针、预览代理与区间碎片缓存。
      </p>
      <p class="pp-safe">
        你的原始视频或音频文件绝不会被删除；已收录的个人词库（含原声切片）与翻译风格校准库也会永久保留，不受影响。
      </p>
      <label class="pp-check">
        <CheckBox
          checked={deleteExports}
          disabled={busy}
          ariaLabel="同时删除该工程已导出的字幕文件"
          onclick={() => {
            if (!busy) deleteExports = !deleteExports;
          }}
        />
        <span>同时删除该工程在输出目录中已导出的字幕文件（.srt / .vtt）</span>
      </label>
    {:else}
      <p class="pp-desc">
        将清空此工程的字幕、译文、撤回历史、章节、断点、疑难标记与第二引擎草稿，
        让你从零重新开始转写。
      </p>
      <p class="pp-safe">
        原始视频/音频文件、音频封面、已导出的字幕文件，以及已收录的个人词库（含原声切片）与翻译风格校准库都会保留。
      </p>
    {/if}
  </div>

  {#snippet footer()}
    <MacButton variant="secondary" size="md" disabled={busy} onclick={oncancel}>取消</MacButton>
    <MacButton
      variant="destructive"
      destructiveSolid={true}
      size="md"
      disabled={busy}
      onclick={() => onconfirm(isDelete ? deleteExports : false)}
    >
      {#if busy}
        {isDelete ? '正在删除…' : '正在重置…'}
      {:else}
        {isDelete ? '确认删除' : '确认重置'}
      {/if}
    </MacButton>
  {/snippet}
</ModalSheet>

<style>
  .pp-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .pp-desc {
    margin: 0;
    font-size: var(--t-sm);
    color: var(--ink-1);
    line-height: 1.55;
  }
  .pp-safe {
    margin: 0;
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--well);
    border: 1px solid var(--line-2);
    font-size: var(--fs-sm);
    color: var(--ink-2);
    line-height: 1.45;
  }
  .pp-check {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--t-sm);
    color: var(--ink-1);
    cursor: pointer;
    user-select: none;
  }
</style>
