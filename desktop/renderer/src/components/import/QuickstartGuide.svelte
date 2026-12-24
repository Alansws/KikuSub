<script lang="ts">
  /**
   * 新手 3 步快速上手卡片：只在导入页完全为空（无历史工程与作品夹）时呈现，
   * 帮助首次打开软件的用户快速理解核心路径，避免被十余个进阶页签吓退。
   */
  import { InsetGroup, InsetRow, MacButton } from '../ui';

  const DISMISS_KEY = 'kikusub.quickstart.dismissed';

  function readDismissed(): boolean {
    try {
      return localStorage.getItem(DISMISS_KEY) === '1';
    } catch {
      return false;
    }
  }

  let dismissed = $state(readDismissed());

  function dismiss() {
    dismissed = true;
    try {
      localStorage.setItem(DISMISS_KEY, '1');
    } catch {
      // 忽略受限存储环境
    }
  }
</script>

{#if !dismissed}
  <div class="qs-wrap" data-testid="quickstart-guide">
    <div class="qs-head">
      <span class="qs-title">三步快速上手</span>
      <MacButton variant="ghost" size="sm" onclick={dismiss}>不再提示</MacButton>
    </div>
    <InsetGroup>
      <InsetRow
        label="导入素材"
        sublabel="拖入视频、音频或已有字幕，原文件不会被修改或上传"
        compact
      />
      <InsetRow
        label="本地生成字幕"
        sublabel="前往「转写」选择对应语言引擎，或直接拖入台本自动对齐时间轴"
        compact
      />
      <InsetRow
        label="核对、翻译与导出"
        sublabel="在「核对台」边听边改、按需生成双语译文，最后导出字幕或压制成片"
        compact
      />
    </InsetGroup>
  </div>
{/if}

<style>
  .qs-wrap {
    width: min(560px, 100%);
    margin: var(--sp-5) auto 0;
    text-align: left;
  }
  .qs-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 var(--sp-1) var(--sp-1);
  }
  .qs-title {
    font-size: var(--fs-sm);
    font-weight: 600;
    color: var(--ink-2);
  }
</style>
