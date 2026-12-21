/**
 * 导入页批量绑封面（2026-12-14 P7）。
 *
 * 单独成模块而不是塞进 `lib/api.ts`：那个文件有 2901 行的预算（只许变短），
 * 而这里只是「一个端点 + 两个纯函数」。`api.ts` 用 `...mediaCoverApi(req)` 展开，
 * 与 `styleMemoryApi` / `lexiconApi` 同构（零运行时环）。
 */

export interface MediaCoverResult {
  ok: boolean;
  written: string[];
  skipped: string[];
  cover_path: string;
  siblings_blocked?: string[];
}

type Req = <T>(path: string, init?: RequestInit) => Promise<T>;

export function mediaCoverApi(req: Req) {
  return {
    /**
     * 给一批媒体直接写封面指针（不需要先打开工程）。
     *
     * 用途：同专辑多轨音频（`TRACK1..5.wav`）共用一张封面——在核对台给 TRACK1
     * 挂上之后，一键把其余轨的 `.monitor.json` 都写掉。
     */
    bindMediaCover: (body: {
      paths: string[];
      cover_path: string;
      fit?: 'cover' | 'contain';
      /** 同时给同目录的其它音频写同一张封面（同专辑多轨）。 */
      include_siblings?: boolean;
    }) =>
      req<MediaCoverResult>('/api/media/cover', {
        method: 'POST',
        body: JSON.stringify(body),
      }),
  };
}

/**
 * 同目录的其它音频文件（纯函数，`node --test` 直接锁）。
 *
 * 只挑**同一父目录**、后缀属于音频集合、且不是自己、也不在 `exclude` 里的。
 * 视频文件不参与：同一部片的视频不需要「共用封面」，而且误改视频工程的封面
 * 会让核对台画面变成一张图（用户会以为软件坏了）。
 */
const AUDIO_EXT = new Set([
  'wav', 'mp3', 'flac', 'm4a', 'aac', 'ogg', 'opus', 'wma', 'aiff', 'aif',
]);

const GENERIC_ROOTS = new Set([
  'downloads',
  'desktop',
  'documents',
  'movies',
  'music',
  'pictures',
  'volumes',
  'tmp',
  'temp',
  '公共',
  '下载',
  '桌面',
  '文稿',
  '影片',
]);

export function audioSiblings(path: string, all: string[]): string[] {
  const normPath = path.normalize('NFC');
  const sep = normPath.includes('\\') ? '\\' : '/';
  const dir = normPath.slice(0, normPath.lastIndexOf(sep));
  const name = normPath.slice(normPath.lastIndexOf(sep) + 1);
  if (!dir || !name) return [];
  const parentName = dir.slice(dir.lastIndexOf(sep) + 1).toLowerCase();
  if (!parentName || GENERIC_ROOTS.has(parentName)) return [];
  const ext = (name.split('.').pop() || '').toLowerCase();
  if (!AUDIO_EXT.has(ext)) return [];
  const seen = new Set<string>();
  const out: string[] = [];
  for (const other of all) {
    const normOther = other.normalize('NFC');
    if (normOther === normPath) continue;
    if (normOther.slice(0, normOther.lastIndexOf(sep)) !== dir) continue;
    const otherName = normOther.slice(normOther.lastIndexOf(sep) + 1);
    const otherExt = (otherName.split('.').pop() || '').toLowerCase();
    if (!AUDIO_EXT.has(otherExt)) continue;
    if (seen.has(normOther)) continue;
    seen.add(normOther);
    out.push(other);
  }
  return out.sort();
}

/** 文件名（不含目录），用于「一并设为封面」提示里的计数文案。 */
export function baseName(path: string): string {
  const sep = path.includes('\\') ? '\\' : '/';
  return path.slice(path.lastIndexOf(sep) + 1) || path;
}
