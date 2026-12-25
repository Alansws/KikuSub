<script lang="ts">
  import { InsetGroup, InsetRow, ToggleSwitch } from '../../ui';
  import { modulePrefs, setLexiconEnabled } from '../../../lib/modulePrefs.svelte';
</script>

<InsetGroup>
  <InsetRow
    settingId="general-modules"
    label="启用「个人词库」学习模块"
    sublabel="关闭后隐藏侧栏入口、核对台生词下划线与右键收录；不删除本地词库与原声切片，随时可重开。"
  >
    <ToggleSwitch
      size="sm"
      checked={modulePrefs.lexiconEnabled}
      ariaLabel="启用「个人词库」学习模块"
      onclick={() => setLexiconEnabled(!modulePrefs.lexiconEnabled)}
    />
  </InsetRow>
</InsetGroup>
