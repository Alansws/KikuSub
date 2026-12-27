"""跨影片个人词库接口（卡片 CRUD / 导入导出 / 速查 / 批匹配）。

与 `routes_glossary.py` 同构，但作用域与隔离口径是**另一套**：

- `glossary` 是「本片专名必须严格统一」（按媒体指纹、上限 200、一条法条）；
- 本模块是「我的语言知识」（跨片、长期、可搜、含例句，是**提示**不是法条），
  落盘在 `lexicon.json` 的用户数据目录（0600），**不进仓库**。

三条与其它路由不同的地方，都是踩过的：

1. **导出只落文件、不回正文**。`GET /api/lexicon/export` 回答的是「写到哪了、几条」，
   正文永远只在磁盘上。这样即使请求来自外部 Agent / CLI，词条也不会经 HTTP 回到
   终端；敏感片源下这条是硬要求（对齐 `routes_glossary.py` 的 `list --out` 口径）。
2. **`match` 与 `search` 是两个口径，不在前端重算**。`match` 只认 `term` 与
   `wrong_forms`（宁缺勿滥，注入错一条就是污染），`search` 给人翻找（多字段、
   长尾、子串）。两条规则都在 `core/lexicon.py`，这里只做参数收敛与脱敏。
3. **sensitive 模式仍回全量给本机 GUI**（零外网请求，GUI 不是泄露面），但 `match`
   的返回里去掉 `preferred_zh`：那个字段是本机之外的语义信息，注入侧另有
   `core.lexicon.format_prompt_block(sensitive=True)` 兜底，这里再少给一份。
"""

from __future__ import annotations

import csv
import io
import json
import logging
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from core import ja_romaji
from core import lexicon as lexicon_store
from core import lexicon_audit
from core import lexicon_ops
from core import lexicon_autofill
from core import lexicon_family
from core import lexicon_srs
from core import lexicon_audio
from core import lexicon_html_export
from core import sensitive as sensitive_mode
from core import settings as settings_store
from core.paths import OUTPUT_DIR
from core.textio import write_text_atomic

from .deps import get_session, media_path, note_actor_activity, settings_path
from .security import require_token
from .sessions import Session

log = logging.getLogger(__name__)

router = APIRouter(tags=["lexicon"], dependencies=[Depends(require_token)])

#: 单次匹配最多收多少条字幕文本（够覆盖任意批次，又挡住畸形载荷）。
MAX_MATCH_TEXTS = 5000
#: 导入体上限（字符）：5000 张满字段卡约 2.5MB，留一倍余量。
MAX_IMPORT_TEXT = 8_000_000
#: `GET /api/lexicon/export` 允许的格式（2026-12-11 加 Markdown：直接丢进 Obsidian）。
EXPORT_FORMATS = ("json", "csv", "md", "html", "anki_tsv")

#: CSV 的列口径（2026-12-11 精简）：只留「我自己会看」的字段，顺序就是阅读顺序。
#: 兼容字段（reading / preferred_zh / wrong_forms / kind / tags / hits）仍随 JSON 导出，
#: 但不再占据 CSV 的版面——它们在界面里已经不出现在主流程。
CSV_COLUMNS = (
    "term",
    "romaji",
    "meaning",
    "example_jp",
    "example_zh",
    "source",
    "note",
    "created_at",
    "updated_at",
)


class CardsRequest(BaseModel):
    """新增或按 `id` / 同 `term` 更新一张卡（`upsert`）。"""

    card: dict = Field(default_factory=dict)
    #: 批量 upsert（一次读、一次写）；与 `card` 二选一，两者都给时以 `cards` 为准。
    cards: list[dict] | None = None


class ImportRequest(BaseModel):
    """导入：JSON 卡数组 / `{"cards": [...]}` / 每行 `原文<TAB>错写<TAB>释义`。

    `mode` 两档：`merge`（默认，并入现有词库）与 `replace`（整表替换，恢复备份用）。
    界面上的批量导入走 `merge`——贴几行新词不该把整份词库冲掉。
    """

    payload: object | None = None
    text: str = Field(default="", max_length=MAX_IMPORT_TEXT)
    mode: str = Field(default="merge", max_length=16)


class SearchRequest(BaseModel):
    query: str = Field(default="", max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=32)
    kind: str = Field(default="", max_length=32)
    limit: int = Field(default=0, ge=0, le=lexicon_store.MAX_CARDS)
    sort: str = Field(default="updated_desc", max_length=32)


class ExportRequest(BaseModel):
    """导出（P0/P1/P5）：可指定子集、HTML 主题与是否内嵌原声；正文仍只落磁盘 0600。"""

    format: str = Field(default="json", max_length=16)
    out: str = Field(default="", max_length=1024)
    card_ids: list[str] | None = None
    html_theme: str = Field(default=lexicon_html_export.DEFAULT_THEME, max_length=16)
    embed_audio: bool = True


class CaptureClipRequest(BaseModel):
    """裁剪一条例句的原片原声（P4）：起止时间来自字幕 cue。"""

    card_id: str = Field(default="", max_length=64)
    start: float = Field(ge=0)
    end: float = Field(gt=0)


class ReviewProgressImportRequest(BaseModel):
    """离线 HTML 复习进度回导：直接传 records，或传原生对话框拾取的 JSON 路径。"""

    path: str = Field(default="", max_length=1024)
    records: list[dict] | None = None


class NearFormRequest(BaseModel):
    """近形重复候选体检（`くっぽり` vs `くっぽりと`、`最初` vs `最初は`）。"""

    limit: int = Field(default=40, ge=1, le=200)


class RomajiRequest(BaseModel):
    """词条 → 罗马音（纯本地、无状态、不写盘；敏感模式全放行）。"""

    term: str = Field(default="", max_length=80)


class MatchRequest(BaseModel):
    """按当前批次字幕做预匹配（给提示词注入 / Agent 看会命中哪些卡）。"""

    texts: list[str] = Field(default_factory=list, max_length=MAX_MATCH_TEXTS)
    limit: int = Field(default=lexicon_store.MAX_PROMPT_HITS, ge=1, le=lexicon_store.MAX_CARDS)


class AutofillRequest(BaseModel):
    """AI 补全：给一个词条，回建议的读音 / 罗马音 / 释义（**不落盘**）。"""

    term: str = Field(min_length=1, max_length=80)
    example_jp: str = Field(default="", max_length=240)
    kind: str = Field(default="chunk", max_length=32)


class MergeRequest(BaseModel):
    """原子合并：把 drop_id 并进 keep_id（例句 / 遇见 / 子卡 / 关联全部迁移）。"""

    keep_id: str = Field(min_length=1, max_length=64)
    drop_id: str = Field(min_length=1, max_length=64)


class BatchDeleteRequest(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=5000)


class BatchTagRequest(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=5000)
    add_tags: list[str] = Field(default_factory=list, max_length=32)
    remove_tags: list[str] = Field(default_factory=list, max_length=32)


class FamilyLinkRequest(BaseModel):
    """词族关系：action = parent / related / batch / unlink。"""

    action: str = Field(default="parent", max_length=16)
    a_id: str = Field(default="", max_length=64)
    b_id: str = Field(default="", max_length=64)
    parent_id: str = Field(default="", max_length=64)
    child_ids: list[str] = Field(default_factory=list, max_length=500)
    note: str | None = Field(default=None, max_length=80)


class FamilyLinkOp(BaseModel):
    """单条批量词族关系操作（parent / unparent / related / unrelate / batch）。"""

    action: str = Field(min_length=1, max_length=16)
    a_id: str = Field(default="", max_length=64)
    b_id: str = Field(default="", max_length=64)
    parent_id: str = Field(default="", max_length=64)
    child_id: str = Field(default="", max_length=64)
    child_ids: list[str] = Field(default_factory=list, max_length=500)
    note: str | None = Field(default=None, max_length=80)


class FamilyLinkBatchRequest(BaseModel):
    """单事务批量更新词族关系（all-or-nothing，单步进撤销栈）。"""

    ops: list[FamilyLinkOp] = Field(min_length=1, max_length=1000)
    dry_run: bool = False
    label: str = Field(default="", max_length=80)


class FamilyIgnoreRequest(BaseModel):
    left_id: str = Field(min_length=1, max_length=64)
    right_id: str = Field(min_length=1, max_length=64)


class TagRenameRequest(BaseModel):
    old_tag: str = Field(min_length=1, max_length=32)
    new_tag: str = Field(min_length=1, max_length=32)


class TagDeleteRequest(BaseModel):
    tag: str = Field(min_length=1, max_length=32)


class ReviewGradeRequest(BaseModel):
    card_id: str = Field(min_length=1, max_length=64)
    grade: int = Field(ge=1, le=4)
    previous_state: dict | None = None


class ReviewQueueRequest(BaseModel):
    scope: str = Field(default="due", max_length=16)
    limit: int = Field(default=lexicon_srs.DEFAULT_LIMIT, ge=1, le=lexicon_store.MAX_CARDS)
    tag: str = Field(default="", max_length=32)
    source: str = Field(default="", max_length=120)
    family_id: str = Field(default="", max_length=64)


class ReviewRestoreRequest(BaseModel):
    card_id: str = Field(min_length=1, max_length=64)
    previous_state: dict = Field(default_factory=dict)


def _history_block() -> dict:
    return lexicon_store.history_state()


def _with_history(payload: dict) -> dict:
    return {**payload, "history": _history_block()}


def _is_sensitive(session: Session) -> bool:
    return session.mode == sensitive_mode.MODE_SENSITIVE


def _card_payload(cards: list[lexicon_store.Card]) -> list[dict]:
    return [card.to_dict() for card in cards]


def _export_dir(request: Request) -> Path:
    """导出默认目录：`{output_dir}/exports`（本机数据目录内，不写用户的临时目录）。"""
    return Path(getattr(request.app.state.config, "output_dir", OUTPUT_DIR)) / "exports"


def _md_cell(value: object) -> str:
    """Markdown 表格单元：竖线会拆列，换行会断行，先归一成一行。"""
    text = " ".join(str(value or "").split())
    return text.replace("|", "\\|")


def _markdown_table(cards: list[lexicon_store.Card]) -> str:
    """Markdown 表格导出（直接粘进 Obsidian / Notion 就能看）。

    只出三列主信息 + 一列例句出处：导出是给人读的，不是 schema dump。
    """
    lines = [
        f"# 个人词库（{len(cards)} 条）",
        "",
        "| 日语 | 罗马音 | 中文释义 | 出处 |",
        "| --- | --- | --- | --- |",
    ]
    for card in cards:
        example = card.examples[0] if card.examples else {}
        lines.append(
            "| "
            + " | ".join(
                _md_cell(value)
                for value in (
                    card.term,
                    card.romaji,
                    card.meaning,
                    example.get("source") or example.get("jp") or "",
                )
            )
            + " |"
        )
    return "\n".join(lines) + "\n"


def _write_export(
    path: Path,
    fmt: str,
    cards: list[lexicon_store.Card],
    *,
    html_theme: str = lexicon_html_export.DEFAULT_THEME,
    embed_audio: bool = True,
) -> dict:
    """原子写导出文件，并 0600 收权限（词条本身是内容）。返回导出统计。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    stats: dict = {"audio_count": 0, "audio_missing": 0, "theme": html_theme}
    if fmt == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(CSV_COLUMNS)
        for card in cards:
            example = card.examples[0] if card.examples else {}
            writer.writerow(
                [
                    card.term,
                    card.romaji,
                    card.meaning,
                    str(example.get("jp") or ""),
                    str(example.get("zh") or ""),
                    str(example.get("source") or ""),
                    card.note,
                    f"{card.created_at:.3f}",
                    f"{card.updated_at:.3f}",
                ]
            )
        body = buffer.getvalue()
    elif fmt == "md":
        body = _markdown_table(cards)
    elif fmt == "html":
        body, html_stats = lexicon_html_export.render_html(
            cards, theme=html_theme, embed_audio=embed_audio
        )
        stats.update(html_stats)
    elif fmt == "anki_tsv":
        body = lexicon_html_export.anki_tsv(cards)
    else:
        body = json.dumps(
            {
                "version": lexicon_store.LEXICON_VERSION,
                "exported_at": round(time.time(), 3),
                "cards": _card_payload(cards),
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n"
    write_text_atomic(path, body)
    lexicon_store.chmod_private(path)
    return stats


# --------------------------------------------------------------------------- 读写


@router.get("/api/lexicon")
def get_lexicon(session: Session = Depends(get_session)) -> dict:
    """全量卡片 + 句首词表（本机 GUI 直读；≤5000 张，不做分页）。

    刻意**不做分页**：执行方案 §2.5 实测 5000 张满字段卡约 2.5MB JSON，本机 sidecar
    与一次 `structuredClone` 都扛得住；分页反而让「速查」要处理翻页状态。
    sensitive 模式照常返回全量——本机 GUI 不是泄露面，页面上不给任何联网入口即可。
    """
    cards = lexicon_store.load_cards()
    fillers = lexicon_store.load_fillers()
    return {
        "cards": _card_payload(cards),
        "count": len(cards),
        "stats": lexicon_store.lexicon_stats(cards),
        "fillers": fillers,
        "limits": {
            "max_cards": lexicon_store.MAX_CARDS,
            "max_prompt_hits": lexicon_store.MAX_PROMPT_HITS,
            "min_match_len": lexicon_store.MIN_MATCH_LEN,
        },
        "sensitive": _is_sensitive(session),
        "redacted": False,
        "history": _history_block(),
    }


@router.post("/api/lexicon/cards")
def save_card(
    payload: CardsRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """新增 / 更新一张卡（或一批）。`reading` 为空且有 `romaji` 时自动补假名。"""
    if payload.cards is not None:
        items = [item for item in payload.cards if isinstance(item, dict)]
        if not items:
            raise HTTPException(status_code=422, detail="cards 不能为空")
        for index, item in enumerate(items, start=1):
            if not str(item.get("term") or "").strip():
                raise HTTPException(status_code=422, detail=f"第 {index} 张卡缺少 term")
        total = lexicon_store.upsert_cards(items)
        note_actor_activity(
            request, session, f"导入个人词库（{len(items)} 张）", category="edit"
        )
        # 批量写只回张数：前端本来就有这份 JSON，回一团 5000 张卡纯属浪费带宽。
        return _with_history({"ok": True, "count": total, "written": len(items)})

    card_raw = payload.card if isinstance(payload.card, dict) else {}
    try:
        card = lexicon_store.upsert_card(card_raw)
    except lexicon_store.TermConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "term_conflict",
                "message": str(exc),
                "conflict_id": exc.conflict_id,
                "conflict_term": exc.conflict_term,
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # 只在日志里记条数，不记词条本身（敏感片源下日志也是外泄面）。
    log.info("lexicon upsert term_len=%d", len(str(card.get("term") or "")))
    note_actor_activity(request, session, "收录个人词库 1 张", category="edit")
    return _with_history({"ok": True, "card": card, "count": len(lexicon_store.load_cards())})


@router.delete("/api/lexicon/cards/{card_id}")
def delete_card(
    card_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """删一张卡；返回删除后的剩余张数（不存在也算成功，幂等）。"""
    remaining = lexicon_store.delete_card(card_id)
    note_actor_activity(request, session, "删除个人词库 1 张", category="edit")
    return _with_history({"ok": True, "deleted": card_id, "count": remaining})


@router.post("/api/lexicon/import")
def import_cards(
    payload: ImportRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """导入（JSON 卡数组 / 纯文本 Tab），返回 `{imported, skipped, count, mode}`。

    纯文本走 `core.lexicon.parse_bulk_text`（Tab 是硬分隔，释义里可以有空格）；
    JSON 既接受裸数组，也接受 `{"cards": [...]}` 与整份 `lexicon.json`。
    `mode=merge`（界面默认）并入现有词库，`replace` 整表替换（恢复备份）。
    """
    raw: object = payload.payload
    if raw is None and payload.text.strip():
        raw = payload.text
    if raw is None:
        raise HTTPException(status_code=422, detail="payload 与 text 至少给一个")
    try:
        result = lexicon_store.import_payload(raw, mode=payload.mode)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    total = len(lexicon_store.load_cards())
    note_actor_activity(
        request,
        session,
        f"导入个人词库（{result.get('imported', 0)} 张 · {result.get('mode', 'merge')}）",
        category="edit",
    )
    return {**result, "count": total}


@router.post("/api/lexicon/autofill")
def autofill_card(
    payload: AutofillRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """AI 补全读音 / 罗马音 / 释义；**只回建议，绝不落盘**。

    三条口径（契约 §3.4.32）：

    1. **sensitive 只许本机回环**：闸门在 `core.lexicon_autofill.resolve_target`，
       在发请求**之前**就拒绝（不是发完再过滤），错误码 `remote_blocked`；
    2. **失败也回结构化错误码**：前端按 `code` 给一句人话（`not_configured` /
       `ai_disabled` / `model_error` / `bad_response`），不解析 message；
    3. **不回显提示词、不记词条正文**：日志只记长度与布尔量。
    """
    is_sensitive = _is_sensitive(session)
    settings = settings_store.load_settings(settings_path(request))
    # Key 只有一跳：渲染层已经按「判定覆盖优先、否则全局」算好 effective key
    # （与 `lib/arbitration.svelte.ts` 同一口径），这里不重算，避免「发到 A 却被
    # 当成给 B 的 Key」。`x-ai-arbitrate-key` 只是兼容 Agent / CLI 直连的写法。
    api_key = (
        request.headers.get("x-ai-key") or request.headers.get("x-ai-arbitrate-key") or ""
    ).strip()
    try:
        result = lexicon_autofill.suggest(
            payload.term,
            example_jp=payload.example_jp,
            kind=payload.kind,
            settings=settings,
            sensitive=is_sensitive,
            api_key=api_key,
        )
    except lexicon_autofill.AutofillError as exc:
        # 期望内的失败（没配模型 / 敏感拦截 / 模型乱答）：422 而不是 500，
        # 因为它要求用户去改配置或改个词再试，不是服务端故障。
        log.info("lexicon autofill %s sensitive=%s", exc.code, is_sensitive)
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    note_actor_activity(request, session, "AI 补全个人词库 1 张", category="edit")
    return {"ok": True, **result, "sensitive": is_sensitive, "saved": False}


@router.post("/api/lexicon/merge")
def merge_cards(payload: MergeRequest, session: Session = Depends(get_session)) -> dict:
    """原子合并两卡（一次读、一次写、一步撤销）。"""

    def apply(cards, fillers, ignored, data):
        keep, updated = lexicon_ops.merge_cards_in_place(cards, payload.keep_id, payload.drop_id)
        return keep, True

    try:
        keep = lexicon_ops.mutate_store(apply, label="合并词条")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _with_history(
        {
            "ok": True,
            "card": keep.to_dict(),
            "count": len(lexicon_store.load_cards()),
        }
    )


@router.post("/api/lexicon/batch-delete")
def batch_delete(payload: BatchDeleteRequest, session: Session = Depends(get_session)) -> dict:
    def apply(cards, fillers, ignored, data):
        removed = lexicon_ops.batch_delete_cards(cards, payload.ids)
        return removed, bool(removed)

    try:
        removed = lexicon_ops.mutate_store(apply, label="批量删除词条")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _with_history({"ok": True, "deleted": removed, "count": len(lexicon_store.load_cards())})


@router.post("/api/lexicon/batch-tag")
def batch_tag(payload: BatchTagRequest, session: Session = Depends(get_session)) -> dict:
    def apply(cards, fillers, ignored, data):
        changed = lexicon_ops.batch_tag_cards(
            cards, payload.ids, add=payload.add_tags, remove=payload.remove_tags
        )
        return changed, bool(changed)

    try:
        changed = lexicon_ops.mutate_store(apply, label="批量打标签")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _with_history({"ok": True, "changed": changed, "count": len(changed)})


@router.post("/api/lexicon/tags/rename")
def rename_tag(payload: TagRenameRequest, session: Session = Depends(get_session)) -> dict:
    """标签重命名 / 合并：目标标签已存在时自动合并去重，单次落盘 + 一步 ⌘Z。"""
    old = payload.old_tag.strip()
    new = payload.new_tag.strip()
    if not old or not new:
        raise HTTPException(status_code=422, detail="标签不能为空")

    def apply(cards, fillers, ignored, data):
        changed = lexicon_ops.rename_tag_in_place(cards, old, new)
        return changed, bool(changed)

    label = "合并标签" if old != new else "重命名标签"
    try:
        changed = lexicon_ops.mutate_store(apply, label=label)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _with_history({"ok": True, "changed": changed, "count": len(changed)})


@router.post("/api/lexicon/tags/delete")
def delete_tag(payload: TagDeleteRequest, session: Session = Depends(get_session)) -> dict:
    """全局删除标签（从所有卡上移除），单次落盘 + 一步 ⌘Z。"""
    tag = payload.tag.strip()
    if not tag:
        raise HTTPException(status_code=422, detail="标签不能为空")

    def apply(cards, fillers, ignored, data):
        changed = lexicon_ops.delete_tag_in_place(cards, tag)
        return changed, bool(changed)

    try:
        changed = lexicon_ops.mutate_store(apply, label="删除标签")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _with_history({"ok": True, "changed": changed, "count": len(changed)})


@router.post("/api/lexicon/migrate-bracket-tags")
def migrate_bracket_tags(session: Session = Depends(get_session)) -> dict:
    def apply(cards, fillers, ignored, data):
        changed = lexicon_ops.migrate_bracket_tags(cards)
        return changed, bool(changed)

    changed = lexicon_ops.mutate_store(apply, label="括号标签转正")
    return _with_history({"ok": True, "changed": changed, "count": len(changed)})


@router.post("/api/lexicon/undo")
def undo_lexicon(session: Session = Depends(get_session)) -> dict:
    result = lexicon_store.undo_change()
    return _with_history({"ok": bool(result.get("ok")), "label": result.get("label", "")})


@router.post("/api/lexicon/redo")
def redo_lexicon(session: Session = Depends(get_session)) -> dict:
    result = lexicon_store.redo_change()
    return _with_history({"ok": bool(result.get("ok")), "label": result.get("label", "")})


@router.post("/api/lexicon/family-suggestions")
def family_suggestions(session: Session = Depends(get_session)) -> dict:
    """零联网词族发现：按母词聚合的建议簇。"""

    def read(cards, fillers, ignored, data):
        return (lexicon_family.discover_family_suggestions(cards, ignored), False)

    result = lexicon_ops.mutate_store(read, label="词族发现", record_history=False)
    return {"ok": True, **result, "sensitive": _is_sensitive(session)}


@router.get("/api/lexicon/family-tree")
def family_tree(session: Session = Depends(get_session)) -> dict:
    """词族树（母卡 / 子卡 / 横向关联）。"""
    return {"ok": True, **lexicon_family.family_tree(lexicon_store.load_cards())}


@router.post("/api/lexicon/family-link")
def family_link(payload: FamilyLinkRequest, session: Session = Depends(get_session)) -> dict:
    """词族关系写入（parent / related / batch / unparent / unrelate）。"""
    action = payload.action.strip().lower()

    def apply(cards, fillers, ignored, data):
        if action == "parent":
            lexicon_family.link_parent(cards, payload.a_id, payload.b_id)
        elif action == "unparent":
            lexicon_family.link_parent(cards, payload.a_id, "")
        elif action == "related":
            lexicon_family.link_related(cards, payload.a_id, payload.b_id, note=payload.note)
        elif action == "unrelate":
            lexicon_family.link_related(cards, payload.a_id, payload.b_id, remove=True)
        elif action == "batch":
            lexicon_family.batch_group_family(cards, payload.parent_id, payload.child_ids)
        else:
            raise HTTPException(status_code=422, detail=f"不支持的操作：{payload.action}")
        return True, True

    labels = {
        "parent": "设置词族母卡", "unparent": "解绑词族母卡",
        "related": "建立词族关联", "unrelate": "移除词族关联",
        "batch": "批量设为词族",
    }
    if action not in labels:
        raise HTTPException(status_code=422, detail=f"不支持的操作：{payload.action}")
    try:
        lexicon_ops.mutate_store(apply, label=labels[action])
    except lexicon_family.FamilyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _with_history({"ok": True, "cards": _card_payload(lexicon_store.load_cards())})


@router.post("/api/lexicon/family-link/batch")
def family_link_batch(
    payload: FamilyLinkBatchRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """单事务批量更新词族关系（all-or-nothing，单步进词库 50 步撤销栈）。"""

    def apply(cards, fillers, ignored, data):
        result = lexicon_family.apply_family_batch(
            cards, [op.model_dump() for op in payload.ops]
        )
        return result, (not payload.dry_run and result["applied"] > 0)

    label = payload.label.strip() or f"批量更新词族关系（{len(payload.ops)} 项）"
    try:
        result = lexicon_ops.mutate_store(
            apply,
            label=label,
            record_history=not payload.dry_run,
        )
    except lexicon_family.FamilyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not payload.dry_run and result["applied"] > 0:
        note_actor_activity(request, session, label, category="edit")
    return _with_history({"ok": True, "dry_run": payload.dry_run, **result})


@router.get("/api/lexicon/audit")
def audit_lexicon_route(
    near_form_limit: int = Query(default=50, ge=0, le=200),
    include_suggestions: bool = True,
    session: Session = Depends(get_session),
) -> dict:
    """全库体检报告（敏感模式下保留计数与 ID，剥离明文字段）。"""

    def read(cards, fillers, ignored, data):
        a_stats = lexicon_audio.audio_stats(cards)
        return (
            lexicon_audit.audit_lexicon(
                cards,
                ignored,
                audio_stats=a_stats,
                near_form_limit=near_form_limit,
                include_suggestions=include_suggestions,
            ),
            False,
        )

    report = lexicon_ops.mutate_store(read, label="词库体检", record_history=False)
    is_sensitive = _is_sensitive(session)
    if is_sensitive:
        raw_tags = report.get("tags") or []
        report["tag_count"] = len(raw_tags)
        report["tags"] = []
        report["top_sources"] = []
        issues = dict(report.get("issues") or {})
        issues["near_forms"] = []
        report["issues"] = issues
    return _with_history({"ok": True, **report, "sensitive": is_sensitive, "redacted": is_sensitive})


@router.get("/api/lexicon/cards/{card_id}")
def get_lexicon_card(card_id: str, session: Session = Depends(get_session)) -> dict:
    """单卡精查（附带解析后的 parent / children / related 含自由备注）。"""
    cards = lexicon_store.load_cards()
    index = {card.id: card for card in cards}
    card = index.get(card_id)
    if card is None:
        raise HTTPException(status_code=404, detail=f"找不到词卡：{card_id}")

    parent = None
    pid = str(getattr(card, "parent_id", "") or "").strip()
    if pid and pid in index and pid != card.id:
        p = index[pid]
        parent = {"id": p.id, "term": p.term, "romaji": p.romaji, "meaning": p.meaning}

    children = [
        {"id": c.id, "term": c.term, "romaji": c.romaji, "meaning": c.meaning}
        for c in cards
        if str(getattr(c, "parent_id", "") or "").strip() == card.id and c.id != card.id
    ]

    notes = getattr(card, "relation_notes", None) or {}
    related = []
    for rid in getattr(card, "related_ids", None) or ():
        r = index.get(rid)
        if r is not None and r.id != card.id:
            related.append(
                {
                    "id": r.id,
                    "term": r.term,
                    "romaji": r.romaji,
                    "meaning": r.meaning,
                    "note": str(notes.get(r.id, "") or ""),
                }
            )

    return {
        "ok": True,
        "card": card.to_dict(),
        "relations": {"parent": parent, "children": children, "related": related},
    }


@router.post("/api/lexicon/family-ignore-all")
def family_ignore_all(session: Session = Depends(get_session)) -> dict:
    """一键忽略当前全部潜在词族建议（单次落盘 + 一步 ⌘Z）。"""

    def apply(cards, fillers, ignored, data):
        result = lexicon_family.discover_family_suggestions(cards, ignored)
        added = 0
        for row in result.get("pairs") or []:
            if lexicon_family.ignore_pair(ignored, row["parent_id"], row["child_id"]):
                added += 1
        return added, added > 0

    added = lexicon_ops.mutate_store(apply, label="忽略全部词族建议")
    return _with_history({"ok": True, "ignored": added})


@router.post("/api/lexicon/family-ignore")
def family_ignore(payload: FamilyIgnoreRequest, session: Session = Depends(get_session)) -> dict:
    def apply(cards, fillers, ignored, data):
        changed = lexicon_family.ignore_pair(ignored, payload.left_id, payload.right_id)
        return changed, changed

    lexicon_ops.mutate_store(apply, label="忽略词族建议")
    return _with_history({"ok": True})


@router.post("/api/lexicon/review/queue")
def review_queue(payload: ReviewQueueRequest, session: Session = Depends(get_session)) -> dict:
    """构建到期 / 范围队列：真正读 next_review_at，未到期卡不混入 due。"""
    cards = lexicon_store.load_cards()
    ids = lexicon_srs.build_due_queue(
        cards,
        scope=payload.scope,
        limit=payload.limit,
        tag=payload.tag,
        source=payload.source,
        family_id=payload.family_id,
    )
    index = {card.id: card for card in cards}
    rows = []
    now = time.time()
    for card_id in ids:
        card = index.get(card_id)
        if not card:
            continue
        rows.append(
            {
                **card.to_dict(),
                "preview": lexicon_srs.preview_intervals(card, now=now),
                "srs": lexicon_srs.ensure_srs(card),
            }
        )
    return {
        "ok": True,
        "items": rows,
        "count": len(rows),
        "scope": payload.scope,
        "due_count": len(lexicon_srs.due_order(cards, now=now)),
        "history": _history_block(),
    }


@router.post("/api/lexicon/review/grade")
def review_grade(payload: ReviewGradeRequest, session: Session = Depends(get_session)) -> dict:
    """单张评分落盘：返回更新后的单卡 + 统计（前端乐观更新，不全量重载）。"""

    def apply(cards, fillers, ignored, data):
        previous = payload.previous_state or None
        lexicon_srs.apply_review(cards, payload.card_id, payload.grade, previous_state=previous)
        return True, True

    try:
        lexicon_ops.mutate_store(apply, label="复习评分")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="找不到词卡") from exc
    card = next((c for c in lexicon_store.load_cards() if c.id == payload.card_id), None)
    if card is None:
        raise HTTPException(status_code=404, detail="找不到词卡")
    return {
        "ok": True,
        "card": {**card.to_dict(), "preview": lexicon_srs.preview_intervals(card)},
        "stats": lexicon_store.lexicon_stats(lexicon_store.load_cards()),
        "history": _history_block(),
    }


@router.post("/api/lexicon/review/restore")
def review_restore(payload: ReviewRestoreRequest, session: Session = Depends(get_session)) -> dict:
    """撤回一次评分（Z）：用 previous_state 写回并落盘。"""

    def apply(cards, fillers, ignored, data):
        card = next((c for c in cards if c.id == payload.card_id), None)
        if card is None:
            return False, False
        lexicon_srs.restore_state(card, payload.previous_state)
        return True, True

    lexicon_ops.mutate_store(apply, label="撤回复习评分")
    card = next((c for c in lexicon_store.load_cards() if c.id == payload.card_id), None)
    if card is None:
        raise HTTPException(status_code=404, detail="找不到词卡")
    return {
        "ok": True,
        "card": card.to_dict(),
        "history": _history_block(),
    }


@router.post("/api/lexicon/near-forms")
def near_form_candidates(
    payload: NearFormRequest,
    session: Session = Depends(get_session),
) -> dict:
    """找出「近形重复候选」：纯本地相似度比对，不联网。

    前缀关系（`我慢` → `我慢できない`）单独标出来——那是语法派生，建议**设为关联词**
    而不是合并。用户的用法是「一键合并（保留较标准形式并叠加遇见次数与例句）
    或设为关联词」。
    """
    cards = lexicon_store.load_cards()
    rows = lexicon_ops.near_form_candidates(cards, limit=payload.limit)
    return {
        "items": rows,
        "count": len(rows),
        "profile": "prefix = 派生关系（建议设为关联词）",
        "sensitive": _is_sensitive(session),
        "redacted": False,
    }


@router.post("/api/lexicon/romaji")
def term_romaji(payload: RomajiRequest) -> dict:
    """词条 → 罗马音：**纯本地、无状态、不写盘**，敏感模式全放行。

    带汉字的词条走 macOS 系统分词器（`core.ja_romaji`），纯假名走本地表；
    返回 `source` 让调用方知道这条读音是「确定快路径」还是「系统分词」。
    """
    romaji, source = ja_romaji.auto_romaji_with_source(payload.term)
    return {"romaji": romaji, "source": source, "term": payload.term}


@router.post("/api/lexicon/backfill-romaji")
def backfill_romaji(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """扫描全部 `romaji == ""` 的历史词条，一键补全并落盘（一次读写）。"""
    result = lexicon_store.backfill_romaji()
    if result.get("updated"):
        note_actor_activity(
            request,
            session,
            f"补齐词库罗马音（{result['updated']} 张）",
            category="edit",
        )
    log.info("lexicon backfill_romaji updated=%d missing=%d", result.get("updated", 0), result.get("missing", 0))
    return {"ok": True, **result}


@router.post("/api/lexicon/capture-clip")
def capture_clip(
    payload: CaptureClipRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """把当前句的原片原声裁成 2–8 秒 Opus/Ogg 切片（0600），只回文件名不回音频。"""
    media = media_path(request, session)
    if not media:
        raise HTTPException(status_code=409, detail="当前没有已加载的媒体，无法裁剪原声")
    try:
        result = lexicon_audio.clip_audio(
            media, payload.start, payload.end, card_id=payload.card_id
        )
    except lexicon_audio.LexiconAudioError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True, **result}


@router.get("/api/lexicon/audio/{filename}")
def lexicon_audio_stream(filename: str, request: Request) -> FileResponse:
    """原声切片流（``<audio>`` 用 ``?token=`` 鉴权）；只认白名单文件名。"""
    path = lexicon_audio.resolve_clip(filename)
    if path is None:
        raise HTTPException(status_code=404, detail="原声切片不存在")
    return FileResponse(
        path,
        media_type="audio/ogg",
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.get("/api/lexicon/audio-stats")
def lexicon_audio_stats() -> dict:
    """原声切片数量、总字节与孤儿数量统计（给体检面板用）。"""
    cards = lexicon_store.load_cards()
    return {"ok": True, **lexicon_audio.audio_stats(cards)}


@router.post("/api/lexicon/audio-sweep")
def lexicon_audio_sweep() -> dict:
    """手动立即清理已不再被任何卡片引用的孤儿原声切片。"""
    cards = lexicon_store.load_cards()
    result = lexicon_audio.sweep_orphans(cards, grace_s=0)
    stats = lexicon_audio.audio_stats(cards)
    return {"ok": True, **result, **stats}


@router.post("/api/lexicon/review/import-progress")
def review_import_progress(
    payload: ReviewProgressImportRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """离线 HTML 复习进度回导：按 id 合并、仅 last_review_at 更新者生效、单次写盘进撤销栈。"""
    records = payload.records
    if records is None and payload.path.strip():
        src = Path(payload.path.strip()).expanduser()
        if not src.is_absolute():
            raise HTTPException(status_code=422, detail="进度文件必须是绝对路径")
        try:
            raw = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=f"无法读取进度文件：{src.name}") from exc
        if not isinstance(raw, dict) or raw.get("kind") != lexicon_html_export.SYNC_KIND:
            raise HTTPException(status_code=422, detail="不是 KikuSub 离线复习进度文件")
        records = raw.get("records") if isinstance(raw.get("records"), list) else []
    if not isinstance(records, list):
        raise HTTPException(status_code=422, detail="records 必须是数组")
    if len(records) > lexicon_store.MAX_CARDS * 2:
        raise HTTPException(status_code=422, detail="进度记录过多")

    def apply(cards, fillers, ignored, data):
        result = lexicon_srs.merge_progress(cards, records or [])
        return result, bool(result.get("updated"))

    try:
        result = lexicon_ops.mutate_store(apply, label="导入离线复习进度")
    except Exception as exc:  # noqa: BLE001 - 合并失败给 422 而不是 500
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    note_actor_activity(
        request, session,
        f"导入离线复习进度（更新 {result.get('updated', 0)} 张）", category="edit",
    )
    return _with_history({"ok": True, **result})


@router.get("/api/lexicon/export")
def export_cards(
    request: Request,
    format: str = "json",  # noqa: A002 - 查询参数名与方案口径一致
    out: str = "",
    session: Session = Depends(get_session),
) -> dict:
    """导出到**文件**，响应只回「写到哪、几条」。

    `out` 为空时落到 `{output_dir}/exports/lexicon-<时间戳>.<fmt>`。无论哪种模式，
    正文都不会出现在响应里——这是与 `routes_glossary.py` 的 `list --out` 同一条
    隔离口径：**读出口只有磁盘，没有 HTTP**。
    """
    fmt = str(format or "json").strip().lower()
    if fmt not in EXPORT_FORMATS:
        raise HTTPException(status_code=422, detail=f"不支持的导出格式：{format}")
    cards = lexicon_store.load_cards()
    if out.strip():
        target = Path(out).expanduser()
        if not target.is_absolute():
            raise HTTPException(status_code=422, detail="out 必须是绝对路径")
    else:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = _export_dir(request) / f"lexicon-{stamp}.{fmt}"
    try:
        stats = _write_export(target, fmt, cards)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"导出失败：{exc}") from exc
    is_sensitive = _is_sensitive(session)
    if is_sensitive:
        # 敏感模式：只记一条审计（导出到 --out 之外的路径也要留痕）。
        log.info("lexicon_export sensitive=true count=%d format=%s", len(cards), fmt)
    note_actor_activity(
        request, session, f"导出个人词库（{len(cards)} 张）", category="export"
    )
    return {
        "path": str(target),
        "format": fmt,
        "count": len(cards),
        "bytes": target.stat().st_size if target.exists() else 0,
        "audio_count": int(stats.get("audio_count") or 0),
        "sensitive": is_sensitive,
        "redacted": is_sensitive,
    }


@router.post("/api/lexicon/export")
def export_cards_post(
    payload: ExportRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """导出指定子集（已勾选 / 当前筛选）到文件；响应只回路径与条数。"""
    fmt = str(payload.format or "json").strip().lower()
    if fmt not in EXPORT_FORMATS:
        raise HTTPException(status_code=422, detail=f"不支持的导出格式：{payload.format}")
    cards = lexicon_store.load_cards()
    if payload.card_ids is not None:
        wanted = set(payload.card_ids)
        cards = [card for card in cards if card.id in wanted]
    if payload.out.strip():
        target = Path(payload.out).expanduser()
        if not target.is_absolute():
            raise HTTPException(status_code=422, detail="out 必须是绝对路径")
    else:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = _export_dir(request) / f"lexicon-{stamp}.{fmt}"
    try:
        stats = _write_export(
            target, fmt, cards,
            html_theme=payload.html_theme,
            embed_audio=payload.embed_audio,
        )
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"导出失败：{exc}") from exc
    if _is_sensitive(session):
        log.info("lexicon_export sensitive=true count=%d format=%s", len(cards), fmt)
    note_actor_activity(
        request, session,
        f"导出个人词库（{len(cards)} 张 · {fmt}）", category="export",
    )
    return {
        "path": str(target),
        "format": fmt,
        "count": len(cards),
        "bytes": target.stat().st_size if target.exists() else 0,
        "audio_count": int(stats.get("audio_count") or 0),
        "audio_missing": int(stats.get("audio_missing") or 0),
        "theme": str(stats.get("theme") or ""),
        "sensitive": _is_sensitive(session),
        "redacted": False,
    }


@router.post("/api/lexicon/search")
def search_cards(payload: SearchRequest, session: Session = Depends(get_session)) -> dict:
    """人用的搜索：多字段子串、长尾、允许很散（规则全在 `core.lexicon`）。"""
    result = lexicon_store.search_cards(
        payload.query,
        tags=payload.tags,
        kind=payload.kind,
        limit=payload.limit,
        sort=payload.sort,
    )
    return {**result, "query": lexicon_store.normalize_query(payload.query)}


@router.post("/api/lexicon/match")
def match_cards(payload: MatchRequest, session: Session = Depends(get_session)) -> dict:
    """按当前批次字幕预匹配（**只认 `term` 与 `wrong_forms`**）。

    sensitive 模式下额外去掉 `preferred_zh`：它是语义字段，注入侧本来也会被
    `format_prompt_block(sensitive=True)` 挡掉，这里不再多给一份。
    """
    result = lexicon_store.match_cards(payload.texts, limit=payload.limit)
    is_sensitive = _is_sensitive(session)
    if is_sensitive:
        result = {
            **result,
            "items": [
                {key: value for key, value in item.items() if key != "preferred_zh"}
                for item in result.get("items") or []
            ],
            "sensitive": True,
        }
        log.info("lexicon_inject blocked_fields=semantic")
    return result


__all__ = ["router", "MAX_MATCH_TEXTS", "EXPORT_FORMATS", "CSV_COLUMNS"]
