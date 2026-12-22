"""Agent UI 语义遥控桥（`/api/ui/command`、`/api/ui/reply`、`/api/ui/capabilities`）。

通过现有 `/ws/workspace` 广播通道向正在运行的渲染进程下发 `ui_command`，
并等待渲染进程通过 `/api/ui/reply` 回传结构化结果或原生 `capturePage()` 截屏。
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core.sensitive import MODE_SENSITIVE
from .deps import get_session
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["ui_bridge"])


UI_VIEWS: list[dict[str, str]] = [
    {"id": "import", "label": "导入"},
    {"id": "transcribe", "label": "转写"},
    {"id": "review", "label": "核对台"},
    {"id": "dual", "label": "双引擎复核"},
    {"id": "polish", "label": "润色"},
    {"id": "reshape", "label": "断句重排"},
    {"id": "translate", "label": "翻译"},
    {"id": "export", "label": "导出"},
    {"id": "lexicon", "label": "个人词库"},
    {"id": "style", "label": "风格记忆"},
    {"id": "glossary", "label": "专名术语库"},
    {"id": "prompts", "label": "提示词库"},
    {"id": "settings", "label": "设置"},
]

UI_ACTIONS: list[str] = [
    "sidebar.toggle",
    "review.select_cue",
    "review.toggle_inspector",
    "review.toggle_glossary",
    "review.toggle_fullscreen",
    "review.seek",
    "batch.open",
    "batch.close",
    "style.open_drawer",
    "style.close_drawer",
    "glossary.open_drawer",
    "glossary.close_drawer",
    "glossary.switch_scope",
    "glossary.scan",
    "glossary.extract_prompt",
    "prompts.select_category",
    "prompts.set_background",
    "lexicon.search",
    "lexicon.clear_search",
    "modal.open_shortcuts",
    "modal.open_palette",
    "modal.close",
]


class UiBridge:
    """挂在 `app.state.ui_bridge` 上的异步请求-应答调度器。"""

    def __init__(self, ws_hub: Any) -> None:
        self.ws_hub = ws_hub
        self.pending: dict[str, asyncio.Future[dict[str, Any]]] = {}

    async def dispatch(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        *,
        timeout_s: float = 15.0,
    ) -> dict[str, Any]:
        if getattr(self.ws_hub, "subscriber_count", 0) <= 0:
            raise HTTPException(
                status_code=503,
                detail="当前没有连接中的 GUI 窗口，请确认 KikuSub 桌面窗口已打开",
            )
        loop = asyncio.get_running_loop()
        cmd_id = uuid.uuid4().hex[:12]
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self.pending[cmd_id] = fut
        self.ws_hub.publish(
            {
                "type": "ui_command",
                "id": cmd_id,
                "action": action,
                "params": params or {},
            }
        )
        try:
            return await asyncio.wait_for(fut, timeout=timeout_s)
        except asyncio.TimeoutError as exc:
            raise HTTPException(
                status_code=504,
                detail=f"UI 指令等待前端回执超时（{timeout_s:.1f}s）：{action}",
            ) from exc
        finally:
            self.pending.pop(cmd_id, None)

    def resolve(self, cmd_id: str, payload: dict[str, Any]) -> bool:
        fut = self.pending.pop(cmd_id, None)
        if fut is None or fut.done():
            return False
        fut.set_result(payload)
        return True


class UiCommandRequest(BaseModel):
    action: str = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    timeout_s: float = Field(default=15.0, ge=0.5, le=120.0)


class UiReplyRequest(BaseModel):
    id: str = Field(min_length=1)
    ok: bool = True
    data: dict[str, Any] = Field(default_factory=dict)
    error: str = ""


def _bridge_of(request: Request) -> UiBridge:
    bridge: UiBridge | None = getattr(request.app.state, "ui_bridge", None)
    if bridge is None:
        raise HTTPException(status_code=500, detail="UI 遥控桥尚未初始化")
    return bridge


@router.post("/api/ui/command", dependencies=[Depends(require_token)])
async def post_ui_command(
    request: Request,
    body: UiCommandRequest,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    if body.action == "ui.screenshot":
        allow_sensitive = bool(body.params.get("allow_sensitive"))
        req_sensitive = getattr(session, "mode", "standard") == MODE_SENSITIVE
        gui_sensitive = False
        runtime = getattr(request.app.state, "runtime", None)
        projects = getattr(request.app.state, "projects", None) or getattr(
            request.app.state, "sessions", None
        )
        active_pid = (
            (getattr(runtime, "active_project_id", "") if runtime is not None else "")
            or (getattr(projects, "active_project_id", "") if projects is not None else "")
        )
        if active_pid and projects is not None and hasattr(projects, "peek"):
            active_sess = projects.peek(active_pid)
            if active_sess is not None and getattr(active_sess, "mode", "standard") == MODE_SENSITIVE:
                gui_sensitive = True
        if (req_sensitive or gui_sensitive) and not allow_sensitive:
            raise HTTPException(
                status_code=403,
                detail=(
                    "当前工程或 GUI 正在显示的工程处于敏感隔离模式（sensitive），默认禁止远程截屏。"
                    "如需显式授权，请传入 allow_sensitive=true（CLI 加 --allow-sensitive）。"
                ),
            )
    bridge = _bridge_of(request)
    return await bridge.dispatch(body.action, body.params, timeout_s=body.timeout_s)


@router.post("/api/ui/reply", dependencies=[Depends(require_token)])
async def post_ui_reply(request: Request, body: UiReplyRequest) -> dict[str, bool]:
    bridge = _bridge_of(request)
    accepted = bridge.resolve(
        body.id,
        {
            "id": body.id,
            "ok": body.ok,
            "data": body.data,
            "error": body.error,
        },
    )
    return {"accepted": accepted}


@router.get("/api/ui/capabilities", dependencies=[Depends(require_token)])
def get_ui_capabilities() -> dict[str, Any]:
    return {
        "views": UI_VIEWS,
        "ui_commands": ["ui.state", "ui.goto", "ui.act", "ui.screenshot"],
        "ui_actions": UI_ACTIONS,
        "cli_domains": [
            {"group": "status", "summary": "服务与会话状态、媒体绑定"},
            {"group": "system", "summary": "内存生命周期、存储盘点清理、引擎参数与任务详报"},
            {"group": "batch", "summary": "多文件批量处理队列管理与等待"},
            {"group": "script", "summary": "台本清洗解析与强制时间轴对齐"},
            {"group": "cues", "summary": "字幕读取、局部/批量编辑、疑难标记、草稿、书签与撤销重做"},
            {"group": "translate", "summary": "译文轨单句编辑、导入、整轨替换与撤回"},
            {"group": "alt", "summary": "双引擎复核 B 轨导入与转正"},
            {"group": "transcribe", "summary": "ASR 转写与双引擎复核"},
            {"group": "style", "summary": "翻译风格记忆库、分组管理、候选收割与蒸馏"},
            {"group": "glossary", "summary": "专名术语库 v2、冷启动发现、全片巡检、一步应用与全局词表"},
            {"group": "prompts", "summary": "提示词模板库查看、编辑、切换与重置"},
            {"group": "lexicon", "summary": "跨影片个人词库查询、合并、打标与 SRS 复习"},
            {"group": "anki", "summary": "AnkiConnect 状态与卡片推送"},
            {"group": "ai", "summary": "云端/本地 AI 配置、仲裁、单句补译与提案回填"},
            {"group": "export", "summary": "字幕、音频切片、导出预设与成片压制导出"},
            {"group": "ui", "summary": "GUI 语义状态、切页、动作遥控与原生截屏"},
        ],
    }
