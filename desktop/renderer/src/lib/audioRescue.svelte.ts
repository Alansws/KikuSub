/**
 * 「音频急救」的动作层：开关状态、候选、试听、采纳。
 *
 * 形态与 `lib/audioClip.svelte.ts` / `lib/chapters.svelte.ts` 一致——**自己读 store、
 * 自己写 store**，`ReviewView.svelte` 只接线（红线 11：两个大文件只许变短）。
 *
 * 三段流程，与方案的两阶段严格对应：
 *
 * 1. **阶段 A｜生成候选**（`rescueRange()`）：`POST /api/jobs` 带
 *    `apply="dry_run" + audio_rescue=true`。服务端只跑 4 条轨的 ASR 并把候选音频
 *    落盘，**会话一个字都不动**（`review_cues` / `history` 长度不变）。
 * 2. **试听**（`auditionCandidate()`）：每行右侧一颗播放键，播的是该轨**整个选区**
 *    的音频（多句选区时不是逐句播）。
 * 3. **阶段 B｜采纳**（`adoptCandidate()`）：用户点了才发生。走
 *    `POST /api/cues/apply-range`，服务端复用 `merge_replace_range()` 一步写入、
 *    一步历史，`⌘Z` 可退。**采纳会 `remap_track()` 重排译文轨，回包却不含译文**，
 *    所以采纳后必须再 `loadTranslations()` 一次，否则双语列整体错位一条
 *    （与「转写选区」同一条教训，契约 `review-console.md` §3.4.20）。
 *
 * **不改显示模式**（2026-12-11 报障）：用户在双语模式下插入空字幕 / 采纳急救候选，
 * 段控必须原地不动。用户看到的「采纳后跳到原文」其实是插入那一刻 `insertCueAt()`
 * 里那句 `setTrackMode('source')` 干的，不是采纳本身。
 *
 * 另有一个与「采纳」无关的旁路：**导出候选音频**（`exportCandidateAudio()`，
 * 2026-12-10）。用户常把 A / B 两条拿到音频编辑器或外部模型里再听，而试听只在
 * 应用里响一次。导出是复制已经生成好的候选 WAV（不重编码），所以导出听到的与
 * 刚才试听的逐字节相同。
 *
 * **不采纳 = 一个字都不写。** 换媒体 / 关候选条 / 取消任务都只清本地状态，
 * 绝不留下半截字幕。
 */
import { api, rescueAudioUrl } from './api';
import type { JobSnapshot } from './api';
import { app, loadTranslations, refreshCues, toast } from './store.svelte';
import { lastClipDir, rememberClipDir, revealClip } from './audioClip.svelte';
import {
  adoptPayload,
  canAdopt,
  candidateSpan,
  rescueEngineOptions,
  rescueExportName,
  rescueLead,
  rescueShortcut,
  tokenFromUrl,
  type RescueCandidate,
  type RescueEngineOption,
  type RescuePayload,
  stepCandidate,
} from './audioRescue';

/** 急救开关（选区工具条上的 checkbox，默认关——方案「开关默认」）。 */
export const audioRescue = $state({
  enabled: false,
});

/** 候选条状态：`open` 为真时浮动条渲染在走带条上方。 */
export const rescueBar = $state({
  open: false,
  /** 正在生成候选（选区工具条的「急救」按钮转圈；面板打开时表示就地切引擎重跑中）。 */
  running: false,
  /** 本次候选由哪个引擎生成（空串 = 未记录，打开时默认初始化为实际运行的引擎）。 */
  engine: '',
  /** 正在就地切往的目标引擎 key（空串 = 非就地重跑）。 */
  rerunningEngine: '',
  /** 当前高亮的候选下标（`-1` = 还没选）。 */
  active: -1,
  /** 正在试听的候选 id（空串 = 没在播）。 */
  playing: '',
  /** 本次候选的完整 payload；`null` = 没有候选。 */
  payload: null as RescuePayload | null,
  /** 采纳中（按钮禁用，防连点写两次）。 */
  adopting: false,
  /** 正在导出哪条候选（候选 id；空串 = 空闲）。 */
  exporting: '',
});

/** 候选音频元素：懒创建、不挂 DOM（与 `lib/audition.svelte.ts` 同一手法）。 */
let el: HTMLAudioElement | null = null;

function ensureAudio(): HTMLAudioElement {
  if (el) return el;
  const node = new Audio();
  node.preload = 'auto';
  node.addEventListener('ended', () => {
    rescueBar.playing = '';
  });
  node.addEventListener('error', () => {
    rescueBar.playing = '';
    toast('这段候选音频播不了，重新点一次「急救」再试', 'warn');
  });
  el = node;
  return node;
}

/** 停掉试听（幂等）。关候选条、采纳、换媒体都要先调它，绝不留后台声音。 */
export function stopRescueAudio() {
  rescueBar.playing = '';
  if (!el) return;
  try {
    el.pause();
  } catch {
    /* 元素已被回收 */
  }
}

/** 关闭候选条并清空状态（**不动字幕**）。 */
export function closeRescueBar() {
  stopRescueAudio();
  rescueBar.open = false;
  rescueBar.engine = '';
  rescueBar.rerunningEngine = '';
  rescueBar.active = -1;
  rescueBar.payload = null;
  rescueBar.adopting = false;
  // 导出中的那一条随候选条一起消失：payload 都清了，转圈再也没有落点。
  rescueBar.exporting = '';
  app.jobMeta = null;
}

/**
 * 仅开发截图 / 无窗口回归：灌一份假候选，避免为看候选条真跑一次模型。
 *
 * 与 `applyDevSecondOpinion()` / `applyDevArbitration()` 同一手法：只在
 * `KIKUSUB_DEV_SEED` 存在时由 `lib/devSeed.ts` 动态 import，正常路径不经过。
 */
export function applyDevRescue(
  seed: Partial<RescuePayload> & { active?: number; engine?: string },
  opts: { open?: boolean } = {},
): void {
  const candidates = (seed.candidates ?? []) as RescueCandidate[];
  rescueBar.payload = {
    kind: 'audio_rescue',
    range: seed.range ?? { start: 0, end: 3 },
    elapsed: Number(seed.elapsed ?? 2.4),
    channels: Number(seed.channels ?? 2),
    candidates,
    baseline: seed.baseline ?? { text: '', audio_url: '' },
  };
  rescueBar.engine = String(seed.engine ?? (app.engine || 'qwen'));
  rescueBar.rerunningEngine = '';
  rescueBar.active = Number(seed.active ?? (candidates.length ? 0 : -1));
  // 默认**不**弹出来：脚本要自己在「框选之后」打开，才能验证开关与按钮文案的变化。
  rescueBar.open = Boolean(opts.open) && candidates.length > 0;
  rescueBar.running = false;
  rescueBar.adopting = false;
  rescueBar.playing = '';
  rescueBar.exporting = '';
}

/** 换媒体 / 断线时清空：候选是一次性试听素材，跨片没有意义。 */
export function resetRescue() {
  closeRescueBar();
  rescueBar.running = false;
  rescueBar.playing = '';
}

/** 当前高亮的候选（`null` = 没有）。 */
export function activeCandidate(): RescueCandidate | null {
  const list = rescueBar.payload?.candidates ?? [];
  const index = rescueBar.active;
  return index >= 0 && index < list.length ? list[index] : null;
}

/** `↑` / `↓` 切换高亮。 */
export function moveCandidate(delta: number) {
  const count = rescueBar.payload?.candidates.length ?? 0;
  if (count <= 0) return;
  rescueBar.active = stepCandidate(rescueBar.active, delta, count);
}

/**
 * 试听当前高亮候选（`Space`）。再按一次 = 停止。
 *
 * 播的是该轨**整个选区**的音频：多句选区时逐句播会把「句间连读」切掉，
 * 而那正是用户判断「这条轨有没有救」的依据。
 */
export function auditionCandidate(index?: number) {
  const list = rescueBar.payload?.candidates ?? [];
  const target = typeof index === 'number' ? index : rescueBar.active;
  const candidate = list[target];
  if (!candidate) return;
  rescueBar.active = target;
  if (rescueBar.playing === candidate.id) {
    stopRescueAudio();
    return;
  }
  const url = candidate.audio_url;
  if (!url) return;
  const node = ensureAudio();
  const absolute = rescueAudioUrl(url);
  try {
    if (node.src !== absolute) node.src = absolute;
    node.currentTime = 0;
  } catch {
    /* 极少数容器不能 seek，重头播即可 */
  }
  rescueBar.playing = candidate.id;
  const started = node.play();
  if (started && typeof started.catch === 'function') {
    started.catch(() => {
      rescueBar.playing = '';
      toast('无法播放候选音频，重新点一次「急救」再试', 'warn');
    });
  }
}

/** 试听「当前稿」对照音频（候选条最下面那一行）。 */
export function auditionBaseline() {
  const url = rescueBar.payload?.baseline.audio_url ?? '';
  if (!url) return;
  if (rescueBar.playing === '__baseline__') {
    stopRescueAudio();
    return;
  }
  const node = ensureAudio();
  const absolute = rescueAudioUrl(url);
  try {
    if (node.src !== absolute) node.src = absolute;
    node.currentTime = 0;
  } catch {
    /* 同上 */
  }
  rescueBar.playing = '__baseline__';
  const started = node.play();
  if (started && typeof started.catch === 'function') {
    started.catch(() => {
      rescueBar.playing = '';
      toast('无法播放对照音频', 'warn');
    });
  }
}

/**
 * 候选条的标题前缀（`第 N 句` / `第 N–M 句` / `选区`）。
 *
 * 从**选区 + 当前字幕表**算，不读 `app.jobMeta`：急救是 `dry_run`，没有转写任务
 * 上下文，`jobMeta` 可能是上一次整片留下的或干脆为 null（2026-12-09 无键盘截图
 * 里标题就只剩「音频急救候选」）。
 */
export function rescueLeadLabel(): string {
  const range = rescueBar.payload?.range;
  if (!range) return '选区';
  return rescueLead(app.cues, Number(range.start), Number(range.end));
}

/** 候选条可用的引擎切换选项（已启用且支持 `transcribe_window`）。 */
export function rescueEngines(): RescueEngineOption[] {
  return rescueEngineOptions(
    app.config?.engines ?? [],
    app.settings?.enabled_engines ?? null,
  );
}

/** 当前候选条展示的引擎 key（尚未记录时回退 `app.engine`）。 */
export function activeRescueEngine(): string {
  return rescueBar.engine || app.engine;
}

function notifyEmptyRescue(payload: RescuePayload) {
  if (!payload.candidates.length) {
    toast('四条候选都没有结果：这句到此为止', 'warn');
  } else if (payload.candidates.every((item) => !canAdopt(item))) {
    toast('四条候选都没转出字：这句可能真的听不清', 'warn');
  }
}

/**
 * 阶段 A：为选区生成候选（只读，不写字幕）。
 *
 * 走的是 `dry_run`——`server/jobs.py` 早就有「只读试探、绝不改动会话状态」的语义，
 * 正好是阶段 A 需要的（方案 §1「复用现成的 dry_run」）。**不需要新造一个
 * 『候选』概念**。
 *
 * `engineOverride` 允许显式指定本次急救使用的引擎；不传时沿用 `app.engine`。
 */
export async function rescueRange(
  start: number,
  end: number,
  engineOverride?: string,
): Promise<boolean> {
  if (!app.media) {
    toast('请先导入媒体', 'warn');
    return false;
  }
  if (end - start < 0.2) {
    toast('选区太短，至少需要 0.2 秒', 'warn');
    return false;
  }
  if (rescueBar.running) return false;
  const engineKey = String(engineOverride || app.engine || '').trim() || app.engine;
  rescueBar.running = true;
  rescueBar.rerunningEngine = '';
  stopRescueAudio();
  rescueBar.open = false;
  rescueBar.active = -1;
  rescueBar.payload = null;
  rescueBar.exporting = '';
  try {
    const job = await api.createRescueJob({
      media_id: app.media.id,
      engine: engineKey,
      start,
      end,
    });
    const payload = await waitRescueJob(job);
    if (!payload) return false;
    rescueBar.engine = engineKey;
    rescueBar.payload = payload;
    rescueBar.active = payload.candidates.length ? 0 : -1;
    rescueBar.open = true;
    notifyEmptyRescue(payload);
    return true;
  } catch (err) {
    toast(`音频急救失败：${(err as Error).message}`, 'error');
    return false;
  } finally {
    rescueBar.running = false;
    rescueBar.rerunningEngine = '';
  }
}

/**
 * 候选条打开期间「就地切引擎重跑同一选区」（只读 `dry_run`，不动字幕）。
 *
 * 刻意不关面板：保持当前选区上下文与旧候选可见（淡显锁态），若新引擎失败或取消
 * 则无损退回原候选；成功后原地替换 4 条候选并切换高亮引擎胶囊。
 */
export async function rerunRescueWithEngine(engineKey: string): Promise<boolean> {
  const range = rescueBar.payload?.range;
  if (!app.media || !range) return false;
  const target = String(engineKey || '').trim();
  if (!target || target === activeRescueEngine()) return false;
  if (rescueBar.running || rescueBar.adopting) return false;
  rescueBar.running = true;
  rescueBar.rerunningEngine = target;
  stopRescueAudio();
  rescueBar.exporting = '';
  try {
    const job = await api.createRescueJob({
      media_id: app.media.id,
      engine: target,
      start: range.start,
      end: range.end,
    });
    const payload = await waitRescueJob(job);
    if (!payload) return false;
    rescueBar.engine = target;
    rescueBar.payload = payload;
    rescueBar.active = payload.candidates.length ? 0 : -1;
    rescueBar.open = true;
    notifyEmptyRescue(payload);
    return true;
  } catch (err) {
    toast(`切换引擎重跑失败：${(err as Error).message}`, 'error');
    return false;
  } finally {
    rescueBar.running = false;
    rescueBar.rerunningEngine = '';
  }
}

/**
 * 轮询到任务结束并取出 `result.rescue`。
 *
 * 为什么不用 WS：候选条要的是**最终结果**，进度由选区工具条的转圈表示；
 * 为一次 2–3 秒的任务再开一条 WS 只会多一个生命周期要管。
 */
async function waitRescueJob(initial: JobSnapshot): Promise<RescuePayload | null> {
  let snapshot = initial;
  const deadline = Date.now() + 180_000;
  while (Date.now() < deadline) {
    if (snapshot.status === 'done') {
      const rescue = (snapshot.result?.rescue ?? null) as RescuePayload | null;
      if (!rescue) {
        toast('任务完成但没有候选结果，重新点一次「急救」', 'warn');
        return null;
      }
      return rescue;
    }
    if (snapshot.status === 'error') {
      toast(`音频急救失败：${snapshot.error || '未知错误'}`, 'error');
      return null;
    }
    if (snapshot.status === 'cancelled') {
      toast('音频急救已取消', 'warn');
      return null;
    }
    await new Promise((resolve) => setTimeout(resolve, 180));
    snapshot = await api.getJob(initial.id);
  }
  toast('音频急救超时，请稍后重试', 'error');
  return null;
}

/**
 * 阶段 B：采纳某条候选（用户点了才发生）。
 *
 * 一步历史：服务端 `apply_range` 复用 `merge_replace_range()`，只替换区间内的
 * 旧句、邻句自动避让、区间外条目一条不动。
 */
export async function adoptCandidate(index?: number): Promise<boolean> {
  const payload = rescueBar.payload;
  const list = payload?.candidates ?? [];
  const target = typeof index === 'number' ? index : rescueBar.active;
  const candidate = list[target];
  if (!payload || !candidate) return false;
  if (!canAdopt(candidate)) {
    toast('这条候选一个字都没转出来，不能采纳', 'warn');
    return false;
  }
  if (rescueBar.running || rescueBar.adopting) return false;
  rescueBar.adopting = true;
  stopRescueAudio();
  try {
    const body = adoptPayload(candidate, payload, `音频急救：采纳 ${candidate.id}`);
    const res = await api.applyRange(body);
    const label =
      res.inserted === 1
        ? `已采纳候选 ${candidate.id}（1 条）`
        : `已采纳候选 ${candidate.id}（${res.inserted} 条）`;
    toast(`${label}，⌘Z 可撤销`);
    closeRescueBar();
    await refreshCues();
    // 服务端会按「起止 + 文本」把区间内外的译文重排（`remap_track`），但回包
    // `_snapshot()` 不含译文——只 refreshCues() 的话双语列会错位一条，直到下一次
    // 任何触发 loadTranslations() 的操作才恢复。
    await loadTranslations();
    return true;
  } catch (err) {
    toast(`采纳失败：${(err as Error).message}`, 'error');
    return false;
  } finally {
    rescueBar.adopting = false;
  }
}

/**
 * 导出一条候选音频（`2026-12-10`，用户要求）。
 *
 * 与「采纳」完全解耦：导出**不改任何字幕**，所以它可以在采纳前后随时点、也可以
 * 一次导好几条（A / B 拿去对比听是真实用法）。
 *
 * 三步与 `exportCueAudioClip()` 同一套约定：
 *
 * 1. 原生保存对话框拿位置（默认落在上次用过的目录，其次「音乐」）；
 * 2. `POST /api/rescue/export` 把候选 WAV **复制**过去（不重编码，导出听到的
 *    与刚才试听的逐字节相同）；
 * 3. 一次性 toast 报文件名，并带「在访达中显示」。
 *
 * `slot` 让「当前稿」对照音频也走同一条路径（`-1` + `'__baseline__'`）：用户做
 * A/B 判断时最需要的正是把「处理前 / 处理后」两份一起交出去。
 *
 * 用户取消对话框时什么都不发生（不发请求、不 toast）。
 */
export async function exportCandidateAudio(
  index?: number,
  slot = '',
): Promise<boolean> {
  const payload = rescueBar.payload;
  const baseline = slot === '__baseline__';
  const list = payload?.candidates ?? [];
  const target = typeof index === 'number' ? index : rescueBar.active;
  const candidate = baseline ? null : list[target];
  const audioUrl = baseline ? (payload?.baseline?.audio_url ?? '') : (candidate?.audio_url ?? '');
  const id = baseline ? '__baseline__' : (candidate?.id ?? '');
  const name = baseline ? '当前稿' : (candidate?.id ?? '');
  if (!baseline && !candidate) {
    toast('先选一条候选，再导出它的音频', 'warn');
    return false;
  }
  const token = tokenFromUrl(audioUrl);
  if (!token) {
    toast(
      baseline
        ? '这次急救没有对照音频，重新点一次「急救」再试'
        : '这条候选没有可导出的音频，重新点一次「急救」再试',
      'warn',
    );
    return false;
  }
  if (rescueBar.exporting) return false;
  const bridge = typeof window !== 'undefined' ? window.kikusub : undefined;
  if (!bridge?.pickSavePath) {
    toast('当前环境不支持原生保存对话框（请用桌面版导出）', 'error');
    return false;
  }
  rescueBar.exporting = id;
  stopRescueAudio();
  try {
    // 默认文件名用候选**实际覆盖的**区间（与采纳同一条边界），而不是用户框选的
    // 范围——多句选区时两者多半相同，但候选因夹边少覆盖半句时后者才是真话。
    const span = baseline
      ? null
      : candidateSpan(candidate, payload?.range ?? null);
    const suggested = rescueExportName(
      baseline ? '原始' : `候选${name}`,
      app.media?.name ?? '',
      span?.start,
      span?.end,
    );
    const dir = lastClipDir();
    const picked = await bridge.pickSavePath(
      dir ? `${dir}/${suggested}` : suggested,
      [{ name: 'WAV 音频', extensions: ['wav'] }],
      `导出急救${baseline ? '对照' : `候选 ${name}`}（无损 PCM WAV）`,
    );
    if (!picked) return false;
    const res = await api.exportRescueAudio({
      token,
      path: picked,
      media_name: app.media?.name ?? '',
      label: baseline ? '原始' : `候选${name}`,
    });
    rememberClipDir(res.path);
    toast(
      `已导出${baseline ? '当前稿对照' : `候选 ${name}`} · ${res.filename} · 在访达中显示`,
      'info',
      { label: '在访达中显示', run: () => revealClip(res.path) },
    );
    return true;
  } catch (err) {
    toast(`导出候选音频失败：${(err as Error).message}`, 'error');
    return false;
  } finally {
    rescueBar.exporting = '';
  }
}

/**
 * 候选条打开期间的键盘分派：返回 `true` 表示已经消费，调用方不要再处理。
 *
 * 由 `App.svelte` 的 `onKey` 在**最前面**调用（只有一处分派，避免组件内的
 * `keydown` 与全局处理互相抢键）。候选条没打开时一律返回 `false`。
 */
export function handleRescueKey(event: KeyboardEvent): boolean {
  const action = rescueShortcut(event, rescueBar.open && Boolean(rescueBar.payload));
  if (!action) return false;
  event.preventDefault();
  event.stopPropagation();
  if (action === 'close') {
    closeRescueBar();
  } else if (action === 'next') {
    moveCandidate(1);
  } else if (action === 'prev') {
    moveCandidate(-1);
  } else if (action === 'audition') {
    auditionCandidate();
  } else if (action === 'adopt') {
    void adoptCandidate();
  }
  return true;
}
