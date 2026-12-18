<script lang="ts">
  /**
   * 本机模型（LM Studio）：敏感模式零泄露闭环 & 双引擎单句判定。
   */
  import Icon from '../../Icon.svelte';
  import { InsetGroup, InsetRow, MacButton, SelectControl, ToggleSwitch } from '../../ui';
  import {
    aiState,
    clearArbKey,
    reloadLocalModel,
    saveAiEndpoint,
    saveArbKey,
    setLocalContext,
    testAiConnection,
    toggleAutoArbitrate,
    unloadLocalModel,
  } from '../../../lib/settings/aiConfig.svelte';
  import { arbitration, setExternalContextCues } from '../../../lib/arbitration.svelte';

  const cfg = $derived(aiState.cfg);
  const showArbKey = $derived(
    Boolean(
      cfg &&
        ((cfg.arbitrate_base_url.trim() && !cfg.arbitrate_loopback) ||
          aiState.arbHasKey ||
          aiState.arbKeyBroken),
    ),
  );
</script>

{#if cfg}
  <InsetGroup>
    <InsetRow
      label="服务地址"
      labelClass="set-row-title"
      info="LM Studio 默认 127.0.0.1:1234/v1；留空则沿用直调接口。"
    >
      <input
        class="ai-input mono ai-wide"
        bind:value={cfg.arbitrate_base_url}
        spellcheck="false"
        placeholder="http://127.0.0.1:1234/v1"
        aria-label="单句判定服务地址"
        onblur={() => saveAiEndpoint(true)}
      />
    </InsetRow>

    <InsetRow label="模型" labelClass="set-row-title">
      <input
        class="ai-input mono ai-wide"
        bind:value={cfg.arbitrate_model}
        spellcheck="false"
        placeholder="留空跟随直调接口"
        aria-label="单句判定模型名"
        onblur={() => saveAiEndpoint(true)}
      />
    </InsetRow>

    {#if showArbKey}
      <InsetRow label="API Key" labelClass="set-row-title">
        <span class="key-state" class:ok={aiState.arbHasKey}>
          {aiState.arbHasKey ? '已配置' : '未配置'}
        </span>
        <input
          class="ai-input key-input"
          type="password"
          bind:value={aiState.arbKeyInput}
          spellcheck="false"
          autocomplete="off"
          placeholder={aiState.arbHasKey ? '输入新值替换' : 'sk-…'}
          aria-label="单句判定 API Key"
        />
        <MacButton
          variant="secondary"
          size="sm"
          onclick={saveArbKey}
          disabled={!aiState.arbKeyInput.trim() || !aiState.keyReady}
        >
          保存
        </MacButton>
        <MacButton variant="ghost" size="sm" onclick={clearArbKey} disabled={!aiState.arbHasKey}>
          清除
        </MacButton>
      </InsetRow>
    {/if}

    {#if cfg.arbitrate_loopback && aiState.localModel.available}
      <InsetRow
        settingId="agent-local-ctx"
        label="上下文档位"
        labelClass="set-row-title"
        sublabel={aiState.localModel.loading
          ? '读取中…'
          : aiState.localModel.loaded
            ? `已加载 · ${aiState.localModel.contextLength ?? '—'}${aiState.localModel.message ? ` · ${aiState.localModel.message}` : ''}`
            : `未加载${aiState.localModel.message ? ` · ${aiState.localModel.message}` : ''}`}
        info="仅 LM Studio 生效：2048 适合仲裁，4096 适合短批润色。"
      >
        <!-- 2026-12：裸 `<select>` → `SelectControl`（`selectClass` 保住 `.ai-input` 钩子）。 -->
        <SelectControl
          selectClass="ai-input"
          size="md"
          value={String(cfg.local_context)}
          ariaLabel="本地上下文档位"
          onchange={(e) =>
            void setLocalContext(Number((e.currentTarget as HTMLSelectElement).value))}
        >
          <option value="2048">2048</option>
          <option value="4096">4096</option>
          <option value="8192">8192</option>
        </SelectControl>
        <MacButton
          variant="secondary"
          size="sm"
          onclick={reloadLocalModel}
          disabled={aiState.localModel.loadingModel || aiState.localModel.loading}
          title={aiState.localModel.loaded ? '重新加载模型权重' : '把模型加载进 LM Studio'}
        >
          {aiState.localModel.loadingModel
            ? '加载中…'
            : aiState.localModel.loaded
              ? '重新加载'
              : '加载模型'}
        </MacButton>
        <!--
          卸载入口（2026-12-12 内存生命周期专项）：LM Studio 用 `mmap+mlock` 把权重
          钉死在物理内存里（本机实测 16.16 GB 联动内存），原先界面上只有「加载」，
          用户只能手动去 LM Studio 面板卸。已加载时才出现，避免在未加载状态下给一个
          点了没反应的按钮。
        -->
        {#if aiState.localModel.loaded}
          <MacButton
            variant="ghost"
            size="sm"
            onclick={unloadLocalModel}
            disabled={aiState.localModel.unloading}
          >
            {aiState.localModel.unloading ? '卸载中…' : '卸载释放内存'}
          </MacButton>
        {/if}
      </InsetRow>
    {/if}

    <InsetRow
      settingId="agent-arbitrate"
      label="自动单句判定"
      labelClass="set-row-title"
      sublabel="双引擎复核结果不一致时自动触发一次判定"
    >
      <ToggleSwitch
        checked={cfg.auto_arbitrate}
        label="两版不一致时自动 AI 判定"
        onclick={toggleAutoArbitrate}
      />
    </InsetRow>

    <InsetRow
      label="外部复制上下文句数"
      labelClass="set-row-title"
      sublabel="纠偏助手复制到外部 AI 时前后各附带的原文句数（0–30，默认 10）"
    >
      <input
        class="ai-input mono arb-ctx-input"
        type="number"
        min="0"
        max="30"
        step="1"
        value={arbitration.externalContextCues}
        aria-label="外部复制上下文句数"
        onchange={(e) => {
          const el = e.currentTarget as HTMLInputElement;
          el.value = String(setExternalContextCues(Number(el.value)));
        }}
        onblur={(e) => {
          const el = e.currentTarget as HTMLInputElement;
          el.value = String(setExternalContextCues(Number(el.value)));
        }}
      />
      <span class="arb-ctx-unit">句</span>
    </InsetRow>

    <InsetRow label="连接测试" labelClass="set-row-title">
      {#if aiState.arbTestMsg}
        <span
          class="test-msg"
          class:test-ok={aiState.arbTestMsg.startsWith('连接正常')}
          class:test-bad={aiState.arbTestMsg.startsWith('连接失败')}
        >
          {aiState.arbTestMsg}
        </span>
      {/if}
      <MacButton
        variant="secondary"
        size="sm"
        onclick={() => testAiConnection('arbitrate')}
        disabled={aiState.arbTesting || !(cfg.arbitrate_base_url || cfg.base_url) || !(cfg.arbitrate_model || cfg.model)}
      >
        {aiState.arbTesting ? '测试中…' : '测试连接'}
      </MacButton>
    </InsetRow>
  </InsetGroup>

  {#if aiState.arbKeyBroken}
    <div class="note-box warn">
      <span class="note-icon"><Icon name="warn" size={13} /></span>
      <span>判定密钥损坏，请重新保存。</span>
    </div>
  {/if}
{/if}

<style>
  .ai-wide {
    min-width: 220px;
  }
  .arb-ctx-input {
    width: 68px;
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
  .arb-ctx-unit {
    font-size: var(--fs-sm);
    color: var(--ink-2);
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
