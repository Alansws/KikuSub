/**
 * 展示用路径格式化（2026-12 前端设计规范 · §2.4 R6）。
 *
 * ## 为什么要抽成纯函数
 *
 * 全站有 5 处各写一份 `shortPath`（`EngineOverviewBoard` / `ReportView` /
 * `ExportView` / `TtsPrefList` / `ExportSubtitlePanel`），逻辑各不相同：
 * 有的取末两段、有的取末一段、有的干脆整条打印。结果是同一个模型目录在
 * 设置页显示成 `…/models`、在报告页显示成 `/Users/xxx/Library/.../models`。
 *
 * ## 三条硬口径
 *
 * 1. **home 目录缩成 `~`** —— 完整绝对路径会暴露用户名，属于「把工程细节
 *    直接摆给用户」（§0.3）。`~` 是 macOS 用户已经认识的写法。
 * 2. **超长中间省略** —— 保留首段（`~` 或根）与末两段，中间用 `…` 折掉。
 *    末两段通常就是用户真正关心的（`models/engines`）。
 * 3. **完整路径交给 `title`** —— 本函数只负责「看得懂」，不负责「能复制」；
 *    需要复制/打开的入口在 UI 上另给按钮。
 *
 * ## 等宽字体白名单（R6）
 *
 * `--font-mono` **只**用于时间码、条号/数值列、快捷键、CLI 命令、日志原文，
 * 以及「设置 → 环境与诊断」里的内部路径/调试值。普通页面的文件夹路径、
 * HF 仓库、模型名一律 `--font-sans` —— 调用方不要再套 `.mono` 类。
 */

/** 常见 home 前缀（`/Users/<name>`），用于缩写为 `~`。 */
const HOME_RE = /^\/(?:Users|home)\/[^/]+/;

/**
 * 把绝对路径压成适合界面展示的短形式。
 *
 * @param path 原始路径（可为空 / 带尾斜杠 / 已是 `~` 开头）
 * @param keepTail 末尾保留几段，默认 2
 * @returns 展示串；空输入返回 `—`
 *
 * @example
 * formatDisplayPath('/Users/sws/Downloads/Kikusub/models/engines')  // '~/Downloads/…/models/engines'
 * formatDisplayPath('/Users/sws/Downloads')                        // '~/Downloads'
 * formatDisplayPath('~/Downloads/models')                          // '~/Downloads/models'
 * formatDisplayPath('')                                            // '—'
 */
export function formatDisplayPath(path: string, keepTail = 2): string {
  const raw = (path ?? '').trim();
  if (!raw) return '—';
  // 统一斜杠、去掉尾斜杠（根目录除外）
  const normalized = raw.replace(/\\/g, '/').replace(/(?<=.)\/+$/, '');
  const homed = normalized.replace(HOME_RE, '~');
  const parts = homed.split('/').filter(Boolean);
  // `~` 与根 `/` 单独处理：段数不够就原样返回。
  if (parts.length <= keepTail + 1) return homed;
  const head = parts[0] === '~' ? '~' : `/${parts[0]}`;
  const tail = parts.slice(-keepTail).join('/');
  return `${head}/…/${tail}`;
}

/**
 * 只把 home 缩成 `~`，不做省略。给「需要看清完整相对位置」的少数位置用
 * （例如路径设置页里用户自己配的目录，省略掉中段会看不出配在哪一层）。
 */
export function homeShortened(path: string): string {
  const raw = (path ?? '').trim();
  if (!raw) return '—';
  return raw.replace(/\\/g, '/').replace(/(?<=.)\/+$/, '').replace(HOME_RE, '~');
}

export interface MiddlePathParts {
  isPath: boolean;
  full: string;
  contracted: string;
  prefix: string;
  tail: string;
}

/**
 * 将 `/Users/<name>/...` 或 `/home/<name>/...` 折叠为 `~/...`；非路径文本原样返回。
 */
export function contractHome(raw: string): string {
  const text = (raw ?? '').trim();
  if (!text) return '';
  if (!/^([/~]|[A-Za-z]:[\\/])/.test(text)) return text;
  return text.replace(/\\/g, '/').replace(/(?<=.)\/+$/, '').replace(HOME_RE, '~');
}

/**
 * 将路径拆为可中段省略的 `{ prefix, tail }`，保证末 `tailSegments` 级目录/文件名永不被截断。
 */
export function splitMiddlePath(raw: string, tailSegments = 2): MiddlePathParts {
  const full = (raw ?? '').trim();
  const isPath = Boolean(full) && /^([/~]|[A-Za-z]:[\\/])/.test(full);
  if (!isPath) {
    return { isPath: false, full, contracted: full, prefix: '', tail: full };
  }
  const contracted = contractHome(full);
  const parts = contracted.split('/').filter(Boolean);
  const keep = Math.max(1, tailSegments);
  if (parts.length <= keep + 1 || contracted.length <= 34) {
    return { isPath: true, full, contracted, prefix: '', tail: contracted };
  }
  const tailParts = parts.slice(-keep);
  const headParts = parts.slice(0, parts.length - keep);
  const leading = contracted.startsWith('/') ? '/' : '';
  const prefix = `${leading}${headParts.join('/')}/`;
  const tail = tailParts.join('/');
  return { isPath: true, full, contracted, prefix, tail };
}
