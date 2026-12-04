<script lang="ts">
  /**
   * AI 优化：开关、服务地址、模型、API Key、连接测试（InsetGroup + InfoTooltip）。
   */
  import Icon from '../../Icon.svelte';
  import { InsetGroup, InsetRow, MacButton } from '../../ui';
  import AiAdvancedFold from './AiAdvancedFold.svelte';
  import {
    aiState,
    clearAiKey,
    loadAiConfig,
    saveAiEndpoint,
    saveAiKey,
    testAiConnection,
    toggleAi,
  } from '../../../lib/settings/aiConfig.svelte';

  const cfg = $derived(aiState.cfg);
  const keySub = $derived(
    aiState.hasKey
      ? '已保存，本机 AES-256-GCM 加密；输入新值可替换'
      : cfg?.key_optional
        ? '当前是本机/局域网地址，Key 可留空'
        : '填一次即可，每次请求由主进程解密',
  );
</script>

{#if !cfg}
  <InsetGroup>
    <div class="ai-empty">
      <span class="ai-empty-text">AI 配置读取失败，内核可能还没连上。</span>
      <MacButton variant="secondary" size="sm" onclick={loadAiConfig} disabled={aiState.loading}>
        {aiState.loading ? '读取中…' : '重试'}
      </MacButton>
    </div>
  </InsetGroup>
{:else}
  <InsetGroup description="调用会把字幕文本发送到该地址；Key 只在本机加密存储，升级或重装不丢失。">
    <InsetRow
      label="启用 AI 优化"
      labelClass="set-row-title"
      info="关闭后「润色 / 翻译」页仍可查看、导入已有建议，只是不能再生成；单句 AI 判定也一并关闭。"
    >
      <button
        type="button"
        class="switch"
        class:on={cfg.enabled}
        role="switch"
        aria-checked={cfg.enabled}
        aria-label="启用 AI 优化"
        onclick={toggleAi}
      >
        <span class="knob"></span>
      </button>
    </InsetRow>

    <InsetRow
      label="服务地址"
      labelClass="set-row-title"
      info="改动离开输入框即保存。本地 OpenAI 兼容服务可填 http://127.0.0.1:1234/v1。"
    >
      <input
        class="ai-input mono ai-wide"
        bind:value={cfg.base_url}
        spellcheck="false"
        placeholder="https://api.deepseek.com"
        aria-label="AI 服务地址"
        onblur={() => saveAiEndpoint(true)}
      />
    </InsetRow>

    <InsetRow label="模型" labelClass="set-row-title">
      <input
        class="ai-input mono ai-wide"
        bind:value={cfg.model}
        spellcheck="false"
        placeholder="deepseek-flash"
        aria-label="模型名"
        onblur={() => saveAiEndpoint(true)}
      />
    </InsetRow>

    <InsetRow label="API Key" labelClass="set-row-title" sublabel={keySub}>
      <span class="key-state" class:ok={aiState.hasKey}>
        {aiState.hasKey ? '已配置' : '未配置'}
      </span>
      <input
        class="ai-input key-input"
        type="password"
        bind:value={aiState.keyInput}
        spellcheck="false"
        autocomplete="off"
        placeholder={aiState.hasKey ? '输入新值可替换' : 'sk-…'}
        aria-label="API Key"
      />
      <MacButton
        variant="secondary"
        size="sm"
        onclick={saveAiKey}
        disabled={!aiState.keyInput.trim() || !aiState.keyReady}
      >
        保存 Key
      </MacButton>
      <MacButton variant="ghost" size="sm" onclick={clearAiKey} disabled={!aiState.hasKey}>
        清除
      </MacButton>
    </InsetRow>

    <InsetRow label="连接测试" labelClass="set-row-title">
      {#if aiState.testMsg}
        <span
          class="test-msg"
          class:test-ok={aiState.testMsg.startsWith('连接正常')}
          class:test-bad={aiState.testMsg.startsWith('连接失败')}
        >
          {aiState.testMsg}
        </span>
      {/if}
      <MacButton
        variant="secondary"
        size="sm"
        onclick={() => testAiConnection('global')}
        disabled={aiState.testing || !cfg.base_url || !cfg.model}
      >
        {aiState.testing ? '测试中…' : '测试连接'}
      </MacButton>
    </InsetRow>
  </InsetGroup>

  {#if aiState.keyBroken}
    <div class="note-box warn">
      <span class="note-icon"><Icon name="warn" size={13} /></span>
      <span>
        检测到已保存的密钥解不开（主密钥文件丢了或密文被改过）{aiState.keyLegacy
          ? '，它来自更早的钥匙串版本'
          : ''}。请在上面的输入框重新填一次。
      </span>
    </div>
  {/if}
  {#if !aiState.keyReady}
    <div class="note-box warn">
      <span class="note-icon"><Icon name="warn" size={13} /></span>
      <span>应用数据目录不可写，密钥无法保存；请检查磁盘权限。</span>
    </div>
  {/if}

  <AiAdvancedFold />

  {#if aiState.arbKeyBroken}
    <div class="note-box warn">
      <span class="note-icon"><Icon name="warn" size={13} /></span>
      <span>单句判定的 Key 解不开（主密钥文件丢了或密文被改过），请在上面的判定 Key 输入框重填一次。</span>
    </div>
  {/if}
{/if}

<style>
  .ai-empty {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
  }
  .ai-empty-text {
    font-size: var(--fs-ui);
    color: var(--ink-2);
  }
  .ai-wide {
    min-width: 220px;
  }
  .test-msg {
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  .test-msg.test-ok {
    color: var(--success);
  }
  .test-msg.test-bad {
    color: var(--danger);
  }
</style>
