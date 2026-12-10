<script lang="ts">
  /**
   * 发起前确认（K-2b）：「生成建议」在**消耗外部付费 API** 之前必须先问一次。
   *
   * 只展示三个真正要做决定的数字：本次范围 / 条数、目标模型、预估请求批数。
   * 多一个字段用户就不看了，少一个就等于没问（清单 §2.1）。
   *
   * 本机 loopback 模型（不花钱）额外给「本会话不再提示」—— 本机生成通常要跑
   * 几十次，每次都弹就是纯噪音。
   */
  import { CheckBox, MacButton, ModalSheet } from '../ui';
  import {
    ai,
    muteAiConfirm,
    settleAiConfirm,
    type AiPreflightConfirm,
  } from '../../lib/aiWorkspace.svelte';

  let muted = $state(false);

  const pending: AiPreflightConfirm | null = $derived(ai.confirm);

  function approve() {
    if (muted) muteAiConfirm();
    settleAiConfirm(true);
  }

  function dismiss() {
    settleAiConfirm(false);
  }
</script>

<ModalSheet
  open={Boolean(pending)}
  title={pending?.local ? '开始本机生成？' : '调用外部 API 生成建议？'}
  subtitle={pending?.local
    ? '本机模型不产生费用，只确认一下范围。'
    : '这次会真的发出请求并计费，先确认范围与模型。'}
  width={440}
  onclose={dismiss}
>
  {#if pending}
    <div class="preflight">
      <dl>
        <div>
          <dt>本次范围</dt>
          <dd>{pending.scopeLabel} · {pending.count} 条</dd>
        </div>
        <div>
          <dt>目标模型</dt>
          <dd class="mono">{pending.model}</dd>
        </div>
        <div>
          <dt>预估请求</dt>
          <dd>{pending.chunks} 批{pending.local ? '' : '（按批计费）'}</dd>
        </div>
      </dl>
      {#if pending.local}
        <label class="mute">
          <CheckBox bind:checked={muted} />
          <span>本会话不再提示</span>
        </label>
      {/if}
    </div>
  {/if}

  {#snippet footer()}
    <MacButton variant="ghost" size="md" onclick={dismiss}>取消</MacButton>
    <MacButton variant="primary" size="md" onclick={approve}>
      {pending?.local ? '开始生成' : '开始（会计费）'}
    </MacButton>
  {/snippet}
</ModalSheet>

<style>
  .preflight dl {
    margin: 0;
    display: grid;
    gap: var(--sp-2);
  }
  .preflight dl > div {
    display: grid;
    grid-template-columns: 72px 1fr;
    gap: var(--sp-3);
    align-items: baseline;
  }
  dt {
    color: var(--ink-3);
    font-size: var(--fs-sm);
  }
  dd {
    margin: 0;
    color: var(--ink);
    font-size: var(--fs-md);
    line-height: 1.45;
  }
  dd.mono {
    font-family: var(--font-mono);
    font-size: var(--fs-sm);
    word-break: break-all;
  }
  .mute {
    margin-top: var(--sp-4);
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    color: var(--ink-2);
    font-size: var(--fs-sm);
    cursor: pointer;
  }
</style>
