import type {
  CleanupFile,
  FragmentCleanupRule,
  ProxyCleanupRule,
  QuitCleanupConfig,
} from '../global.d.ts';

export interface GroupSelectionState {
  totalCount: number;
  deleteCount: number;
  deleteBytes: number;
  totalBytes: number;
  allSelected: boolean;
  someSelected: boolean;
  matchesRecommended: boolean;
}

export interface FileStatusBadge {
  label: string;
  tone: 'neutral' | 'warn' | 'info';
}

function fileKind(file: CleanupFile): 'fragment' | 'proxy' {
  return file.kind === 'proxy' ? 'proxy' : 'fragment';
}

function recommendedKeep(file: CleanupFile): boolean {
  if (typeof file.defaultKeep === 'boolean') return file.defaultKeep;
  if (file.orphanPart) return false;
  if (!file.mediaStem) return true;
  if (fileKind(file) === 'proxy') return Boolean(file.current);
  return !file.superseded;
}

export function initDeleteMap(files: CleanupFile[]): Record<string, boolean> {
  const next: Record<string, boolean> = {};
  for (const file of files) {
    next[file.path] = !(file.defaultKeep ?? true);
  }
  return next;
}

export function keepPathsFromDeleteMap(
  files: CleanupFile[],
  deleteMap: Record<string, boolean>,
): string[] {
  return files.filter((file) => !deleteMap[file.path]).map((file) => file.path);
}

export function toggleItemDelete(
  deleteMap: Record<string, boolean>,
  targetPath: string,
): Record<string, boolean> {
  return {
    ...deleteMap,
    [targetPath]: !deleteMap[targetPath],
  };
}

export function toggleGroupDelete(
  files: CleanupFile[],
  deleteMap: Record<string, boolean>,
  kind: 'fragment' | 'proxy',
  deleteAll: boolean,
): Record<string, boolean> {
  const next = { ...deleteMap };
  for (const file of files) {
    if (fileKind(file) === kind) {
      next[file.path] = deleteAll;
    }
  }
  return next;
}

export function resetGroupToRecommended(
  files: CleanupFile[],
  deleteMap: Record<string, boolean>,
  kind: 'fragment' | 'proxy',
): Record<string, boolean> {
  const next = { ...deleteMap };
  for (const file of files) {
    if (fileKind(file) === kind) {
      next[file.path] = !(file.defaultKeep ?? true);
    }
  }
  return next;
}

export function computeGroupState(
  files: CleanupFile[],
  deleteMap: Record<string, boolean>,
  kind: 'fragment' | 'proxy',
): GroupSelectionState {
  const groupFiles = files.filter((file) => fileKind(file) === kind);
  let deleteCount = 0;
  let deleteBytes = 0;
  let totalBytes = 0;
  let matchesRecommended = true;

  for (const file of groupFiles) {
    const size = Number(file.size) || 0;
    const markedDelete = Boolean(deleteMap[file.path]);
    const recDelete = !(file.defaultKeep ?? true);
    totalBytes += size;
    if (markedDelete) {
      deleteCount += 1;
      deleteBytes += size;
    }
    if (markedDelete !== recDelete) {
      matchesRecommended = false;
    }
  }

  const totalCount = groupFiles.length;
  return {
    totalCount,
    deleteCount,
    deleteBytes,
    totalBytes,
    allSelected: totalCount > 0 && deleteCount === totalCount,
    someSelected: deleteCount > 0 && deleteCount < totalCount,
    matchesRecommended,
  };
}

export function fileStatusBadge(file: CleanupFile): FileStatusBadge {
  if (file.orphanPart) {
    return { label: '残留半成品', tone: 'warn' };
  }
  if (fileKind(file) === 'proxy') {
    return file.current
      ? { label: '当前影片', tone: 'info' }
      : { label: '可重建', tone: 'neutral' };
  }
  return file.superseded
    ? { label: '已被工程覆盖', tone: 'neutral' }
    : { label: '唯一副本', tone: 'warn' };
}

export function describeDerivedRule(
  files: CleanupFile[],
  deleteMap: Record<string, boolean>,
  baseConfig?: Partial<QuitCleanupConfig> | null,
): string {
  const baseFragments: FragmentCleanupRule = baseConfig?.fragments ?? 'superseded';
  const baseProxies: ProxyCleanupRule = baseConfig?.proxies ?? 'non-current';

  const deriveGroup = <T extends string>(
    kind: 'fragment' | 'proxy',
    recommendedRule: T,
    fallbackRule: T,
  ): T | 'keep' | 'all' => {
    const groupFiles = files.filter((file) => fileKind(file) === kind);
    if (groupFiles.length === 0) return fallbackRule;
    const isKept = (file: CleanupFile) => !deleteMap[file.path];
    if (groupFiles.every((file) => isKept(file) === recommendedKeep(file))) {
      return recommendedRule;
    }
    if (groupFiles.every((file) => isKept(file))) return 'keep';
    if (groupFiles.every((file) => !isKept(file))) return 'all';
    return recommendedRule;
  };

  const fragments = deriveGroup('fragment', 'superseded', baseFragments);
  const proxies = deriveGroup('proxy', 'non-current', baseProxies);
  const allKept = files.length > 0 && files.every((file) => !deleteMap[file.path]);

  if (allKept && fragments === 'keep' && proxies === 'keep') {
    return '退出时不再清理临时文件（全部保留）';
  }

  const fragDesc =
    fragments === 'superseded'
      ? '已覆盖片段'
      : fragments === 'all'
        ? '全部片段字幕'
        : '';
  const proxyDesc =
    proxies === 'non-current'
      ? '非当前代理'
      : proxies === 'all'
        ? '全部视频代理'
        : '';

  if (fragDesc && proxyDesc) {
    return `将自动清理${fragDesc}与${proxyDesc}`;
  }
  if (fragDesc) {
    return `将自动清理${fragDesc}，保留全部视频代理`;
  }
  if (proxyDesc) {
    return `将自动清理${proxyDesc}，保留全部片段字幕`;
  }
  return '退出时不再清理临时文件（全部保留）';
}
