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
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from core import prompts as prompts_store
from core import style_distill_local as style_distill_local
from core import translation_style_mine as style_mine
from core import sensitive as sensitive_mode
from core import settings as settings_store
from core import translation_style as style_store
from core import translation_style_audit as style_audit
from core.paths import OUTPUT_DIR
from core.textio import write_text_atomic

from .collection_context import resolve_effective_style_profile, resolve_project_collection_id
from .ws_workspace import emit_workspace_event
from .deps import get_session, note_actor_activity, settings_path
from .security import require_token
from .sessions import Session

log = logging.getLogger(__name__)

router = APIRouter(tags=["style-memory"], dependencies=[Depends(require_token)])

EXPORT_FORMATS = ("json", "tsv", "md")
#: 关闭状态在请求里可能的三种写法（历史上有 `off` 与中文「关闭」两种）。
STYLE_OFF = "off"
MAX_IMPORT_TEXT = 2_000_000


class ExamplesRequest(BaseModel):
    card: dict = Field(default_factory=dict)


class ExamplePinRequest(BaseModel):
    pinned: bool = True


class ExamplePatchRequest(BaseModel):
    """局部更新单条风格样本。"""

    profile: str | None = Field(default=None, max_length=40)
    jp: str | None = Field(default=None, max_length=240)
    bad_zh: str | None = Field(default=None, max_length=240)
    good_zh: str | None = Field(default=None, max_length=240)
    reason: str | None = Field(default=None, max_length=400)
    terms: list[str] | None = None
    source: str | None = Field(default=None, max_length=120)
    pinned: bool | None = None


class ImportRequest(BaseModel):
    text: str = Field(default="", max_length=MAX_IMPORT_TEXT)
    rows: list[dict] | None = None
    profile: str = Field(default="default", max_length=40)


class ProfileRequest(BaseModel):
    id: str = Field(default="", max_length=40)
    name: str = Field(default="", max_length=40)
    description: str | None = Field(default=None, max_length=200)
    max_inject: int | None = Field(default=None, ge=1, le=30)
    max_pinned: int | None = Field(default=None, ge=0, le=10)
    banned_zh: list[str] | None = None
    forbid_mid_ellipsis: bool | None = None
    inherit_default: bool | None = None
    activate: bool = False


class ExampleBatchPatchRequest(BaseModel):
    items: list[dict] = Field(min_length=1, max_length=500)
    dry_run: bool = False
    label: str = Field(default="", max_length=120)


class LintItemsRequest(BaseModel):
    items: list[dict] = Field(default_factory=list)
    profile: str = Field(default="auto", max_length=40)
    max_cpl: int = Field(default=style_store.DEFAULT_MAX_CPL, ge=0, le=80)
    source: Literal["items", "track"] = "items"
    lang: str = Field(default="", max_length=20)
    from_index: int = Field(default=0, ge=0)
    to_index: int = Field(default=0, ge=0)


class ActiveProfileRequest(BaseModel):
    profile: str = Field(default="default", max_length=40)


class TermPrefRequest(BaseModel):
    id: str = Field(default="", max_length=64)
    profile: str = Field(default="default", max_length=40)
    jp: str = Field(min_length=1, max_length=80)
    prefer: str = Field(min_length=1, max_length=240)
    avoid: list[str] = Field(default_factory=list, max_length=8)


class TermPrefBatchRequest(BaseModel):
    items: list[dict] = Field(min_length=1, max_length=200)
    profile: str = Field(default="", max_length=40)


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
    #: 要迭代哪一版翻译模板（空串 = 当前选中的 translate 模板）。
    template_id: str = Field(default="", max_length=80)
    #: 是否把 `default`（通用默认）分组的样本一起打包。默认关：用户选哪个分组就只发哪个，
    #: 混进通用默认会让「只针对这一部片的语感」被稀释成平均口味（2026-12-14 改）。
    include_default: bool = False
    #: 是否附上作为 V1 基准的翻译提示词全文。默认开：不带 V1 的蒸馏只能凭空编一版。
    include_base_prompt: bool = True


class DistillLocalRequest(BaseModel):
    """本机直跑蒸馏：让本地模型给出可勾选回写的结构化草稿。"""

    profile: str = Field(default="", max_length=40)
    #: 最多打包多少条样本（再多本地小模型读不完）。
    max_items: int = Field(default=60, ge=5, le=200)


class MineRequest(BaseModel):
    """挖矿：`profile` 空串 = 全部分组（体检不该被分组挡住）。"""

    profile: str = Field(default="", max_length=40)


class BatchMoveRequest(BaseModel):
    """把若干条样本批量移到另一个分组（10 秒拆清 52 条的那种操作）。"""

    ids: list[str] = Field(default_factory=list, max_length=500)
    profile: str = Field(default="default", max_length=40)
    mode: Literal["move", "copy"] = "move"


class BatchIdsRequest(BaseModel):
    """批量删 / 批量置顶的入参（2026-12-14 / T4）。"""

    ids: list[str] = Field(default_factory=list, max_length=500)


class BatchPinRequest(BatchIdsRequest):
    pinned: bool = True


class DedupeRequest(BaseModel):
    profile: str = Field(default="", max_length=40)
    #: 要删的样本 id（前端展示聚类结果，用户勾中的才进来）。
    remove_ids: list[str] = Field(default_factory=list, max_length=500)


class MetricsRequest(BaseModel):
    media_key: str = Field(default="", max_length=80)
    media_name: str = Field(default="", max_length=160)
    profile: str = Field(default="default", max_length=40)
    total_cues: int = Field(ge=1, le=100000)
    ai_accepted_as_is: int = Field(default=0, ge=0, le=100000)


def _export_dir(request: Request) -> Path:
    return Path(getattr(request.app.state.config, "output_dir", OUTPUT_DIR)) / "exports"


def _history() -> dict:
    """撤销 / 重做状态（每个写接口都附带，前端按钮的禁用态只读它）。"""
    return style_store.history_state()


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


def _redact_stats(stats: dict) -> dict:
    """脱敏聚合统计：剥离 recent_pass_rates[].media_name。"""
    out = dict(stats or {})
    out["recent_pass_rates"] = [
        {"pass_rate": r.get("pass_rate"), "recorded_at": r.get("recorded_at")}
        for r in (out.get("recent_pass_rates") or [])
        if isinstance(r, dict)
    ]
    return out


def _redact_audit_report(report: dict) -> dict:
    """逐字段重建脱敏版风格体检报告（敏感模式零明文）。"""
    effective = report.get("effective_view")
    redacted_effective = None
    if isinstance(effective, dict):
        redacted_effective = {
            "profile": effective.get("profile", ""),
            "inherit_default": bool(effective.get("inherit_default", False)),
            "effective_forbid_mid_ellipsis": bool(
                effective.get("effective_forbid_mid_ellipsis", False)
            ),
            "counts": dict(effective.get("counts") or {}),
            "effective_term_pref_count": len(effective.get("effective_term_prefs") or []),
            "effective_banned_zh_count": len(effective.get("effective_banned_zh") or []),
        }
    return {
        "profile": report.get("profile", "all"),
        "summary": dict(report.get("summary") or {}),
        "integrity": dict(report.get("integrity") or {}),
        "orphan_examples": dict(report.get("orphan_examples") or {}),
        "low_info_examples": dict(report.get("low_info_examples") or {}),
        "pinned_quota": dict(report.get("pinned_quota") or {}),
        "dangling_profile_term_prefs": list(
            report.get("dangling_profile_term_prefs") or []
        ),
        "duplicate_clusters": [
            {
                "profile": c.get("profile", ""),
                "keep_id": c.get("keep_id", ""),
                "remove_ids": list(c.get("remove_ids") or []),
                "similarity": c.get("similarity", 0.0),
            }
            for c in (report.get("duplicate_clusters") or [])
            if isinstance(c, dict)
        ],
        "banned_pref_conflicts": [
            {
                "profile": c.get("profile", ""),
                "pref_id": c.get("pref_id", ""),
            }
            for c in (report.get("banned_pref_conflicts") or [])
            if isinstance(c, dict)
        ],
        "duplicate_term_pref_groups": [
            {
                "profile": g.get("profile", ""),
                "effective_pref_id": g.get("effective_pref_id", ""),
                "shadowed_ids": list(g.get("shadowed_ids") or []),
            }
            for g in (report.get("duplicate_term_pref_groups") or [])
            if isinstance(g, dict)
        ],
        "cross_profile_term_overrides": [
            {
                "profile": o.get("profile", ""),
                "pref_id": o.get("pref_id", ""),
                "default_pref_id": o.get("default_pref_id", ""),
                "inherit_default": bool(o.get("inherit_default", False)),
            }
            for o in (report.get("cross_profile_term_overrides") or [])
            if isinstance(o, dict)
        ],
        "effective_view": redacted_effective,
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


def _scoped_examples(store: dict, profile: str) -> list[dict]:
    """按分组取样本（2026-12-14 / T2）。

    `profile` 为空 = 全部分组（「体检 / 挖矿」本来就不该被分组挡住）；
    非空时走 `profiles_in_scope()`——**不再硬编码 `{profile, "default"}`**，
    否则「新建分组里只有 3 条」也会被通用默认那几十条稀释成一份平均口味。
    """
    pid = str(profile or "").strip()
    rows = list(store.get("examples") or [])
    if not pid:
        return rows
    scope = style_store.profiles_in_scope(store, pid)
    return [row for row in rows if row.get("profile") in scope]


# --------------------------------------------------------------------------- 读


@router.get("/api/style-memory")
def get_style_memory(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    store = style_store.load_store()
    valid_ids = {
        str(row.get("id") or "")
        for row in (store.get("profiles") or [])
        if isinstance(row, dict) and row.get("id")
    }
    cid = resolve_project_collection_id(request, session)
    project_bound_profile = ""
    project_bound_collection_name = ""
    if cid:
        creg = getattr(request.app.state, "collection_registry", None)
        col = creg.get(cid) if creg is not None else None
        if col is not None and col.style_profile_id and col.style_profile_id in valid_ids:
            project_bound_profile = col.style_profile_id
            project_bound_collection_name = col.name or ""
    return {
        **store,
        "stats": _derive(store),
        "history": _history(),
        "sensitive": session.mode == sensitive_mode.MODE_SENSITIVE,
        "redacted": False,
        "project_bound_profile": project_bound_profile,
        "project_bound_collection_name": project_bound_collection_name,
    }


@router.post("/api/style-memory/examples")
def save_example(
    payload: ExamplesRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """单条 upsert（同 `id` 或同内容不会变成两条）。

    2026-12-11（W2-1）：直接返回 `upsert_example_with_item()` 给出的那一行 +
    `action`。旧实现写完之后按 `fold(jp) + fold(good_zh)` 再反查一次，而 `fold()`
    不折叠连续空白（`_clip()` 折叠），于是「原文里带双空格 / Tab / 换行」的输入
    永远反查不到，接口回 `example: null`，前端静默失败——用户连点四次，磁盘上
    留下 4 条重复变体。
    """
    raw = payload.card if isinstance(payload.card, dict) else {}
    try:
        store, saved, action = style_store.upsert_example_with_item(raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    log.info("style example upsert len=%d action=%s", len(str(raw.get("jp") or "")), action)
    note_actor_activity(request, session, "翻译风格库：收录 1 条对照", category="edit")
    return {
        "ok": True,
        "action": action,
        "example": saved or None,
        "stats": _derive(store),
        "history": _history(),
    }


@router.get("/api/style-memory/audit")
def get_style_audit(
    profile: str = Query(default="", max_length=40),
    session: Session = Depends(get_session),
) -> dict:
    """只读风格库体检报告与分组生效视图。"""
    try:
        report = style_audit.audit_style_store(style_store.load_store(), profile=profile)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if _is_sensitive(session):
        return {
            "ok": True,
            **_redact_audit_report(report),
            "sensitive": True,
            "redacted": True,
        }
    return {
        "ok": True,
        **report,
        "sensitive": False,
        "redacted": False,
    }


@router.post("/api/style-memory/examples/batch-patch")
def batch_patch_examples(
    payload: ExampleBatchPatchRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """批量原子更新风格样本（支持 dry_run 预检）。"""
    try:
        result = style_audit.patch_examples_batch(
            payload.items,
            dry_run=payload.dry_run,
            label=payload.label,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"未找到风格样本：{exc.args[0]}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    store = result.pop("store", None) or style_store.load_store()
    updated = int(result.get("updated") or 0)
    if not payload.dry_run and updated > 0:
        note_actor_activity(
            request,
            session,
            f"翻译风格库：批量更新 {updated} 条对照",
            category="edit",
        )
    stats = _derive(store)
    if _is_sensitive(session):
        return {
            "ok": True,
            "dry_run": bool(result.get("dry_run")),
            "updated": updated,
            "unchanged": int(result.get("unchanged") or 0),
            "ids": list(result.get("ids") or []),
            "results": [
                {
                    "id": r.get("id", ""),
                    "changed_fields": list(r.get("changed_fields") or []),
                    "updated": bool(r.get("updated")),
                }
                for r in (result.get("results") or [])
            ],
            "stats": _redact_stats(stats),
            "history": _history(),
            "mode": sensitive_mode.MODE_SENSITIVE,
            "redacted": True,
        }
    return {
        "ok": True,
        "dry_run": bool(result.get("dry_run")),
        "updated": updated,
        "unchanged": int(result.get("unchanged") or 0),
        "ids": list(result.get("ids") or []),
        "results": list(result.get("results") or []),
        "stats": stats,
        "history": _history(),
    }


@router.patch("/api/style-memory/examples/{example_id}")
def patch_example(
    example_id: str,
    payload: ExamplePatchRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """原地局部修改单条风格样本。"""
    patch = payload.model_dump(include=payload.model_fields_set)
    try:
        store, updated = style_store.patch_example(example_id, patch)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"未找到风格样本：{example_id}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    note_actor_activity(request, session, "翻译风格库：更新 1 条对照", category="edit")
    return {"ok": True, "example": updated, "stats": _derive(store), "history": _history()}


@router.delete("/api/style-memory/examples/{example_id}")
def delete_example(
    example_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    store = style_store.delete_example(example_id)
    note_actor_activity(request, session, "翻译风格库：删除 1 条对照", category="edit")
    return {"ok": True, "deleted": example_id, "stats": _derive(store), "history": _history()}


@router.post("/api/style-memory/examples/{example_id}/pin")
def pin_example(
    example_id: str,
    payload: ExamplePinRequest,
    session: Session = Depends(get_session),
) -> dict:
    store = style_store.set_example_pinned(example_id, payload.pinned)
    return {
        "ok": True,
        "stats": _derive(store),
        "count": len(store.get("examples") or []),
        "history": _history(),
    }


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
    return {**result, "stats": _derive(style_store.load_store()), "history": _history()}


def _find_profile(store: dict, payload: ProfileRequest) -> dict:
    """`upsert_profile()` 之后回查「刚才落库的那一条」。

    优先级：显式 `id` → 折叠同名 → 列表末条。前两条覆盖了「新建（后端可能幂等复用了
    同名分组的 id）」与「改名」两种情形；末条只是兜底，不该出现在正常路径上。
    """
    profiles = store.get("profiles") or []
    pid = (payload.id or "").strip()
    if pid:
        hit = next((row for row in profiles if row.get("id") == pid), None)
        if hit:
            return hit
    folded = style_store.fold(payload.name)
    if folded:
        hit = next((row for row in profiles if style_store.fold(row.get("name")) == folded), None)
        if hit:
            return hit
    return profiles[-1] if profiles else {}


@router.post("/api/style-memory/profiles")
def save_profile(payload: ProfileRequest, session: Session = Depends(get_session)) -> dict:
    store = style_store.upsert_profile(payload.model_dump(exclude_none=True), activate=payload.activate)
    # `profile` 回传实际落库的那一条：前端靠它拿到 id（同名分组被幂等复用时尤其重要，
    # 老前端取 `profiles[length-1]` 会指到一个不是刚建的分组上）。
    saved = _find_profile(store, payload)
    return {
        "ok": True,
        "profiles": store.get("profiles") or [],
        "stats": _derive(store),
        "profile": saved,
        "active_profile": store.get("active_profile", "default"),
        "history": _history(),
    }


@router.post("/api/style-memory/lint")
def lint_style_items(
    payload: LintItemsRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    extra: dict = {}
    if payload.source == "items":
        if payload.lang.strip() or payload.from_index or payload.to_index:
            raise HTTPException(
                status_code=422,
                detail="source=items 模式下不支持 lang / from_index / to_index",
            )
        items = payload.items
    else:
        if payload.items:
            raise HTTPException(
                status_code=422,
                detail="source=track 模式下请勿同时传入 items",
            )
        if (payload.from_index == 0) != (payload.to_index == 0):
            raise HTTPException(
                status_code=422,
                detail="from_index 与 to_index 必须同时提供（1-based 闭区间）",
            )
        track, code = _current_track(session, payload.lang)
        if track is None or not session.review_cues:
            raise HTTPException(status_code=409, detail="当前工程没有可体检的译文轨")
        total = len(session.review_cues)
        if payload.from_index or payload.to_index:
            if not (1 <= payload.from_index <= payload.to_index <= total):
                raise HTTPException(
                    status_code=422,
                    detail=f"区间越界：要求 1 <= from_index <= to_index <= {total}",
                )
            lo, hi = payload.from_index, payload.to_index
        else:
            lo, hi = 1, total
        items = [
            {
                "i": idx + 1,
                "before": session.review_cues[idx].text,
                "after": track.texts[idx] if idx < len(track.texts) else "",
            }
            for idx in range(lo - 1, hi)
        ]
        extra = {"lang": code, "cue_count": len(items)}

    effective_profile = resolve_effective_style_profile(
        request, session, payload.profile, empty_means_off=False
    )
    result = style_store.lint_translation_items(
        items,
        profile=effective_profile or "off",
        max_cpl=payload.max_cpl,
    )
    if extra:
        result.update(extra)
    if _is_sensitive(session):
        result["warnings"] = [
            {"i": w.get("i"), "kind": w.get("kind")}
            for w in (result.get("warnings") or [])
        ]
        result["redacted"] = True
    return result


@router.put("/api/style-memory/active-profile")
def set_active_profile(payload: ActiveProfileRequest) -> dict:
    try:
        store = style_store.set_active_profile(payload.profile)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True, "active_profile": store.get("active_profile", "default")}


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
    pid = str(profile_id or "").strip()[:40]
    creg = getattr(request.app.state, "collection_registry", None)
    if creg is not None and pid:
        try:
            unbound = creg.clear_style_profile(pid)
            for cid in unbound:
                emit_workspace_event(
                    request.app,
                    {
                        "type": "assets_changed",
                        "domain": "collections",
                        "collection_id": cid,
                        "ts": time.time(),
                    },
                )
        except Exception as exc:  # noqa: BLE001 - 解绑通知失败不阻断删除
            log.debug("删除风格分组后解绑作品集失败 | profile=%s | %s", pid, exc)
    note_actor_activity(request, session, "翻译风格库：删除一个分组", category="edit")
    return {
        "ok": True,
        "profiles": store.get("profiles") or [],
        "stats": _derive(store),
        "history": _history(),
    }


@router.post("/api/style-memory/term-prefs")
def save_term_pref(payload: TermPrefRequest, session: Session = Depends(get_session)) -> dict:
    try:
        store, saved_pref = style_store.upsert_term_pref_with_item(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "ok": True,
        "item": saved_pref,
        "term_prefs": store.get("term_prefs") or [],
        "stats": _derive(store),
        "history": _history(),
    }


@router.post("/api/style-memory/term-prefs/batch")
def save_term_prefs_batch(
    payload: TermPrefBatchRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    try:
        store, saved_items, skipped = style_store.upsert_term_prefs_batch(
            payload.items, profile=payload.profile
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    note_actor_activity(
        request,
        session,
        f"翻译风格库：批量保存术语偏好（{len(saved_items)} 条）",
        category="edit",
    )
    return {
        "ok": True,
        "imported": len(saved_items),
        "skipped": skipped,
        "items": saved_items,
        "stats": _derive(store),
        "history": _history(),
    }


@router.delete("/api/style-memory/term-prefs/{pref_id}")
def delete_term_pref(pref_id: str, session: Session = Depends(get_session)) -> dict:
    store = style_store.delete_term_pref(pref_id)
    return {
        "ok": True,
        "term_prefs": store.get("term_prefs") or [],
        "stats": _derive(store),
        "history": _history(),
    }


# --------------------------------------------------------------------------- 采集与召回


@router.get("/api/style-memory/candidates")
def get_candidates(
    request: Request,
    lang: str = "",
    max_items: int = 0,
    profile: str = "",
    session: Session = Depends(get_session),
) -> dict:
    """当前影片「AI 初译 vs 我的终稿」的差异候选 + 本片一次性通过率。

    2026-12-14（T2/T3）两处口径：

    - `profile`：只按**目标分组**（空则当前分组）的已有样本去重。旧实现拿全库
      所有分组去重，于是在新建分组里收割与 `default` 相同的一句会被当成「已入库」
      直接消失（用户看到 0 条候选，以为收割坏了）；
    - `max_items`：`0` = 不截断（收割抽屉要本片**全部**差异句）。
    """
    track, code = _current_track(session, lang)
    if track is None:
        return {
            "lang": code,
            "candidates": [],
            "total": len(session.review_cues),
            "with_ai": 0,
            "accepted": 0,
            "edited": 0,
            "skipped_source_changed": 0,
            "pass_rate": 0.0,
            "media_key": session.media_key,
            "media_name": Path(session.media_path).name if session.media_path else "",
        }
    store = style_store.load_store()
    pid = resolve_effective_style_profile(
        request, session, profile, empty_means_off=False
    ) or "default"
    scope = style_store.profiles_in_scope(store, pid)
    known = [row for row in store.get("examples") or [] if row.get("profile") in scope]
    result = style_store.extract_diff_candidates(
        session.review_cues,
        track.ai_initial,
        track.texts,
        known,
        ai_initial_bases=track.ai_initial_base,
        max_items=max(0, min(2000, int(max_items or 0))),
    )
    return {
        **result,
        "lang": code,
        "profile": pid,
        "media_key": session.media_key,
        "media_name": Path(session.media_path).name if session.media_path else "",
    }


@router.post("/api/style-memory/preview-match")
def preview_match(
    payload: PreviewRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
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
    effective_profile = resolve_effective_style_profile(
        request, session, payload.profile, empty_means_off=False
    ) or "default"
    selection = style_store.select_for_batch(
        texts,
        profile=effective_profile,
        max_total=payload.max_total,
        max_chars=payload.max_chars,
    )
    return {
        "preview": style_store.format_preview(selection),
        "block": style_store.format_style_block(selection),
    }


@router.post("/api/style-memory/distill-prompt")
def distill_prompt(
    payload: DistillRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """生成「风格规则蒸馏」元提示词（复制给外部最强模型用）。

    2026-12-13 修 S-B4 第二半：`base_prompt` 为空时**自动带上当前选中的翻译模板**。
    旧实现要用户自己把模板正文粘进来，而蒸馏的全部价值就是「在我这版提示词上改写」；
    不带 V1 时模型只能凭空编一版，导回去反而把人自己的模板覆盖掉。

    2026-12-14 三处收紧（见 docs/2026-12-14-…-风格库分组与蒸馏闭环）：

    1. **分组不再无条件混入 `default`**：老实现恒定 `{pid, "default"}`，用户想只打包
       当前分组做不到。现在只有 `pid == "default"` 或显式 `include_default` 才合并；
    2. **全量打包**：`build_distill_prompt(..., max_items=None)`，样本 / 词偏好 / 基准模板
       都不再静默截断（截在 `{{SRT}}` 之前会让外部模型交回一份没有占位符的模板）；
    3. 返回 `term_pref_count` / `template_id` / `template_name` / `profile_name`，
       前端才能显示「打包了几条、以哪一版为基准」并做占位符校验。
    """
    store = style_store.load_store()
    pid = resolve_effective_style_profile(
        request, session, payload.profile, empty_means_off=False
    ) or "default"
    # `default` 就是通用分组本身；其余分组只有显式要求时才把通用样本一起带上。
    wanted = {pid} if pid == "default" else ({pid, "default"} if payload.include_default else {pid})
    examples = [row for row in store.get("examples") or [] if row.get("profile") in wanted]
    prefs = style_store.resolve_scoped_term_prefs(
        store,
        pid,
        include_default=payload.include_default,
    )
    profile_row = next((row for row in store["profiles"] if row["id"] == pid), None)
    base_prompt = payload.base_prompt.strip()
    template_name = ""
    template_id = ""
    if payload.include_base_prompt:
        if not base_prompt:
            template = _translate_template(request, payload.template_id)
            base_prompt = str(template.get("content") or "").strip()
            template_name = str(template.get("name") or "")
            template_id = str(template.get("id") or "")
        else:
            # 用户自己粘了 V1 正文：仍然报出「当前选中的是哪一版」，回写时才选得中它。
            template = _translate_template(request, payload.template_id)
            template_name = str(template.get("name") or "")
            template_id = str(template.get("id") or "")
    else:
        base_prompt = ""
    prompt = style_store.build_distill_prompt(
        examples,
        base_prompt=base_prompt,
        profile_name=(profile_row or {}).get("name", pid),
        term_prefs=prefs,
        max_items=None,
    )
    return {
        "prompt": prompt,
        "count": len(examples),
        "profile": pid,
        "profile_name": str((profile_row or {}).get("name") or pid),
        "term_pref_count": len(prefs),
        "base_prompt_used": bool(base_prompt),
        "template_id": template_id,
        "template_name": template_name,
    }


def _insert_style_block(prompt: str, block: str) -> str:
    """将风格块写入提示词：优先替换占位符，其次插在待译 SRT 边界之前，最后回退末尾。"""
    if "{{STYLE_EXAMPLES}}" in prompt:
        return prompt.replace("{{STYLE_EXAMPLES}}", block)
    for marker in ("\n内容如下：", "\n【待译字幕】", "\n待译字幕："):
        idx = prompt.find(marker)
        if idx >= 0:
            return prompt[:idx].rstrip() + "\n\n" + block + "\n" + prompt[idx:]
    return prompt.rstrip() + "\n\n" + block


def append_style_to_prompt_ex(
    prompt: str, texts: list[str], style_profile: str
) -> tuple[str, int, str]:
    """把风格块拼进提示词并记账：返回 ``(提示词, 示例条数, 解析后的分组 ID)``。"""
    block, selection = style_block_for(texts, style_profile)
    resolved = str((selection or {}).get("profile") or "")
    if not block:
        return prompt, 0, resolved
    prompt = _insert_style_block(prompt, block)
    bump_style_used(selection)
    return prompt, len(selection.get("examples") or []), resolved


def append_style_to_prompt(prompt: str, texts: list[str], style_profile: str) -> tuple[str, int]:
    """把风格块拼进提示词并记账：返回 ``(提示词, 本次带的示例条数)``。

    翻译出口的两条通道（自动 API / 手动复制）必须**只差在怎么把 prompt 送出去**，
    拼装与记账一分都不能漂开，所以整段收在这里：
    `{{STYLE_EXAMPLES}}` 占位符存在时替换，其次插在待译 SRT 边界之前，否则追加在末尾。
    """
    prompt, count, _resolved = append_style_to_prompt_ex(prompt, texts, style_profile)
    return prompt, count


def _is_sensitive(session: Session) -> bool:
    """当前会话是不是「敏感片源」模式（与 `routes_lexicon` 同一条判定）。"""
    return session.mode == sensitive_mode.MODE_SENSITIVE


def style_block_for(
    texts: list[str],
    style_profile: str,
    *,
    path: str | None = None,
) -> tuple[str, dict]:
    """按一批台词挑风格示范并渲染成提示词块：``(块, selection)``。

    翻译出口有两条通道（自动 API / 手动复制提示词）都要用同一份规则，
    所以实现只能有一处：`routes_ai` 只调这一个函数。
    `style_profile` 为空 / `off` / `关闭` 时返回空块（关闭态）；
    为 `auto` 时自动解析 `store.active_profile`（为空回退 `"default"`）。
    """
    profile = str(style_profile or "").strip()
    if profile in {"", STYLE_OFF, "关闭"}:
        return "", {"examples": [], "term_prefs": [], "profile": ""}
    if profile.lower() == "auto":
        store = style_store.load_store(path)
        profile = str(store.get("active_profile") or "default").strip() or "default"
    selection = style_store.select_for_batch(texts, profile=profile, path=path)
    selection.setdefault("profile", profile)
    return style_store.format_style_block(selection), selection


def bump_style_used(selection: dict) -> None:
    """把这次真发出去的风格示例记一次命中（失败不影响主线）。

    「复制提示词」与自动通道共用同一份记账口径；重复点复制会重复计数，
    这是有意的——它确实又用了一次这些示范。
    """
    ids = [
        str(row.get("id") or "")
        for row in (selection or {}).get("examples") or []
        if row.get("id")
    ]
    if not ids:
        return
    try:
        style_store.bump_used(ids)
    except OSError as exc:  # pragma: no cover - 写盘失败只降级
        log.warning("推进风格样本命中次数失败：%s", exc)


@router.post("/api/style-memory/distill-local")
def distill_local(
    payload: DistillLocalRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """本机直跑蒸馏 → 可勾选回写的 `term_prefs` / `rules` 草稿（**不落盘**）。

    走 `core.style_distill_local`，闸门与 `lexicon_autofill` 同一条：sensitive
    模式在发请求**之前**拒绝非回环地址（`remote_blocked`）。
    """
    store = style_store.load_store()
    profile = str(payload.profile or "").strip()
    examples = _scoped_examples(store, profile)
    settings = settings_store.load_settings(settings_path(request))
    api_key = (request.headers.get("x-ai-key") or "").strip()
    try:
        result = style_distill_local.distill_local(
            examples,
            settings=settings,
            sensitive=_is_sensitive(session),
            api_key=api_key,
        )
    except style_distill_local.AutofillError as exc:
        log.info("style distill-local %s", exc.code)
        raise HTTPException(
            status_code=422, detail={"code": exc.code, "message": exc.message}
        ) from exc
    note_actor_activity(request, session, "本机蒸馏风格规则", category="edit")
    return {"ok": True, **result, "saved": False, "sensitive": _is_sensitive(session)}


def _translate_template(request: Request, template_id: str) -> dict:
    """取当前选中的翻译模板（`template_id` 优先，否则用「当前选中」那一版）。

    模板是用户自己的提示词资产，这里只读正文，绝不改它。
    """
    from .deps import settings_path

    try:
        library = prompts_store.load_library(settings_path=settings_path(request))
        row = prompts_store.find_template(
            library,
            template_id or None,
            category=prompts_store.CATEGORY_TRANSLATE,
        )
    except Exception:  # noqa: BLE001 - 模板读取失败不该挡住蒸馏
        return {}
    if not row:
        return {}
    return {
        "id": str(row.get("id") or ""),
        "name": str(row.get("name") or ""),
        # 模板正文的字段名是 `content`（`core/prompts.py::_normalize_template`）。
        "content": str(row.get("content") or ""),
    }


@router.post("/api/style-memory/mine")
def mine_suggestions(payload: MineRequest) -> dict:
    """0-token 挖矿：词偏好建议 + 标点规律 + 近重复组 + 置顶推荐。

    只**建议**，一条都不落库：`requires_review` 恒为 true，用户点采纳才走
    `/term-prefs` 或 `/examples/{id}/pin`。自动写进去会污染每一次翻译的召回。
    """
    store = style_store.load_store()
    profile = str(payload.profile or "").strip()
    examples = _scoped_examples(store, profile)
    punctuation = style_mine.mine_punctuation(examples)
    return {
        "term_prefs": style_mine.mine_term_prefs(examples),
        "punctuation": punctuation,
        "punctuation_rule": style_mine.punctuation_rule_text(punctuation),
        "duplicates": style_mine.cluster_duplicates(examples),
        "suggested_pins": style_mine.recommend_pins(examples),
        "profile": profile or "all",
        "requires_review": True,
    }


@router.post("/api/style-memory/batch-move")
def batch_move(
    payload: BatchMoveRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """把多条样本批量移到指定分组（按来源影片筛出 22 条、10 秒归到「ASMR 舔耳」）。"""
    store = style_store.load_store()
    known = {row["id"] for row in store.get("profiles") or []}
    target = str(payload.profile or "").strip() or "default"
    if target not in known:
        raise HTTPException(status_code=422, detail=f"没有这个分组：{target}")
    wanted = {str(item).strip() for item in payload.ids if str(item).strip()}
    if not wanted:
        raise HTTPException(status_code=422, detail="没有选中任何样本")
    if payload.mode == "copy":
        store, st = style_store.copy_items_with_stats(wanted, target)
        copied = int(st["copied"])
        skipped = int(st["skipped"])
        note_actor_activity(
            request, session, f"风格条目批量复制到分组（{copied} 条）", category="edit"
        )
        return {
            "ok": True,
            "mode": "copy",
            "moved": 0,
            "copied": copied,
            "skipped": skipped,
            "moved_examples": 0,
            "moved_term_prefs": 0,
            "copied_examples": int(st["copied_examples"]),
            "copied_term_prefs": int(st["copied_term_prefs"]),
            "skipped_examples": int(st["skipped_examples"]),
            "skipped_term_prefs": int(st["skipped_term_prefs"]),
            "profile": target,
            "stats": _derive(store),
            "history": _history(),
        }
    store, st = style_store.move_items_with_stats(wanted, target)
    moved = int(st["moved"])
    skipped = int(st["skipped"])
    note_actor_activity(
        request, session, f"风格条目批量移入分组（{moved} 条）", category="edit"
    )
    return {
        "ok": True,
        "mode": "move",
        "moved": moved,
        "copied": 0,
        "skipped": skipped,
        "moved_examples": int(st["moved_examples"]),
        "moved_term_prefs": int(st["moved_term_prefs"]),
        "copied_examples": 0,
        "copied_term_prefs": 0,
        "skipped_examples": int(st["skipped_examples"]),
        "skipped_term_prefs": int(st["skipped_term_prefs"]),
        "profile": target,
        "stats": _derive(store),
        "history": _history(),
    }


@router.post("/api/style-memory/batch-delete")
def batch_delete(
    payload: BatchIdsRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """一次删除多条样本（一步撤销，前端批量条只发一次请求）。"""
    wanted = {str(item).strip() for item in payload.ids if str(item).strip()}
    if not wanted:
        raise HTTPException(status_code=422, detail="没有选中任何样本")
    store = style_store.delete_examples(wanted)
    note_actor_activity(
        request, session, f"翻译风格库：批量删除 {len(wanted)} 条样本", category="edit"
    )
    return {
        "ok": True,
        "deleted": len(wanted),
        "stats": _derive(store),
        "history": _history(),
    }


@router.post("/api/style-memory/batch-pin")
def batch_pin(
    payload: BatchPinRequest,
    session: Session = Depends(get_session),
) -> dict:
    """一次置顶 / 取消置顶多条样本（同样一步撤销）。"""
    wanted = {str(item).strip() for item in payload.ids if str(item).strip()}
    if not wanted:
        raise HTTPException(status_code=422, detail="没有选中任何样本")
    store = style_store.set_examples_pinned(wanted, payload.pinned)
    return {
        "ok": True,
        "pinned": bool(payload.pinned),
        "count": len(wanted),
        "stats": _derive(store),
        "history": _history(),
    }


# --------------------------------------------------------------------------- 撤销 / 重做


def _store_payload(store: dict, session: Session) -> dict:
    """整份 store + 统计 + 敏感态（撤销 / 重做要一次性替换前端全部状态）。"""
    return {
        **store,
        "stats": _derive(store),
        "history": _history(),
        "sensitive": session.mode == sensitive_mode.MODE_SENSITIVE,
        "redacted": False,
    }


@router.post("/api/style-memory/undo")
def undo_style_memory(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """撤销上一步风格库写操作；空栈返回 409（前端据此提示「没有可撤销的操作」）。"""
    result = style_store.undo_store()
    if result is None:
        raise HTTPException(status_code=409, detail="没有可撤销的操作")
    note_actor_activity(
        request, session, f"翻译风格库：撤销「{result['label'] or '上一次操作'}」", category="edit"
    )
    return {**_store_payload(result["store"], session), "undone": result["label"]}


@router.post("/api/style-memory/redo")
def redo_style_memory(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """重做下一步风格库写操作；空栈返回 409。"""
    result = style_store.redo_store()
    if result is None:
        raise HTTPException(status_code=409, detail="没有可重做的操作")
    note_actor_activity(
        request, session, f"翻译风格库：重做「{result['label'] or '下一步操作'}」", category="edit"
    )
    return {**_store_payload(result["store"], session), "redone": result["label"]}


@router.post("/api/style-memory/dedupe")
def dedupe(payload: DedupeRequest, request: Request, session: Session = Depends(get_session)) -> dict:
    """删掉用户勾中的近重复变体（保留他选的「留哪条」由前端决定，这里只执行）。"""
    store = style_store.load_store()
    allowed = {str(row.get("id") or "") for row in _scoped_examples(store, payload.profile)}
    doomed = [str(item).strip() for item in payload.remove_ids if str(item).strip()]
    unknown = [item for item in doomed if item not in allowed]
    if unknown:
        raise HTTPException(status_code=422, detail=f"这些样本不在范围内：{unknown[:5]}")
    # 一次写盘 = 一步撤销（旧实现逐条 delete_example，删 12 条就留 12 步历史）。
    store = style_store.delete_examples(doomed)
    note_actor_activity(request, session, f"清理风格近重复（{len(doomed)} 条）", category="edit")
    return {
        "ok": True,
        "deleted": len(doomed),
        "stats": _derive(store),
        "history": _history(),
    }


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
