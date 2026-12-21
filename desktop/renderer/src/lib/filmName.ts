/**
 * 影片名的**唯一口径**（纯函数，零 runes / 零运行时依赖，`node --test` 直接加载）。
 *
 * 2026-12-14 T2：后端 `core/lexicon_ops.py:film_name` 早就改成「剥时间码 + 剥媒体后缀」，
 * 但前端当时写了三套各自为政的逻辑——
 *
 * - `lexicon.svelte.ts:lexiconStats()` 直接按原始 `source` 去重（没剥时间码）→ 页头
 *   把 3 部片报成「来源 48 部片」；
 * - `lexicon.svelte.ts:sourceFilm()` 只剥 `HH:MM:SS`、只看 `examples[0]`、不剥扩展名；
 * - `styleList.ts:styleSources()` 与 `StyleMemoryView` 的 `sourceFilter` 直接用原始串，
 *   于是风格库的「按来源筛选」下拉里同一部片裂成十几个选项。
 *
 * 所以这里只做一件事：把后端口径**逐字搬成 TS**，所有地方都调它，不再复制正则。
 * 与 `core/lexicon_ops.py` 的两个正则保持同一张表（改一边必须改另一边，两侧都有单测）。
 */

/** 尾部时间码与句号索引：`TRACK1 00:10:17` / `foo.mp3 #107` / `foo.mp3 #107 00:01:23`，容忍毫秒及任意组合。 */
const FILM_TAIL = /(?:\s+(?:\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?|#\d+))+$/;

/** 播放器 / 素材常见后缀：剥掉后才是影片名。 */
const MEDIA_EXT =
  /\.(?:mp4|mkv|mov|avi|wmv|flv|webm|m4v|ts|m2ts|mp3|wav|flac|m4a|aac|ogg|opus|aiff?)$/i;

/**
 * `GVH-710_restored 00:29:40` → `GVH-710_restored`。
 *
 * 空串原样返回空串；**只有时间码**的串（`00:10:17`）不剥——它不是影片名也不是
 * 时间码尾巴，剥完会变成空串，反而丢掉信息（与后端行为一致）。
 */
export function filmName(source: unknown): string {
  const text = String(source ?? '').trim();
  if (!text) return '';
  const stripped = text.replace(FILM_TAIL, '').trim();
  if (!stripped) return text;
  return stripped.replace(MEDIA_EXT, '').trim() || stripped;
}

/**
 * 一张卡（或一条样本）涉及的全部影片名，**已去重**。
 *
 * 同一张卡的 `examples` 可能跨两部片（`TRACK1 00:10:17` + `GVH-710 00:00:10`），
 * 统计时「一部片一张票」，所以按卡去重——这与 `core.lexicon_ops.lexicon_stats`
 * 里的 `seen` 集合是同一件事。
 */
export function filmNames(sources: Iterable<unknown>): string[] {
  const out: string[] = [];
  for (const raw of sources) {
    const name = filmName(raw);
    if (name && !out.includes(name)) out.push(name);
  }
  return out;
}
