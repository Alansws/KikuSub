"""多文件批量处理队列 REST 接口（Phase 8）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .batch_queue import BatchItemBusy, BatchItemNotFound, BatchQueueManager, VALID_STEPS
from .security import require_token

router = APIRouter(tags=["batch"], dependencies=[Depends(require_token)])


class BatchCounts(BaseModel):
    total: int = 0
    queued: int = 0
    running: int = 0
    done: int = 0
    failed: int = 0


class BatchItemView(BaseModel):
    id: str
    media_path: str
    title: str
    steps: list[str]
    engine_key: str = ""
    target_lang: str = "zh-CN"
    export_format: str = "srt"
    status: str
    current_step: str = ""
    step_index: int = 0
    percent: int = 0
    error: str = ""
    session_id: str = ""
    output_path: str = ""
    created_at: float
    started_at: float = 0.0
    finished_at: float = 0.0


class BatchSnapshotResponse(BaseModel):
    paused: bool = False
    running_id: str = ""
    counts: BatchCounts = Field(default_factory=BatchCounts)
    items: list[BatchItemView] = Field(default_factory=list)


class BatchEnqueueRequest(BaseModel):
    media_paths: list[str] = Field(min_length=1, max_length=200)
    steps: list[str] = Field(default_factory=lambda: ["transcribe", "export"])
    engine_key: str = Field(default="", max_length=64)
    target_lang: str = Field(default="zh-CN", max_length=32)
    export_format: str = Field(default="srt", max_length=16)


class BatchEnqueueResponse(BaseModel):
    added: list[BatchItemView]
    snapshot: BatchSnapshotResponse


class BatchRemoveResponse(BaseModel):
    ok: bool = True
    snapshot: BatchSnapshotResponse


def _manager(request: Request) -> BatchQueueManager:
    mgr = getattr(request.app.state, "batch_queue", None)
    if mgr is None:
        raise HTTPException(status_code=503, detail="批量队列服务未初始化")
    return mgr


@router.get("/api/batch", response_model=BatchSnapshotResponse)
def get_batch_queue(request: Request) -> BatchSnapshotResponse:
    return BatchSnapshotResponse(**_manager(request).snapshot())


@router.post("/api/batch/enqueue", response_model=BatchEnqueueResponse)
def enqueue_batch_items(req: BatchEnqueueRequest, request: Request) -> BatchEnqueueResponse:
    invalid = [s for s in req.steps if s not in VALID_STEPS]
    if invalid:
        raise HTTPException(status_code=400, detail=f"不支持的批量步骤: {', '.join(invalid)}")
    mgr = _manager(request)
    added = mgr.enqueue(
        req.media_paths,
        steps=req.steps,
        engine_key=req.engine_key,
        target_lang=req.target_lang,
        export_format=req.export_format,
    )
    if not added:
        raise HTTPException(status_code=400, detail="没有有效的媒体文件路径")
    return BatchEnqueueResponse(
        added=[BatchItemView(**item) for item in added],
        snapshot=BatchSnapshotResponse(**mgr.snapshot()),
    )


@router.post("/api/batch/{item_id}/retry", response_model=BatchItemView)
def retry_batch_item(item_id: str, request: Request) -> BatchItemView:
    mgr = _manager(request)
    try:
        item = mgr.retry(item_id)
    except BatchItemNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BatchItemBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return BatchItemView(**item)


@router.delete("/api/batch/{item_id}", response_model=BatchRemoveResponse)
def delete_batch_item(item_id: str, request: Request) -> BatchRemoveResponse:
    mgr = _manager(request)
    try:
        mgr.remove(item_id)
    except BatchItemNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BatchItemBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return BatchRemoveResponse(ok=True, snapshot=BatchSnapshotResponse(**mgr.snapshot()))


@router.post("/api/batch/pause", response_model=BatchSnapshotResponse)
def pause_batch_queue(request: Request) -> BatchSnapshotResponse:
    return BatchSnapshotResponse(**_manager(request).pause())


@router.post("/api/batch/resume", response_model=BatchSnapshotResponse)
def resume_batch_queue(request: Request) -> BatchSnapshotResponse:
    return BatchSnapshotResponse(**_manager(request).resume())
