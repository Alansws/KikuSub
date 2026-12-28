"""项目级专名词表 v2 接口：实体卡读写、作用域切换、发现 / 巡检 / 批量替换。

与 `routes_lexicon.py` 是同构的两套东西，口径完全不同（别合并）：

- ``glossary`` 是「**本片 / 本系列**专名必须严格统一」——按媒体父目录共享、上限 200、
  三条通道（ASR / 原文轨 / 译文轨）各自投影；
- ``lexicon`` 是「用户的**语言知识**」——全局、可跨所有作品复利。

2026-12-13（Q1）之前这里只有 `GET/POST /api/glossary` 的扁平 `src → dst`，既有
「1 对 1 强迫重复录入」也有「与核对台/ASR 彻底断联」。v2 的接口面：

| 端点 | 作用 |
| --- | --- |
| ``GET /api/glossary`` | 读当前作用域的词表（v2 实体卡；`legacy_entries` 兼容旧消费方） |
| ``POST /api/glossary`` | 整表保存（收 v2 `entities`，也收 v1 `entries`） |
| ``POST /api/glossary/discover`` | 冷启动「本片有哪几个角色」，纯本地 0 token |
| ``POST /api/glossary/scan`` | 全片巡检：确定命中 + 待审队列 |
| ``POST /api/glossary/apply`` | 批量替换：**一步历史**写回原文与译文 |
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import ai_client
from core import asset_snapshots
from core import glossary as glossary_store
from core import glossary_extract
from core import glossary_scan
from core import paths as core_paths
from core.subtitles import SubtitleCue

from .collection_context import resolve_project_collection_id
from .deps import get_session, note_actor_activity
from .payloads import _output_dir, _snapshot, ai_settings
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["glossary"], dependencies=[Depends(require_token)])


class GlossaryEntityPayload(BaseModel):
    """一张实体卡。``id`` 留空时由内核生成（前端新建实体就是留空）。"""

    id: str = Field(default="", max_length=40)
    kind: str = Field(default="person", max_length=16)
    canonical: str = Field(default="", max_length=glossary_store.MAX_TERM)
    reading: str = Field(default="", max_length=glossary_store.MAX_READING)
    target: str = Field(default="", max_length=glossary_store.MAX_TERM)
    aliases: list[str] = Field(default_factory=list, max_length=glossary_store.MAX_ALIASES)
    note: str = Field(default="", max_length=glossary_store.MAX_NOTE)
    asr_hint: bool = True
    conflict_candidates: list[str] = Field(default_factory=list, max_length=glossary_store.MAX_ALIASES)


class GlossaryEntryPayload(BaseModel):
    """v1 兼容条目（CLI 与老前端仍在传这个形状）。"""

    src: str = Field(default="", max_length=glossary_store.MAX_TERM)
    dst: str = Field(default="", max_length=glossary_store.MAX_TERM)
    note: str = Field(default="", max_length=glossary_store.MAX_NOTE)


class GlossaryRequest(BaseModel):
    entities: list[GlossaryEntityPayload] = Field(
        default_factory=list,
        max_length=glossary_store.MAX_ENTRIES,
    )
    entries: list[GlossaryEntryPayload] = Field(
        default_factory=list,
        max_length=glossary_store.MAX_ENTRIES,
    )
    scope: str = Field(default="", max_length=16)


class GlossaryDiscoverRequest(BaseModel):
    """冷启动发现：不传任何先验人名。"""

    limit: int = Field(default=40, ge=1, le=200)
    repeat: int = Field(default=2, ge=1, le=20)


class GlossaryScanRequest(BaseModel):
    """全片巡检：``entity_ids`` 留空表示当前词表里全部实体。"""

    entity_ids: list[str] = Field(default_factory=list, max_length=glossary_store.MAX_ENTRIES)
    threshold: float = Field(default=glossary_scan.SIMILARITY_THRESHOLD, ge=0.3, le=1.0)


class GlossaryApplyRequest(BaseModel):
    """批量替换：``cue_indices`` / ``entity_ids`` 留空表示「全片 × 全词表」。"""

    entity_ids: list[str] = Field(default_factory=list, max_length=glossary_store.MAX_ENTRIES)
    cue_indices: list[int] = Field(default_factory=list, max_length=20000)
    replace_targets: bool = True
    label: str = Field(default="", max_length=120)


class GlobalGlossaryRequest(BaseModel):
    entities: list[GlossaryEntityPayload] = Field(
        default_factory=list,
        max_length=glossary_store.MAX_ENTRIES,
    )
    seed_starter: bool = False


class GlobalGlossaryPromoteRequest(BaseModel):
    entities: list[GlossaryEntityPayload] = Field(
        default_factory=list,
        max_length=glossary_store.MAX_ENTRIES,
    )


class GlossaryExtractPromptRequest(BaseModel):
    max_chars: int = Field(default=18000, ge=1000, le=60000)


class GlossaryExtractParseRequest(BaseModel):
    raw_text: str = Field(default="", max_length=200000)


def _payload(
    entries: list[glossary_store.GlossaryEntity],
    media_path: str,
    scope: str,
    *,
    sensitive: bool = False,
    collection_id: str = "",
) -> dict:
    kind, group = glossary_store.resolve_scope(media_path, scope, collection_id=collection_id)
    missing = glossary_store.missing_target_canonicals(entries)
    out = {
        "entities": [entry.to_dict() for entry in entries],
        # v1 视图：CLI 的 `glossary list` 与老前端只认 `{src, dst, note}`。
        "legacy_entries": glossary_store.legacy_view(entries),
        "entries": [
            glossary_store.GlossaryEntry(**item).to_dict()
            for item in glossary_store.legacy_view(entries)
        ],
        "count": len(entries),
        "missing_target_count": len(missing),
        "scope": kind,
        "group": group,
        "media_path": media_path,
    }
    if not sensitive:
        out["missing_target_canonicals"] = missing
    return out


def _raw_entities(payload: GlossaryRequest) -> list[dict]:
    """把请求体里两种形状合成一份原始列表（v2 优先，v1 走折叠）。"""
    raw = [item.model_dump() for item in payload.entities]
    if raw:
        return raw
    return [item.model_dump() for item in payload.entries]


def _active_track(session: Session):
    """当前译文轨：与 `/api/cues/clean-punct` 同一口径（`zh-Hans` 优先，其次字母序）。"""
    if "zh-Hans" in session.translations:
        return session.translations["zh-Hans"]
    if session.translations:
        return session.translations[sorted(session.translations.keys())[0]]
    return None


def _effective_scope(request: Request, session: Session, requested: str) -> str:
    """作用域：请求体指定 > 会话记住的 > 默认 `series`。"""
    explicit = str(requested or "").strip().lower()
    if explicit in glossary_store.SCOPES:
        return explicit
    remembered = str(getattr(session, "glossary_scope", "") or "").strip().lower()
    return remembered if remembered in glossary_store.SCOPES else "series"


def _cue_rows(cues: list[SubtitleCue]) -> list[dict]:
    """内核字幕 → 巡检引擎认的 `{index, start, end, text}` 行。"""
    return [
        {"index": i + 1, "start": float(cue.start), "end": float(cue.end), "text": cue.text}
        for i, cue in enumerate(cues)
    ]


@router.get("/api/glossary")
def get_glossary(request: Request, session: Session = Depends(get_session)) -> dict:
    """读取当前作用域的专名词表（未导入媒体时读默认词表）。"""
    scope = _effective_scope(request, session, "")
    cid = resolve_project_collection_id(request, session)
    entries = glossary_store.load_entities(
        _output_dir(request),
        session.media_path,
        scope=scope,
        project_dir=session.project_dir or None,
        collection_id=cid,
    )
    return _payload(
        entries,
        session.media_path,
        scope,
        sensitive=(getattr(session, "mode", "standard") == "sensitive"),
        collection_id=cid,
    )


def _snapshot_root(request: Request) -> Path:
    settings_p = Path(getattr(request.app.state, "settings_path", core_paths.SETTINGS_PATH))
    return asset_snapshots.snapshots_root(settings_p.parent)


@router.post("/api/glossary")
def save_glossary(
    payload: GlossaryRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """整表保存当前作用域的专名词表（原子落盘，作用域可一并切换）。"""
    scope = _effective_scope(request, session, payload.scope)
    cid = resolve_project_collection_id(request, session)
    raw = _raw_entities(payload)
    entities = (
        glossary_store.normalize_entities(raw)
        if raw and ("canonical" in raw[0] or "aliases" in raw[0])
        else glossary_store.migrate_v1_entries(raw)
    )
    with glossary_store._LOCK:
        glossary_store.save_entities(
            _output_dir(request),
            session.media_path,
            entities,
            scope=scope,
            project_dir=session.project_dir or None,
            collection_id=cid,
        )
        saved = glossary_store.load_entities(
            _output_dir(request),
            session.media_path,
            scope=scope,
            project_dir=session.project_dir or None,
            collection_id=cid,
        )
    session.glossary_scope = scope
    session.bump("glossary")
    note_actor_activity(request, session, f"更新专名词表（{len(saved)} 条）")
    return _payload(
        saved,
        session.media_path,
        scope,
        sensitive=(getattr(session, "mode", "standard") == "sensitive"),
        collection_id=cid,
    )


@router.post("/api/glossary/discover")
def discover_glossary(
    payload: GlossaryDiscoverRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """冷启动「发现本片人名」：自我介绍句式 + 敬称呼告 + 高频片假名聚类。

    纯本地、0 token；主稿与副稿（第二引擎）按时间配对后一起看，
    所以「`甘夏` vs `栞菜`」这种跨引擎错字会直接摊在卡片上。
    """
    cues = session.review_cues
    if not cues:
        return {"anchors": [], "count": 0, "cues": 0}
    alt = session.alt_review
    anchors = glossary_scan.discover_anchors(
        _cue_rows(cues),
        alt_cues=_cue_rows(list(alt.cues)) if alt and alt.cues else None,
        threshold_repeat=int(payload.repeat),
        limit=int(payload.limit),
    )
    return {
        "anchors": anchors,
        "count": len(anchors),
        "cues": len(cues),
        "alt_cues": len(alt.cues) if alt and alt.cues else 0,
    }


@router.post("/api/glossary/scan")
def scan_glossary(
    payload: GlossaryScanRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """全片巡检：返回「确定命中（可一键替换）」与「疑似队列（只供听审）」。

    **绝不在这里改任何字幕**：Tier 2 只是把 200 条压成十几条，改不改由人决定。
    """
    cues = session.review_cues
    if not cues:
        return {"exact": [], "phonetic": [], "summary": {"cues": 0}}
    entities = glossary_store.load_entities(
        _output_dir(request),
        session.media_path,
        scope=_effective_scope(request, session, ""),
        project_dir=session.project_dir or None,
        collection_id=resolve_project_collection_id(request, session),
    )
    if payload.entity_ids:
        wanted = {str(i) for i in payload.entity_ids}
        entities = [entity for entity in entities if entity.id in wanted]
    alt = session.alt_review
    translations = None
    track = _active_track(session)
    if track is not None and track.texts:
        translations = list(track.texts)
    result = glossary_scan.scan_entities(
        _cue_rows(cues),
        entities,
        alt_cues=_cue_rows(list(alt.cues)) if alt and alt.cues else None,
        translations=translations,
        similarity_threshold=float(payload.threshold),
    )
    return result


@router.post("/api/glossary/apply")
def apply_glossary(
    payload: GlossaryApplyRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """把选中的命中批量替换成规范名 / 规范译名，**一步历史**（`⌘Z` 一次全退回）。

    走的是与「查找替换」同一条路径：组装两份完整数组 → `replace_review` +
    `set_translation` → 只 `record()` 一次。所以 `cue.id` 与疑难句标记都保得住
    （红线 5，`replaceAllCues.ts` 的教训）。
    """
    cues = session.review_cues
    if not cues:
        return {"ok": False, "detail": "当前没有字幕"}
    entities = glossary_store.load_entities(
        _output_dir(request),
        session.media_path,
        scope=_effective_scope(request, session, ""),
        project_dir=session.project_dir or None,
        collection_id=resolve_project_collection_id(request, session),
    )
    track = _active_track(session)
    plan = glossary_scan.plan_apply(
        _cue_rows(cues),
        entities,
        translations=list(track.texts) if track is not None else None,
        entity_ids=payload.entity_ids or None,
        cue_indices=payload.cue_indices or None,
        replace_targets=bool(payload.replace_targets),
    )
    if plan.replaced_source == 0 and plan.replaced_target == 0:
        return {
            "ok": False,
            "detail": "没有命中可替换的别名",
            "replaced_source": 0,
            "replaced_target": 0,
        }

    label = (payload.label or "").strip()[:120] or (
        f"专名统一（原文 {plan.replaced_source} 处"
        + (f" · 译文 {plan.replaced_target} 处" if plan.replaced_target else "")
        + "）"
    )
    fresh = [
        SubtitleCue(start=cue.start, end=cue.end, text=plan.texts[pos], id=cue.id)
        for pos, cue in enumerate(cues)
    ]
    session.ensure_baseline()
    rebased = session.replace_review(fresh, label=label, record=False)
    if track is not None and plan.replaced_target:
        from core.i18n import merge_translation_texts
        from .sessions import TranslationTrack

        merged_texts, merged_base, _changed, _kept = merge_translation_texts(
            [cue.text for cue in session.review_cues],
            track.texts,
            track.base,
            {index: text for index, text in enumerate(plan.translations)},
            skip_empty=False,
            sync_unchanged_base=False,
        )
        session.set_translation(
            TranslationTrack(
                lang=track.lang,
                texts=merged_texts,
                base=merged_base,
                created_at=track.created_at,
                entry=track.entry,
            ),
            label=label,
            record=False,
            remember=False,
        )
    session.record(label)
    note_actor_activity(
        request,
        session,
        label,
        focus_index=(plan.touched[0] if plan.touched else None),
    )
    # 返回**完整快照**（与 `/api/cues/replace-all` 同一形状）：渲染层的
    # `applyCueSnapshot()` 只认这个形状，且 `rebased` 必须回传，否则前端本地的
    # 译文 base 会与后端脱钩（下一次「原文已改」提示就错位）。
    return {
        **_snapshot(session, rebased=rebased),
        "ok": True,
        "label": label,
        "replaced_source": plan.replaced_source,
        "replaced_target": plan.replaced_target,
        "touched": plan.touched,
        "unmatched": plan.unmatched,
    }


@router.get("/api/glossary/global")
def get_global_glossary(request: Request) -> dict:
    """读取唯一全局总库（默认绝不自动注入翻译/润色提示词）。"""
    out_dir = _output_dir(request)
    entities = glossary_store.load_global_glossary(out_dir, seed_if_missing=False)
    return {
        "entities": entities,
        "count": len(entities),
        "path": str(glossary_store.global_store_path(out_dir)),
        "starter_count": len(glossary_store.STARTER_GLOBAL_ENTITIES),
    }


@router.post("/api/glossary/global")
def save_global_glossary(payload: GlobalGlossaryRequest, request: Request) -> dict:
    """保存整份全局总库，或按需一键导入常用日语人名种子。"""
    out_dir = _output_dir(request)
    snap_root = _snapshot_root(request)
    if payload.seed_starter and not payload.entities:
        res = glossary_store.promote_to_global(
            out_dir,
            glossary_store.STARTER_GLOBAL_ENTITIES,
            snapshot_root=snap_root,
        )
        saved = res["entities"]
    else:
        raw = [item.model_dump() for item in payload.entities]
        saved = glossary_store.save_global_glossary(out_dir, raw, snapshot_root=snap_root)
    return {
        "entities": saved,
        "count": len(saved),
        "path": str(glossary_store.global_store_path(out_dir)),
        "starter_count": len(glossary_store.STARTER_GLOBAL_ENTITIES),
    }


@router.post("/api/glossary/global/promote")
def promote_global_glossary(payload: GlobalGlossaryPromoteRequest, request: Request) -> dict:
    """将当前工程词条单向沉淀到全局总库。"""
    out_dir = _output_dir(request)
    raw = [item.model_dump() for item in payload.entities]
    return glossary_store.promote_to_global(out_dir, raw, snapshot_root=_snapshot_root(request))


@router.post("/api/glossary/global/match")
def match_global_glossary(request: Request, session: Session = Depends(get_session)) -> dict:
    """0-token 扫描当前字幕，匹配全局总库中尚未引入本工程的熟人名。"""
    cues = session.review_cues
    if not cues:
        return {"matches": [], "count": 0}
    out_dir = _output_dir(request)
    global_entities = glossary_store.load_global_glossary(out_dir, seed_if_missing=False)
    if not global_entities:
        return {"matches": [], "count": 0}
    current = glossary_store.load_entities(
        out_dir,
        session.media_path,
        scope=_effective_scope(request, session, ""),
        project_dir=session.project_dir or None,
        collection_id=resolve_project_collection_id(request, session),
    )
    existing_canonicals = {e.canonical for e in current if e.canonical}
    matches = glossary_store.match_global_entities(
        _cue_rows(cues),
        global_entities,
        existing_canonicals=existing_canonicals,
    )
    return {"matches": matches, "count": len(matches)}


@router.post("/api/glossary/extract-prompt")
def build_glossary_extract_prompt(
    payload: GlossaryExtractPromptRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """生成外部手动复制的专名提取提示词。"""
    cues = session.review_cues
    alt = session.alt_review
    existing = glossary_store.load_entities(
        _output_dir(request),
        session.media_path,
        scope=_effective_scope(request, session, ""),
        project_dir=session.project_dir or None,
        collection_id=resolve_project_collection_id(request, session),
    )
    return glossary_extract.build_extract_prompt(
        _cue_rows(cues),
        alt_cues=_cue_rows(list(alt.cues)) if alt and alt.cues else None,
        existing=existing,
        max_chars=int(payload.max_chars),
    )


@router.post("/api/glossary/extract-parse")
def parse_glossary_extract_reply(
    payload: GlossaryExtractParseRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """宽容解析外部大模型返回的专名列表。"""
    existing = glossary_store.load_entities(
        _output_dir(request),
        session.media_path,
        scope=_effective_scope(request, session, ""),
        project_dir=session.project_dir or None,
        collection_id=resolve_project_collection_id(request, session),
    )
    existing_canonicals = {e.canonical for e in existing if e.canonical}
    candidates = glossary_extract.parse_extract_reply(
        payload.raw_text,
        existing_canonicals=existing_canonicals,
    )
    return {"candidates": candidates, "count": len(candidates)}


@router.post("/api/glossary/extract")
def extract_glossary_via_api(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """调用已配置的 OpenAI 兼容接口自动提取专名候选。"""
    settings = ai_settings(request)
    base_url = str(settings.get("ai_base_url") or "").strip()
    model = str(settings.get("ai_model") or "").strip()
    key = (request.headers.get("x-ai-key") or "").strip()
    allow_no_key = ai_client.is_local_url(base_url)
    if not base_url or not model or (not key and not allow_no_key):
        raise HTTPException(
            status_code=400,
            detail="请先在设置中配置 AI API，或切换为外部手动模式",
        )
    cues = session.review_cues
    if not cues:
        return {"candidates": [], "count": 0}
    alt = session.alt_review
    existing = glossary_store.load_entities(
        _output_dir(request),
        session.media_path,
        scope=_effective_scope(request, session, ""),
        project_dir=session.project_dir or None,
        collection_id=resolve_project_collection_id(request, session),
    )
    cfg = ai_client.AiConfig(
        base_url=base_url,
        model=model,
        api_key=key,
        timeout_s=120.0,
        allow_no_key=allow_no_key,
    )
    try:
        candidates = glossary_extract.extract_entities_via_api(
            cfg,
            _cue_rows(cues),
            alt_cues=_cue_rows(list(alt.cues)) if alt and alt.cues else None,
            existing=existing,
        )
    except ai_client.AiError as exc:
        raise HTTPException(status_code=exc.status or 424, detail=exc.message) from exc
    return {"candidates": candidates, "count": len(candidates)}


class GlossaryUpsertRequest(BaseModel):
    scope: str = Field(default="", max_length=16)
    canonical: str = Field(..., min_length=1, max_length=glossary_store.MAX_TERM)
    target: str = Field(default="", max_length=glossary_store.MAX_TERM)
    aliases: list[str] = Field(default_factory=list, max_length=glossary_store.MAX_ALIASES)
    note: str = Field(default="", max_length=glossary_store.MAX_NOTE)
    alias_only: bool = False
    match_dst_as_canonical: bool = False


@router.post("/api/glossary/upsert")
def upsert_glossary_entity(
    payload: GlossaryUpsertRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """线程安全、幂等追加/合并单条专名（同名异译写入 ``conflict_candidates`` 不覆盖原译）。"""
    out_dir = _output_dir(request)
    cid = resolve_project_collection_id(request, session)
    eff_scope = _effective_scope(request, session, payload.scope)
    with glossary_store._LOCK:
        existing = glossary_store.load_entities(
            out_dir,
            session.media_path,
            scope=eff_scope,
            project_dir=session.project_dir or None,
            collection_id=cid,
        )
        updated, meta = glossary_store.upsert_entity(
            existing,
            canonical=payload.canonical,
            target=payload.target,
            aliases=payload.aliases,
            note=payload.note,
            alias_only=payload.alias_only,
            match_dst_as_canonical=payload.match_dst_as_canonical,
        )
        glossary_store.save_entities(
            out_dir,
            session.media_path,
            updated,
            scope=eff_scope,
            project_dir=session.project_dir or None,
            collection_id=cid,
        )
    session.bump("glossary")
    missing_count = len(glossary_store.missing_target_canonicals(updated))
    conflict_count = sum(1 for e in updated if e.conflict_candidates)
    return {
        "status": meta["status"],
        "warning": meta["warning"],
        "entity": meta["entity"],
        "count": len(updated),
        "missing_target_count": missing_count,
        "conflict_count": conflict_count,
    }
