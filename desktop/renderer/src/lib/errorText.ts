/**
 * 错误码 → 用户可读文案的唯一映射表。
 *
 * 为什么不再匹配中文报错文本：服务端文案随时会改（"当前没有字幕" → "还没有字幕"），
 * 前端 `message.includes('…')` 就静默失效，用户看到的是原样报错。这里只认 `code`，
 * 文案改了也不影响判断。
 *
 * 新增 code 的流程：`server/errors.py` 的 `ERRORS` 加一条 → 这里补一句 →
 * `tests/test_error_codes.py` 会校验两边不漏（前端可以多，后端不能多）。
 */

export interface ErrorLike {
  code?: string;
  hint?: string;
  message?: string;
  status?: number;
}

/** 稳定错误码 → 一句话。语气统一为「发生了什么 + 怎么办」。 */
export const ERROR_TEXT: Record<string, string> = {
  JOB_BUSY: '当前有任务在跑，等它结束再试',
  JOB_NOT_FOUND: '这个任务已经结束了',
  JOB_NOT_PAUSABLE: '只有编码中的成片导出可以暂停',

  SESSION_NO_CUES: '当前还没有字幕，先转写或导入一份',
  SESSION_NO_MEDIA: '还没有打开影片',
  MEDIA_NOT_FOUND: '找不到这个影片',
  MEDIA_UNREADABLE: '影片读不了，可能已损坏或格式不支持',
  MEDIA_MOVED: '影片文件被移走了，请重新定位',
  MEDIA_UNSUPPORTED: '不支持这个封装或编码',
  COVER_NOT_FOUND: '封面图不存在，重新选一张',
  COVER_NOT_IMAGE: '不是支持的图片格式（JPG / PNG / WebP）',

  FFMPEG_NOT_FOUND: '找不到 ffmpeg，装好后再试',
  FFMPEG_FAILED: '音视频处理失败',
  FFMPEG_TIMEOUT: '音视频处理超时，试试缩短片段或降低分辨率',
  DISK_FULL: '磁盘空间不足，清理一下或换个目录',
  PATH_NOT_WRITABLE: '这个目录不可写，换一个',

  EXPORT_FAILED: '成片导出失败',
  EXPORT_SRT_FAILED: '成片出来了，但字幕文件没写出来',

  MODEL_NOT_INSTALLED: '模型还没安装，到设置里下载',
  MODEL_DOWNLOAD_FAILED: '模型下载失败，检查网络后重试',
  MODEL_LOAD_FAILED: '模型加载失败，重启应用再试',

  AI_NOT_CONFIGURED: '还没配置 AI 服务，到设置里填一下',
  AI_AUTH_FAILED: 'AI 服务鉴权失败，检查 API Key',
  AI_TIMEOUT: 'AI 服务超时了',
  AI_RATE_LIMITED: 'AI 服务限流，稍等一会再试',
  AI_UPSTREAM_ERROR: 'AI 服务出错了，稍后重试',
  AI_BAD_OUTPUT: '模型返回的内容不合规，重试一次',
  AI_DISABLED: 'AI 优化没启用，到设置 → 实验功能里打开',

  PROPOSAL_STALE: '提案已过期（字幕改过了），重新生成一份',
  PROPOSAL_INVALID: '提案格式不对',
  TRANSLATION_STALE: '译文轨已过期，重新对齐或翻译',

  PROJECT_NOT_FOUND: '工程不存在或已被删除，请刷新工程列表',
  WORKSPACE_SAVE_FAILED: '工程保存失败，检查磁盘空间',
  SETTINGS_INVALID: '设置项不合法',
  TTS_MODEL_MISSING: '语音模型还没安装，到设置里下载',

  CHAPTER_LEASE_CONFLICT: '章节已被锁定或租约已失效，请先确认章节占用状态',
  PARALLEL_MODE_LOCKED: '并行分章模式进行中，界面编辑已暂停，全部章节释放后自动恢复',

  INTERNAL: '服务内部错误',
  // 前端自造（后端不会产生）：网络层失败没有 HTTP 响应。
  NETWORK: '连不上本地服务',
  UNKNOWN: '操作失败',
};

/**
 * 把任意异常转成给用户看的一句话。
 *
 * 优先级：code 文案 + hint → 服务端 message → 原始 message → 兜底。
 * `hint` 只在有 code 时追加，避免把服务端的长句重复一遍。
 */
export function errorText(err: unknown): string {
  if (err === null || err === undefined) return ERROR_TEXT.UNKNOWN;
  const e = err as ErrorLike & { message?: string };
  const code = typeof e.code === 'string' ? e.code : '';
  const base = code ? ERROR_TEXT[code] : '';
  const hint = typeof e.hint === 'string' ? e.hint.trim() : '';
  if (base) return hint ? `${base}（${hint}）` : base;
  const message = typeof e.message === 'string' ? e.message.trim() : '';
  if (message) return message;
  return ERROR_TEXT.UNKNOWN;
}

/** 解析 FastAPI 返回的任意 `detail`（string / Pydantic 验证数组 / 嵌套对象）为可读文本。 */
export function formatApiError(detail: unknown): string {
  if (typeof detail === 'string') return detail.trim();
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => {
        if (typeof item === 'string') return item.trim();
        if (item && typeof item === 'object') {
          const rec = item as { loc?: unknown[]; msg?: unknown; message?: unknown };
          const msg =
            typeof rec.msg === 'string'
              ? rec.msg.trim()
              : typeof rec.message === 'string'
                ? rec.message.trim()
                : '';
          if (!msg) return '';
          const loc = Array.isArray(rec.loc)
            ? rec.loc.filter((s) => s !== 'body' && (typeof s === 'string' || typeof s === 'number')).join('.')
            : '';
          return loc ? `${loc}: ${msg}` : msg;
        }
        return '';
      })
      .filter(Boolean);
    return parts.join('; ');
  }
  if (detail && typeof detail === 'object') {
    const rec = detail as { message?: unknown; detail?: unknown; msg?: unknown };
    if (typeof rec.message === 'string' && rec.message.trim()) return rec.message.trim();
    if (rec.detail !== undefined) {
      const nested = formatApiError(rec.detail);
      if (nested) return nested;
    }
    if (typeof rec.msg === 'string' && rec.msg.trim()) return rec.msg.trim();
    try {
      return JSON.stringify(detail);
    } catch {
      return '';
    }
  }
  return '';
}

/** 是否值得给用户一个「重试」按钮。没有 code 时按 5xx/网络判断。 */
export function isRetryable(err: unknown): boolean {
  const e = err as ErrorLike & { retryable?: boolean };
  if (typeof e?.retryable === 'boolean') return e.retryable;
  const status = typeof e?.status === 'number' ? e.status : 0;
  return status === 0 || status >= 500;
}
