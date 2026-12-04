"""项目级专名词表 / 术语表接口：按当前媒体读写，润色 / 重排 / 翻译共用。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from core import glossary as glossary_store

from .deps import get_session, note_actor_activity
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["glossary"], dependencies=[Depends(require_token)])


class GlossaryEntryPayload(BaseModel):
    src: str = Field(default="", max_length=glossary_store.MAX_TERM)
    dst: str = Field(default="", max_length=glossary_store.MAX_TERM)
    note: str = Field(default="", max_length=glossary_store.MAX_NOTE)


class GlossaryRequest(BaseModel):
    entries: list[GlossaryEntryPayload] = Field(
        default_factory=list,
        max_length=glossary_store.MAX_ENTRIES,
    )


def _output_dir(request: Request) -> Path:
    return Path(getattr(request.app.state.config, "output_dir", "."))


def _payload(entries: list[glossary_store.GlossaryEntry], media_path: str) -> dict:
    return {
        "entries": [entry.to_dict() for entry in entries],
        "count": len(entries),
        "media_path": media_path,
    }


@router.get("/api/glossary")
def get_glossary(request: Request, session: Session = Depends(get_session)) -> dict:
    """读取当前媒体的专名词表（未导入媒体时读默认词表）。"""
    entries = glossary_store.load_glossary(_output_dir(request), session.media_path)
    return _payload(entries, session.media_path)


@router.post("/api/glossary")
def save_glossary(
    payload: GlossaryRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """整表保存当前媒体的专名词表（原子落盘）。"""
    raw = [item.model_dump() for item in payload.entries]
    glossary_store.save_glossary(_output_dir(request), session.media_path, raw)
    saved = glossary_store.load_glossary(_output_dir(request), session.media_path)
    session.bump("glossary")
    note_actor_activity(request, session, f"更新专名词表（{len(saved)} 条）")
    return _payload(saved, session.media_path)
