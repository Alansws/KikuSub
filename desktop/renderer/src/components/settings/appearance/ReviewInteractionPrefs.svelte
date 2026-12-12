<script lang="ts">
  /**
   * 核对台交互偏好：InsetGroup + InsetRow + 开关。
   */
  import { InsetGroup, InsetRow, ToggleSwitch } from '../../ui';
  import {
    reviewDragPrefs,
    toggleSelectAfterCueDrag,
  } from '../../../lib/reviewDragPrefs.svelte';
</script>

<InsetGroup>
  <InsetRow
    label="拖完字幕条后自动弹出选区工具条"
    sublabel="在底部字幕轨道拖动起止点或移动整句并松手后，自动按新范围选中该句并显示转写选区条"
  >
    <ToggleSwitch
      checked={reviewDragPrefs.selectAfterDrag}
      label="拖完字幕条后自动弹出选区工具条"
      onclick={toggleSelectAfterCueDrag}
    />
  </InsetRow>
</InsetGroup>
