<script lang="ts">
  /**
   * 右侧检查器的页签外壳：「当前条目 / 质检待核 / 章节」。
   *
   * 2026-11-21（Step 3）拆成子组件后，这里只做两件事：页签、装页签内容
   * （挂载点仍在 `App.svelte`：只有核对台显示它）。原来 2200 行的单文件让每次动
   * 排版都得先读完整个检查器。
   *
   * - 「当前条目」→ `inspector/CuePane.svelte`：编辑区 + 操作行 + 朗读控件 + 纠偏助手
   * - 「质检待核」→ `QaPanel mode="docked"`（不遮挡画面）
   * - 「章节」   → `ChaptersPanel.svelte`
   * - 保存栏已移出检查器（2026-11-24 Phase 1）：暂存走底栏 `DraftDock`，
   *   导出走顶栏「导出」与导出视图。检查器只留「与当前条目/队列/章节有关」的内容。
   *
   * 2026-11-25（Step 4.2）：页签从「蓝底胶囊」换成台本的**底下划线**语法——
   * 选中 = 深墨 + 2px 蓝铅笔底线，计数退成等宽数字。理由有两条：一是同一屏里
   * `.seg`（原文/译文/双语、产出的分段）已经占用了「白色凸起胶囊」，页签再用
   * 第三种选中语法会把「这一屏哪个控件是分段」搞混；二是台本页签本来就是
   * 「翻到哪一叠纸」，底线比涂色更像纸上的标记。
   */
  import { untrack } from 'svelte';
  import Icon from './Icon.svelte';
  import QaPanel from './QaPanel.svelte';
  import ChaptersPanel from './ChaptersPanel.svelte';
  import CuePane from './inspector/CuePane.svelte';
  import { IconButton, TabBar, type SegmentOption } from './ui';
  import {
    app,
    loadTtsVoices,
    loadTranslations,
    qa,
    refreshDraftInfo,
    setInspectorTab,
  } from '../lib/store.svelte';
  import { chapterCount, refreshChapterCoverage } from '../lib/chapters.svelte';
  import { garble, refreshGarble } from '../lib/garble.svelte';
  import { handoff, refreshHandoff } from '../lib/handoff.svelte';
  import { glossary } from '../lib/glossary.svelte';
  import { summarizeQaState } from '../lib/qaSummary';
  import { qaView } from '../lib/qaView.svelte';
  import { dismissedSetFor, mediaDismissKey } from '../lib/timelineQaDismiss.svelte';

  let { instant = false }: { instant?: boolean } = $props();

  let qaMounted = $state(app.inspectorTab === 'qa');
  let chaptersMounted = $state(app.inspectorTab === 'chapters');

  $effect(() => {
    if (app.inspectorTab === 'qa') qaMounted = true;
    if (app.inspectorTab === 'chapters') chaptersMounted = true;
  });

  const activeTrack = $derived(app.translations[app.trackLang]);
  const activeTranslationTexts = $derived(
    activeTrack && activeTrack.texts.length === app.cues.length ? activeTrack.texts : undefined,
  );
  const qaSummary = $derived(
    summarizeQaState({
      qaPayload: qa.payload,
      reviewSourceKind: app.reviewSource?.kind,
      handoffPending: handoff.pending,
      garbleErrorCount: garble.errors.length,
      cues: app.cues,
      videoFps: app.media?.video_fps,
      translations: activeTranslationTexts,
      targetLang: app.trackLang,
      timelinePreset: qaView.timelinePreset,
      glossaryEntities: glossary.entries,
      dismissedTimelineIds: dismissedSetFor(mediaDismissKey(app.media)),
    }),
  );
  const chaptersTotal = $derived(chapterCount());

  const tabOptions = $derived<SegmentOption[]>([
    { value: 'cue', label: '当前条目' },
    {
      value: 'qa',
      label: '质检待核',
      title: qaSummary.title,
      badge: qaSummary.totalBadge || undefined,
      badgeTone: qaSummary.badgeTone,
      badgeClass: 'tab-badge',
    },
    {
      value: 'chapters',
      label: '章节',
      title: '章节与时刻点标记（会写入导出容器）',
      badge: chaptersTotal || undefined,
    },
  ]);

  /** 进入核对屏 / 换片时刷新工作草稿状态（是否存在、多少条、最后写入时间）。 */
  $effect(() => {
    void app.media?.id;
    if (app.connected && app.media) {
      void refreshDraftInfo();
      void loadTranslations();
      void loadTtsVoices();
      void refreshHandoff();
      void refreshGarble();
    }
  });

  /** 本地编辑字幕后防抖 200ms 刷新乱码检测，手工修掉乱码字符即自动消红。 */
  $effect(() => {
    void app.cuesRevision;
    if (!app.connected || !app.media) return;
    const timer = window.setTimeout(() => {
      untrack(() => void refreshGarble());
    }, 200);
    return () => window.clearTimeout(timer);
  });

  /**
   * 切到「章节」页签时立刻拉齐一次覆盖率。
   *
   * 用户主动翻到这一页就是「我现在要看每章多少句」，等 1.5s 轮询才更新是不可接受的；
   * 而覆盖率只能靠轮询或字幕/译文修订号推进来刷新，翻页签本身不动任何修订号。
   * `untrack` 包住调用：`refreshChapterCoverage()` 内部会写 `chapters.marks`，
   * 不隔离就会把本 effect 变成「写自己依赖」的循环。
   */
  $effect(() => {
    if (!app.inspectorOpen || app.inspectorTab !== 'chapters') return;
    if (!app.connected || !app.media?.path) return;
    untrack(() => void refreshChapterCoverage());
  });
</script>

<aside class="inspector" class:hidden={!app.inspectorOpen} class:inspector-instant={instant}>
  <!--
    顶层三页签用 `TabBar`（下划线），**不是** `SegmentedControl`（凹槽）：
    `CuePane` 里「原文 / 译文 / 双语」是互斥持久状态、正该是分段控件，
    两层凹槽上下紧贴时用户分不清哪一层切面板（R9 / §2.3）。
    `itemClass="insp-tab"` 是兼容钩子 —— `tools/shots/` 下 9 个脚本按它取页签。
  -->
  <div class="insp-tabs">
    <TabBar
      options={tabOptions}
      value={app.inspectorTab}
      itemClass="insp-tab"
      ariaLabel="右侧面板"
      onchange={(v) => setInspectorTab(v as 'cue' | 'qa' | 'chapters')}
    />
    <IconButton
      class="ins-close"
      label="收起检查器"
      hint="Esc"
      onclick={() => (app.inspectorOpen = false)}
    >
      <Icon name="close" size={11} />
    </IconButton>
  </div>
  <!-- 三页签按需挂载后保活：切换页签不销毁子树，保留子页签、筛选与滚动位置。 -->
  <div class="insp-pane ins-scroll" class:pane-hidden={app.inspectorTab !== 'cue'}>
    <CuePane />
  </div>
  {#if qaMounted && !qa.floating}
    <div class="insp-pane" class:pane-hidden={app.inspectorTab !== 'qa'}>
      <QaPanel mode="docked" />
    </div>
  {/if}
  {#if chaptersMounted}
    <div class="insp-pane" class:pane-hidden={app.inspectorTab !== 'chapters'}>
      <ChaptersPanel />
    </div>
  {/if}
</aside>

<style>
  .inspector {
    width: var(--inspector-w);
    flex: 0 0 var(--inspector-w);
    min-width: 0;
    /* 检查器夹在台面与铬件之间的一档：浅色下比台面暗半阶、比侧栏浅半阶；
       深色下比舞台亮一阶。三块并排时每两块都能读出边界。 */
    background: var(--bg-inspector);
    border-left: 1px solid var(--line);
    overflow: hidden;
    overflow-x: hidden;
    display: flex;
    flex-direction: column;
    transition: width var(--dur-panel) var(--ease), flex-basis var(--dur-panel) var(--ease),
      opacity 140ms var(--ease);
  }
  .insp-pane {
    flex: 1;
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .insp-pane.pane-hidden {
    display: none;
  }
  /* 左右各 14px：台词框与检查器卡片再宽 4px，长句少折一行。 */
  .ins-scroll {
    overflow-y: auto;
    overflow-x: hidden;
    padding: var(--sp-3) 14px var(--sp-3);
  }
  .insp-tabs {
    flex: 0 0 44px;
    min-width: 0;
    max-width: 100%;
    overflow: hidden;
    display: flex;
    align-items: stretch;
    gap: var(--sp-1);
    height: 44px;
    padding: 0 var(--sp-3);
    border-bottom: 0.5px solid var(--line);
    background: var(--bg-inspector);
  }
  /* 页签条自己吃掉剩余宽度（下划线要落到 44px 条底），关闭钮固定在最右。 */
  .insp-tabs > :global(.ui-tabbar) {
    flex: 1 1 auto;
    min-width: 0;
  }
  .insp-tabs :global(.ui-tab) {
    font-size: var(--fs-sm);
  }
  /* 只有紧凑模式的抽屉才需要显式的关闭入口（桌面由工具栏开关控制） */
  .insp-tabs :global(.ins-close) {
    display: none;
  }

  .inspector.hidden {
    width: 0;
    flex-basis: 0;
    opacity: 0;
    overflow: hidden;
    border-left-color: transparent;
  }
  .inspector.inspector-instant {
    transition: none !important;
  }

  /* 紧凑模式（≤900px）：不再占列，改成右侧抽屉。
     收起 = 平移出屏幕（不动 width，避免每次开关都触发布局）；
     遮罩与 Esc 关闭由 App.svelte 负责。 */
  @media (max-width: 900px) {
    .inspector {
      position: absolute;
      top: 0;
      right: 0;
      bottom: 0;
      width: min(var(--inspector-w), 92vw);
      flex: 0 0 auto;
      z-index: 20;
      border-left: 1px solid var(--line);
      box-shadow: -18px 0 46px -26px rgba(27, 39, 64, 0.5);
      transform: translateX(103%);
      transition: transform 180ms var(--ease);
      opacity: 1;
      overflow: hidden;
    }
    .inspector:not(.hidden) {
      transform: none;
    }
    .inspector.hidden {
      width: min(var(--inspector-w), 92vw);
      flex-basis: auto;
      opacity: 1;
      border-left-color: transparent;
      box-shadow: none;
      overflow: hidden;
      pointer-events: none;
    }
    .insp-tabs :global(.ins-close) {
      display: grid;
      flex: 0 0 auto;
    }
  }
</style>
