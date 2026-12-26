"""稳定错误码注册表与统一错误响应。

**为什么需要它**：`server/` 里 400+ 处 `HTTPException(detail="中文…")` 只能靠文本
匹配判断错误类型，改一个字前端就断；CLI 也没法按类型分支。这里给每个"用户能遇到
的失败"一个**永不改名的 code**，文案随便改。

三条硬约束（改这个文件前必须读）：

1. **`detail` 永远保留字符串**。旧客户端、`kikusub` CLI、以及 400 多处未改造的
   `HTTPException` 都只读 `detail`；新字段一律是"附加信息"。
2. **`code` 只增不改**。已发布的 code 是契约，重命名等于破坏兼容。
3. **`details` 只放数值/枚举/布尔**。绝不放路径全文、字幕正文、Key/Token。

未改造的 `HTTPException` 走 FastAPI 默认处理器，响应体仍是 `{"detail": "..."}`，
与今天逐字节一致——这是"只加不改"的迁移路径。
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


@dataclass(frozen=True)
class ErrorSpec:
    code: str
    status: int
    message: str
    hint: str = ""
    retryable: bool = False


def _spec(code: str, status: int, message: str, hint: str = "", retryable: bool = False) -> ErrorSpec:
    return ErrorSpec(code=code, status=status, message=message, hint=hint, retryable=retryable)


# 首批 32 个：覆盖现有 409/422 的高频语义（会话/媒体/任务/AI/提案/导出）。
ERRORS: dict[str, ErrorSpec] = {
    spec.code: spec
    for spec in (
        # ---- 任务槽 ----
        _spec("JOB_BUSY", 409, "当前有任务在跑", "等它结束，或先取消再试", True),
        _spec("JOB_NOT_FOUND", 404, "任务不存在或已结束"),
        _spec("JOB_NOT_PAUSABLE", 409, "这个任务不能暂停", "只有编码中的成片导出支持暂停"),
        # ---- 会话 / 媒体 ----
        _spec("SESSION_NO_CUES", 409, "当前没有字幕", "先转写或导入一份字幕"),
        _spec("SESSION_NO_MEDIA", 409, "还没有绑定媒体", "先打开一部影片"),
        _spec("MEDIA_NOT_FOUND", 404, "找不到这个媒体"),
        _spec("MEDIA_UNREADABLE", 422, "媒体文件读不了", "确认文件没损坏、格式受支持"),
        _spec("MEDIA_MOVED", 409, "媒体文件已被移走", "重新定位文件或重新导入"),
        _spec("MEDIA_UNSUPPORTED", 422, "不支持这个封装或编码"),
        # 导入页「最近打开」批量绑封面（P7）：不需要先打开工程，所以错误码按
        # 「封面图本身有问题」而不是「媒体有问题」来分。
        _spec("COVER_NOT_FOUND", 400, "封面图不存在", "重新选一张本地图片"),
        _spec("COVER_NOT_IMAGE", 400, "不是支持的图片格式", "支持 JPG / PNG / WebP / BMP / AVIF"),
        # ---- 外部工具 / 磁盘 ----
        _spec("FFMPEG_NOT_FOUND", 503, "找不到 ffmpeg", "安装 ffmpeg 或在设置里指定路径"),
        _spec("FFMPEG_FAILED", 502, "音视频处理失败", "看诊断包里的 ffmpeg 错误尾巴", True),
        _spec("FFMPEG_TIMEOUT", 504, "音视频处理超时", "缩短片段范围或降低分辨率", True),
        _spec("DISK_FULL", 507, "磁盘空间不足", "清理输出目录，或换一个导出目录"),
        _spec("PATH_NOT_WRITABLE", 422, "目录不可写", "换一个有写权限的目录"),
        # ---- 导出 ----
        _spec("EXPORT_FAILED", 502, "成片导出失败", "看诊断包里的导出日志", True),
        _spec("EXPORT_SRT_FAILED", 502, "成片成功，但字幕文件没写出来", "换一个导出目录再试", True),
        # ---- 模型 ----
        _spec("MODEL_NOT_INSTALLED", 424, "模型未安装", "到设置 → 引擎与模型里下载"),
        _spec("MODEL_DOWNLOAD_FAILED", 502, "模型下载失败", "检查网络或镜像后重试", True),
        _spec("MODEL_LOAD_FAILED", 500, "模型加载失败", "重启应用后重试", True),
        # ---- AI ----
        _spec("AI_NOT_CONFIGURED", 424, "还没配置 AI 服务", "到设置 → AI 里填 Base URL 与 Key"),
        _spec("AI_AUTH_FAILED", 403, "AI 服务鉴权失败", "检查 API Key 是否有效"),
        _spec("AI_TIMEOUT", 504, "AI 服务超时", "换更快的模型或缩短范围", True),
        _spec("AI_RATE_LIMITED", 429, "AI 服务限流", "稍等一会再试", True),
        _spec("AI_UPSTREAM_ERROR", 502, "AI 服务异常", "稍后重试或换一个服务", True),
        _spec("AI_BAD_OUTPUT", 502, "模型返回格式不正确", "重试一次；持续失败请换模型", True),
        _spec("AI_DISABLED", 503, "AI 优化未启用", "到设置 → 实验功能里打开"),
        # ---- 提案 / 译文 ----
        _spec("PROPOSAL_STALE", 409, "提案已过期", "字幕改过了，重新生成提案"),
        _spec("PROPOSAL_INVALID", 422, "提案结构不合法"),
        _spec("TRANSLATION_STALE", 409, "译文轨已过期", "重新对齐或重新翻译"),
        # ---- 工程 / 设置 ----
        _spec("PROJECT_NOT_FOUND", 404, "工程不存在或未登记", "请刷新工程列表或重新打开影片"),
        _spec("WORKSPACE_SAVE_FAILED", 500, "工程保存失败", "检查磁盘空间与目录权限", True),
        _spec("SETTINGS_INVALID", 422, "设置项不合法"),
        _spec("TTS_MODEL_MISSING", 424, "TTS 模型未安装", "到设置 → 语音里下载"),
        # ---- 并行分章租约 ----
        _spec("CHAPTER_LEASE_CONFLICT", 409, "章节租约冲突或已失效", "确认章节未被占用且租约有效"),
        _spec("PARALLEL_MODE_LOCKED", 409, "并行分章进行中，当前操作已暂停", "待所有章节释放后再试"),
        # ---- 兜底 ----
        _spec("INTERNAL", 500, "服务内部错误", "把诊断包发给开发者", True),
    )
}


class ApiError(Exception):
    """带稳定错误码的接口异常。

    用法：``raise ApiError("JOB_BUSY")``，需要覆盖文案时传 ``message``；
    需要结构化上下文时传 ``details``（只放数值/枚举，别放路径与正文）。
    """

    def __init__(
        self,
        code: str,
        *,
        message: str = "",
        hint: str = "",
        status: int | None = None,
        details: dict | None = None,
    ) -> None:
        if code not in ERRORS:
            raise KeyError(f"未注册的错误码：{code}")
        self.code = code
        self.message = message
        self.hint = hint
        self.status = status
        self.details = details or {}
        super().__init__(message or ERRORS[code].message)

    @property
    def spec(self) -> ErrorSpec:
        return ERRORS[self.code]


def error_body(exc: ApiError, *, request_id: str = "") -> dict:
    """组装响应体。``detail`` 必须是字符串——旧客户端只认它。"""
    spec = exc.spec
    message = exc.message or spec.message
    return {
        "detail": message,
        "code": spec.code,
        "message": message,
        "hint": exc.hint or spec.hint,
        "request_id": request_id,
        "retryable": spec.retryable,
        "details": exc.details,
    }


def install_error_handlers(app: FastAPI) -> None:
    """注册 ApiError 处理器。**不接管** FastAPI 原生 HTTPException。"""

    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        status = exc.status or exc.spec.status
        return JSONResponse(
            status_code=status,
            content=error_body(exc, request_id=getattr(request.state, "req_id", "")),
        )


def is_legacy_http_error(exc: BaseException) -> bool:
    """给测试/调试用：判断一个异常是否仍是未改造的 HTTPException。"""
    return isinstance(exc, StarletteHTTPException)


def from_ai_error(exc: BaseException) -> ApiError:
    """把 `core.ai_client.AiError` 映射成带稳定 code 的接口异常。

    **HTTP 状态码保持改造前的值**（403 / 429 / 502），只新增 `code`：
    老客户端若按状态码分支，行为不变。
    """
    status = int(getattr(exc, "status", 0) or 0)
    kind = str(getattr(exc, "kind", "") or "")
    if status == 401:
        code = "AI_NOT_CONFIGURED"
    elif status == 403:
        code = "AI_AUTH_FAILED"
    elif status == 429 or kind == "rate":
        code = "AI_RATE_LIMITED"
    elif kind == "timeout":
        code = "AI_TIMEOUT"
    else:
        code = "AI_UPSTREAM_ERROR"
    http_status = 403 if status == 403 else 429 if status == 429 else 502
    message = str(getattr(exc, "message", "") or exc)
    return ApiError(code, message=message, status=http_status)
