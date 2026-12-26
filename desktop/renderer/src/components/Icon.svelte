<script lang="ts">
  /**
   * 图标：内联 SVG，模拟 SF Symbols 的线条风格。
   * 零 emoji 是这次改造里收益/成本比最高的一条（见规划 §6）。
   */
  let { name, size = 16 }: { name: string; size?: number } = $props();

  const STROKE: Record<string, string> = {
    tray: '<path d="M2 9.5V12a1.5 1.5 0 0 0 1.5 1.5h9A1.5 1.5 0 0 0 14 12V9.5"/><path d="M2 9.5h3l1 2h4l1-2h3"/><path d="M8 2v5.5"/><path d="M5.8 5.3 8 7.5l2.2-2.2"/>',
    list: '<path d="M2.5 4h11"/><path d="M2.5 8h11"/><path d="M2.5 12h11"/>',
    wave: '<path d="M1.5 8h1.2"/><path d="M4.2 5.4v5.2"/><path d="M6.6 3.2v9.6"/><path d="M9 6v4"/><path d="M11.4 4.2v7.6"/><path d="M13.8 6.6v2.8"/>',
    listcheck:
      '<path d="M2 4h1.6"/><path d="M2 8h1.6"/><path d="M2 12h1.6"/><path d="M6 4h8"/><path d="M6 8h8"/><path d="M6 12h4"/><path d="M11.6 11.6 12.8 12.8 15 10"/>',
    doc: '<path d="M9.2 1.8H4.5A1.5 1.5 0 0 0 3 3.3v9.4a1.5 1.5 0 0 0 1.5 1.5h7a1.5 1.5 0 0 0 1.5-1.5V5.3z"/><path d="M9.2 1.8v3.5H13"/><path d="M5.6 8.6h4.8"/><path d="M5.6 11h3.2"/>',
    save: '<path d="M3.2 2.4h7.6L13.6 5v7a1.6 1.6 0 0 1-1.6 1.6H4A1.6 1.6 0 0 1 2.4 12V4a1.6 1.6 0 0 1 1.6-1.6z"/><path d="M5.2 2.4v3.4h5.2V2.4"/><rect x="4.8" y="8.6" width="6.4" height="5" rx=".8"/>',
    gear: '<circle cx="8" cy="8" r="4.2"/><circle cx="8" cy="8" r="1.7"/><path d="M8 1.2v2.6M8 12.2v2.6M14.8 8h-2.6M3.8 8H1.2M12.8 3.2l-1.9 1.9M5.1 10.9l-1.9 1.9M12.8 12.8l-1.9-1.9M5.1 5.1 3.2 3.2"/>',
    moon: '<path d="M13.2 9.6A5.6 5.6 0 0 1 6.4 2.8 5.6 5.6 0 1 0 13.2 9.6z"/>',
    // 外观三档（2026-11-25）：auto = 半明半暗的圆，light = 太阳，dark = 月亮
    'appearance-auto':
      '<circle cx="8" cy="8" r="6"/><path d="M8 2a6 6 0 0 1 0 12z" fill="currentColor" stroke="none"/>',
    sun: '<circle cx="8" cy="8" r="3"/><path d="M8 1.2v1.9M8 12.9v1.9M1.2 8h1.9M12.9 8h1.9M3.3 3.3l1.35 1.35M11.35 11.35l1.35 1.35M12.7 3.3l-1.35 1.35M4.65 11.35 3.3 12.7"/>',
    sidebar:
      '<rect x="1.8" y="2.8" width="12.4" height="10.4" rx="2"/><path d="M6.2 2.8v10.4"/>',
    // 右栏折叠（2026-12 4D）：右列高亮的侧栏图标，用于润色/翻译页折叠 B 栏。
    'panel-right':
      '<rect x="1.8" y="2.8" width="12.4" height="10.4" rx="2"/><path d="M10 2.8v10.4"/>',
    // 侧栏折叠开关（2026-11-24）：MacWhisper 那颗「侧栏」图标 —— 圆角外框 + 左列实底，
    // 不再是会把顶栏读成「上一页 / 下一页」的尖角箭头。
    // 实底块自带圆角并留出 0.7（描边半宽）内缩，与外框描边贴合；右边缘就是分隔线。
    'sidebar-toggle':
      '<rect x="1.6" y="2.6" width="12.8" height="10.8" rx="2.4"/><path d="M6.4 3.3H4.1A1.8 1.8 0 0 0 2.3 5.1v5.8a1.8 1.8 0 0 0 1.8 1.8h2.3z" fill="currentColor" stroke="none"/>',
    film: '<rect x="2" y="3.4" width="12" height="9.2" rx="1.6"/><path d="M5.4 3.4v9.2M10.6 3.4v9.2M2 6.4h3.4M2 9.6h3.4M10.6 6.4H14M10.6 9.6H14"/>',
    rows: '<rect x="2" y="3" width="12" height="3.2" rx="1"/><rect x="2" y="9.8" width="12" height="3.2" rx="1"/>',
    // 章节 / 时刻点（2026-12-10）：一条书脊 + 三条条目，比 listcheck 更「分章」。
    chapters:
      '<path d="M2.6 2.8v10.4"/><path d="M5.4 4.4h8"/><path d="M5.4 8h6"/><path d="M5.4 11.6h8"/>',
    eye: '<path d="M1.6 8S4 3.9 8 3.9 14.4 8 14.4 8 12 12.1 8 12.1 1.6 8 1.6 8z"/><circle cx="8" cy="8" r="1.8"/>',
    'eye-off':
      '<path d="M6.2 4.2A6.6 6.6 0 0 1 8 3.9c4 0 6.4 4.1 6.4 4.1a11 11 0 0 1-2 2.5"/><path d="M4.1 5.3A11 11 0 0 0 1.6 8S4 12.1 8 12.1a6.5 6.5 0 0 0 2.4-.5"/><path d="M2.6 2.6 13.4 13.4"/>',
    grid: '<rect x="2" y="2.6" width="5.2" height="4.8" rx="1"/><rect x="8.8" y="2.6" width="5.2" height="4.8" rx="1"/><rect x="2" y="8.6" width="5.2" height="4.8" rx="1"/><rect x="8.8" y="8.6" width="5.2" height="4.8" rx="1"/>',
    search: '<circle cx="7.2" cy="7.2" r="4.4"/><path d="M10.6 10.6 13.6 13.6"/>',
    // 筛选（Stage 5）：漏斗轮廓，用于质检「按章节筛选」与列表过滤入口。
    filter: '<path d="M2.2 3.2h11.6l-4.4 5.2v4.4l-2.8 1.2V8.4z"/>',
    warn: '<path d="M8 4.4v4.2"/><circle cx="8" cy="11.4" r=".85" fill="currentColor" stroke="none"/>',
    check: '<path d="M3 8.4 6.3 11.7 13 5"/>',
    folder:
      '<path d="M1.8 4.6a1.4 1.4 0 0 1 1.4-1.4h2.6l1.4 1.6h5.6a1.4 1.4 0 0 1 1.4 1.4v5.4a1.4 1.4 0 0 1-1.4 1.4H3.2a1.4 1.4 0 0 1-1.4-1.4z"/>',
    undo: '<path d="M4.2 6.2H10a3.8 3.8 0 0 1 0 7.6H6.4"/><path d="M6.6 3.8 4.2 6.2l2.4 2.4"/>',
    redo: '<path d="M11.8 6.2H6a3.8 3.8 0 0 0 0 7.6h3.6"/><path d="M9.4 3.8l2.4 2.4-2.4 2.4"/>',
    history:
      '<path d="M2.4 6.2a5.8 5.8 0 1 1-.2 3.2"/><path d="M2.2 2.6v3.8h3.8"/><path d="M8 5.2v3.1l2.2 1.4"/>',
    refresh:
      '<path d="M13.1 6.3a5.5 5.5 0 1 0 .1 3.4"/><path d="M13.4 2.8v3.7H9.7"/>',
    speaker:
      '<path d="M2.4 6.1h2.1L7.8 3.4v9.2L4.5 9.9H2.4z"/><path d="M10.2 5.9a3.1 3.1 0 0 1 0 4.2"/><path d="M12.1 4.1a5.4 5.4 0 0 1 0 7.8"/>',
    trash: '<path d="M2.8 4.4h10.4"/><path d="M6.4 4.4V3.2a1 1 0 0 1 1-1h1.2a1 1 0 0 1 1 1v1.2"/><path d="M4.4 4.4l.6 8a1.2 1.2 0 0 0 1.2 1.1h3.6a1.2 1.2 0 0 0 1.2-1.1l.6-8"/>',
    export: '<path d="M8 9.8V2.6"/><path d="M5.2 5.4 8 2.6l2.8 2.8"/><path d="M2.6 11.4v1.2a1.4 1.4 0 0 0 1.4 1.4h8a1.4 1.4 0 0 0 1.4-1.4v-1.2"/>',
    plus: '<path d="M8 3v10"/><path d="M3 8h10"/>',
    minus: '<path d="M3 8h10"/>',
    close: '<path d="M4.2 4.2 11.8 11.8"/><path d="M11.8 4.2 4.2 11.8"/>',
    // 溢出菜单的「⋯」：三颗实心点，垂直居中靠几何而不是字体基线
    // （Step 4.2.1 起检查器的译文轨菜单也用它）。
    // 时间轴锁定（锁轴润色页）：闭合的挂锁，描边风格与其它图标一致
    lock: '<rect x="3.2" y="7" width="9.6" height="6.8" rx="1.6"/><path d="M5.6 7V5.2a2.4 2.4 0 0 1 4.8 0V7"/><path d="M8 9.8v1.6"/>',
    more: '<circle cx="3.3" cy="8" r="1.6" fill="currentColor" stroke="none"/><circle cx="8" cy="8" r="1.6" fill="currentColor" stroke="none"/><circle cx="12.7" cy="8" r="1.6" fill="currentColor" stroke="none"/>',
    'chevron-left': '<path d="M10 3.5 5.5 8 10 12.5"/>',
    // 「仅播选区」（2026-12-10）：两段圆弧箭头，比文字按钮省 40px。
    // 导出页走带条在窄窗里只要折行，视频区就矮 26px —— 所以低频动作一律图标化。
    loop: '<path d="M3 6.5A3.5 3.5 0 0 1 6.5 3H12"/><path d="M9.8 1.2 12.2 3l-2.4 1.8"/><path d="M13 9.5A3.5 3.5 0 0 1 9.5 13H4"/><path d="M6.2 14.8 3.8 13l2.4-1.8"/>',
    'chevron-right': '<path d="M6 3.5 10.5 8 6 12.5"/>',
    'chevron-up': '<path d="M3.5 10 8 5.5 12.5 10"/>',
    'chevron-down': '<path d="M3.5 6 8 10.5 12.5 6"/>',
    'chevrons-up-down': '<path d="M5.2 6.2 8 3.4l2.8 2.8"/><path d="M5.2 9.8 8 12.6l2.8-2.8"/>',
    'arrow-right': '<path d="M3 8h10"/><path d="M9.2 4.4 13 8l-3.8 3.6"/>',
    sort: '<path d="M5.2 3.2v9.6"/><path d="M3 5.4 5.2 3.2 7.4 5.4"/><path d="M10.8 12.8V3.2"/><path d="M8.6 10.6 10.8 12.8 13 10.6"/>',
    target:
      '<circle cx="8" cy="8" r="5.2"/><circle cx="8" cy="8" r="1.4" fill="currentColor" stroke="none"/><path d="M8 1v2M8 13v2M1 8h2M13 8h2"/>',
    sparkle:
      '<path d="M8 1.8 9.4 6.1 13.8 7.5 9.4 8.9 8 13.2 6.6 8.9 2.2 7.5 6.6 6.1z"/><path d="M12.8 11.2 13.4 12.8 15 13.4 13.4 14 12.8 15.6 12.2 14 10.6 13.4 12.2 12.8z"/>',
    quote:
      '<path d="M4.1 4.2h3.1v3.1c0 2.3-1.1 3.9-3.1 4.9"/><path d="M9.2 4.2H12v3.1c0 2.3-1 3.9-3 4.9"/>',
    // 「区间」：两侧区间括号 + 中间双向箭头。
    // 2026-12-11 之前这里是「两条竖线夹一条居中横线」，12px 下**就是一个大写字母 H**，
    // 用户完全读不出它表示「范围」。现在读作 `|[↔]|`，不再像任何字母。
    range:
      '<path d="M4.9 3.2H2.9v9.6h2"/><path d="M11.1 3.2h2v9.6h-2"/><path d="M6.2 8h3.6"/><path d="M7.3 6.9 6.2 8l1.1 1.1"/><path d="M8.7 6.9 9.8 8 8.7 9.1"/>',
    // 「来源与模板」：三道带圆点的横滑块（配置类按钮的通用隐喻）
    sliders:
      '<path d="M2.4 4.4h11.2"/><path d="M2.4 8h11.2"/><path d="M2.4 11.6h11.2"/><circle cx="5.6" cy="4.4" r="1.5" fill="currentColor" stroke="none"/><circle cx="10.2" cy="8" r="1.5" fill="currentColor" stroke="none"/><circle cx="7.2" cy="11.6" r="1.5" fill="currentColor" stroke="none"/>',
    // 「范围与分批」：三层叠放的卡片（一批一批往下叠）
    layers:
      '<path d="M8 1.8 2.6 4.6 8 7.4l5.4-2.8z"/><path d="M2.6 7.6 8 10.4l5.4-2.8"/><path d="M2.6 10.6 8 13.4l5.4-2.8"/>',
    split:
      '<path d="M8 1.6v12.8" stroke-dasharray="2 1.7"/><path d="M5.4 4.2 2.6 6.9l2.8 2.7"/><path d="M10.6 4.2l2.8 2.7-2.8 2.7"/>',
    merge:
      '<path d="M2.6 4.2 5.4 6.9 2.6 9.6"/><path d="M13.4 4.2 10.6 6.9l2.8 2.7"/><path d="M5.4 6.9h5.2"/><path d="M8 8.4v5.6"/>',
    // 「清理标点」：一道斜杠压在一个句点上（去掉句读的意象）
    punct:
      '<path d="M13.4 2.8 2.6 13.2"/><circle cx="4.9" cy="10.2" r="1.5" fill="currentColor" stroke="none"/>',
    // 「清理句首语气词」（2026-12-09）：左侧一道句首竖线，第一行的短段被斜杠划掉，
    // 下面两行是留下的台词。与 `punct`（压句点）区分：这里删的是**句首那个词**。
    filler:
      '<path d="M2.4 2.6v10.8"/><path d="M5.4 4.4h3.4"/><path d="M4.4 3.2 9.6 8.8"/><path d="M5.4 8.6h8.2"/><path d="M5.4 11.6h5.4"/>',
    // 设置页第 5 页签「个人词库」（2026-12-09）：一本立起来的书——书脊 + 两道书页线。
    // 不用 emoji（全站零 emoji 约定），与 chip / swatch / gauge 同一套 1.4px 描边。
    book:
      '<path d="M2.6 2.6h4.2a1.2 1.2 0 0 1 1.2 1.2v9.6a1 1 0 0 0-1-1H2.6z"/><path d="M13.4 2.6H9.2a1.2 1.2 0 0 0-1.2 1.2v9.6a1 1 0 0 1 1-1h4.4z"/><path d="M3.7 5.1h2.6"/><path d="M3.7 7.3h2.6"/>',
    // 设置页四个页签（2026-11）
    chip: '<rect x="4.2" y="4.2" width="7.6" height="7.6" rx="1.4"/><path d="M6.4 1.6v2.6M9.6 1.6v2.6M6.4 11.8v2.6M9.6 11.8v2.6M1.6 6.4h2.6M1.6 9.6h2.6M11.8 6.4h2.6M11.8 9.6h2.6"/>',
    swatch: '<circle cx="8" cy="8" r="6"/><path d="M8 2v12"/><path d="M8 8h6"/>',
    gauge: '<path d="M2.2 11.4a6 6 0 1 1 11.6 0"/><path d="M8 11.4 10.9 6.9"/><circle cx="8" cy="11.4" r="1.1" fill="currentColor" stroke="none"/>',
    mic: '<rect x="6" y="1.8" width="4" height="7.2" rx="2"/><path d="M3.6 7.4a4.4 4.4 0 0 0 8.8 0"/><path d="M8 11.8v2.4"/>',
    star: '<path d="M8 1.9l1.75 3.72 4.05.52-2.98 2.83.76 4.02L8 10.98l-3.58 2.01.76-4.02L2.2 6.14l4.05-.52z"/>',
    copy: '<rect x="5.4" y="5.4" width="8" height="8" rx="1.4"/><path d="M10.6 5.4V3.6a1.4 1.4 0 0 0-1.4-1.4H3.6a1.4 1.4 0 0 0-1.4 1.4v5.6a1.4 1.4 0 0 0 1.4 1.4h1.8"/>',
    flag: '<path d="M3.4 1.8v12.4"/><path d="M3.4 2.4h7.4l-1.7 2.9 1.7 2.9H3.4"/>',
    pencil:
      '<path d="M3.2 10.4 10.6 3l2.4 2.4-7.4 7.4-3 .6z"/><path d="M9.6 4l2.4 2.4"/>',
    paste:
      '<rect x="3.4" y="2.8" width="9.2" height="11.6" rx="1.4"/><path d="M6 2.8V1.5h4v1.3"/><path d="M5.7 7.1h4.6"/><path d="M5.7 9.9h3.1"/>',
    // 页头「快捷键」入口（2026-11-26）：一块带底座的键帽——
    // 用一个「可以按的键」而不是问号/齿轮，和「任务报告」的文档图标同族。
    keyboard:
      '<rect x="1.8" y="4.2" width="12.4" height="7.6" rx="1.6"/><path d="M4.3 6.7h.9M7 6.7h.9M9.7 6.7h.9M11.8 6.7h.6"/><path d="M5.4 9.4h5.2"/>',
    // 「任务报告」：一页带折角的报告纸 + 两行正文（与 doc 区分开：doc 是导入的稿子）
    report:
      '<path d="M9 1.8H4.2A1.4 1.4 0 0 0 2.8 3.2v9.6a1.4 1.4 0 0 0 1.4 1.4h7.6a1.4 1.4 0 0 0 1.4-1.4V5.6z"/><path d="M9 1.8v3.8h4.2"/><path d="M5.2 8.2h5.6"/><path d="M5.2 10.8h3.6"/>',
    // 收录弹窗的重词预警条（2026-12-13）：一枚描边的信息圆，不用感叹号——这不是错误。
    info: '<circle cx="8" cy="8" r="6"/><path d="M8 7.2v4.2"/><circle cx="8" cy="4.9" r=".85" fill="currentColor" stroke="none"/>',
    // 「衍生自母卡」（2026-12-13）：一条折角箭头，语义是「从上面那条派生的」。
    'corner-down-right': '<path d="M3.4 3.4v4.2a2 2 0 0 0 2 2h6.2"/><path d="M9.6 7.6l2.2 2-2.2 2"/>',
    // 词族角标（2026-12-13）：三格层级，指「这张卡下面还挂着衍生卡」。
    family:
      '<rect x="5.6" y="1.8" width="4.8" height="3.4" rx="1"/><rect x="1.6" y="10.8" width="4.2" height="3.4" rx="1"/><rect x="10.2" y="10.8" width="4.2" height="3.4" rx="1"/><path d="M8 5.2v3.1"/><path d="M3.7 8.3h8.6"/><path d="M3.7 8.3v2.5"/><path d="M12.3 8.3v2.5"/>',
    // 核对台全屏播放（2026-12-18）：对角向外展开 / 向内收起箭头，对齐 FCP 右下角全屏图标。
    expand:
      '<path d="M9.6 2.8h3.6v3.6M13.2 2.8 9.2 6.8M6.4 13.2H2.8V9.6M2.8 13.2l4-4"/>',
    compress:
      '<path d="M10.2 2.4v3.4h3.4M13.4 2.6l-3.2 3.2M5.8 13.6v-3.4H2.4M2.6 13.4l3.2-3.2"/>',
    file:
      '<path d="M9.2 1.8H4.5A1.5 1.5 0 0 0 3 3.3v9.4a1.5 1.5 0 0 0 1.5 1.5h7a1.5 1.5 0 0 0 1.5-1.5V5.3z"/><path d="M9.2 1.8v3.5H13"/>',
    terminal:
      '<rect x="1.8" y="2.8" width="12.4" height="10.4" rx="2"/><path d="M4.6 6.2 6.8 8 4.6 9.8"/><path d="M8.2 10h3.2"/>',
    // 极速克隆（ZONOS3-Mini）：干脆的闪电轮廓，与 sparkle（高保真）配对
    bolt: '<path d="M9.1 1.8 3.6 8.8h4.2l-.9 5.4 5.5-7H8.2z"/>',
    // 多轮对话入口（复核与判定顶栏）
    chat: '<path d="M2.6 4.2A1.8 1.8 0 0 1 4.4 2.4h7.2a1.8 1.8 0 0 1 1.8 1.8v5.2a1.8 1.8 0 0 1-1.8 1.8H6.8L3.4 13.8v-2.6h-.8a1.8 1.8 0 0 1 0-3.6z"/>',
  };

  const FILL: Record<string, string> = {
    play: '<path d="M5.2 3.1c0-.6.66-.98 1.18-.66l6.2 3.9c.5.32.5 1.05 0 1.37l-6.2 3.9A.78.78 0 0 1 5.2 11z"/>',
    pause:
      '<rect x="4" y="3" width="2.6" height="10" rx=".9"/><rect x="9.4" y="3" width="2.6" height="10" rx=".9"/>',
    stop: '<rect x="4" y="4" width="8" height="8" rx="1.6"/>',
    'star-fill': '<path d="M8 1.9l1.75 3.72 4.05.52-2.98 2.83.76 4.02L8 10.98l-3.58 2.01.76-4.02L2.2 6.14l4.05-.52z"/>',
  };
</script>

{#if FILL[name]}
  <svg viewBox="0 0 16 16" width={size} height={size} fill="currentColor" aria-hidden="true">
    {@html FILL[name]}
  </svg>
{:else}
  <svg
    viewBox="0 0 16 16"
    width={size}
    height={size}
    fill="none"
    stroke="currentColor"
    stroke-width="1.5"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    {@html STROKE[name] ?? ''}
  </svg>
{/if}

<style>
  svg {
    display: block;
    flex: 0 0 auto;
  }
</style>
