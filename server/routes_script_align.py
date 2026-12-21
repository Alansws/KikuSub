"""已有台本强制对齐路由：台本解析清洗 + 提交对齐任务。

- `POST /api/script/parse`：接收粘贴文本或本地 `.txt` / `.docx` 路径 + 清洗选项，
  返回清洗后文本、行数与剔除摘要（供前端可编辑预览框）；
- `POST /api/script/align`：校验媒体 / 台本非空 / 强制对齐模型就绪态，提交单槽
  异步任务并返回 `JobSnapshot`（进度走现有 `/ws/jobs/{id}`）。

所有路由都挂 `Depends(require_token)`。
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import engines as engine_registry
from core import forced_aligner, script_align
from core.script_parse import (
    ScriptCleanOptions,
    clean_script_text,
    read_script_file,
    split_script_lines,
)

from .deps import get_session, request_actor
from .jobs import JobConflict
from .script_align_runner import start_script_align_job
from .security import require_token
from .sessions import Session

router = APIRouter(tags=["script-align"], dependencies=[Depends(require_token)])
log = logging.getLogger("kikusub.server.script_align")


class ScriptCleanOptionsPayload(BaseModel):
    strip_brackets: bool = True
    strip_sfx: bool = True
    strip_speakers: bool = True
    strip_separators: bool = True


class ScriptParseRequest(BaseModel):
    text: str = ""
    path: str = ""
    options: ScriptCleanOptionsPayload = Field(default_factory=ScriptCleanOptionsPayload)


class ScriptLineInput(BaseModel):
    line_no: int = Field(ge=1)
    text: str


class ScriptAlignRequest(BaseModel):
    media_id: str
    lines: list[str | ScriptLineInput] = Field(default_factory=list)
    text: str = ""
    preset: str = Field(default="standard", pattern="^(standard|dlsite)$")
    engine: str = "whisper"
    language: str = "Japanese"
    reuse_existing_cues: bool = False
    vad_backend: str | None = None
    separate_vocals: bool = False
    max_chunk_s: float = Field(default=25.0, ge=5.0, le=60.0)


@router.post("/api/script/parse")
def parse_script(payload: ScriptParseRequest) -> dict:
    """读取并规则清洗台本（不落盘、不改会话）。"""
    raw = ""
    source = ""
    path_text = str(payload.path or "").strip()
    if path_text:
        try:
            raw = read_script_file(path_text)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        source = path_text
    elif str(payload.text or "").strip():
        raw = payload.text
        source = "paste"
    else:
        raise HTTPException(
            status_code=422,
            detail="台本为空：请粘贴台本内容，或提供 .txt / .docx 文件路径",
        )
    opts = ScriptCleanOptions.from_mapping(payload.options.model_dump())
    cleaned = clean_script_text(raw, opts)
    return {
        "text": cleaned.text,
        "line_count": len(cleaned.lines),
        "lines": [line.to_dict() for line in cleaned.lines],
        "stats": cleaned.stats.to_dict(),
        "source": source,
    }


@router.post("/api/script/align", status_code=201)
async def start_script_align(
    payload: ScriptAlignRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """提交一次台本强制对齐任务（单槽；完成后写入会话历史与 QA 队列）。"""
    manager = request.app.state.jobs
    try:
        media = request.app.state.media.get(payload.media_id)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    media_path = Path(media.path)
    if not media_path.is_file():
        raise HTTPException(status_code=404, detail=f"媒体文件不存在：{media_path}")

    lines: list[dict] = []
    for idx, item in enumerate(payload.lines or [], start=1):
        if isinstance(item, ScriptLineInput):
            text = item.text.strip()
            if text:
                lines.append({"line_no": int(item.line_no), "text": text})
        else:
            text = str(item or "").strip()
            if text:
                lines.append({"line_no": idx, "text": text})
    if not lines and str(payload.text or "").strip():
        lines = [{"line_no": line.line_no, "text": line.text} for line in split_script_lines(payload.text)]
    if not lines:
        raise HTTPException(status_code=422, detail="台本为空：请先导入或粘贴至少一行台词")

    if payload.engine not in engine_registry.KEYS:
        raise HTTPException(
            status_code=422,
            detail=f"未知的识别引擎：{payload.engine}（可选：{', '.join(engine_registry.KEYS)}）",
        )

    if not forced_aligner.aligner_ready():
        raise HTTPException(
            status_code=409,
            detail="Qwen3-ForcedAligner-0.6B 尚未就绪：请先在「设置 → 引擎与模型」下载对齐模型",
        )

    anchor_segments = None
    if payload.reuse_existing_cues:
        cues = list(getattr(session, "review_cues", []) or [])
        if cues:
            anchor_segments = [
                {"start": float(c.start), "end": float(c.end), "text": str(c.text or "")}
                for c in cues
            ]

    cfg = script_align.ScriptAlignConfig(
        preset=payload.preset,
        language=payload.language or "Japanese",
        engine=payload.engine,
        reuse_existing_cues=bool(payload.reuse_existing_cues),
        anchor_segments=anchor_segments,
        vad_backend=payload.vad_backend,
        separate_vocals=bool(payload.separate_vocals),
        max_chunk_s=float(payload.max_chunk_s or 25.0),
        media_duration_s=float(getattr(media, "duration", 0.0) or 0.0),
    )

    session.media_id = payload.media_id
    loop = asyncio.get_running_loop()
    try:
        job = start_script_align_job(
            manager,
            session=session,
            media_path=media_path,
            lines=lines,
            cfg=cfg,
            session_id=session.id,
            loop=loop,
            actor=request_actor(request),
        )
    except JobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    log.info(
        "台本强制对齐任务已提交 | job=%s | lines=%s | preset=%s | engine=%s | reused_existing_cues=%s",
        job.id,
        len(lines),
        cfg.preset,
        cfg.engine,
        bool(anchor_segments),
    )
    return job.snapshot()
