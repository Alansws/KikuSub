<script lang="ts">
  /**
   * 设置 → AI 与技能 →「进阶：单句判定独立模型与本地部署」折叠区。
   */
  import Icon from '../../Icon.svelte';
  import { InsetGroup, InsetRow, MacButton } from '../../ui';
  import AdvancedParams from './AdvancedParams.svelte';
  import {
    aiState,
    clearArbKey,
    reloadLocalModel,
    saveAiEndpoint,
    saveArbKey,
    setLocalContext,
    testAiConnection,
    toggleAutoArbitrate,
  } from '../../../lib/settings/aiConfig.svelte';
  import { advancedAiInUse, advancedAiMeta } from '../../../lib/settings/aiFold';

  const cfg = $derived(aiState.cfg);

  let open = $state(false);
  let touched = false;

  $effect(() => {
    if (touched || !cfg || !aiState.keyChecked) return;
    open = advancedAiInUse(cfg, aiState.arbHasKey || aiState.arbKeyBroken);
  });

  function onToggle(event: Event) {
    const el = event.currentTarget as HTMLDetailsElement;
    if (el.open === open) return;
    open = el.open;
  }

  const meta = $derived(advancedAiMeta(cfg, aiState.arbHasKey));
  const arbKeySub = $derived(
    aiState.arbHasKey
      ? '已单独保存，与全局 Key 互不影响'
      : cfg?.arbitrate_key_optional && cfg?.arbitrate_base_url
        ? '本机/局域网地址，Key 可留空'
        : '留空时若指向全局地址则使用全局 Key',
  );
</script>

<details class="ai-adv" {open} ontoggle={onToggle} onclick={() => (touched = true)}>
  <summary>
    <span class="adv-chev" class:open><Icon name="chevron-down" size={11} /></span>
    <span class="adv-title">进阶：单句判定独立模型与本地部署</span>
    {#if meta}
      <span class="adv-meta">{meta}</span>
    {/if}
  </summary>

  {#if cfg}
    <div class="adv-body">
      <InsetGroup>
        <InsetRow
          label="判定服务地址"
          labelClass="set-row-title"
          info="两版引擎不一致时，右侧「AI 判定」默认用全局配置；可单独指向 LM Studio / Ollama，留空跟随全局。"
        >
          <input
            class="ai-input mono ai-wide"
            bind:value={cfg.arbitrate_base_url}
            spellcheck="false"
            placeholder="留空 = 跟随全局"
            aria-label="单句判定服务地址"
            onblur={() => saveAiEndpoint(true)}
          />
        </InsetRow>

        <InsetRow label="判定模型" labelClass="set-row-title">
          <input
            class="ai-input mono ai-wide"
            bind:value={cfg.arbitrate_model}
            spellcheck="false"
            placeholder="留空 = 跟随全局"
            aria-label="单句判定模型名"
            onblur={() => saveAiEndpoint(true)}
          />
        </InsetRow>

        <InsetRow label="判定 API Key" labelClass="set-row-title" sublabel={arbKeySub}>
          <span class="key-state" class:ok={aiState.arbHasKey}>
            {aiState.arbHasKey ? '已配置' : '未配置'}
          </span>
          <input
            class="ai-input key-input"
            type="password"
            bind:value={aiState.arbKeyInput}
            spellcheck="false"
            autocomplete="off"
            placeholder={aiState.arbHasKey ? '输入新值可替换' : 'sk-… / 本地可留空'}
            aria-label="单句判定 API Key"
          />
          <MacButton
            variant="secondary"
            size="sm"
            onclick={saveArbKey}
            disabled={!aiState.arbKeyInput.trim() || !aiState.keyReady}
          >
            保存 Key
          </MacButton>
          <MacButton variant="ghost" size="sm" onclick={clearArbKey} disabled={!aiState.arbHasKey}>
            清除
          </MacButton>
        </InsetRow>

        <InsetRow label="判定连接测试" labelClass="set-row-title">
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
            {aiState.arbTesting ? '测试中…' : '测试判定连接'}
          </MacButton>
        </InsetRow>

        <InsetRow
          label="两版不一致时自动 AI 判定"
          labelClass="set-row-title"
          info="开启后，B 引擎复核完成且与当前稿不一致时自动判定一次；切换句子、编辑或取消都会中断在途请求。"
        >
          <button
            type="button"
            class="switch"
            class:on={cfg.auto_arbitrate}
            role="switch"
            aria-checked={cfg.auto_arbitrate}
            aria-label="两版不一致时自动 AI 判定"
            onclick={toggleAutoArbitrate}
          >
            <span class="knob"></span>
          </button>
        </InsetRow>

        {#if cfg.arbitrate_loopback && aiState.localModel.available}
          <InsetRow
            label="本地上下文档位"
            labelClass="set-row-title"
            sublabel={aiState.localModel.loading
              ? '正在读取 LM Studio 状态…'
              : aiState.localModel.loaded
                ? `已加载 · context ${aiState.localModel.contextLength ?? '—'}${aiState.localModel.message ? ` · ${aiState.localModel.message}` : ''}`
                : `模型未加载（首次判定将按默认档位 JIT 加载）${aiState.localModel.message ? ` · ${aiState.localModel.message}` : ''}`}
            info="仅对 LM Studio 生效；2048 最省内存，切换档位后点右侧按钮重载。"
          >
            <select
              class="ai-input mono"
              value={cfg.local_context}
              aria-label="本地上下文档位"
              onchange={(e) => void setLocalContext(Number((e.currentTarget as HTMLSelectElement).value))}
            >
              <option value={2048}>2048（推荐 · 省内存）</option>
              <option value={4096}>4096</option>
              <option value={8192}>8192</option>
            </select>
            <MacButton
              variant="secondary"
              size="sm"
              onclick={reloadLocalModel}
              disabled={aiState.localModel.loadingModel || aiState.localModel.loading}
            >
              {aiState.localModel.loadingModel ? '加载中…' : '加载 / 重载本地模型'}
            </MacButton>
          </InsetRow>
        {/if}
      </InsetGroup>

      <AdvancedParams />
    </div>
  {/if}
</details>

<style>
  .ai-adv {
    margin-top: var(--sp-1);
  }
  .ai-adv > summary {
    list-style: none;
    cursor: default;
    display: flex;
    align-items: center;
    gap: 6px;
    height: var(--ctl-h);
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    font-size: 12px;
    color: var(--ink-2);
    line-height: 1.5;
  }
  .ai-adv > summary::-webkit-details-marker {
    display: none;
  }
  .ai-adv > summary:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .adv-chev {
    display: grid;
    place-items: center;
    transition: transform var(--dur) var(--ease);
  }
  .adv-chev.open {
    transform: rotate(180deg);
  }
  .adv-title {
    font-weight: 500;
  }
  .adv-meta {
    margin-left: auto;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .adv-body {
    margin-top: var(--sp-2);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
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
