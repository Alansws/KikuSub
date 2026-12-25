<script lang="ts">
  import { tick, untrack } from 'svelte';
  import { isInsideInspector } from './lib/reviewFocus';
  import type {
    CleanupFile,
    CleanupSummary,
    QuitCleanupConfig,
    QuitCleanupPolicy,
    QuitPromptPayload,
  } from './global';
  import Icon from './components/Icon.svelte';
  import Sidebar from './components/Sidebar.svelte';
  import Toolbar from './components/Toolbar.svelte';
  import StatusBar from './components/StatusBar.svelte';
  import DockProgressSync from './components/DockProgressSync.svelte';
  import AgentMonitorDrawer from './components/AgentMonitorDrawer.svelte';
  import BatchQueueModal from './components/BatchQueueModal.svelte';
  import GlossaryDrawer from './components/glossary/GlossaryDrawer.svelte';
  import Inspector from './components/Inspector.svelte';
  import QaPanel from './components/QaPanel.svelte';
  import ArbitrationDialog from './components/ArbitrationDialog.svelte';
  import FirstRun from './components/FirstRun.svelte';
  import QuitPrompt from './components/QuitPrompt.svelte';
  import ShortcutsDialog from './components/ShortcutsDialog.svelte';
  import CommandPaletteHost from './components/CommandPaletteHost.svelte';
  import { commandPalette } from './lib/commandPalette.svelte';
  import { initBatchSync, stageBatchPathsAndOpen } from './lib/batchStore.svelte';
  import { MacButton, WindowDropOverlay } from './components/ui';
  import ImportView from './views/ImportView.svelte';
  import TranscribeView from './views/TranscribeView.svelte';
  import LexiconView from './views/LexiconView.svelte';
  import RulesHubView from './views/RulesHubView.svelte';
  import { openRulesHub, rememberRulesTab } from './lib/rulesTab.svelte';
  import ReviewView from './views/ReviewView.svelte';
  import DualView from './views/DualView.svelte';
  import AiPolishPage from './views/AiPolishPage.svelte';
  import TranslateView from './views/TranslateView.svelte';
  import ReportView from './views/ReportView.svelte';
  import ExportView from './views/ExportView.svelte';
  import FloatingPreferencesWindow from './components/settings/FloatingPreferencesWindow.svelte';
  import { closeSettings, openSettings, settingsNav } from './lib/settings/nav.svelte';
  import { exitStageFullscreen, stageFullscreen } from './lib/stageFullscreen.svelte';
  import { prepareBeforeProjectSwitch, schedulePlayheadSync } from './lib/projectLifecycle.svelte';
  // 这两个动作直接来自各自的 lib 模块：store 再导出会与 lib 成环（S9）
  import { insertCueAt } from './lib/cueInsert.svelte';
  import { handleResplitKey } from './lib/cueResplit.svelte';
  import { clearOriginalTrack, removeTranslationTrack } from './lib/trackRemoval.svelte';
  import {
    app,
    boot,
    cancelJob,
    closeFind,
    findState,
    importSubtitleFromExport,
    importTranslationFromExport,
    markQuitting,
    markSidecarDown,
    openFind,
    openMedia,
    play,
    restoreDraft,
    restoreLastSession,
    qa,
    redo,
    saveDraft,
    setView,
    startProxyJob,
    toast,
    runToastAction,
    toggleCueHistory,
    toggleQaPanel,
    undo,
    type View,
  } from './lib/store.svelte';
  import { comboMatches, comboOf, resolveShortcut, shortcuts } from './lib/shortcuts.svelte';
  import { toggleLastView } from './lib/viewHistory.svelte';
  import { openAiPolish, rememberAiTab } from './lib/aiTab.svelte';
  import { hasBlockingModalOpen } from './lib/modalGuard.svelte';
  import { toggleAppearance } from './lib/appearanceState.svelte';
  import { handleRescueKey } from './lib/audioRescue.svelte';
  import { openPunctPanel } from './lib/punctuationPanel.svelte';
  import { openFillerPanel } from './lib/fillerClean.svelte';
  import { lexicon, openLexiconCapture, openLexiconLookup, undoLexicon, redoLexicon } from './lib/lexicon.svelte';
  import { modulePrefs, setLexiconEnabled } from './lib/modulePrefs.svelte';
  import { openStyleCapture, redoStyleMemory, undoStyleMemory } from './lib/styleMemory.svelte';
  import FillerCleanSheet from './components/review/FillerCleanSheet.svelte';
  import MonitorSourcePanel from './components/review/MonitorSourcePanel.svelte';
  import LexiconCaptureSheet from './components/review/LexiconCaptureSheet.svelte';
  import UncertainNotePopover from './components/review/UncertainNotePopover.svelte';
  import LexiconImportSheet from './components/review/LexiconImportSheet.svelte';
  import LexiconLookupPopover from './components/review/LexiconLookupPopover.svelte';
  import LexiconTagManager from './components/lexicon/LexiconTagManager.svelte';
  import StyleCaptureSheet from './components/review/StyleCaptureSheet.svelte';
  import StyleHarvestSheet from './components/review/StyleHarvestSheet.svelte';
  import StyleDistillSheet from './components/review/StyleDistillSheet.svelte';
  import StylePreviewSheet from './components/review/StylePreviewSheet.svelte';
  import { markBookmark, gotoBookmark } from './lib/reviewBookmark.svelte';
  import { closeNotePopover, getNotePopover, stepFlag, toggleCurrentFlag } from './lib/reviewFlags.svelte';
  import { openMonitorPanel } from './lib/monitorPanel.svelte';
  import { refreshAltReview } from './lib/dualReview.svelte';
  import {
    addPointAtPlayhead,
    cancelChapterDraft,
    chapters,
    loadChapters,
    refreshChapterCoverage,
    saveChapterDraft,
    setChapterDraftEdge,
  } from './lib/chapters.svelte';
  import { resetProposalWatcher, startProposalWatcher } from './lib/externalProposals.svelte';
  import { startWorkspaceSync, resetWorkspaceSync } from './lib/workspaceSync.svelte';
  import { setUiCommandHandler } from './lib/workspaceSocket.svelte';
  import { handleUiCommand } from './lib/uiAutopilot.svelte';
  import { applyDevSeed } from './lib/devSeed';
  import { arbitration, closeArbitrationDialog } from './lib/arbitration.svelte';
  import { copySelectedCue, pasteCueAtPlayhead } from './lib/cueClipboard.svelte';
  import {
    pauseSpeed,
    resetRate,
    speedDown,
    speedDownCoarse,
    speedUp,
    speedUpCoarse,
    stepFrames,
    stepSeconds,
  } from './lib/transport.svelte';
  import { toggleSnap } from './lib/snapPrefs.svelte';
  import { toggleSidebar, sidebarPrefs } from './lib/sidebarPrefs.svelte';
  import { loadLexicon } from './lib/lexicon.svelte';
  import {
    clearGlossaryInspectorStash,
    closeGlossaryOnViewChange,
    glossary,
    loadGlossary,
    shouldCollapseInspectorForGlossary,
    stashInspectorForGlossary,
    triggerGlossaryInstantSwap,
  } from './lib/glossary.svelte';
  import {
    alignSelectedCueEnd,
    alignSelectedCueStart,
    auditionSelectedCue,
    rollSeamToPlayhead,
    splitSelectedAtPlayhead,
  } from './lib/cueEditActions';

  let engine = $state('whisper');
  let review: {
    api_play: () => void;
    api_pause: () => void;
    api_step: (d: number) => void;
    api_focus: () => void;
    api_deleteSelected: () => void;
    api_findStep: (d: number) => void;
    api_toggleFit: () => void;
    api_resplitAtPlayhead: () => void;
    api_clearSelection: () => boolean;
  } | undefined = $state();
  let dragging = $state(false);
  /** 紧凑模式（≤900px CSS 视口）：检查器变成抽屉，内容区拿回整宽。 */
  let compact = $state(false);
  /**
   * 首屏不播页面转场：冷启动时淡入一次会像「页面晚了一拍」，切页才播。
   * 故意不用 $state：Keep-Alive 后它只在首次挂载各视图时读取，
   * 变成响应式反而会把 class 补到已有元素上，等于又播了一次。
   */
  let viewsAnimate = $state(false);
  import { loadPrompts } from './lib/promptStore.svelte';
  import { loadStyleMemory, styleMemory } from './lib/styleMemory.svelte';
  import { reviewStage } from './lib/lexiconReviewStore.svelte';
  import {
    assetsSync,
    checkAssetVersions,
    flushPendingAssets,
    refreshAssetsOnViewEnter,
    startAssetsSync,
  } from './lib/assetsSync.svelte';
  /** 核心页 Keep-Alive：访问过的视图不销毁，切页只换显示，视频/波形/滚动现场都留在原处。 */
  let visitedViews = $state<Set<View>>(new Set([app.view]));
  let prevAppView: View = app.view;

  $effect(() => {
    const view = app.view;
    // 只依赖 `app.view`：读 `visitedViews` 会把「本 effect 自己写过的 Set」也变成
    // 依赖，于是每加一个视图就再跑一轮（`effect_update_depth_exceeded` 的经典形态）。
    untrack(() => {
      if (!visitedViews.has(view)) visitedViews = new Set([...visitedViews, view]);
      if (view !== prevAppView) {
        closeGlossaryOnViewChange();
        refreshAssetsOnViewEnter(view);
        prevAppView = view;
      }
    });
    // 离开核对台就暂停。必须用**幂等**的 api_pause()：这里原来调的是 api_play()
    // （toggle），而 play.playing 在「播到出点自动停」之后会停在 true，于是这一行
    // 把暂停着的片子重新拉起来（点左下角「风格校准」就自己开播）。
    if (view !== 'review') review?.api_pause();
  });

  $effect(() => {
    const view = app.view;
    viewsAnimate = false;
    const id = requestAnimationFrame(() => {
      viewsAnimate = true;
    });
    return () => cancelAnimationFrame(id);
  });

  // 章节标记属于「跟着影片走」的状态：换片后立即按新媒体重新加载，
  // 导出页不必先经过核对台也能显示标记数量。
  $effect(() => {
    const path = app.media?.path ?? '';
    if (path && app.connected) void loadChapters(true);
  });

  // 首次启动向导 / 退出前清理。两者都由主进程先问状态，不依赖 sidecar。
  let setup = $state<{
    firstRun: boolean;
    modelsDir: string;
    defaultModelsDir: string;
    dataDir: string;
    ffmpeg: string;
  } | null>(null);
  let setupLoading = $state(true);
  let quitFiles = $state<CleanupFile[]>([]);
  let quitSummary = $state<CleanupSummary | null>(null);
  let quitPolicy = $state<QuitCleanupPolicy>('ask');
  let quitConfig = $state<QuitCleanupConfig | null>(null);
  let quitActiveJobs = $state<QuitPromptPayload['activeJobs']>(null);
  let quitBusy = $state(false);

  /** 主进程给的 `{files, summary, policy, config, activeJobs}` 一律走这里，`quit:prompt` 与 `quit:get` 同口径。 */
  function applyQuitPayload(payload: QuitPromptPayload | null) {
    quitFiles = payload?.files ?? [];
    quitSummary = payload?.summary ?? null;
    quitPolicy = payload?.policy ?? 'ask';
    quitConfig = payload?.config ?? null;
    quitActiveJobs = payload?.activeJobs ?? null;
  }

  $effect(() => {
    let alive = true;
    const bridge = window.kikusub;
    if (!bridge?.getSetupState) {
      setupLoading = false;
      return;
    }
    bridge
      .getSetupState()
      .then((state) => {
        if (alive) setup = state;
      })
      .catch(() => {
        /* 老版本主进程没有这个桥时按“非首次启动”处理 */
      })
      .finally(() => {
        if (alive) setupLoading = false;
      });
    return () => {
      alive = false;
    };
  });

  let prevPlayingForSync = false;
  $effect(() => {
    const mediaId = app.media?.id;
    const playing = play.playing;
    const time = play.time;
    if (mediaId) {
      if (prevPlayingForSync && !playing) {
        schedulePlayheadSync(time, { immediate: true });
      } else if (playing) {
        schedulePlayheadSync(time);
      }
    }
    prevPlayingForSync = playing;
  });

  $effect(() => {
    const offPrompt = window.kikusub?.onQuitPrompt?.((payload) => {
      applyQuitPayload(payload);
      quitBusy = false;
    });
    const offCancelled = window.kikusub?.onQuitCancelled?.(() => {
      quitFiles = [];
      quitActiveJobs = null;
      quitBusy = false;
    });
    // 主进程开始退出：收掉启动遮罩，别再让用户对着「正在启动转写内核」等 sidecar 收尾
    const offQuitting = window.kikusub?.onQuitting?.(() => {
      quitFiles = [];
      quitActiveJobs = null;
      markQuitting();
    });
    const offFlushRenderer = window.kikusub?.onQuitFlushRenderer?.(() => {
      void Promise.resolve(prepareBeforeProjectSwitch())
        .catch(() => {})
        .finally(() => {
          window.kikusub?.notifyQuitFlushDone?.();
        });
    });
    // 事件可能在 App 挂载前就发出（启动瞬间按 ⌘Q），补问一次
    window.kikusub
      ?.getQuitPrompt?.()
      .then((payload) => {
        if (payload?.files?.length || payload?.activeJobs?.active) applyQuitPayload(payload);
      })
      .catch(() => {});
    const onTestPrompt = (ev: Event) => {
      const detail = (ev as CustomEvent<QuitPromptPayload | null>).detail;
      if (detail) applyQuitPayload(detail);
    };
    window.addEventListener('kikusub:test-quit-prompt', onTestPrompt);
    return () => {
      window.removeEventListener('kikusub:test-quit-prompt', onTestPrompt);
      offPrompt?.();
      offCancelled?.();
      offQuitting?.();
      offFlushRenderer?.();
    };
  });

  // ---------------- 握手 ----------------
  $effect(() => {
    let alive = true;
    let booting = false;
    let lastPort = 0;

    /**
     * 握手可能发生多次：首次启动、改模型目录后内核重启、崩溃自动重启。
     *
     * 注意：页面挂载时 sidecar 通常还没起好，`getSidecar()` 会返回 null；
     * 真正可用的是随后到达的 `sidecar:ready` 事件。两条路径都要走这里，
     * 否则「启动后注入种子」这类逻辑只会在其中一条上生效（踩过）。
     */
    async function onReady(payload: { port: number; token: string } | null) {
      if (!alive || booting || !payload?.port) return;
      // 同一个内核的重复 ready（getSidecar + 事件广播）不必重新握手
      if (lastPort === payload.port && app.connected) return;
      booting = true;
      try {
        await boot(payload.port, payload.token);
        if (!alive) return;
        initBatchSync();
        lastPort = payload.port;
        const seed = await window.kikusub.getDevSeed?.().catch(() => null);
        if (!alive) return;
        if (seed) {
          await applyDevSeed(seed);
        } else {
          // 冷启动自动接上上次的视频、草稿/导入字幕与播放头。
          // 有种子（开发截图）或双击文件启动（openMedia 已绑定）时不会走到这里。
          await restoreLastSession();
        }
        // 外部 CLI 提交提案或直接修改工作区后，界面自己发现并增量刷新。
        startProposalWatcher();
        startWorkspaceSync();
      } finally {
        booting = false;
      }
    }

    window.kikusub.getSidecar().then(onReady).catch(() => {});

    const offReady = window.kikusub.onSidecarReady((p) => onReady(p));
    const offDown = window.kikusub.onSidecarDown(() => {
      lastPort = 0;
      markSidecarDown();
      resetWorkspaceSync();
      resetProposalWatcher();
    });
    const offFile = window.kikusub.onFileOpened((path) => openMedia(path));
    const offUiCommand = setUiCommandHandler((ev) => {
      void handleUiCommand(ev);
    });

    return () => {
      alive = false;
      offReady();
      offDown();
      offFile();
      offUiCommand();
    };
  });

  /**
   * 「内核未连接」遮罩上的手动出口：崩溃自动重连 3 次用完之后，用户不该只能重启 App。
   * 成功只是把遮罩换回「正在启动转写内核…」；真正的连接状态仍由 sidecar:ready 决定。
   */
  let retrying = $state(false);
  async function retryKernel() {
    retrying = true;
    try {
      const ok = await window.kikusub.restartSidecar();
      if (ok) app.connecting = true;
    } catch {
      /* 主进程拒绝（正在退出等）：保持遮罩，不假装成功 */
    } finally {
      retrying = false;
    }
  }

  function finishFirstRun() {
    if (setup) setup = { ...setup, firstRun: false };
  }

  async function confirmQuit(keep: string[], remember = false) {
    quitBusy = true;
    try {
      await window.kikusub.confirmQuit(keep, remember);
    } catch (err) {
      quitBusy = false;
      toast(`退出清理失败：${(err as Error).message}`, 'error');
    }
  }

  async function cancelQuit() {
    quitFiles = [];
    quitSummary = null;
    quitConfig = null;
    quitBusy = false;
    await window.kikusub.cancelQuit?.();
  }

  async function openStorageFromQuit() {
    await cancelQuit();
    openSettings('storage', 'env-storage');
  }

  // ---------------- 紧凑模式（≤900px） ----------------
  // 页面缩放会让 CSS 视口变小，媒体查询自动生效；这里只做两件 CSS 做不到的事：
  // 1) 进入紧凑模式时先把抽屉收起一次，200% 下先看到画面而不是被检查器盖住；
  // 2) 回到宽屏时恢复「上一次宽屏的开关」，不永久改写用户的桌面偏好。
  $effect(() => {
    const mq = window.matchMedia('(max-width: 900px)');
    let wideOpen = untrack(() => app.inspectorOpen);
    compact = mq.matches;
    app.compact = mq.matches;
    if (mq.matches) app.inspectorOpen = false;

    const onChange = () => {
      if (mq.matches) {
        // 进紧凑模式前记下宽屏值，回到宽屏原样还回去
        wideOpen = untrack(() => app.inspectorOpen);
        app.inspectorOpen = false;
      } else {
        app.inspectorOpen = wideOpen;
      }
      compact = mq.matches;
      app.compact = mq.matches;
    };
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  });

  // 专名词表抽屉与核对台检查器双向互斥（B11）：主舞台宽度 < 900px 时禁止两者并存
  let viewportWidth = $state(typeof window === 'undefined' ? 0 : window.innerWidth);
  $effect(() => {
    const onResize = () => {
      viewportWidth = window.innerWidth;
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  });

  let prevGlossaryOpen = false;
  let prevInspectorOpen = false;
  $effect(() => {
    const inReview = app.view === 'review';
    const gOpen = glossary.open;
    const iOpen = app.inspectorOpen;
    const collapsed = sidebarPrefs.collapsed;
    const vw = viewportWidth;

    untrack(() => {
      if (inReview && gOpen && iOpen && shouldCollapseInspectorForGlossary(vw, collapsed)) {
        triggerGlossaryInstantSwap();
        if (!prevGlossaryOpen) {
          stashInspectorForGlossary();
        } else if (!prevInspectorOpen) {
          clearGlossaryInspectorStash();
          glossary.open = false;
        } else {
          stashInspectorForGlossary();
        }
      } else if (inReview && prevGlossaryOpen && !gOpen && !prevInspectorOpen && iOpen) {
        triggerGlossaryInstantSwap();
      }
      prevGlossaryOpen = glossary.open;
      prevInspectorOpen = app.inspectorOpen;
    });
  });

  // ---------------- 冷启动预拉取词库与风格库计数（B8） ----------------
  let didPreloadCounts = false;
  $effect(() => {
    if (!app.connected) {
      didPreloadCounts = false;
      return;
    }
    if (didPreloadCounts) return;
    didPreloadCounts = true;
    const id = window.setTimeout(() => {
      void loadLexicon(true);
      void loadGlossary(true);
      void loadPrompts(true);
      void loadStyleMemory(true);
    }, 300);
    return () => window.clearTimeout(id);
  });

  // ---------------- 全局资产实时同步与磁盘指纹对账 ----------------
  $effect(() => {
    if (!app.connected) return;
    const stopSync = startAssetsSync();
    const onFocus = () => void checkAssetVersions();
    let focusOutTimer: number | undefined;
    const onFocusOut = () => {
      if (focusOutTimer !== undefined) window.clearTimeout(focusOutTimer);
      focusOutTimer = window.setTimeout(() => {
        focusOutTimer = undefined;
        flushPendingAssets();
      }, 50);
    };
    window.addEventListener('focus', onFocus);
    window.addEventListener('focusout', onFocusOut);
    return () => {
      window.removeEventListener('focus', onFocus);
      window.removeEventListener('focusout', onFocusOut);
      if (focusOutTimer !== undefined) window.clearTimeout(focusOutTimer);
      stopSync();
    };
  });

  $effect(() => {
    void assetsSync.pending.length;
    void lexicon.captureOpen;
    void lexicon.importOpen;
    void lexicon.drawerId;
    void reviewStage.open;
    void styleMemory.captureOpen;
    void styleMemory.editOpen;
    void styleMemory.drawerId;
    void styleMemory.importOpen;
    void styleMemory.harvestOpen;
    void styleMemory.distillOpen;
    void app.view;
    untrack(() => flushPendingAssets());
  });

  // ---------------- 第二版徽标 ----------------
  // 第二版存在时侧栏要显示差异行数；核对台改一句后也要更新统计（防抖）。
  $effect(() => {
    void app.connected;
    void app.media?.id;
    void app.cuesRevision;
    if (!app.connected) return;
    const id = window.setTimeout(() => void refreshAltReview(), 350);
    return () => window.clearTimeout(id);
  });

  // ---------------- 章节覆盖率兜底 ----------------
  // 覆盖率（每章「N 句 / 已译 N/N」）是字幕与译文的派生量，但 `chapters_rev` 不会跟着涨：
  // GUI 自己写入字幕（转写落库 / 粘贴外部译稿）、应用或修改译文都只 bump cues / translations。
  // `workspaceSync` 那条轮询在「焦点在输入框里」时会把这一轮判成 `defer` 并推进 `seenRevs`，
  // 之后再也不触发——这就是「章节卡片一直停在 0 句」的第三个漏刷点。
  // 这里按 250ms 防抖再兜一层：只要字幕 / 译文修订号动过，就把覆盖率拉齐。
  $effect(() => {
    void app.connected;
    void app.media?.id;
    void app.cuesRevision;
    void app.translationsRevision;
    if (!app.connected || !chapters.marks.length) return;
    const id = window.setTimeout(() => void refreshChapterCoverage(), 250);
    return () => window.clearTimeout(id);
  });

  /**
   * 撤销 / 重做：章节标记和字幕在同一条历史里，服务端已经回滚，
   * 这里补一次重读（标记不在 cue 快照的返回体里）。
   */
  function historyStep(kind: 'undo' | 'redo') {
    // 风格校准库是**跨影片的全局资产**，有自己的 50 步快照栈
    // （`core/translation_style_history.py`）：在它那一页按 ⌘Z / ⇧⌘Z 必须撤风格库，
    // 而不是去撤核对台字幕（那里此刻根本没有「当前句」）。
    if (app.view === 'style') {
      void (kind === 'undo' ? undoStyleMemory() : redoStyleMemory());
      return;
    }
    // 个人词库同样是跨影片全局资产：它在自己的页面上按 ⌘Z / ⇧⌘Z 撤词库的独立撤销栈
    // （`core/lexicon_history.py`），而不是去撤核对台字幕（那里此刻没有当前句）。
    if (app.view === 'lexicon') {
      void (kind === 'undo' ? undoLexicon() : redoLexicon());
      return;
    }
    // 章节标记与字幕共用服务端同一条历史：必须等撤回 / 重做回包后再重读章节，
    // 否则 loadChapters 可能抢在 undo 落库前拿到旧标题（2026-12-16 Stage 5 实测竞态）。
    const step = kind === 'undo' ? undo() : redo();
    void step.then(() => loadChapters(true));
  }

  // ---------------- 菜单 ----------------
  $effect(() => {
    return window.kikusub.onMenu((ev) => {
      switch (ev.type) {
        case 'undo':
          historyStep('undo');
          break;
        case 'redo':
          historyStep('redo');
          break;
        case 'play':
          review?.api_play();
          break;
        case 'prev-cue':
          review?.api_step(-1);
          break;
        case 'next-cue':
          review?.api_step(1);
          break;
        case 'view':
          // 菜单里两个 AI 子页是**显式**选择（「仅改文字」/「重排断句」），直进并记住；
          // 侧栏那一个入口才走「回到上次停的那一页」。
          if (ev.view === 'polish' || ev.view === 'reshape') rememberAiTab(ev.view);
          if (ev.view === 'rules') {
            openRulesHub();
            break;
          }
          if (ev.view === 'glossary' || ev.view === 'style' || ev.view === 'prompts') {
            rememberRulesTab(ev.view);
          }
          setView(ev.view as View);
          break;
        case 'inspector':
          app.inspectorOpen = !app.inspectorOpen;
          break;
        case 'sidebar':
          toggleSidebar();
          break;
        case 'appearance':
          // ⇧⌘A：直接翻转（日间校样 ⇄ 夜间配音）；跟随系统只在设置 → 外观
          toggleAppearance();
          break;
        case 'history':
          toggleCueHistory();
          break;
        case 'save-draft':
          void saveDraft();
          break;
        case 'restore-draft':
          void restoreDraft();
          break;
        // 「字幕与代理」菜单：与标题栏「⋯」里的同名动作走同一条路
        case 'import-subtitle':
          void importSubtitleFromExport();
          break;
        case 'import-translation':
          void importTranslationFromExport();
          break;
        case 'proxy':
          void startProxyJob();
          break;
        case 'import-proxy':
          openMonitorPanel();
          break;
        case 'clear-original':
          void clearOriginalTrack();
          break;
        case 'clear-translation':
          void removeTranslationTrack();
          break;
        case 'settings':
          openSettings();
          break;
        case 'export':
          setView('export');
          break;
        case 'find':
          openFind();
          break;
        case 'punct':
          openPunctPanel();
          break;
        case 'shortcuts':
          shortcuts.open = true;
          break;
      }
    });
  });

  // 进入核对屏时先交还键盘焦点：从 AI 建议 / 其他页面跳回来时，如果光标还停在
  // 右侧检查器的文本框里（且可能选中了整段文本），用户习惯性按空格试听就会把
  // 文本替换成一个空格。核对台的空格应该是播放 / 暂停，不是输入。
  $effect(() => {
    if (app.view !== 'review') return;
    const el = document.activeElement as HTMLElement | null;
    if (!el || el === document.body) return;
    // 只处理右侧检查器里的输入框：查找栏、AI 编辑框等由各自组件管理焦点，
    // 在这里统一 blur 会把刚打开的查找框也踢掉。
    const inInspector = Boolean(el.closest?.('.inspector')) || el.classList?.contains('cue-text');
    if (!inInspector) return;
    if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT' || el.isContentEditable) {
      el.blur();
    }
  });

  // ---------------- 拖放 ----------------
  function onDragOver(e: DragEvent) {
    e.preventDefault();
    if (e.dataTransfer?.types.includes('Files')) dragging = true;
  }

  function onDragLeave(e: DragEvent) {
    if (e.target === document.documentElement || !e.relatedTarget) dragging = false;
  }

  async function onDrop(e: DragEvent) {
    e.preventDefault();
    dragging = false;
    const files = Array.from(e.dataTransfer?.files ?? []);
    if (!files.length) return;
    const paths = files
      .map((f) => window.kikusub.getPathForFile(f))
      .filter((p): p is string => Boolean(p));
    if (paths.length >= 2) {
      void stageBatchPathsAndOpen(paths);
      return;
    }
    if (paths[0]) await openMedia(paths[0]);
  }

  // ---------------- 快捷键 ----------------
  /** 执行一个可自定义快捷键对应的动作。 */
  function runShortcut(id: string, keyTarget: EventTarget | null = null) {
    switch (id) {
      case 'shortcuts.open':
        shortcuts.open = !shortcuts.open;
        return;
      case 'commandPalette.open':
        commandPalette.open = !commandPalette.open;
        return;
      case 'review.togglePlay':
        if (app.view === 'review') review?.api_play();
        return;
      case 'review.prevCue':
        if (app.view === 'review') review?.api_step(-1);
        return;
      case 'review.nextCue':
        if (app.view === 'review') review?.api_step(1);
        return;
      case 'review.stepBack':
        stepFrames(-1);
        return;
      case 'review.stepForward':
        stepFrames(1);
        return;
      case 'review.stepBackSecond':
        stepSeconds(-1);
        return;
      case 'review.stepForwardSecond':
        stepSeconds(1);
        return;
      case 'review.inPoint':
        void alignSelectedCueStart();
        return;
      case 'review.outPoint':
        void alignSelectedCueEnd();
        return;
      case 'review.rollSeamToPlayhead':
        void rollSeamToPlayhead();
        return;
      case 'review.chapterStart':
        if (app.view === 'review' && app.media) setChapterDraftEdge('start', play.time);
        return;
      case 'review.chapterEnd':
        if (app.view === 'review' && app.media) setChapterDraftEdge('end', play.time);
        return;
      // 时刻点是「随手标记」，草稿进行中也必须能按：不中断当前 `I` / `O` 草稿。
      case 'review.addChapterPoint':
        if (app.view === 'review' && app.media) void addPointAtPlayhead();
        return;
      case 'review.splitAtPlayhead':
        void splitSelectedAtPlayhead();
        return;
      case 'review.resplitAtPlayhead':
        if (app.view === 'review') review?.api_resplitAtPlayhead();
        return;
      case 'review.auditionCue':
        auditionSelectedCue();
        return;
      case 'review.toggleSnap':
        toggleSnap();
        return;
      case 'review.toggleFit':
        if (app.view === 'review') review?.api_toggleFit();
        return;
      case 'review.speedDown':
        speedDown();
        return;
      case 'review.speedDownCoarse':
        speedDownCoarse();
        return;
      case 'review.speedPause':
        pauseSpeed();
        return;
      case 'review.speedUp':
        speedUp();
        return;
      case 'review.speedUpCoarse':
        speedUpCoarse();
        return;
      case 'review.speedReset':
        resetRate();
        return;
      case 'review.deleteCue':
        // 右侧检查器内只认它自己的「删除」按钮：改完一句顺手按 Enter 不该删句。
        if (app.view === 'review' && !isInsideInspector(keyTarget)) {
          review?.api_deleteSelected();
        }
        return;
      case 'review.addCue': {
        if (app.view !== 'review') setView('review');
        void tick().then(() => insertCueAt(play.time));
        return;
      }
      case 'review.copyCue':
        void copySelectedCue();
        return;
      case 'review.pasteCue':
        void pasteCueAtPlayhead();
        return;
      case 'review.find':
        openFind();
        return;
      case 'review.cleanPunct':
        openPunctPanel();
        return;
      case 'review.cleanFillers':
        openFillerPanel();
        return;
      case 'review.lexicon':
        if (!modulePrefs.lexiconEnabled) {
          toast('「个人词库」学习模块已关闭', 'info', { label: '立即开启', run: () => { setLexiconEnabled(true); openLexiconLookup(); } });
          return;
        }
        openLexiconLookup();
        return;
      case 'review.findPrev':
        if (app.view === 'review') review?.api_findStep(-1);
        return;
      case 'review.findNext':
        if (app.view === 'review') review?.api_findStep(1);
        return;
      case 'review.markBookmark':
        if (app.view === 'review') void markBookmark();
        return;
      case 'review.gotoBookmark':
        if (app.view === 'review') gotoBookmark();
        return;
      case 'review.advanceBookmark':
        if (app.view === 'review') void markBookmark(true);
        return;
      case 'review.toggleFlag':
        if (app.view === 'review') void toggleCurrentFlag();
        return;
      case 'review.nextFlag':
        if (app.view === 'review') stepFlag(1);
        return;
      case 'review.prevFlag':
        if (app.view === 'review') stepFlag(-1);
        return;
      case 'review.toggleQa':
        void toggleQaPanel();
        return;
      case 'view.import':
        setView('import');
        return;
      case 'view.transcribe':
        setView('transcribe');
        return;
      case 'view.review':
        setView('review');
        return;
      case 'view.dual':
        setView('dual');
        return;
      case 'view.polish':
        // ⌘5 = 「打开 AI 润色」，落回上次停的子页签（与侧栏同一个入口）。
        openAiPolish();
        return;
      case 'view.reshape':
        // ⌘6 是显式子页签：直进重排断句，并把它记成「上次停的那一页」。
        rememberAiTab('reshape');
        setView('reshape');
        return;
      case 'view.translate':
        setView('translate');
        return;
      case 'view.export':
        setView('export');
        return;
      case 'view.lexicon':
        if (!modulePrefs.lexiconEnabled) {
          toast('「个人词库」学习模块已关闭', 'info', { label: '立即开启', run: () => { setLexiconEnabled(true); setView('lexicon'); } });
          return;
        }
        setView('lexicon');
        return;
      case 'view.style':
        openRulesHub();
        return;
      case 'view.glossary':
        rememberRulesTab('glossary');
        setView('glossary');
        return;
      case 'view.styleDirect':
        rememberRulesTab('style');
        setView('style');
        return;
      case 'view.prompts':
        rememberRulesTab('prompts');
        setView('prompts');
        return;
      case 'view.toggleLast': {
        // 严格互换最近两页（坑 7 的连发抖动在 NO_REPEAT_ACTIONS 里挡住）。
        const target = toggleLastView();
        if (target) setView(target);
        return;
      }
      case 'global.toggleSidebar':
        toggleSidebar();
        return;
      case 'review.captureStyle':
        // 与检查器里的「记入风格校准」同一个入口；不切页、不动播放头。
        openStyleCapture();
        return;
      case 'review.captureLexicon':
        if (!modulePrefs.lexiconEnabled) {
          toast('「个人词库」学习模块已关闭', 'info', { label: '立即开启', run: () => { setLexiconEnabled(true); openLexiconCapture(); } });
          return;
        }
        openLexiconCapture();
        return;
    }
  }

  /** 这些动作按住不放会连续触发；切割 / 入出点 / 试听必须只在第一次按下时执行。 */
  const NO_REPEAT_ACTIONS = new Set([
    'review.inPoint',
    'review.outPoint',
    'review.rollSeamToPlayhead',
    'review.chapterStart',
    'review.chapterEnd',
    'review.addChapterPoint',
    'review.splitAtPlayhead',
    'review.resplitAtPlayhead',
    'review.markBookmark',
    'review.gotoBookmark',
    'review.auditionCue',
    'review.toggleSnap',
    'review.toggleFit',
    'review.speedDown',
    'review.speedDownCoarse',
    'review.speedPause',
    'review.speedUp',
    'review.speedUpCoarse',
    'review.speedReset',
    // ⌥Q：按住不放会在两页之间每秒闪十几次，比没反应更糟。
    'view.toggleLast',
  ]);

  // 全屏观影模式只允许走带/切句/步进/倍速快捷键，阻断编辑、切页、命令面板与设置弹窗穿透。
  const FULLSCREEN_ALLOWED_ACTIONS = new Set([
    'review.togglePlay',
    'review.prevCue',
    'review.nextCue',
    'review.stepBack',
    'review.stepForward',
    'review.stepBackSecond',
    'review.stepForwardSecond',
    'review.speedDown',
    'review.speedDownCoarse',
    'review.speedPause',
    'review.speedUp',
    'review.speedUpCoarse',
    'review.speedReset',
  ]);

  function onKey(e: KeyboardEvent) {
    // 日语输入法组合中不抢键（否则 J/K/L、[ / ]、数字键会被当成命令）。
    if (e.isComposing || e.keyCode === 229) return;

    // 音频急救候选条：浮层打开时 ↑↓ / Space / ⏎ / Esc 归它。
    // **必须在最前面**：候选条是浮层，焦点通常还在页面上，Space 会被下面的
    // 「播放 / 暂停」先吃掉，组件自己的 keydown 永远收不到（2026-12-09 实测）。
    if (handleRescueKey(e)) return;

    if (e.key === 'Escape' && getNotePopover()) {
      e.preventDefault();
      closeNotePopover();
      return;
    }

    if (stageFullscreen.active && e.key === 'Escape') {
      e.preventDefault();
      void exitStageFullscreen();
      return;
    }
    if (stageFullscreen.active) {
      // 放行系统级窗口键（⌘Q 退出 / ⌘H 隐藏 / ⌘M 最小化）
      if (e.metaKey && !e.ctrlKey && !e.altKey && ['q', 'h', 'm'].includes(e.key.toLowerCase())) {
        return;
      }
      const fsAction = resolveShortcut(e, 'review', { findOpen: false });
      if (fsAction && FULLSCREEN_ALLOWED_ACTIONS.has(fsAction.id)) {
        e.preventDefault();
        if (e.repeat && NO_REPEAT_ACTIONS.has(fsAction.id)) return;
        runShortcut(fsAction.id, e.target);
        return;
      }
      e.preventDefault();
      return;
    }

    // ⌘, 是 macOS 的「设置…」惯例。菜单里也绑了同一条，但菜单快捷键在
    // 输入框聚焦时会被输入法/文本框吃掉，这里再兜一层。
    // （⌃⌘S 折叠侧栏不再在这里特判：它已是注册表里的 `global.toggleSidebar`，
    //   同样 allowInTyping，改键后自动跟着走。）
    const mod = e.metaKey || e.ctrlKey;
    if (mod && (e.key === ',' || e.code === 'Comma')) {
      e.preventDefault();
      openSettings();
      return;
    }

    if (commandPalette.open && e.key === 'Escape') {
      e.preventDefault();
      commandPalette.open = false;
      return;
    }

    if (shortcuts.open && e.key === 'Escape') {
      e.preventDefault();
      shortcuts.open = false;
      return;
    }

    if (e.key === 'Escape' && quitFiles.length) {
      e.preventDefault();
      void cancelQuit();
      return;
    }

    // AI 多轮对话浮窗在最上层：Esc 先收它，再轮到设置浮窗 / 质检面板 / 查找栏 / 抽屉。
    if (e.key === 'Escape' && arbitration.dialogOpen) {
      e.preventDefault();
      closeArbitrationDialog();
      return;
    }

    if (e.key === 'Escape' && settingsNav.open) {
      e.preventDefault();
      closeSettings();
      return;
    }

    // 质检面板是浮层：Esc 先收起它，再轮到查找栏 / 抽屉。
    if (e.key === 'Escape' && qa.open) {
      e.preventDefault();
      void toggleQaPanel(false);
      return;
    }

    // 查找栏打开时 Esc 关闭它（输入框自己的 onkeydown 也会处理，这里兜住焦点不在输入框的情况）
    if (e.key === 'Escape' && app.view === 'review' && findState.open) {
      e.preventDefault();
      closeFind();
      return;
    }

    // 紧凑模式：抽屉打开时 Esc 先收抽屉，和工具栏的开关是同一个动作
    if (e.key === 'Escape' && compact && app.inspectorOpen) {
      e.preventDefault();
      app.inspectorOpen = false;
      return;
    }

    // ---- 模态层守卫（Wave 3 · 坑 6）----
    // 任何「盖住整屏」的浮层打开时，除 Esc（上面已处理）与「再按一次 ⌘K」之外一律不向下
    // 穿透：否则弹窗期间按 Space / Delete / Enter / ⌘1..9 会改到背景里的核对台
    // （误删字幕、偷偷切页）。判定集中在 lib/modalGuard.svelte.ts，这里只做分流。
    if (hasBlockingModalOpen(quitFiles.length > 0)) {
      if (commandPalette.open && comboMatches(e, comboOf('commandPalette.open'))) {
        e.preventDefault();
        commandPalette.open = false;
        return;
      }
      if (shortcuts.open && comboMatches(e, comboOf('shortcuts.open'))) {
        e.preventDefault();
        shortcuts.open = false;
      }
      return;
    }

    const target = e.target as HTMLElement | null;
    const typing =
      target &&
      (target.tagName === 'INPUT' ||
        target.tagName === 'TEXTAREA' ||
        target.isContentEditable);
    // 文本框里保留原生的逐字撤销；滑杆 / 复选框 / 下拉没有原生撤销，
    // 焦点停在字号滑杆上按 ⌘Z 也要能撤回导出设置（用户报过这里没反应）。
    const textEntry =
      target &&
      (target.tagName === 'TEXTAREA' ||
        target.isContentEditable ||
        (target.tagName === 'INPUT' &&
          ['text', 'search', 'email', 'number', 'password', 'url'].includes(
            (target as HTMLInputElement).type,
          )));
    if (mod && (e.key === 'z' || e.key === 'Z')) {
      if (!textEntry) {
        e.preventDefault();
        historyStep(e.shiftKey ? 'redo' : 'undo');
      }
      return;
    }

    // 核对台的 ← / →、⌘← / ⌘→ 是传输键：即使动作被用户改绑到别处、或焦点在按钮上，
    // 也不能让 WebView 解释成 history 前进/后退。输入控件（含 range 滑杆）保持原生。
    const arrowNav = e.key === 'ArrowLeft' || e.key === 'ArrowRight';
    const nativeArrowConsumer =
      target &&
      (target.tagName === 'INPUT' ||
        target.tagName === 'TEXTAREA' ||
        target.tagName === 'SELECT' ||
        target.isContentEditable);
    if (app.view === 'review' && arrowNav && !nativeArrowConsumer) {
      e.preventDefault();
    }

    if (handleResplitKey(e, () => review?.api_play())) return;

    // 章节草稿激活且未在输入框打字时：Enter 直接保存章节（优先于默认 Enter 删除当前字幕）。
    if (
      app.view === 'review' &&
      !typing &&
      !shortcuts.open &&
      !mod &&
      !e.altKey &&
      !e.shiftKey &&
      e.key === 'Enter' &&
      chapters.draft
    ) {
      e.preventDefault();
      void saveChapterDraft();
      return;
    }

    // 用户自定义的快捷键：输入框聚焦时只有 allowInTyping 的动作生效。
    const action = resolveShortcut(e, app.view, { findOpen: findState.open });
    if (action) {
      e.preventDefault();
      // 步进允许按住连发；离散编辑动作只认第一次按下，避免长按切出一串字幕。
      if (e.repeat && NO_REPEAT_ACTIONS.has(action.id)) return;
      runShortcut(action.id, e.target);
      return;
    }

    if (typing) return;

    // 物理 Delete / Backspace 始终可以删除选中的字幕（多选时一起删），
    // 不必先记住默认的 Enter；文本框里不触发。检查器内与按钮焦点上不触发，
    // 否则右侧改完一句点卡片空白 / 按钮后顺手按退格就把当前句删了。
    if (
      app.view === 'review' &&
      (e.key === 'Backspace' || e.key === 'Delete') &&
      !isInsideInspector(target) &&
      target?.tagName !== 'BUTTON'
    ) {
      e.preventDefault();
      review?.api_deleteSelected();
      return;
    }

    if (e.key === 'Escape' && app.job?.status === 'running') {
      cancelJob();
      return;
    }

    // 章节草稿：Esc 先撤草稿（它只是个未保存的两端），再轮到时间选区。
    if (e.key === 'Escape' && app.view === 'review' && cancelChapterDraft()) {
      e.preventDefault();
      return;
    }

    // 核对台的时间选区：Esc 只清选区，不丢当前选中行 / 多选集合。
    // 放在任务取消之后，避免转写中按 Esc 把「取消任务」改成「清选区」。
    if (e.key === 'Escape' && app.view === 'review' && review?.api_clearSelection()) {
      e.preventDefault();
    }
  }

  $effect(() => {
    // 工具栏只列「已启用」的引擎；当前引擎被停用/移除时自动切到第一个可用的。
    const enabled = (app.config?.engines ?? []).filter((e) => e.enabled);
    if (!enabled.length) return;
    if (!enabled.some((e) => e.key === engine)) {
      engine = (enabled.find((e) => e.installed) ?? enabled[0]).key;
    }
    // 核对台的「重转此句 / 质检补录」用同一个引擎
    app.engine = engine;
  });

  $effect(() => {
    // 窗口标题跟着媒体走，Dock 与 Mission Control 才对得上
    window.kikusub.setTitle(app.media ? `${app.media.name} — KikuSub` : 'KikuSub');
    // 同一个 $effect 里顺手把「当前媒体」告诉主进程：退出清理靠它认出
    // 「当前影片的代理」（默认保留，其它影片的代理才默认删）。
    window.kikusub.setCurrentMedia(app.media?.path ?? '');
  });
</script>

<svelte:window
  ondragover={onDragOver}
  ondragleave={onDragLeave}
  ondrop={onDrop}
  onkeydown={onKey}
/>

<div class="shell">
  <!-- 标题栏横跨整窗：红绿灯永远落在它里面，侧栏不必再为原生控件让位 -->
  <Toolbar />

  <div class="shell-body">
    <Sidebar />

    <div class="main">
      <div class="workspace">
        <section class="content">
          {#if visitedViews.has('import')}
            <div class="view-enter" class:animated={viewsAnimate && app.view === 'import'} class:view-hidden={app.view !== 'import'}><ImportView /></div>
          {/if}
          {#if visitedViews.has('transcribe')}
            <div class="view-enter" class:animated={viewsAnimate && app.view === 'transcribe'} class:view-hidden={app.view !== 'transcribe'}><TranscribeView bind:engine /></div>
          {/if}
          {#if visitedViews.has('review')}
            <div class="view-enter" class:animated={viewsAnimate && app.view === 'review' && !stageFullscreen.active} class:view-hidden={app.view !== 'review'}><ReviewView bind:this={review} bind:engine /></div>
          {/if}
          {#if visitedViews.has('dual')}
            <div class="view-enter" class:animated={viewsAnimate && app.view === 'dual'} class:view-hidden={app.view !== 'dual'}><DualView /></div>
          {/if}
          {#if visitedViews.has('polish') || visitedViews.has('reshape')}
            <div class="view-enter" class:animated={viewsAnimate && (app.view === 'polish' || app.view === 'reshape')} class:view-hidden={!['polish', 'reshape'].includes(app.view)}>
              <AiPolishPage view={app.view === 'reshape' ? 'reshape' : 'polish'} />
            </div>
          {/if}
          {#if visitedViews.has('translate')}
            <div class="view-enter" class:animated={viewsAnimate && app.view === 'translate'} class:view-hidden={app.view !== 'translate'}><TranslateView /></div>
          {/if}
          {#if visitedViews.has('export')}
            <div class="view-enter" class:animated={viewsAnimate && app.view === 'export'} class:view-hidden={app.view !== 'export'}><ExportView /></div>
          {/if}
          {#if visitedViews.has('report')}
            <div class="view-enter" class:animated={viewsAnimate && app.view === 'report'} class:view-hidden={app.view !== 'report'}><ReportView /></div>
          {/if}
          {#if visitedViews.has('lexicon')}
            <div class="view-enter" class:animated={viewsAnimate && app.view === 'lexicon'} class:view-hidden={app.view !== 'lexicon'}><LexiconView /></div>
          {/if}
          {#if visitedViews.has('glossary') || visitedViews.has('style') || visitedViews.has('prompts')}
            <div
              class="view-enter"
              class:animated={viewsAnimate && ['glossary', 'style', 'prompts'].includes(app.view)}
              class:view-hidden={!['glossary', 'style', 'prompts'].includes(app.view)}
            >
              <RulesHubView view={app.view === 'style' || app.view === 'prompts' ? app.view : 'glossary'} />
            </div>
          {/if}
        </section>

        {#if app.view === 'review'}
          {#if compact && app.inspectorOpen}
            <!-- 紧凑模式下检查器是抽屉：点空白处收起，Esc 同样关闭 -->
            <button
              class="ins-scrim"
              aria-label="关闭检查器"
              onclick={() => (app.inspectorOpen = false)}
            ></button>
          {/if}
          <Inspector instant={glossary.instantSwap} />
        {/if}

        <!--
          专名词表抽屉（2026-12-13 Q1-S3）：**全局只挂一次**，且是 `.workspace`
          里的一列（不是 position: fixed 的浮层）。这样主舞台会让出宽度给它，
          **画面与字幕表永远不被遮挡**——v1 的 ModalSheet 居中弹窗正是死在这一点上。
          原来 Polish / Translate / Reshape 三个视图各挂一份，打开会出现三份。
          仅在工作台类视图挂载，切到资产页/设置页绝不粘滞。
        -->
        {#if app.view === 'review' || app.view === 'dual' || app.view === 'polish' || app.view === 'reshape' || app.view === 'translate'}
          <GlossaryDrawer animateEnter={!glossary.instantSwap} />
        {/if}

        {#if qa.floating}
          <QaPanel mode="floating" />
        {/if}

        {#if app.view === 'review' && arbitration.dialogOpen}
          <ArbitrationDialog />
        {/if}
      </div>

      <AgentMonitorDrawer />
      <BatchQueueModal />
      <StatusBar {engine} />
      <!-- 不渲染任何东西：只把导出/转写进度推到 macOS Dock（无窗口模式下主进程 no-op） -->
      <DockProgressSync />
    </div>
  </div>
</div>

{#if stageFullscreen.exitVeil !== 'idle'}
  <div
    class="fs-exit-veil"
    class:fading={stageFullscreen.exitVeil === 'fade'}
    aria-hidden="true"
  ></div>
{/if}

{#if app.quitting}
  <!-- 退出流程里什么都不显示：窗口马上就会被主进程收起 -->
{:else if setupLoading}
  <div class="overlay">
    <div class="overlay-card">
      <div class="spinner"></div>
      <div>正在准备…</div>
    </div>
  </div>
{:else if setup?.firstRun}
  <FirstRun
    defaultDir={setup.defaultModelsDir}
    currentDir={setup.modelsDir}
    dataDir={setup.dataDir}
    ffmpeg={setup.ffmpeg}
    ondone={finishFirstRun}
  />
{:else if app.connecting}
  <div class="overlay">
    <div class="overlay-card">
      <div class="spinner"></div>
      <div>正在启动转写内核…</div>
    </div>
  </div>
{/if}

{#if !app.quitting && !setupLoading && !setup?.firstRun && !app.connected && !app.connecting}
  <div class="overlay">
    <div class="overlay-card error">
      <Icon name="warn" size={18} />
      <div>内核未连接</div>
      <div class="hint">
        崩溃后会自动重连 3 次；都没成时点下面这颗按钮再拉一次。持续失败请到
        「设置 → 日志与诊断」复制日志反馈。
      </div>
      <MacButton variant="primary" size="md" class="retry" onclick={retryKernel} disabled={retrying}>
        {retrying ? '正在重启内核…' : '重启内核'}
      </MacButton>
    </div>
  </div>
{/if}

{#if !app.quitting && (quitFiles.length || quitActiveJobs?.active)}
  <QuitPrompt
    files={quitFiles}
    summary={quitSummary}
    policy={quitPolicy}
    config={quitConfig}
    activeJobs={quitActiveJobs}
    busy={quitBusy}
    onconfirm={confirmQuit}
    oncancel={cancelQuit}
    onOpenStorage={openStorageFromQuit}
  />
{/if}

<WindowDropOverlay active={dragging} />

<FloatingPreferencesWindow />

<!-- 清理句首语气词：必须挂在 App 根上，不能像 PunctCleanPanel 那样挂在 Toolbar 里。
     Toolbar 有 backdrop-filter，那会给 position:fixed 的后代另造一个包含块，
     模态浮窗会被夹在 48px 标题栏里（实测顶部直接被裁掉）。 -->
<FillerCleanSheet />

<!-- 监看画面（问题三 B）：与上面两张同一条挂载口径——Toolbar 的 backdrop-filter 会把
     position: fixed 的后代夹进标题栏。三个入口（⋯ 菜单 / 菜单栏 / 纯音频占位）共用
     lib/monitorPanel.svelte.ts 里的同一份开关状态。 -->
<MonitorSourcePanel />

<!-- 个人词库：收录面板与速查浮层同样必须挂在 App 根上。
     `Toolbar` 有 backdrop-filter，会给 position: fixed 的后代另造一个包含块
     ——Phase 1 的 FillerCleanSheet 就是这么被夹进 48px 标题栏的（实测顶部被裁）。
     速查浮层的定位锚点也在这里，`PopoverControl` 内部再 `portal` 到 body。 -->
<LexiconCaptureSheet />
<UncertainNotePopover />
<LexiconTagManager bind:open={lexicon.tagManagerOpen} />
<!-- 批量导入：从设置页第 5 页签搬出来的大块粘贴框。与上面两张同一条挂载口径——
     `Toolbar` 的 `backdrop-filter` 会给 `position: fixed` 的后代另造包含块。 -->
<LexiconImportSheet />
<!-- 翻译风格库：单句确认 / 全片收割 / 蒸馏三个弹窗都挂在根部（同一套包含块口径）。 -->
<StyleCaptureSheet />
<StyleHarvestSheet />
<StyleDistillSheet />
<StylePreviewSheet />
<!-- 速查浮层的定位锚点：一个 fixed 的 1×1 包裹层，落在顶栏下方居中。
     为什么要包裹层而不是让锚点自己 fixed：`PopoverControl` 的 `.ui-pop-wrap`
     才是它量 rect 的对象，锚点自己 fixed 时包裹层仍是 0×0，会被当成「触发器
     已卸载」立刻关掉面板（实测）。 -->
<div class="lexicon-anchor-wrap">
  <LexiconLookupPopover />
</div>
<ShortcutsDialog />
<CommandPaletteHost />

{#if app.toast}
  <div class="toast" class:warn={app.toastKind === 'warn'} class:error={app.toastKind === 'error'}>
    <span class="toast-text">{app.toast}</span>
    {#if app.toastAction}
      <button type="button" class="toast-act" onclick={runToastAction}>{app.toastAction.label}</button>
    {/if}
    <button
      type="button"
      class="toast-close"
      aria-label="关闭提示"
      title="关闭提示"
      onclick={() => {
        app.toast = '';
        app.toastAction = null;
      }}
    >
      <Icon name="close" size={11} />
    </button>
  </div>
{/if}

<style>
  .lexicon-anchor-wrap {
    position: fixed;
    top: calc(var(--topbar-h) + var(--sp-2));
    left: 50%;
    width: 1px;
    height: 1px;
    z-index: 60;
    pointer-events: none;
    -webkit-app-region: no-drag;
  }
  .overlay {
    position: fixed;
    inset: 0;
    background: var(--scrim);
    display: grid;
    place-items: center;
    z-index: 200;
  }
  .overlay-card {
    background: var(--raise);
    border: 1px solid var(--separator);
    border-radius: var(--rad-sheet);
    box-shadow: var(--shadow-pop);
    padding: var(--sp-5) 26px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 10px;
    font-size: 12.5px;
  }
  .overlay-card.error {
    color: var(--danger);
  }
  .hint {
    color: var(--ink-3);
    font-size: 12px;
    max-width: 260px;
    text-align: center;
  }
  .overlay-card .retry {
    margin-top: var(--sp-2);
  }
  .spinner {
    width: 18px;
    height: 18px;
    border-radius: 50%;
    border: 2px solid var(--fill-strong);
    border-top-color: var(--accent);
    animation: spin 700ms linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }

  .view-enter {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .view-hidden { display: none; }
  /* 只有切页才播；首屏（冷启动）不播，避免「页面晚了一拍」 */
  .view-enter.animated {
    animation: viewIn var(--dur-page) var(--ease);
  }
  /* 紧凑模式的抽屉遮罩：只盖住工作区，不挡工具栏（工具栏仍是拖窗与切换入口） */
  /* 检查器的关闭遮罩：同样是中性遮罩，只是压在半透明浮层下面一档。 */
  .ins-scrim {
    position: absolute;
    inset: 0;
    z-index: 19;
    border: 0;
    padding: 0;
    background: var(--scrim);
    cursor: default;
    animation: scrimIn 120ms var(--ease) both;
  }
  @keyframes scrimIn {
    from {
      opacity: 0;
    }
  }
  @keyframes viewIn {
    from {
      opacity: 0;
      transform: translateY(4px);
    }
  }
  .fs-exit-veil {
    position: fixed;
    inset: 0;
    z-index: 9999;
    background: var(--surface-stage);
    pointer-events: none;
    opacity: 1;
    transition: opacity 90ms ease-out;
  }
  .fs-exit-veil.fading {
    opacity: 0;
  }
  @media (prefers-reduced-motion: reduce) {
    .fs-exit-veil {
      transition-duration: 40ms;
    }
  }

  .toast {
    animation: toastIn 180ms var(--ease) both;
    position: fixed;
    right: var(--sp-4);
    bottom: calc(var(--statusbar-h) + 12px);
    background: var(--hud-bg);
    border: 1px solid var(--hud-border);
    backdrop-filter: var(--hud-blur);
    -webkit-backdrop-filter: var(--hud-blur);
    color: var(--hud-ink);
    font-size: 12.5px;
    line-height: 18px;
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-card);
    box-shadow: var(--hud-shadow);
    z-index: 250;
    max-width: min(360px, calc(100vw - 32px));
    text-align: left;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .toast-text {
    min-width: 0;
  }
  .toast-close {
    appearance: none;
    flex: 0 0 auto;
    width: 20px;
    height: 20px;
    margin: -2px -4px -2px 0;
    border: 0;
    border-radius: var(--rad-control);
    background: transparent;
    color: var(--hud-ink-2);
    display: grid;
    place-items: center;
    cursor: pointer;
  }
  .toast-close:hover {
    background: rgba(255, 255, 255, 0.14);
    color: var(--hud-ink);
  }
  /* toast 上的动作（「在访达中显示」）：一次性，不占版面。 */
  .toast-act {
    appearance: none;
    flex: 0 0 auto;
    border: 1px solid var(--hud-border);
    background: rgba(255, 255, 255, 0.14);
    color: inherit;
    font: inherit;
    font-size: 11.5px;
    padding: 2px var(--sp-2);
    border-radius: var(--rad-pill);
    cursor: pointer;
    white-space: nowrap;
  }
  .toast-act:hover {
    background: rgba(255, 255, 255, 0.24);
  }
  @keyframes toastIn {
    from {
      opacity: 0;
      transform: translateY(6px);
    }
    to {
      opacity: 1;
      transform: none;
    }
  }
  .toast.warn {
    background: color-mix(in srgb, var(--warn) 82%, var(--hud-bg));
  }
  .toast.error {
    background: color-mix(in srgb, var(--danger) 82%, var(--hud-bg));
  }
</style>
