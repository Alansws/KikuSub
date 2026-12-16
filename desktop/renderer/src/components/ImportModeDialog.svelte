<script lang="ts">
  import { CheckBox, MacButton, ModalSheet } from './ui';
  import { formatBytes } from '../lib/time';

  let {
    open,
    fileName,
    fileSize = 0,
    onchoose,
    oncancel,
  }: {
    open: boolean;
    fileName: string;
    fileSize?: number;
    onchoose: (mode: 'leave' | 'copy', remember: boolean) => void;
    oncancel: () => void;
  } = $props();

  let remember = $state(false);
  $effect(() => {
    if (open) remember = false;
  });
</script>

<ModalSheet
  {open}
  title="选择媒体导入方式"
  subtitle={fileSize > 0 ? `${fileName} · ${formatBytes(fileSize)}` : fileName}
  width={460}
  onclose={oncancel}
>
  <div class="im-body">
    <div class="im-choices">
      <button type="button" class="im-card" onclick={() => onchoose('leave', remember)}>
        <strong class="im-title">保留在原位</strong>
        <span class="im-desc">直接引用原文件，零额外磁盘占用。若原文件被移动或删除，需要重新关联。</span>
      </button>
      <button type="button" class="im-card" onclick={() => onchoose('copy', remember)}>
        <strong class="im-title">拷贝到资源库</strong>
        <span class="im-desc">复制一份到 KikuSub 受管媒体库；原文件删掉或移走后工程依然可用。</span>
      </button>
    </div>

    <label class="im-remember">
      <CheckBox
        checked={remember}
        ariaLabel="记住我的选择"
        onclick={() => (remember = !remember)}
      />
      <span>记住我的选择（可在「设置 → 环境与诊断 → 存储」随时修改）</span>
    </label>
  </div>

  {#snippet footer()}
    <MacButton variant="secondary" size="md" onclick={oncancel}>取消</MacButton>
  {/snippet}
</ModalSheet>

<style>
  .im-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .im-choices {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .im-card {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: var(--sp-1);
    padding: var(--sp-3);
    border-radius: var(--r-md);
    border: 1px solid var(--line-2);
    background: var(--bg-2);
    color: var(--ink-1);
    text-align: left;
    cursor: pointer;
  }
  .im-card:hover {
    border-color: var(--accent);
    background: var(--bg-3);
  }
  .im-title {
    font-size: var(--t-md);
    font-weight: 600;
    color: var(--ink-1);
  }
  .im-desc {
    font-size: var(--t-sm);
    color: var(--ink-2);
    line-height: 1.45;
  }
  .im-remember {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--t-sm);
    color: var(--ink-2);
    cursor: pointer;
  }
</style>
