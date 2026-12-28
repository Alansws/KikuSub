"""工作区实时事件推送（`/ws/workspace`）。

替代前端双定时器高频闲置轮询：
- `workspace_changed`：`Session.bump()` 推进工作区版本时触发；
- `proposals_changed`：AI 提案或外部提案写盘时触发；
- `job_progress`：后台任务启动 / 节流进度 / 终态时触发。

只推轻量事件（`type` / `session_id` / `rev` / `ts`），不传大包；前端收到后按需拉取对应接口。
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from . import payloads
from .security import token_ok, ws_origin_ok

router = APIRouter(tags=["workspace"])

QUEUE_MAXSIZE = 256
HEARTBEAT_INTERVAL_S = 25.0
MAX_SUBSCRIBERS = 64


class WorkspaceEventHub:
    """线程安全的工作区多客户端事件广播器。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[tuple[asyncio.Queue, asyncio.AbstractEventLoop]] = []

    def subscribe(
        self,
        loop: asyncio.AbstractEventLoop | None = None,
        *,
        max_subscribers: int | None = None,
    ) -> asyncio.Queue | None:
        limit = MAX_SUBSCRIBERS if max_subscribers is None else max_subscribers
        queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_MAXSIZE)
        target_loop = loop or asyncio.get_running_loop()
        with self._lock:
            if len(self._subscribers) >= limit:
                return None
            self._subscribers.append((queue, target_loop))
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            self._subscribers = [item for item in self._subscribers if item[0] is not queue]

    def publish(self, event: dict) -> None:
        with self._lock:
            subscribers = list(self._subscribers)
        for queue, loop in subscribers:
            if loop is not None and loop.is_running():
                try:
                    loop.call_soon_threadsafe(payloads.offer_queue, queue, event)
                except RuntimeError:
                    pass
            else:
                payloads.offer_queue(queue, event)

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)


def emit_workspace_event(app_or_state, event: dict) -> None:
    """安全地向 `app.state.ws_hub` 广播事件（未挂载时静默跳过）。"""
    state = getattr(app_or_state, "state", app_or_state)
    hub = getattr(state, "ws_hub", None)
    if hub is not None:
        hub.publish(event)


@router.websocket("/ws/workspace")
async def workspace_stream(websocket: WebSocket) -> None:
    # Origin 必须在 accept() 前拒绝：不向跨站恶意网页完成 HTTP 101 握手。
    if not ws_origin_ok(websocket):
        await websocket.close(code=4403)
        return
    # 合法 Origin 先 accept 再验 token/上限，使 Electron 客户端能收到 4401/1013 关闭码。
    await websocket.accept()
    if not token_ok(websocket):
        await websocket.close(code=4401)
        return

    hub: WorkspaceEventHub | None = getattr(websocket.app.state, "ws_hub", None)
    if hub is None:
        await websocket.close(code=1011)
        return
    queue = hub.subscribe(asyncio.get_running_loop())
    if queue is None:
        await websocket.close(code=1013)
        return

    recv_task: asyncio.Task | None = None
    get_task: asyncio.Task | None = None
    try:
        await websocket.send_json({"type": "connected", "ts": time.time()})
        recv_task = asyncio.create_task(websocket.receive())
        get_task = asyncio.create_task(queue.get())
        while True:
            done, _pending = await asyncio.wait(
                {recv_task, get_task},
                timeout=HEARTBEAT_INTERVAL_S,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if recv_task in done:
                try:
                    msg = recv_task.result()
                except Exception:  # noqa: BLE001 - 连接异常/断开，走 finally 清理
                    break
                if not isinstance(msg, dict) or msg.get("type") == "websocket.disconnect":
                    break
                recv_task = asyncio.create_task(websocket.receive())
            if get_task in done:
                try:
                    event = get_task.result()
                except Exception:  # noqa: BLE001
                    break
                await websocket.send_json(event)
                get_task = asyncio.create_task(queue.get())
            if not done:
                await websocket.send_json({"type": "ping", "ts": time.time()})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        for task in (recv_task, get_task):
            if task is not None and not task.done():
                task.cancel()
        for task in (recv_task, get_task):
            if task is not None:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        hub.unsubscribe(queue)
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):
            await websocket.close()
