/**
 * 重启接力的**纯逻辑**：把服务端的恢复报告翻成人话，以及「上次工程离线」的记录。
 *
 * 抽到这里的理由有两个：
 *  - `lib/store.svelte.ts` 有只许变短的预算守卫（`tests/test_big_file_budget.py`）；
 *  - 这两件事都是「输入数据 → 输出文案/记录」的纯函数，`node --test` 能直接测，
 *    不需要挂一个内核。
 *
 * 契约见 `docs/contracts/review-console.md`「核对期保存」一节（K-1）。
 */

/** 服务端 /api/session/bind 与 /api/cues/draft/restore 回传的恢复报告。 */
export interface RestoreReport {
  restored: boolean;
  cues: number;
  translations: Record<string, number>;
  aligned: Record<string, { matched: number; total: number }>;
  dropped: string[];
  source: string;
}

/** 上次工程当前打不开（外置盘拔出 / NAS 掉线）。 */
export interface OfflineSession {
  path: string;
  at: number;
}

/**
 * 把「恢复时对齐救回了几条、哪条轨整份拒绝了」翻成一句人话。
 *
 * 没有异常就返回空串（调用方据此决定要不要弹提示）：正常恢复不该打扰用户，
 * 只有**真的发生过对齐 / 丢弃**时才值得说一句。
 */
export function describeRestoreReport(report?: RestoreReport | null): string {
  if (!report) return '';
  const alignParts = Object.entries(report.aligned || {}).map(
    ([lang, stat]) => `${lang} ${stat.matched}/${stat.total}`,
  );
  const dropped = report.dropped || [];
  const bits: string[] = [];
  if (alignParts.length) bits.push(`已自动对齐恢复译文 ${alignParts.join('、')} 条`);
  if (dropped.length) bits.push(`${dropped.join('、')} 译文轨条数偏差过大未恢复`);
  return bits.length ? `；${bits.join('；')}` : '';
}

/**
 * 记下「这次没打开成功」的工程。
 *
 * **不删记录是刻意的**（K-1 §3.2-5）：以前启动失败会直接 `removeItem(lastMedia)`，
 * 用户把外置盘接回来也等不到续接，而且界面上没有任何「我本来可以回来」的暗示。
 */
export function makeOfflineRecord(path: string, now: number = Date.now()): OfflineSession | null {
  const trimmed = String(path || '').trim();
  return trimmed ? { path: trimmed, at: now } : null;
}

/** 离线卡片上显示的一句话：把绝对路径压成「文件夹/文件名」。 */
export function offlineSessionLabel(record: OfflineSession | null): string {
  if (!record) return '';
  const parts = record.path.split('/').filter(Boolean);
  if (parts.length <= 1) return record.path;
  return `${parts[parts.length - 2]}/${parts[parts.length - 1]}`;
}
