/**
 * 校对断点的动作层（标记 / 推进 / 跳回 / 清除 + 导入页摘要缓存）。
 *
 * 状态本身在 `app.bookmark`（服务端会话快照的一部分）：它和字幕、译文、质检、
 * 导出设置共用同一条 `Session.history`，所以每一次标记 / 清除都是「一步 ⌘Z」。
 * 纯计算在 `lib/reviewBookmark.ts`；这里只负责请求、toast 与 localStorage 摘要。
 *
 * 为什么还要一份 localStorage：导入页的「最近打开」要在**打开影片之前**就能
 * 显示「上次校对到第几句」，而那时没有会话快照可读。它只是只读摘要缓存，
 * 权威值仍以服务端绑定媒体后回传的 `bookmark` 为准。
 */

import { api } from './api';
import type { ReviewBookmark } from './api';
import {
  app,
  applyCueSnapshot,
  jumpToCue,
  play,
  seekTo,
  toast,
} from './store.svelte';
import { flushCueDraft } from './cueDraftCommit';
import {
  bookmarkFromCue,
  bookmarkFromPlayhead,
  resolveBookmarkIndex,
  resumeHint,
} from './reviewBookmark';
import { planMarkBookmark } from './reviewBookmarkPlan';

const STORE_KEY = 'kikusub.reviewBookmarks';
const MAX_ENTRIES = 50;

type BookmarkMap = Record<string, ReviewBookmark>;

function readMap(): BookmarkMap {
  try {
    const raw = JSON.parse(localStorage.getItem(STORE_KEY) || '{}');
    if (!raw || typeof raw !== 'object') return {};
    const out: BookmarkMap = {};
    for (const [path, value] of Object.entries(raw as Record<string, unknown>)) {
      const item = value as ReviewBookmark;
      if (!path || !item || typeof item !== 'object') continue;
      if (!Number.isFinite(Number(item.time))) continue;
      out[path] = {
        time: Number(item.time),
        cue_index: Number(item.cue_index ?? -1),
        cue_start: Number(item.cue_start ?? 0),
        cue_end: Number(item.cue_end ?? 0),
        text: String(item.text ?? ''),
        at: Number(item.at ?? 0),
      };
    }
    return out;
  } catch {
    return {};
  }
}

function writeMap(map: BookmarkMap) {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(map));
  } catch {
    /* 隐私模式 / 配额满：导入页少一行摘要不影响核对 */
  }
}

/** 记下某一部片的最新断点（`null` = 清掉这一部的摘要）。 */
export function rememberBookmark(path: string, bookmark: ReviewBookmark | null) {
  if (!path) return;
  const map = readMap();
  if (!bookmark) delete map[path];
  else map[path] = { ...bookmark, at: bookmark.at || Date.now() / 1000 };
  // 只留最近 50 部：与核对台现场快照（reviewViewports）同一套 LRU 口径。
  const entries = Object.entries(map).sort((a, b) => Number(b[1].at) - Number(a[1].at));
  writeMap(Object.fromEntries(entries.slice(0, MAX_ENTRIES)));
}

/** 导入页「最近打开」用：某一部片上次校对到哪里。 */
export function bookmarkForPath(path: string): ReviewBookmark | null {
  if (!path) return null;
  return readMap()[path] ?? null;
}

/** 导入页一行的摘要文案；没有断点时返回空串（不占位）。 */
export function resumeHintForPath(
  path: string,
  timeText?: (seconds: number) => string,
): string {
  return resumeHint(bookmarkForPath(path), timeText);
}

/** 把当前快照同步进摘要缓存（组件挂载 / 换片 / 撤销后调用）。 */
export function syncBookmarkCache() {
  const path = app.media?.path ?? '';
  if (!path) return;
  rememberBookmark(path, app.bookmark);
}

/** 当前断点落在第几句（表格页边线、波形标尺用它）。 */
export function bookmarkIndex(): number {
  return resolveBookmarkIndex(app.cues, app.bookmark);
}

/**
 * 标记 / 更新断点（铅笔、⌘B）。
 *
 * 语义（2026-12-09 修）：**光标在哪，断点就在哪**。
 *
 * - 播放头落在某句里 → 标到那一句；
 * - 播放头落在两句之间的空隙 → 标到「起点在它之前、离它最近」的那句
 *   （用户刚看完的那句），**不再无脑 +1**；
 * - 断点已经在那里 → 什么都不改，只提示「已经在这里」；
 * - 想往后推进一句 → `advance=true`（⇧ 点铅笔）：在目标句上 +1，跨空隙也稳定。
 *
 * 旧实现在空隙里点一下就会 +1，连续点还会在两句之间来回横跳；根因是它只判断
 * 「断点是否在当前选中句上」，没看光标与断点的前后关系。
 */
export async function markBookmark(advance = false) {
  if (!app.media) {
    toast('请先导入媒体', 'warn');
    return;
  }
  if (!app.connected) {
    toast('内核还在启动，稍后再标记断点', 'warn');
    return;
  }
  // ⌘B 允许在 Cue 编辑框里按（见 shortcuts 的 allowInTyping）：先把框里没失焦的
  // 草稿提交掉，否则断点快照里的 text / cue_end 还是旧值，撤销回来会对不上。
  await flushCueDraft();
  const at = Date.now() / 1000;
  const plan = planMarkBookmark(app.cues, app.bookmark, play.selected, play.time, advance);
  const cueIndex = plan.cue_index;
  const payload =
    cueIndex >= 0 && app.cues[cueIndex]
      ? bookmarkFromCue(app.cues[cueIndex], cueIndex, at)
      : bookmarkFromPlayhead(play.time, at);

  if (plan.onCurrent) {
    // 断点已经在这里：不压历史、不发请求，只说明怎么推进。
    toast(`校对断点已经停在第 ${cueIndex + 1} 句（要往后推进一句：⇧ 再点铅笔）`);
    return;
  }
  const label =
    cueIndex >= 0 ? `标记校对断点到第 ${cueIndex + 1} 句` : '标记校对断点';
  try {
    const data = await api.setBookmark({ ...payload, label });
    applyCueSnapshot(data);
    syncBookmarkCache();
    toast(
      cueIndex >= 0
        ? `校对断点已${plan.advanced ? '推进' : '更新'}到第 ${cueIndex + 1} 句（⌘Z 可撤回）`
        : '已把校对断点标在播放头位置（⌘Z 可撤回）',
    );
  } catch (err) {
    toast(`标记校对断点失败：${(err as Error).message}`, 'error');
  }
}

/** 一键跳回断点：有字幕就选中并滚到对应行；没有就只 seek 到时间码。 */
export function gotoBookmark(): boolean {
  const bookmark = app.bookmark;
  if (!bookmark) {
    toast('还没有设置校对断点：在核对台按 ⌘B 标记当前句', 'warn');
    return false;
  }
  const index = resolveBookmarkIndex(app.cues, bookmark);
  if (index >= 0) {
    jumpToCue(index);
    return true;
  }
  seekTo(Number(bookmark.time) || 0);
  return true;
}

/** 清除断点（进历史，⌘Z 能把上一个水位线退回来）。 */
export async function clearBookmark() {
  if (!app.bookmark) {
    toast('还没有设置校对断点');
    return;
  }
  try {
    const data = await api.clearBookmark();
    applyCueSnapshot(data);
    syncBookmarkCache();
    toast('已清除校对断点（⌘Z 可撤回）');
  } catch (err) {
    toast(`清除校对断点失败：${(err as Error).message}`, 'error');
  }
}
