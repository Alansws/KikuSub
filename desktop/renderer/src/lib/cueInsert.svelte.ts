/**
 * 「添加空字幕」的动作层（2026-12-09 从 `lib/store.svelte.ts` 抽出）。
 *
 * 为什么单独一个文件：store 有 3160 行的体积预算（只许变短，红线 11），而这次要给
 * 插入落点加「有选区就按选区铺」的分支。落点判定本来就是纯函数
 * （`lib/cueInsertPlan.ts`，有单测），剩下的请求与状态接线放这里，store 只留一行
 * 再导出（`export { insertCueAt } from './cueInsert'`），预算反而降下来。
 *
 * 两种落点：
 *
 * - 传了 `range`（波形上框选一段时间后右键「添加字幕」）→ 起止就是选区两端；
 * - 没传（⌘↩ / 在空隙里右键）→ 光标处居中插 0.8 秒，贴片尾自动前移。
 */
import { api } from './api';
import {
  app,
  applyCueSnapshot,
  loadTranslations,
  play,
  scheduleDraftSave,
  seekTo,
  setTrackMode,
  toast,
} from './store.svelte';
import { insertToastText, planCueAt, planCueInRange } from './cueInsertPlan';
import { tcShort } from './time';

/**
 * 插入一条空字幕，并直接把光标放进右侧文本框。
 * 用于气声 / 模型识别为空 / 只想手打一个「啊」的场景。
 */
export async function insertCueAt(
  center: number,
  range?: { start: number; end: number } | null,
): Promise<number> {
  if (!app.media) {
    toast('请先导入媒体', 'warn');
    return -1;
  }
  const mediaDuration = app.media.duration || 0;
  const plan = range
    ? planCueInRange({ start: range.start, end: range.end, mediaDuration, cues: app.cues })
    : planCueAt({ center, mediaDuration, cues: app.cues });
  if (!plan.ok) {
    toast(plan.reason, 'warn');
    return -1;
  }
  const { start, end, index } = plan;
  try {
    const data = await api.insertCue(index, {
      start,
      end,
      text: '',
      label: range
        ? `按选区添加字幕 ${tcShort(start)}`
        : `在 ${tcShort(start)} 添加空字幕`,
    });
    applyCueSnapshot(data);
    await loadTranslations();
    scheduleDraftSave();
    // 空字幕一定是日文原文，但**不改用户当前的显示模式**（2026-12-11 报障：
    // 双语模式下加一条空字幕会被踢回原文，而且偏好被写死——`setTrackMode()` 会同时
    // 写 `localStorage['kikusub.track']` 与该片的 `mediaTrackPrefs`，用户下次打开
    // 这部片还是原文）。只有「只显示译文」时才需要把原文框露出来，否则用户看不到
    // 自己刚插的那条；双语模式下 `app.track === 'both'`，CuePane 的 `editNonce`
    // 本来就落在原文框，不需要额外切模式。
    app.inspectorOpen = true;
    if (app.track === 'target') {
      setTrackMode(app.translations[app.trackLang] ? 'both' : 'source');
    }
    play.selected = index;
    seekTo(start + 0.02);
    play.selectNonce += 1;
    play.editNonce += 1;
    toast(insertToastText({ start, end }, Boolean(range)));
    return index;
  } catch (err) {
    toast(`插入字幕失败：${(err as Error).message}`, 'error');
    return -1;
  }
}
