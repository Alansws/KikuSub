"""翻译风格记忆库接口（对比三元组 / 词偏好 / 成片通过率 / 动态召回 / 蒸馏）。

与 `routes_lexicon.py` 同一套隔离口径：落盘 0600、导出只回「写到哪、几条」、
敏感模式额外记审计日志。区别是这里的正文**确实**要进提示词——它存在的唯一目的
就是被翻译通道读取，所以 `GET /api/style-memory` 会把样例回给本机 GUI，而导出口
仍然只落磁盘。

两条口径必须分开：

- `preview-match` 只做「这次会带哪几条 / 多少字符」的预览，**不消耗** `used_count`；
- `candidates` 把「AI 初译 vs 我的终稿」的差异算出来，交核对台收割抽屉展示，
  用户勾选后才 `POST /examples` 入库。
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import sensitive as sensitive_mode
from core import translation_style as style_store
from core.paths import OUTPUT_DIR
from core.textio import write_text_atomic

from .deps import get_session, note_actor_activity
from .security import require_token
from .sessions import Session

log = logging.getLogger(__name__)

router = APIRouter(tags=["style-memory"], dependencies=[Depends(require_token)])

EXPORT_FORMATS = ("json", "tsv", "md")
MAX_IMPORT_TEXT = 2_000_000


class ExamplesRequest(BaseModel):
    card: dict = Field(default_factory=dict)


class ExamplePinRequest(BaseModel):
    pinned: bool = True


class ImportRequest(BaseModel):
    text: str = Field(default="", max_length=MAX_IMPORT_TEXT)
    rows: list[dict] | None = None
    profile: str = Field(default="default", max_length=40)


class ProfileRequest(BaseModel):
    id: str = Field(default="", max_length=40)
    name: str = Field(default="", max_length=40)
    description: str = Field(default="", max_length=200)
    max_inject: int = Field(default=style_store.DEFAULT_MAX_TOTAL, ge=1, le=30)
    max_pinned: int = Field(default=style_store.DEFAULT_MAX_PINNED, ge=0, le=10)


class TermPrefRequest(BaseModel):
    id: str = Field(default="", max_length=64)
    profile: str = Field(default="default", max_length=40)
    jp: str = Field(min_length=1, max_length=80)
    prefer: str = Field(min_length=1, max_length=240)
    avoid: list[str] = Field(default_factory=list, max_length=8)


class CandidatesRequest(BaseModel):
    lang: str = Field(default="", max_length=20)
    max_items: int = Field(default=60, ge=1, le=200)


class PreviewRequest(BaseModel):
    profile: str = Field(default="", max_length=40)
    indices: list[int] = Field(default_factory=list, max_length=5000)
    from_index: int = Field(default=0, ge=0)
    to_index: int = Field(default=0, ge=0)
    max_total: int = Field(default=style_store.DEFAULT_MAX_TOTAL, ge=1, le=30)
    max_chars: int = Field(default=style_store.DEFAULT_MAX_CHARS, ge=200, le=8000)


class DistillRequest(BaseModel):
    profile: str = Field(default="", max_length=40)
    base_prompt: str = Field(default="", max_length=12000)


class MetricsRequest(BaseModel):
    media_key: str = Field(default="", max_length=80)
    media_name: str = Field(default="", max_length=160)
    profile: str = Field(default="default", max_length=40)
    total_cues: int = Field(ge=1, le=100000)
    ai_accepted_as_is: int = Field(default=0, ge=0, le=100000)


def _export_dir(request: Request) -> Path:
    return Path(getattr(request.app.state.config, "output_dir", OUTPUT_DIR)) / "exports"


def _derive(store: dict) -> dict:
    """给前端一份现成的聚合指标（复利看板只读这些数字）。"""
    examples = store.get("examples") or []
    metrics = store.get("film_metrics") or []
    recent = sorted(metrics, key=lambda row: -float(row.get("recorded_at") or 0))[:5]
    rates = [float(row.get("pass_rate") or 0.0) for row in recent]
    return {
        "examples": len(examples),
        "pinned": sum(1 for row in examples if row.get("pinned")),
        "term_prefs": len(store.get("term_prefs") or []),
        "profiles": len(store.get("profiles") or []),
        "films": len(metrics),
        "avg_pass_rate": round(sum(rates) / len(rates), 4) if rates else 0.0,
        "recent_pass_rates": [
            {
                "media_name": row.get("media_name") or row.get("media_key") or "",
                "pass_rate": float(row.get("pass_rate") or 0.0),
                "recorded_at": float(row.get("recorded_at") or 0.0),
            }
            for row in recent
        ],
    }


def _current_track(session: Session, lang: str):
    code = str(lang or "").strip()
    if code:
        return session.translations.get(code), code
    if "zh-Hans" in session.translations:
        return session.translations.get("zh-Hans"), "zh-Hans"
    if session.translations:
        first = sorted(session.translations.keys())[0]
        return session.translations.get(first), first
    return None, ""


# --------------------------------------------------------------------------- 读


@router.get("/api/style-memory")
def get_style_memory(session: Session = Depends(get_session)) -> dict:
    store = style_store.load_store()
    return {
        **store,
        "stats": _derive(store),
        "sensitive": session.mode == sensitive_mode.MODE_SENSITIVE,
        "redacted": False,
    }


@router.post("/api/style-memory/examples")
def save_example(
    payload: ExamplesRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """单条 upsert（同 `id` 或同内容不会变成两条）。"""
    raw = payload.card if isinstance(payload.card, dict) else {}
    try:
        store = style_store.upsert_example(raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    example_id = str(raw.get("id") or "").strip()
    saved = next(
        (
            row
            for row in store.get("examples") or []
            if (example_id and row["id"] == example_id)
            or (
                style_store.fold(row.get("jp")) == style_store.fold(raw.get("jp"))
                and style_store.fold(row.get("good_zh")) == style_store.fold(raw.get("good_zh"))
            )
        ),
        None,
    )
    log.info("style example upsert len=%d", len(str(raw.get("jp") or "")))
    note_actor_activity(request, session, "翻译风格库：收录 1 条对照", category="edit")
    return {"ok": True, "example": saved, "stats": _derive(store)}


@router.delete("/api/style-memory/examples/{example_id}")
def delete_example(
    example_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    store = style_store.delete_example(example_id)
    note_actor_activity(request, session, "翻译风格库：删除 1 条对照", category="edit")
    return {"ok": True, "deleted": example_id, "stats": _derive(store)}


@router.post("/api/style-memory/examples/{example_id}/pin")
def pin_example(
    example_id: str,
    payload: ExamplePinRequest,
    session: Session = Depends(get_session),
) -> dict:
    store = style_store.set_example_pinned(example_id, payload.pinned)
    return {"ok": True, "stats": _derive(store), "count": len(store.get("examples") or [])}


@router.post("/api/style-memory/import")
def import_examples(
    payload: ImportRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """批量导入：三列文本（原文；AI 译文；理想译文）或 JSON 行数组。"""
    if payload.rows is None and not payload.text.strip():
        raise HTTPException(status_code=422, detail="text 与 rows 至少给一个")
    try:
        result = style_store.import_triplets(
            payload.text, rows=payload.rows, profile=payload.profile
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    note_actor_activity(
        request,
        session,
        f"翻译风格库：批量导入（{result.get('imported', 0)} 条）",
        category="edit",
    )
    return {**result, "stats": _derive(style_store.load_store())}


@router.post("/api/style-memory/profiles")
def save_profile(payload: ProfileRequest, session: Session = Depends(get_session)) -> dict:
    store = style_store.upsert_profile(payload.model_dump())
    return {"ok": True, "profiles": store.get("profiles") or [], "stats": _derive(store)}


@router.delete("/api/style-memory/profiles/{profile_id}")
def delete_profile(
    profile_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    try:
        store = style_store.delete_profile(profile_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    note_actor_activity(request, session, "翻译风格库：删除一个分组", category="edit")
    return {"ok": True, "profiles": store.get("profiles") or [], "stats": _derive(store)}


@router.post("/api/style-memory/term-prefs")
def save_term_pref(payload: TermPrefRequest, session: Session = Depends(get_session)) -> dict:
    try:
        store = style_store.upsert_term_pref(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True, "term_prefs": store.get("term_prefs") or [], "stats": _derive(store)}


@router.delete("/api/style-memory/term-prefs/{pref_id}")
def delete_term_pref(pref_id: str, session: Session = Depends(get_session)) -> dict:
    store = style_store.delete_term_pref(pref_id)
    return {"ok": True, "term_prefs": store.get("term_prefs") or [], "stats": _derive(store)}


# --------------------------------------------------------------------------- 采集与召回


@router.get("/api/style-memory/candidates")
def get_candidates(
    lang: str = "",
    max_items: int = 60,
    session: Session = Depends(get_session),
) -> dict:
    """当前影片「AI 初译 vs 我的终稿」的差异候选 + 本片一次性通过率。"""
    track, code = _current_track(session, lang)
    if track is None:
        return {
            "lang": code,
            "candidates": [],
            "total": len(session.review_cues),
            "with_ai": 0,
            "accepted": 0,
            "edited": 0,
            "pass_rate": 0.0,
            "media_key": session.media_key,
            "media_name": Path(session.media_path).name if session.media_path else "",
        }
    result = style_store.extract_diff_candidates(
        session.review_cues,
        track.ai_initial,
        track.texts,
        style_store.load_store().get("examples") or [],
        max_items=max(1, min(200, int(max_items))),
    )
    return {
        **result,
        "lang": code,
        "media_key": session.media_key,
        "media_name": Path(session.media_path).name if session.media_path else "",
    }


@router.post("/api/style-memory/preview-match")
def preview_match(payload: PreviewRequest, session: Session = Depends(get_session)) -> dict:
    """预览「这一批会带哪几条校准示范」：不写盘、不推进 `used_count`。"""
    if payload.indices:
        chosen = [i for i in payload.indices if 0 <= i < len(session.review_cues)]
        texts = [session.review_cues[i].text for i in chosen]
    elif payload.from_index and payload.to_index:
        lo = max(0, payload.from_index - 1)
        hi = min(len(session.review_cues), payload.to_index)
        texts = [cue.text for cue in session.review_cues[lo:hi]]
    else:
        texts = [cue.text for cue in session.review_cues]
    selection = style_store.select_for_batch(
        texts,
        profile=payload.profile,
        max_total=payload.max_total,
        max_chars=payload.max_chars,
    )
    return {
        "preview": style_store.format_preview(selection),
        "block": style_store.format_style_block(selection),
    }


@router.post("/api/style-memory/distill-prompt")
def distill_prompt(payload: DistillRequest) -> dict:
    """生成「风格规则蒸馏」元提示词（复制给外部最强模型用）。"""
    store = style_store.load_store()
    pid = payload.profile or store.get("active_profile") or "default"
    examples = [row for row in store.get("examples") or [] if row.get("profile") in {pid, "default"}]
    prefs = [row for row in store.get("term_prefs") or [] if row.get("profile") in {pid, "default"}]
    profile_row = next((row for row in store["profiles"] if row["id"] == pid), None)
    prompt = style_store.build_distill_prompt(
        examples,
        base_prompt=payload.base_prompt,
        profile_name=(profile_row or {}).get("name", pid),
        term_prefs=prefs,
    )
    return {"prompt": prompt, "count": len(examples), "profile": pid}


@router.post("/api/style-memory/film-metrics")
def record_metrics(payload: MetricsRequest, session: Session = Depends(get_session)) -> dict:
    """记一部片的初译通过率（收割抽屉入库时一起写）。"""
    key = payload.media_key or session.media_key or ""
    if not key:
        raise HTTPException(status_code=409, detail="当前没有绑定影片，无法记录通过率")
    try:
        store = style_store.record_film_metrics(
            {
                "media_key": key,
                "media_name": payload.media_name
                or (Path(session.media_path).name if session.media_path else ""),
                "profile": payload.profile,
                "total_cues": payload.total_cues,
                "ai_accepted_as_is": payload.ai_accepted_as_is,
            }
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True, "stats": _derive(store)}


@router.get("/api/style-memory/export")
def export_style_memory(
    request: Request,
    format: str = "json",  # noqa: A002 - 查询参数名与方案口径一致
    out: str = "",
    session: Session = Depends(get_session),
) -> dict:
    """导出到文件；响应只回路径与条数（正文不回 HTTP 之外的通道）。"""
    fmt = str(format or "json").strip().lower()
    if fmt not in EXPORT_FORMATS:
        raise HTTPException(status_code=422, detail=f"不支持的导出格式：{format}")
    store = style_store.load_store()
    if out.strip():
        target = Path(out).expanduser()
        if not target.is_absolute():
            raise HTTPException(status_code=422, detail="out 必须是绝对路径")
    else:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = _export_dir(request) / f"translation-style-{stamp}.{fmt}"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(target, style_store.export_payload(store, fmt))
        style_store.chmod_private(target)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"导出失败：{exc}") from exc
    note_actor_activity(
        request,
        session,
        f"导出翻译风格库（{len(store.get('examples') or [])} 条）",
        category="export",
    )
    return {
        "path": str(target),
        "format": fmt,
        "count": len(store.get("examples") or []),
        "bytes": target.stat().st_size if target.exists() else 0,
    }


__all__ = ["router", "EXPORT_FORMATS"]
