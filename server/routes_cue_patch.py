"""批量结构修订（合并 / 删除 / 插入）原子路由。"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from core import sensitive as sensitive_mode

from contextlib import nullcontext

from .chapter_leases import allow_chapter_lease_write
from .chapter_parallel import enforce_chapter_write_guard
from .cue_patch import DigestMismatchError, patch_session_cues
from .deps import get_session, note_actor_activity
from .payloads import mark_garble_edited, sync_qa_after_range
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["cues"], dependencies=[Depends(require_token)])


class MergePatchOp(BaseModel):
    model_config = ConfigDict(extra="forbid")
    op: Literal["merge"]
    indices: list[StrictInt]
    text: str | None = None


class DeletePatchOp(BaseModel):
    model_config = ConfigDict(extra="forbid")
    op: Literal["delete"]
    indices: list[StrictInt]


class InsertPatchOp(BaseModel):
    model_config = ConfigDict(extra="forbid")
    op: Literal["insert"]
    start: float
    end: float
    text: str
    after: StrictInt | None = None


CuePatchOp = Annotated[
    MergePatchOp | DeletePatchOp | InsertPatchOp,
    Field(discriminator="op"),
]


class CuePatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ops: list[CuePatchOp] = Field(min_length=1)
    label: str = ""
    dry_run: bool = False
    expected_digest: str = ""
    chapter: str = ""
    lease: str = ""


@router.post("/api/cues/batch-ops")
def batch_patch_cues(
    payload: CuePatchRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """在单次原子提交中执行多处字幕合并、删除与插入，仅占 1 步撤销栈。"""
    chapter_window, lease_id = enforce_chapter_write_guard(
        session, request, chapter=payload.chapter, lease=payload.lease
    )
    write_ctx = (
        allow_chapter_lease_write(session, lease_id)
        if (lease_id and not payload.dry_run)
        else nullcontext()
    )
    with write_ctx:
        try:
            result = patch_session_cues(
                session,
                ops=[op.model_dump(exclude_none=True) for op in payload.ops],
                label=payload.label,
                dry_run=payload.dry_run,
                expected_digest=payload.expected_digest,
                chapter_window=chapter_window,
            )
        except DigestMismatchError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        edited_cue_ids = result.pop("edited_cue_ids", [])
        qa_synced = False
        if not payload.dry_run:
            if edited_cue_ids:
                mark_garble_edited(request, session, edited_cue_ids)
            owner_window = (
                (float(chapter_window["start"]), float(chapter_window["end"]))
                if chapter_window
                else None
            )
            for op in payload.ops:
                if isinstance(op, InsertPatchOp):
                    if sync_qa_after_range(
                        request,
                        session,
                        float(op.start),
                        float(op.end),
                        owner_window=owner_window,
                    ):
                        qa_synced = True
            note_actor_activity(
                request,
                session,
                result.get("undo_label") or "批量结构修订",
            )

    result["qa_synced"] = qa_synced
    if session.mode == sensitive_mode.MODE_SENSITIVE:
        result["mode"] = sensitive_mode.MODE_SENSITIVE
        result["redacted"] = True
    return result
