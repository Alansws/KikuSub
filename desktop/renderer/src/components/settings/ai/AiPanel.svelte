<script lang="ts">
  /**
   * 软件内直调外部 AI：仅服务软件内润色/翻译按钮；关闭时收起配置项。
   */
  import Icon from '../../Icon.svelte';
  import { InsetGroup, InsetRow, MacButton, SelectControl, ToggleSwitch } from '../../ui';
  import AdvancedParams from './AdvancedParams.svelte';
  import {
    aiState,
    clearAiKey,
    fetchAiModels,
    loadAiConfig,
    saveAiEndpoint,
    saveAiKey,
    testAiConnection,
    toggleAi,
  } from '../../../lib/settings/aiConfig.svelte';

  const cfg = $derived(aiState.cfg);
  const expanded = $derived(Boolean(cfg?.enabled || aiState.keyBroken));
</script>

{#if !cfg}
  <InsetGroup>
    <div class="ai-empty">
      <span class="ai-empty-text">配置读取失败，内核尚未连接。</span>
      <MacButton variant="secondary" size="sm" onclick={loadAiConfig} disabled={aiState.loading}>
        {aiState.loading ? '读取中…' : '重试'}
      </MacButton>
    </div>
  </InsetGroup>
{:else}
  <InsetGroup>
    <InsetRow
      label="启用软件内直调"
      labelClass="set-row-title"
      info="仅控制软件内润色与翻译按钮；外部 Agent 与本机模型不受此开关影响。"
    >
      <ToggleSwitch checked={cfg.enabled} label="启用软件内直调" onclick={toggleAi} />
    </InsetRow>

    {#if expanded}
      <InsetRow
        label="服务地址"
        labelClass="set-row-title"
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

      <InsetRow settingId="ai-models" label="模型" labelClass="set-row-title">
        {#if aiState.models.length > 0}
          <SelectControl
            ariaLabel="选择拉取的模型"
            value={aiState.models.includes(cfg.model) ? cfg.model : ''}
            onchange={(e) => {
              const v = (e.currentTarget as HTMLSelectElement).value;
              if (v) {
                cfg.model = v;
                void saveAiEndpoint(true);
              }
            }}
          >
            <option value="">选择模型</option>
            {#each aiState.models as m (m)}
              <option value={m}>{m}</option>
            {/each}
          </SelectControl>
        {/if}
        <input
          class="ai-input mono ai-wide"
          bind:value={cfg.model}
          spellcheck="false"
          placeholder="deepseek-flash"
          aria-label="模型名"
          onblur={() => saveAiEndpoint(true)}
        />
        <MacButton
          variant="secondary"
          size="sm"
          onclick={fetchAiModels}
          disabled={aiState.modelsLoading || !cfg.base_url}
          title="从 /models 自动拉取可用模型"
        >
          {aiState.modelsLoading ? '拉取中…' : '刷新列表'}
        </MacButton>
      </InsetRow>

      <InsetRow
        label="API Key"
        labelClass="set-row-title"
        info={cfg.key_optional ? '本机/局域网地址可留空。' : '本机 AES-256-GCM 加密存储。'}
      >
        <span class="key-state" class:ok={aiState.hasKey}>
          {aiState.hasKey ? '已配置' : '未配置'}
        </span>
        <input
          class="ai-input key-input"
          type="password"
          bind:value={aiState.keyInput}
          spellcheck="false"
          autocomplete="off"
          placeholder={aiState.hasKey ? '输入新值替换' : 'sk-…'}
          aria-label="API Key"
        />
        <MacButton
          variant="secondary"
          size="sm"
          onclick={saveAiKey}
          disabled={!aiState.keyInput.trim() || !aiState.keyReady}
        >
          保存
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
    {/if}
  </InsetGroup>

  {#if aiState.keyBroken}
    <div class="note-box warn">
      <span class="note-icon"><Icon name="warn" size={13} /></span>
      <span>已保存密钥损坏，请重新输入。</span>
    </div>
  {/if}
  {#if !aiState.keyReady}
    <div class="note-box warn">
      <span class="note-icon"><Icon name="warn" size={13} /></span>
      <span>应用数据目录不可写，无法保存密钥。</span>
    </div>
  {/if}

  {#if expanded}
    <div data-setting-id="ai-advanced">
      <AdvancedParams />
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
