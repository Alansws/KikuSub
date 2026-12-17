"""本机 AnkiConnect 推送接口（可选集成，不阻塞词库主流程）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core import anki_connect
from core import lexicon as lexicon_store

from .security import require_token

router = APIRouter(tags=["anki"], dependencies=[Depends(require_token)])


class AnkiStatusResponse(BaseModel):
    connected: bool
    version: int = 0
    decks: list[str] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)
    error: str = ""


class AnkiPushFailure(BaseModel):
    id: str = ""
    term: str = ""
    error: str = ""


class AnkiPushRequest(BaseModel):
    card_ids: list[str] = Field(default_factory=list, max_length=5000)
    all_cards: bool = False
    deck_name: str = Field(min_length=1, max_length=200)
    model_name: str = Field(default="Basic", max_length=200)
    url: str = Field(default=anki_connect.DEFAULT_ANKI_CONNECT_URL, max_length=300)
    allow_duplicate: bool = False


class AnkiPushResponse(BaseModel):
    ok: bool = True
    total: int = 0
    added: int = 0
    skipped: int = 0
    failed: list[AnkiPushFailure] = Field(default_factory=list)


@router.get("/api/anki/status", response_model=AnkiStatusResponse)
def anki_status(
    url: str = Query(default=anki_connect.DEFAULT_ANKI_CONNECT_URL, max_length=300),
) -> AnkiStatusResponse:
    """探测本机 AnkiConnect 是否在线，并返回可用牌组与模板。"""
    res = anki_connect.check_status(url=url)
    return AnkiStatusResponse(**res)


@router.post("/api/anki/push", response_model=AnkiPushResponse)
def anki_push(req: AnkiPushRequest) -> AnkiPushResponse:
    """将指定（或全部）个人词库卡片推送到本机 AnkiConnect。"""
    cards = lexicon_store.load_cards()
    if req.all_cards:
        targets = cards
    else:
        wanted = set(req.card_ids)
        targets = [c for c in cards if c.id in wanted]

    try:
        res = anki_connect.push_cards(
            targets,
            deck_name=req.deck_name,
            model_name=req.model_name,
            url=req.url,
            allow_duplicate=req.allow_duplicate,
        )
    except anki_connect.AnkiConnectUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except anki_connect.AnkiConnectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return AnkiPushResponse(**res)
