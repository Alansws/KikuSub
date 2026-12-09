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
 *    一步历史，`⌘Z` 可退。
 *
 * **不采纳 = 一个字都不写。** 换媒体 / 关候选条 / 取消任务都只清本地状态，
 * 绝不留下半截字幕。
 */
import { api, rescueAudioUrl } from './api';
import type { JobSnapshot } from './api';
import { app, refreshCues, toast } from './store.svelte';
import {
  adoptPayload,
  canAdopt,
  rescueLead,
  rescueShortcut,
  type RescueCandidate,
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
  /** 正在生成候选（选区工具条的「急救」按钮转圈）。 */
  running: false,
  /** 当前高亮的候选下标（`-1` = 还没选）。 */
  active: -1,
  /** 正在试听的候选 id（空串 = 没在播）。 */
  playing: '',
  /** 本次候选的完整 payload；`null` = 没有候选。 */
  payload: null as RescuePayload | null,
  /** 采纳中（按钮禁用，防连点写两次）。 */
  adopting: false,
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
  rescueBar.active = -1;
  rescueBar.payload = null;
  rescueBar.adopting = false;
  app.jobMeta = null;
}

/**
 * 仅开发截图 / 无窗口回归：灌一份假候选，避免为看候选条真跑一次模型。
 *
 * 与 `applyDevSecondOpinion()` / `applyDevArbitration()` 同一手法：只在
 * `KIKUSUB_DEV_SEED` 存在时由 `lib/devSeed.ts` 动态 import，正常路径不经过。
 */
export function applyDevRescue(
  seed: Partial<RescuePayload> & { active?: number },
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
  rescueBar.active = Number(seed.active ?? (candidates.length ? 0 : -1));
  // 默认**不**弹出来：脚本要自己在「框选之后」打开，才能验证开关与按钮文案的变化。
  rescueBar.open = Boolean(opts.open) && candidates.length > 0;
  rescueBar.running = false;
  rescueBar.adopting = false;
  rescueBar.playing = '';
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

/**
 * 阶段 A：为选区生成候选（只读，不写字幕）。
 *
 * 走的是 `dry_run`——`server/jobs.py` 早就有「只读试探、绝不改动会话状态」的语义，
 * 正好是阶段 A 需要的（方案 §1「复用现成的 dry_run」）。**不需要新造一个
 * 『候选』概念**。
 */
export async function rescueRange(start: number, end: number): Promise<boolean> {
  if (!app.media) {
    toast('请先导入媒体', 'warn');
    return false;
  }
  if (end - start < 0.2) {
    toast('选区太短，至少需要 0.2 秒', 'warn');
    return false;
  }
  if (rescueBar.running) return false;
  rescueBar.running = true;
  stopRescueAudio();
  rescueBar.open = false;
  rescueBar.active = -1;
  rescueBar.payload = null;
  try {
    const job = await api.createRescueJob({
      media_id: app.media.id,
      engine: app.engine,
      start,
      end,
    });
    const payload = await waitRescueJob(job);
    if (!payload) return false;
    rescueBar.payload = payload;
    rescueBar.active = payload.candidates.length ? 0 : -1;
    rescueBar.open = true;
    if (!payload.candidates.length) {
      toast('四条候选都没有结果：这句到此为止', 'warn');
    } else if (payload.candidates.every((item) => !canAdopt(item))) {
      toast('四条候选都没转出字：这句可能真的听不清', 'warn');
    }
    return true;
  } catch (err) {
    toast(`音频急救失败：${(err as Error).message}`, 'error');
    return false;
  } finally {
    rescueBar.running = false;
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
  if (rescueBar.adopting) return false;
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
    return true;
  } catch (err) {
    toast(`采纳失败：${(err as Error).message}`, 'error');
    return false;
  } finally {
    rescueBar.adopting = false;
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
