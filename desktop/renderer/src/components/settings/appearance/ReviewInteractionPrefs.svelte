<script lang="ts">
  /**
   * 核对台交互偏好：InsetGroup + InsetRow + 开关。
   */
  import { InsetGroup, InsetRow } from '../../ui';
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
    <button
      type="button"
      class="switch"
      class:on={reviewDragPrefs.selectAfterDrag}
      role="switch"
      aria-checked={reviewDragPrefs.selectAfterDrag}
      aria-label="拖完字幕条后自动弹出选区工具条"
      onclick={toggleSelectAfterCueDrag}
    >
      <span class="knob"></span>
    </button>
  </InsetRow>
</InsetGroup>
