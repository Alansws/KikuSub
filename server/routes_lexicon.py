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

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import ja_romaji
from core import lexicon as lexicon_store
from core import lexicon_ops
from core import lexicon_autofill
from core import sensitive as sensitive_mode
from core import settings as settings_store
from core.paths import OUTPUT_DIR
from core.textio import write_text_atomic

from .deps import get_session, note_actor_activity, settings_path
from .security import require_token
from .sessions import Session

log = logging.getLogger(__name__)

router = APIRouter(tags=["lexicon"], dependencies=[Depends(require_token)])

#: 单次匹配最多收多少条字幕文本（够覆盖任意批次，又挡住畸形载荷）。
MAX_MATCH_TEXTS = 5000
#: 导入体上限（字符）：5000 张满字段卡约 2.5MB，留一倍余量。
MAX_IMPORT_TEXT = 8_000_000
#: `GET /api/lexicon/export` 允许的格式（2026-12-11 加 Markdown：直接丢进 Obsidian）。
EXPORT_FORMATS = ("json", "csv", "md")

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


def _write_export(path: Path, fmt: str, cards: list[lexicon_store.Card]) -> None:
    """原子写导出文件，并 0600 收权限（词条本身是内容）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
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
        return {"ok": True, "count": total, "written": len(items)}

    card_raw = payload.card if isinstance(payload.card, dict) else {}
    try:
        card = lexicon_store.upsert_card(card_raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # 只在日志里记条数，不记词条本身（敏感片源下日志也是外泄面）。
    log.info("lexicon upsert term_len=%d", len(str(card.get("term") or "")))
    note_actor_activity(request, session, "收录个人词库 1 张", category="edit")
    return {"ok": True, "card": card, "count": len(lexicon_store.load_cards())}


@router.delete("/api/lexicon/cards/{card_id}")
def delete_card(
    card_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """删一张卡；返回删除后的剩余张数（不存在也算成功，幂等）。"""
    remaining = lexicon_store.delete_card(card_id)
    note_actor_activity(request, session, "删除个人词库 1 张", category="edit")
    return {"ok": True, "deleted": card_id, "count": remaining}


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
        _write_export(target, fmt, cards)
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
        "sensitive": is_sensitive,
        "redacted": is_sensitive,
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
