<script lang="ts">
  /**
   * 「提炼风格规则」复利蒸馏弹窗（2026-12-11 建，2026-12-14 改成两步闭环）。
   *
   * 飞轮最后一环：单句纠偏 → 动态 Few-Shot 生效 → **规则蒸馏升级模板** → 下一片初译跃升。
   *
   * 老版本的断点全在「复制出去之后」：用户拿着提示词去外部模型，拿回一版新版提示词，
   * 然后要自己关弹窗 → 进「提示词库」→ 建模板 → 粘贴 → 肉眼核对占位符。任何一步漏掉，
   * 翻译就静默产出 0 条字幕（`{{SRT}}` 被模型顺手改名成 `{{字幕}}` 是常态）。
   *
   * 现在同一个弹窗里走完两步：
   * 1. **复制**：顶部选分组 / 选基准模板 → 实时重算提示词 → 一键复制；
   * 2. **回写**：粘回外部 AI 的回复 → 自动提取正文 → 占位符校验（缺了不许保存，
   *    或一键补到末尾）→ 另存为新模板 / 覆盖当前模板，并立刻启用。
   *
   * 「本机直接提炼」收进 `<details>`（默认收起）：它是次要路径，不该占主视线。
   */
  import Icon from '../Icon.svelte';
  import { CheckBox, MacButton, ModalSheet, SelectControl } from '../ui';
  import {
    DISTILL_NO_TEMPLATE,
    copyStyleDistill,
    reloadStyleDistill,
    runStyleDistillLocal,
    saveDistilledAsTemplate,
    saveDistilledPrefs,
    styleMemory,
    updateDistilledTemplate,
  } from '../../lib/styleMemory.svelte';
  import { promptItemsFor } from '../../lib/promptStore.svelte';
  import {
    appendPlaceholders,
    extractPromptFromReply,
    missingPlaceholders,
    suggestNextTemplateName,
  } from '../../lib/styleDistill';

  /** 回写步骤的粘贴区（粘进来就自动提取）。 */
  let replyRaw = $state('');
  /** 提取后的正文（可继续手改）。 */
  let nextContent = $state('');
  let nextName = $state('');
  let extracted = $state<'' | 'marker' | 'fence' | 'raw'>('');
  let replyOpen = $state(false);

  const translateTemplates = $derived(promptItemsFor('translate'));
  const baseTemplate = $derived(
    translateTemplates.find((item) => item.id === styleMemory.distillTemplateId) ?? null,
  );
  /** 缺失的占位符：回写前唯一的安全闸。 */
  const missing = $derived(
    styleMemory.distillBaseContent && nextContent
      ? missingPlaceholders(styleMemory.distillBaseContent, nextContent)
      : [],
  );
  const canUpdateExisting = $derived(
    Boolean(baseTemplate && !baseTemplate.builtin) && styleMemory.distillTemplateId !== DISTILL_NO_TEMPLATE,
  );
  const canSave = $derived(
    Boolean(nextContent.trim()) && Boolean(nextName.trim()) && missing.length === 0,
  );
  const profileOptions = $derived(
    styleMemory.profiles.map((row) => ({ value: row.id, label: row.name })),
  );
  const templateOptions = $derived([
    ...translateTemplates.map((row) => ({
      value: row.id,
      label: row.builtin ? `${row.name}（内置）` : row.name,
    })),
    { value: DISTILL_NO_TEMPLATE, label: '仅提炼规则（不附原模板）' },
  ]);

  function onProfileChange(e: Event & { currentTarget: HTMLSelectElement }) {
    styleMemory.distillProfile = e.currentTarget.value;
    void reloadStyleDistill();
  }

  function onTemplateChange(e: Event & { currentTarget: HTMLSelectElement }) {
    styleMemory.distillTemplateId = e.currentTarget.value;
    void reloadStyleDistill();
  }

  function onIncludeDefaultChange() {
    styleMemory.distillIncludeDefault = !styleMemory.distillIncludeDefault;
    void reloadStyleDistill();
  }

  /** 粘入即提取：先把「正文」拿到手，用户再决定要不要手改。 */
  function applyReply() {
    const result = extractPromptFromReply(replyRaw);
    nextContent = result.content;
    extracted = result.extracted ? result.source : '';
    if (!nextName.trim()) {
      const baseName = styleMemory.distillTemplate || baseTemplate?.name || '翻译模板';
      nextName = suggestNextTemplateName(baseName, styleMemory.distillProfileName || '');
    }
  }

  async function saveAsNew() {
    const ok = await saveDistilledAsTemplate(nextName, nextContent);
    if (ok) styleMemory.distillOpen = false;
  }

  async function updateExisting() {
    if (!baseTemplate) return;
    const ok = await updateDistilledTemplate(baseTemplate.id, nextContent);
    if (ok) styleMemory.distillOpen = false;
  }
</script>

<ModalSheet
  bind:open={styleMemory.distillOpen}
  title="提炼风格规则"
  subtitle={`用该分组的 ${styleMemory.distillCount} 条对比样本，让更强的模型升级翻译模板`}
  width={820}
  onclose={() => (styleMemory.distillOpen = false)}
>
  <div class="distill">
    <!-- 顶部配置条：改任一项即实时重算提示词 -->
    <section class="config">
      <label class="cfg">
        <span class="cfg-k">风格分组</span>
        <SelectControl
          value={styleMemory.distillProfile}
          options={profileOptions}
          size="sm"
          class="cfg-sel"
          data-sty-distill-profile
          onchange={onProfileChange}
        />
      </label>
      {#if styleMemory.distillProfile !== 'default'}
        <label class="cfg-check">
          <CheckBox
            checked={styleMemory.distillIncludeDefault}
            ariaLabel="同时包含通用默认分组"
            onclick={onIncludeDefaultChange}
          />
          <span>同时包含通用默认</span>
        </label>
      {/if}
      <label class="cfg">
        <span class="cfg-k">基准模板</span>
        <SelectControl
          value={styleMemory.distillTemplateId}
          options={templateOptions}
          size="sm"
          class="cfg-sel"
          data-sty-distill-template
          onchange={onTemplateChange}
        />
      </label>
    </section>

    <p class="stat" data-sty-distill-stat>
      {#if styleMemory.distillBusy}
        正在打包…
      {:else}
        已打包该分组全部 <b>{styleMemory.distillCount}</b> 条对比样本 ·
        <b>{styleMemory.distillTermPrefCount}</b> 条词偏好 ·
        <b>{styleMemory.distillPrompt.length}</b> 字符（一条都不截断）
      {/if}
    </p>

    <!-- 步骤 1 -->
    <section class="step">
      <header class="step-head">
        <span class="step-no">1</span>
        <b>复制发给外部 AI</b>
        <span class="step-tip">用你手上最强的模型（Claude / Gemini / GPT 网页版）</span>
      </header>
      {#if !styleMemory.distillPrompt && !styleMemory.distillBusy}
        <div class="sty-empty">当前分组还没有对比样本：先在核对台改几句、收割入库后再来。</div>
      {:else}
        <textarea class="prompt mono" readonly value={styleMemory.distillPrompt}></textarea>
      {/if}
      <div class="step-acts">
        <MacButton
          size="sm"
          variant="primary"
          data-sty-distill-copy
          disabled={!styleMemory.distillPrompt.trim()}
          onclick={() => void copyStyleDistill()}
        >
          一键复制全部提示词
        </MacButton>
        <span class="hint">
          提示词要求它分两段回答：先规则摘要，再「=== 新版翻译提示词全文 ===」。
        </span>
      </div>
    </section>

    <!-- 步骤 2 -->
    <section class="step">
      <header class="step-head">
        <span class="step-no">2</span>
        <b>粘贴外部 AI 的结果，更新翻译模板</b>
        <MacButton
          size="sm"
          variant="ghost"
          data-sty-distill-reply-toggle
          onclick={() => (replyOpen = !replyOpen)}
          title="粘贴框默认收起，避免抢走提示词预览的高度"
        >
          {replyOpen ? '收起粘贴框' : '展开粘贴框'}
        </MacButton>
      </header>

      {#if replyOpen}
        <textarea
          class="reply mono"
          bind:value={replyRaw}
          data-sty-distill-reply
          placeholder="把外部 AI 的整段回复粘进来（含标题、代码围栏都行），下面会自动提取正文"
        ></textarea>
        <div class="step-acts">
          <MacButton size="sm" variant="secondary" data-sty-distill-extract onclick={applyReply}>
            自动提取正文
          </MacButton>
          {#if extracted}
            <span class="hint">
              已按{extracted === 'marker' ? '「新版翻译提示词全文」标记' : extracted === 'fence' ? '代码围栏' : '原文'}提取
            </span>
          {/if}
        </div>
      {/if}

      {#if nextContent || replyOpen}
        <textarea
          class="final mono"
          bind:value={nextContent}
          data-sty-distill-final
          placeholder="最终要写进模板的正文（提取后可在这里微调）"
        ></textarea>

        {#if missing.length}
          <p class="warn" role="note" data-sty-distill-missing>
            <Icon name="warn" size={10} />
            新版正文漏掉了占位符：{missing.join('、')} —— 保存后翻译会填不进字幕。
            <MacButton
              size="sm"
              variant="ghost"
              onclick={() => (nextContent = appendPlaceholders(nextContent, missing))}
            >
              追加到末尾
            </MacButton>
          </p>
        {:else if styleMemory.distillBaseContent}
          <p class="ok" role="note">
            <Icon name="check" size={10} />
            占位符齐全（{styleMemory.distillBaseContent.match(/\{\{/g)?.length ?? 0} 处）
          </p>
        {/if}

        <div class="write">
          <label class="cfg">
            <span class="cfg-k">新模板名</span>
            <input
              class="name-input"
              type="text"
              bind:value={nextName}
              maxlength="80"
              data-sty-distill-name
              placeholder="如：通用翻译 · 成人互动 V2"
            />
          </label>
          <div class="write-acts">
            <MacButton
              size="sm"
              variant="primary"
              data-sty-distill-save-new
              disabled={!canSave}
              title={!nextName.trim() ? '先给新模板起个名字' : missing.length ? '先补齐缺失的占位符' : '另存为一版新的翻译模板并立刻启用'}
              onclick={() => void saveAsNew()}
            >
              另存为新翻译模板并启用
            </MacButton>
            <MacButton
              size="sm"
              variant="secondary"
              data-sty-distill-save-existing
              disabled={!canSave || !canUpdateExisting}
              title={canUpdateExisting ? '覆盖当前基准模板正文并启用' : '内置模板不许覆盖：请用「另存为新模板」'}
              onclick={() => void updateExisting()}
            >
              更新所选模板并启用
            </MacButton>
          </div>
        </div>
      {/if}
    </section>

    <!-- 次级路径：本机直跑，收起来 -->
    <details class="local">
      <summary>
        <Icon name="sparkle" size={11} />
        本机直接提炼（不联网，产出可勾选的词偏好草稿）
      </summary>
      <div class="local-body">
        <div class="step-acts">
          <MacButton
            size="sm"
            variant="ghost"
            data-sty-distill-local
            disabled={styleMemory.distillLocalBusy}
            title="用本机模型把样本变成可勾选的词偏好与规则草稿（敏感模式只走本机回环）"
            onclick={() => void runStyleDistillLocal()}
          >
            {styleMemory.distillLocalBusy ? '提炼中…' : '开始提炼'}
          </MacButton>
          {#if styleMemory.distillError}
            <span class="warn">
              <Icon name="warn" size={10} />
              {styleMemory.distillError}
            </span>
          {/if}
        </div>
        {#if styleMemory.distillPrefs.length}
          <div class="local-sec">
            <span class="local-label">词偏好（勾中的写进库）</span>
            {#each styleMemory.distillPrefs as row (row.jp)}
              <label class="local-row">
                <CheckBox checked={true} ariaLabel={`采纳「${row.jp}」`} />
                <span class="local-jp">{row.jp}</span>
                <span class="local-arrow">→</span>
                <span class="local-good">{row.prefer}</span>
                {#if row.avoid.length}
                  <span class="local-avoid">不用：{row.avoid.join(' / ')}</span>
                {/if}
              </label>
            {/each}
          </div>
        {/if}
        {#if styleMemory.distillRules.length}
          <div class="local-sec">
            <span class="local-label">规则</span>
            {#each styleMemory.distillRules as rule, index (index)}
              <p class="local-rule">{rule}</p>
            {/each}
          </div>
        {/if}
        {#if styleMemory.distillPrefs.length}
          <div class="step-acts">
            <MacButton
              size="sm"
              variant="primary"
              data-sty-distill-save
              onclick={() => void saveDistilledPrefs()}
            >
              写入 {styleMemory.distillPrefs.length} 条词偏好
            </MacButton>
            <span class="hint">规则请用上面两步并入模板</span>
          </div>
        {/if}
      </div>
    </details>
  </div>

  {#snippet footer()}
    <div class="foot">
      <span class="hint">
        {styleMemory.distillPrompt.length} 字符 · 分组「{styleMemory.distillProfileName || '通用默认'}」
      </span>
      <MacButton size="sm" variant="ghost" onclick={() => (styleMemory.distillOpen = false)}>
        关闭
      </MacButton>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .distill {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
  }
  .config {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--sp-3);
  }
  .cfg {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .cfg-k {
    flex: none;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .cfg-sel {
    min-width: 150px;
    max-width: 240px;
  }
  .cfg-check {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  .stat {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .stat b {
    color: var(--ink-2);
    font-weight: 600;
  }
  .step {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-card);
    border: 0.5px solid var(--line);
    background: var(--surface);
  }
  .step-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--fs-sm);
  }
  .step-no {
    display: inline-grid;
    place-items: center;
    width: 16px;
    height: 16px;
    border-radius: 50%;
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: var(--fs-label);
    font-weight: 700;
  }
  .step-tip {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .step-head > :global(.ui-btn) {
    margin-left: auto;
  }
  .step-acts {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .prompt {
    width: 100%;
    height: min(300px, 32vh);
    resize: vertical;
    padding: 10px;
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line);
    background: var(--well);
    color: var(--ink-2);
    font-size: 11px;
    line-height: 1.6;
    outline: none;
    user-select: text;
  }
  .reply,
  .final {
    width: 100%;
    height: 110px;
    resize: vertical;
    padding: var(--sp-2) 10px;
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line);
    background: var(--well);
    color: var(--ink);
    font-size: 11px;
    line-height: 1.6;
    outline: none;
    user-select: text;
  }
  .final {
    height: 160px;
  }
  .mono {
    font-family: var(--font-mono);
  }
  .warn {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    margin: 0;
    font-size: var(--fs-label);
    color: var(--danger);
  }
  .ok {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    margin: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .write {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--sp-2);
  }
  .name-input {
    width: 220px;
    height: 22px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--well);
    color: var(--ink);
    font-size: var(--fs-sm);
  }
  .write-acts {
    display: inline-flex;
    gap: var(--sp-2);
    margin-left: auto;
  }
  .local {
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--well);
  }
  .local summary {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: var(--fs-label);
    font-weight: 600;
    color: var(--ink-2);
    cursor: default;
  }
  .local-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding-top: var(--sp-2);
  }
  .local-sec {
    display: flex;
    flex-direction: column;
    gap: 3px;
  }
  .local-label {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .local-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--fs-sm);
  }
  .local-jp {
    font-family: var(--font-cue);
    color: var(--ink);
  }
  .local-arrow {
    color: var(--ink-3);
  }
  .local-good {
    color: var(--accent-text);
  }
  .local-avoid {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .local-rule {
    margin: 0;
    font-size: var(--fs-sm);
    line-height: 1.6;
    color: var(--ink-2);
  }
  .sty-empty {
    padding: var(--sp-10) var(--sp-3);
    text-align: center;
    font-size: 12px;
    color: var(--ink-3);
  }
  .foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    width: 100%;
  }
  .hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
</style>
