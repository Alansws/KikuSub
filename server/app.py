"""FastAPI 应用装配。

职责边界：这里只做「把路由拼起来 + 错误翻译」，不含任何业务逻辑。
业务逻辑要么在 `core/`，要么在 `server/routes_*.py`。
"""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from core import agent_diag
from core import local_model_idle
from core import obs
from core.paths import MODELS_DIR, ensure_usable_cwd
from core.presets import PresetStore
from core.procutil import reset_shutdown, terminate_all_processes
from core import settings as settings_store
from core.tts import TTSManager

from . import API_VERSION, diag_hooks
from .batch_queue import BatchQueueManager
from .chapter_leases import extract_lease_token
from .chapter_parallel import parallel_route_guard
from .config import ServerConfig
from .deps import actor_label
from .errors import ERRORS, ApiError, error_body
from .errors import install_error_handlers as errors_install
from .jobs import JobManager
from .media import MediaError, MediaStore
from .routes_ai import router as ai_router
from .routes_asset_snapshots import router as asset_snapshots_router
from .routes_audio_clip import router as audio_clip_router
from .routes_batch import router as batch_router
from .routes_bookmark import router as bookmark_router
from .routes_alt_review import router as alt_review_router
from .routes_anki import router as anki_router
from .routes_chapters import router as chapters_router
from .routes_collections import router as collections_router
from .routes_cues import router as cues_router
from .routes_uncertain import router as uncertain_router
from .routes_cue_patch import router as cue_patch_router
from .routes_cue_resplit import router as cue_resplit_router
from .routes_export import router as export_router
from .routes_filler import router as filler_router
from .routes_glossary import router as glossary_router
from .routes_history import router as history_router
from .routes_handoff import router as handoff_router
from .routes_jobs import router as jobs_router
from .routes_lexicon import router as lexicon_router
from .routes_style_memory import router as style_memory_router
from .routes_media import router as media_router
from .routes_memory import router as memory_router
from .routes_storage import router as storage_router
from .routes_presets import router as presets_router
from .routes_proposals import router as proposals_router
from .routes_evidence import router as evidence_router
from .routes_prompts import router as prompts_router
from .routes_qa import router as qa_router
from .routes_qa_v2 import router as qa_v2_router
from .routes_script_align import router as script_align_router
from .routes_report import router as report_router
from .routes_rescue import router as rescue_router
from .routes_session import router as session_router
from .routes_settings import router as settings_router
from .routes_reshape import router as reshape_router
from .routes_structure import router as structure_router
from .routes_translations import router as translations_router
from .routes_tts import router as tts_router
from .security import require_token, token_ok
from .session_history import REQUEST_ACTOR
from .deps import peek_request_project
from .project_runtime import ProjectStore
from core.project_collections import CollectionRegistry
from core.project_registry import ProjectRegistry
from .ws_workspace import WorkspaceEventHub, router as ws_workspace_router
from .routes_ui_bridge import UiBridge, router as ui_bridge_router
from . import warmup as warmup_mod

log = logging.getLogger("kikusub.server")


@asynccontextmanager
async def _lifespan(app: FastAPI):
    # 每个新 app（含测试里的 TestClient）都从「允许 spawn」开始。
    reset_shutdown()
    # 预热只在「真的要用内核」时做（`POST /api/system/warmup`）或显式要求时做：
    # 启动即 `import torch` 会白吃 350–600 MB，而纯核对/改字/导出会话整场都不需要它。
    if warmup_mod.eager_enabled():
        warmup_mod.warmup_async(app)
    try:
        yield
    finally:
        # 退出收尾：**先把工作区刷盘**，再取消任务、杀 ffmpeg。
        # 顺序不能反：反了会让 worker 在清理之后又 spawn 一个子进程；而刷盘放在
        # 最前面，是因为它必须拿到「任务被取消之前」的最后一份完整状态。
        # 这是 K-1 的「退出两阶段 Flush」在内核一侧的那一半（另一半在主进程
        # `before-quit` 里发 `/api/session/flush` 并等确认）。
        try:
            with obs.stage("app.quit.flush", phase="pre_cancel"):
                app.state.sessions.flush_all()
        except Exception:  # noqa: BLE001 - 退出阶段不能抛，但必须留痕
            log.warning("退出前刷盘失败（pre_cancel）", exc_info=True)
        try:
            app.state.batch_queue.stop()
        except Exception:  # noqa: BLE001
            log.warning("退出时停止批量队列失败", exc_info=True)
        try:
            app.state.jobs.cancel_all(reason="应用正在退出，任务已取消")
        except Exception:  # noqa: BLE001
            log.warning("退出时取消任务失败", exc_info=True)
        # 取消之后立刻收掉内核：停空闲巡检线程、卸 ASR 引擎、卸共享缓存
        # （Silero / WhisperSeg / CTC 对齐 / 强制对齐）、卸托管的本机 LM Studio 模型。
        # 少了这一步，sidecar 收尾期间还要多占几 GB，而 LM Studio 那 16 GB 联动内存
        # 更会一直钉到用户手动关掉 LM Studio 为止（2026-12-12 现场取证）。
        try:
            from .shutdown import shutdown_kernel

            shutdown_kernel(app)
        except Exception:  # noqa: BLE001 - 退出阶段不能抛
            log.warning("退出时释放模型失败", exc_info=True)
        try:
            app.state.tts.close()
        except Exception:  # noqa: BLE001
            log.warning("退出时关闭 TTS 失败", exc_info=True)
        # 取消之后再刷一次：worker 可能在收到取消信号后回写「已完成的字幕」，
        # 那一份也该落盘（K-1 验收要求「取消后保存已完成字幕」不被退出吃掉）。
        try:
            with obs.stage("app.quit.flush", phase="post_cancel"):
                app.state.sessions.flush_all(stop=True)
        except Exception:  # noqa: BLE001 - 同上
            log.warning("取消后刷盘失败（post_cancel）", exc_info=True)
        try:
            terminate_all_processes(2.0)
        except Exception:  # noqa: BLE001
            log.warning("退出时终止子进程失败", exc_info=True)


def _session_diag_snapshot(session) -> dict:
    if session is None:
        return {}
    cues = getattr(session, "review_cues", None) or []
    total = len(cues)
    tr_parts: list[str] = []
    for lang, track in (getattr(session, "translations", None) or {}).items():
        if len(track.texts) == total:
            filled = sum(1 for t in track.texts if (t or "").strip())
            tr_parts.append(f"{lang}:{filled}/{total}")
        else:
            tr_parts.append(f"{lang}:misaligned")
    active_scope = getattr(session, "active_scope", None)
    audio_channels = None
    media_obj = getattr(session, "media", None)
    streams = (
        media_obj.get("audio_streams")
        if isinstance(media_obj, dict)
        else getattr(media_obj, "audio_streams", None)
    )
    if isinstance(streams, list):
        for st in streams:
            if isinstance(st, dict) and st.get("channels"):
                try:
                    ch = int(st["channels"])
                    if ch > 0:
                        audio_channels = ch
                        break
                except (TypeError, ValueError):
                    continue
    snap = {
        "cue_count": total,
        "alt_cue_count": len(session.alt_review.cues) if getattr(session, "alt_review", None) else 0,
        "workspace_revision": getattr(session, "workspace_revision", 0),
        "mode": getattr(session, "mode", "standard"),
        "translations_summary": ",".join(tr_parts) if tr_parts else "",
        "scope_label": str(active_scope.get("label") or "") if isinstance(active_scope, dict) else "",
        "session_run_id": str(getattr(session, "diag_run_id", "") or ""),
    }
    if audio_channels is not None:
        snap["audio_channels"] = audio_channels
    return snap


_AUX_METADATA_GET_PATHS = frozenset(
    {"/api/chapters", "/api/settings", "/api/presets", "/api/engines", "/api/projects", "/api/projects/recent"}
)
_HEAVY_CLI_CMDS = frozenset({"transcribe", "retry", "export", "local-llm", "clean-punct"})
_ASSET_DOMAINS = frozenset({"lexicon", "style", "prompts", "glossary_global"})
_ASSET_READONLY_POST_PATHS = frozenset(
    {
        "/api/lexicon/search",
        "/api/lexicon/match",
        "/api/lexicon/review/queue",
        "/api/lexicon/near-forms",
        "/api/lexicon/romaji",
        "/api/lexicon/family-suggestions",
        "/api/lexicon/export",
        "/api/lexicon/autofill",
        "/api/lexicon/capture-clip",
        "/api/style-memory/preview-match",
        "/api/style-memory/lint",
        "/api/style-memory/distill-prompt",
        "/api/style-memory/distill-local",
        "/api/style-memory/mine",
    }
)


def _asset_domain_for_mutation(method: str, path: str) -> str | None:
    verb = (method or "").upper()
    if verb not in {"POST", "PATCH", "PUT", "DELETE"}:
        return None
    norm = path.rstrip("/") if path != "/" else path
    if verb == "POST" and norm in _ASSET_READONLY_POST_PATHS:
        return None
    if norm == "/api/lexicon" or norm.startswith("/api/lexicon/"):
        return "lexicon"
    if norm == "/api/style-memory" or norm.startswith("/api/style-memory/"):
        return "style"
    if norm == "/api/prompts" or norm.startswith("/api/prompts/"):
        return "prompts"
    if verb == "POST" and norm in {"/api/glossary/global", "/api/glossary/global/promote"}:
        return "glossary_global"
    if verb == "POST" and norm.startswith("/api/assets/snapshots/") and norm.endswith("/restore"):
        parts = norm.split("/")
        if len(parts) == 7 and parts[4] in _ASSET_DOMAINS and parts[5]:
            return parts[4]
    return None


def _asset_file_fingerprint(path: Path) -> str:
    try:
        st = path.stat()
    except OSError:
        return "missing"
    return f"{st.st_ino}:{st.st_mtime_ns}:{st.st_size}"


def _infer_diag_op(method: str, path: str, cli_cmd: str) -> str:
    if method == "GET" and path in _AUX_METADATA_GET_PATHS and cli_cmd in _HEAVY_CLI_CMDS:
        return f"get:{path}"
    if cli_cmd:
        return cli_cmd
    if path == "/api/evidence/gaps":
        return "scan_gaps"
    if path == "/api/evidence/range/metrics":
        return "probe"
    if path == "/api/jobs" and method == "POST":
        return "job.submit"
    if path == "/api/ai/local-vision":
        return "local_vision"
    if path == "/api/ai/local-vision/ocr":
        return "local_vision_ocr"
    if path == "/api/ai/local-model/load":
        return "local_model.load"
    if path == "/api/session/mode" and method == "POST":
        return "mode.set"
    if path == "/api/export/srt":
        return "export.srt"
    return f"{method.lower()}:{path}"


def _should_record_diag(method: str, path: str, actor: str, status_code: int, explicit_op: str) -> bool:
    if not path.startswith("/api/"):
        return False
    if path in {"/api/health", "/api/config", "/api/log"} or path.startswith("/api/diagnostics/runs"):
        return False
    if path.endswith("/peaks"):
        return False
    if status_code >= 400 and (actor == "cli" or explicit_op):
        return True
    if explicit_op:
        return True
    if actor != "cli":
        return False
    # 跳过纯轮询接口，避免事件流膨胀
    if method == "GET" and (
        path in {"/api/workspace/status", "/api/session", "/api/session/mode", "/api/ai/local-model/status", "/api/ai/local-traces"}
        or path.startswith("/api/jobs/")
    ):
        return False
    return True


def create_app(config: ServerConfig | None = None) -> FastAPI:
    config = config or ServerConfig()

    app = FastAPI(
        title="KikuSub Local API",
        version=API_VERSION,
        # 本地自用服务，文档端点没有意义，还多两条攻击面
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=_lifespan,
        dependencies=[Depends(parallel_route_guard)],
    )
    app.state.config = config
    app.state.token = config.token
    app.state.settings_path = config.settings_path
    # 由后台预热线程写入；设置页/底部状态栏在预热完成前显示“检测中”。
    app.state.device = "unknown"
    app.state.project_registry = ProjectRegistry(config.output_dir)
    app.state.collection_registry = CollectionRegistry(config.output_dir)
    app.state.media = MediaStore(
        output_dir=config.output_dir,
        project_registry=app.state.project_registry,
    )
    app.state.ws_hub = WorkspaceEventHub()
    app.state.ui_bridge = UiBridge(app.state.ws_hub)
    app.state.projects = ProjectStore(
        app.state.project_registry,
        output_dir=config.output_dir,
        media_store=app.state.media,
        on_workspace_event=app.state.ws_hub.publish,
    )
    # 单表 SSOT：app.state.sessions 与 app.state.projects 指向同一实例
    app.state.sessions = app.state.projects
    app.state.presets = PresetStore()
    # TTS 的引擎是懒加载的：这里只建管理器，不 import torch、不占显存。
    app.state.tts = TTSManager(config.output_dir, model_dir=config.tts_model_dir)
    # 本机 LM Studio 的托管登记表（内存生命周期专项）：`core.ai_local_model.load()`
    # 成功后会自己登记，退出收尾与设置页都从这里读。
    app.state.local_models = local_model_idle.TRACKER
    try:
        local_model_idle.configure_from_settings(
            settings_store.load_settings(config.settings_path), app.state.local_models
        )
    except Exception:  # noqa: BLE001 - 设置读不出来就用默认值，不挡启动
        log.warning("读取本地模型内存偏好失败（用默认值）", exc_info=True)

    def _release_before_heavy(reason: str) -> None:
        """重型任务开跑前让路：TTS 克隆模型 + 本机 LM Studio 大模型。

        两者都跟 ASR 抢同一块统一内存。5 GB 的 ASR + 16 GB 的 LLM 同时驻留会把
        16 GB 机器直接压到换页，所以「让路」必须在任务启动前完成，而不是撞了再退。
        """
        try:
            app.state.tts.release(reason)
        except Exception:  # noqa: BLE001 - 让路失败不能挡住真正的任务
            log.warning("释放 TTS 模型失败", exc_info=True)
        try:
            local_model_idle.TRACKER.release_before_heavy(reason)
        except Exception:  # noqa: BLE001
            log.warning("释放本地大模型失败", exc_info=True)

    app.state.jobs = JobManager(
        config.output_dir,
        on_heavy_job=_release_before_heavy,
        settings_path=config.settings_path,
        on_workspace_event=app.state.ws_hub.publish,
    )
    app.state.batch_queue = BatchQueueManager(
        state_path=config.output_dir / "batch_queue.json",
        sessions=app.state.sessions,
        jobs=app.state.jobs,
        media=app.state.media,
        settings_path=config.settings_path,
        output_dir=config.output_dir,
        on_workspace_event=app.state.ws_hub.publish,
    )

    # 渲染进程可能以 file:// 或 vite dev server 为 origin 发请求；真正的门是 token，
    # 这里放开 origin 只是为了不被浏览器预检拦住。
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["null"],
        allow_origin_regex=r"^(file://.*|https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?)$",
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
    )

    @app.middleware("http")
    async def _log_requests(request: Request, call_next):
        """把每个 API 请求写进日志。

        排查用户问题时最缺的往往不是 traceback，而是「他到底点了什么、服务回了几
        几毫秒、哪个会话」。`/media/*` 与波形轮询量太大，降为 DEBUG；写操作、
        错误、任务/质检/报告接口保留 INFO。token 永远不写进日志。
        """
        # cwd 可能在应用运行期间被删掉（打包脚本原地重建 .app 就是这样）：之后任何
        # 懒加载（torch / transformers / TTS）都会在 os.getcwd() 上抛
        # "[Errno 2] No such file or directory"，一路传到界面只剩这一句。每个请求
        # 开头确认一次，代价只有一次系统调用。
        ensure_usable_cwd()

        req_id = uuid.uuid4().hex[:8]
        request.state.req_id = req_id
        actor_hdr = (request.headers.get("x-kikusub-actor") or "").strip().lower()
        pre_session = peek_request_project(request)
        state_before = _session_diag_snapshot(pre_session) if actor_hdr == "cli" else {}
        # 工作区版本必须在 call_next **之前**读：写路由在请求里 bump，
        # 请求结束后再读只会拿到已经加过的值，等于永远「没有变化」。
        rev_before = (
            int(getattr(pre_session, "workspace_revision", 0) or 0)
            if pre_session is not None
            else None
        )
        pre_history_seq = (
            pre_session.current_history_seq()
            if pre_session is not None
            else None
        )
        request.state.pre_workspace_rev = rev_before
        request.state.pre_history_seq = pre_history_seq
        path = request.url.path
        req_json = None
        if actor_hdr == "cli" or path.startswith("/api/"):
            cl_hdr = request.headers.get("content-length")
            try:
                cl_val = int(cl_hdr) if cl_hdr else None
            except ValueError:
                cl_val = None
            if token_ok(request, allow_query=False) and diag_hooks.should_capture_request_body(
                request.method, path, request.headers.get("content-type", ""), cl_val
            ):
                try:
                    req_json = diag_hooks.safe_parse_json_object(await request.body())
                except Exception:  # noqa: BLE001
                    req_json = None
        started = time.perf_counter()
        actor_token = REQUEST_ACTOR.set("agent" if actor_hdr else "user")
        try:
            response = await call_next(request)
        except Exception:
            # 统一由下面的 exception_handler 记录堆栈，这里只把 req id 带过去，
            # 避免同一个异常打两遍。
            raise
        finally:
            REQUEST_ACTOR.reset(actor_token)
        elapsed = (time.perf_counter() - started) * 1000
        response.headers["X-Request-Id"] = req_id
        explicit_op = str(getattr(request.state, "diag_op", "") or "")
        if _should_record_diag(request.method, path, actor_hdr, response.status_code, explicit_op):
            resp_json = None
            if diag_hooks.should_capture_response_body(
                path, response.status_code, response.headers.get("content-type", "")
            ):
                try:
                    chunks = [chunk async for chunk in response.body_iterator]
                    body_bytes = b"".join(chunks)
                    resp_json = diag_hooks.safe_parse_json_object(body_bytes)
                    rebuilt = Response(
                        content=body_bytes,
                        status_code=response.status_code,
                        media_type=response.media_type,
                    )
                    rebuilt.raw_headers = list(response.raw_headers)
                    response = rebuilt
                except Exception:  # noqa: BLE001
                    log.debug("捕获诊断响应体失败", exc_info=True)
            try:
                bound_s = getattr(request.state, "session", None) or pre_session
                media_p = getattr(bound_s, "media_path", "") if bound_s is not None else ""
                stem = Path(media_p).stem if media_p else "session"
                if not getattr(app.state, "_agent_runs_pruned", False):
                    app.state._agent_runs_pruned = True
                    agent_diag.prune_old_runs(app.state.config.output_dir)
                cli_cmd = (request.headers.get("x-kikusub-command") or "").strip()[:64]
                diag_op = explicit_op or _infer_diag_op(request.method, path, cli_cmd)
                run_id = str(getattr(bound_s, "diag_run_id", "") or "") if bound_s is not None else ""
                active_scope = getattr(bound_s, "active_scope", None) if bound_s is not None else None
                scope_label = str(active_scope.get("label") or "") if isinstance(active_scope, dict) else ""
                is_sensitive = getattr(bound_s, "mode", "standard") == "sensitive"
                diag_params = diag_hooks.extract_diag_params(
                    request.method,
                    path,
                    request.query_params,
                    req_json,
                    getattr(request.state, "diag_params", None),
                )
                diag_metrics, diag_error = diag_hooks.extract_diag_metrics_and_error(
                    path,
                    response.status_code,
                    resp_json,
                    getattr(request.state, "diag_metrics", None),
                    sensitive=is_sensitive,
                )
                recorder = agent_diag.AgentRunRecorder(
                    app.state.config.output_dir,
                    media_stem=stem,
                    run_id=run_id,
                    scope_label=scope_label,
                )
                recorder.record(
                    op=diag_op,
                    actor=actor_hdr or "gui",
                    method=request.method,
                    path=path,
                    http_status=response.status_code,
                    ok=200 <= response.status_code < 400,
                    elapsed_ms=int(elapsed),
                    req_id=req_id,
                    params=diag_params,
                    state_before=state_before,
                    state_after=_session_diag_snapshot(bound_s),
                    metrics=diag_metrics,
                    error=diag_error,
                    session_run_id=run_id,
                    scope_label=scope_label,
                )
            except Exception:  # noqa: BLE001
                log.debug("记录 Agent 诊断事件失败", exc_info=True)
        if (
            request.method in {"POST", "PATCH", "PUT", "DELETE"}
            and 200 <= response.status_code < 300
            and path.startswith("/api/")
            and not getattr(request.state, "activity_noted", False)
            and not getattr(request.state, "skip_activity", False)
        ):
            actor = (request.headers.get("x-kikusub-actor") or "").strip().lower()
            bound_session = getattr(request.state, "session", None)
            if actor and bound_session is not None:
                # 只记录**真正改动了工作区**的写操作：dry-run 任务、plan/preview、
                # 轨道偏好、日志这类请求也会进这里，但它们没有 bump 工作区版本，
                # 记进时间线只会把环形队列刷满（现场是每秒一条 dry-run 探针）。
                rev_after = int(getattr(bound_session, "workspace_revision", 0) or 0)
                if rev_before is None or rev_after != rev_before:
                    # 标签绝不能取 undo_label()：那是「上一次可撤销操作」的名字，
                    # 与新请求无关，会让之后每一次 CLI 写操作都复读同一个旧标签。
                    fallback_label = (
                        actor_label(request)
                        or (request.headers.get("x-kikusub-command") or "").strip()
                        or f"{request.method} {path}"
                    )
                    # 同类连续操作（同一 Actor 打同一路径）就地替换最后一条，
                    # 避免一次批量操作铺满 80 条时间线。
                    bound_session.note_activity(
                        source=actor,
                        label=fallback_label,
                        path=path,
                        replace_key=f"{actor}:{request.method}:{path}",
                        history_seq=(
                            bound_session.current_history_seq()
                            if bound_session.current_history_seq()
                            and (pre_history_seq is None or bound_session.current_history_seq() != pre_history_seq)
                            else None
                        ),
                        pre_history_seq=pre_history_seq,
                        milestone_id=bound_session.consume_pending_auto_milestone(rev_before, key=extract_lease_token(request)),
                    )
        elif (
            actor_hdr
            and response.status_code >= 400
            and getattr(request.state, "session", pre_session) is not None
        ):
            getattr(request.state, "session", pre_session).clear_pending_auto_milestone(key=extract_lease_token(request))
        if 200 <= response.status_code < 300:
            asset_domain = _asset_domain_for_mutation(request.method, path)
            if asset_domain is not None:
                try:
                    app.state.ws_hub.publish(
                        {
                            "type": "assets_changed",
                            "domain": asset_domain,
                            "source": actor_hdr or "gui",
                            "path": path,
                            "ts": time.time(),
                        }
                    )
                except Exception:  # noqa: BLE001
                    log.debug("广播 assets_changed 失败", exc_info=True)
        if path.startswith(("/api", "/media")):
            noisy = path.endswith("/peaks") or path.startswith("/media/")
            important = (
                request.method != "GET"
                or response.status_code >= 400
                or path in {"/api/jobs", "/api/qa", "/api/report", "/api/diagnostics"}
            )
            # 客户端日志自己会写一行，不必再让中间件重复一条
            if path == "/api/log":
                important = False
            level = logging.INFO if (important and not noisy) or response.status_code >= 400 else logging.DEBUG
            session_id = (
                request.headers.get("x-kikusub-session", "")
                or request.cookies.get("kikusub_sid", "")
            )[:8]
            log.log(
                level,
                "%s %s -> %s | %.0fms | req=%s | sid=%s",
                request.method,
                path,
                response.status_code,
                elapsed,
                req_id,
                session_id or "-",
            )
        return response

    errors_install(app)

    @app.exception_handler(MediaError)
    async def _media_error(request: Request, exc: MediaError) -> JSONResponse:
        # 媒体不可读是用户最常遇到的失败之一：给稳定 code，前端不再靠中文匹配。
        body = error_body(
            ApiError("MEDIA_UNREADABLE", message=str(exc)),
            request_id=getattr(request.state, "req_id", ""),
        )
        return JSONResponse(status_code=400, content=body)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        """兜底：任何未捕获异常都回 JSON。

        否则 Starlette 会回纯文本 `Internal Server Error`，
        前端 `JSON.parse` 直接炸成「Unexpected token 'I'」——用户看不懂，
        我们也定位不到。日志里仍然有完整堆栈。
        """
        req_id = getattr(request.state, "req_id", "") or uuid.uuid4().hex[:8]
        log.exception(
            "未处理异常 | %s %s | req=%s",
            request.method,
            request.url.path,
            req_id,
        )
        # 500 由 ServerErrorMiddleware 处理，它在我们这层中间件**外面**，
        # 所以 X-Request-Id 头不会自动带上，这里手动补——否则用户报障时
        # 界面上那个请求号在日志里搜不到。
        return JSONResponse(
            status_code=500,
            headers={"X-Request-Id": req_id},
            content={
                "detail": f"{type(exc).__name__}: {exc}",
                "code": "INTERNAL",
                "message": "服务内部错误",
                "hint": ERRORS["INTERNAL"].hint,
                "request_id": req_id,
                "retryable": True,
                "details": {},
            },
        )

    app.include_router(media_router)
    app.include_router(history_router)
    app.include_router(uncertain_router)
    app.include_router(cues_router)
    app.include_router(cue_resplit_router)
    app.include_router(cue_patch_router)
    app.include_router(audio_clip_router)
    app.include_router(chapters_router)
    app.include_router(bookmark_router)
    app.include_router(export_router)
    # 句首语气词清理（预览 / 提交同一函数）与用户词表读写
    app.include_router(filler_router)
    app.include_router(glossary_router)
    # 跨影片个人词库（卡片 CRUD / 导入导出 / 速查 / 批匹配）
    app.include_router(lexicon_router)
    app.include_router(anki_router)
    # 翻译风格记忆库（对比三元组 / 词偏好 / 成片通过率 / 动态召回 / 蒸馏）
    app.include_router(style_memory_router)
    app.include_router(asset_snapshots_router)
    app.include_router(handoff_router)
    app.include_router(presets_router)
    app.include_router(prompts_router)
    app.include_router(proposals_router)
    app.include_router(evidence_router)
    app.include_router(jobs_router)
    app.include_router(batch_router)
    app.include_router(script_align_router)
    app.include_router(report_router)
    # 音频急救候选音频走 /media/rescue/*（?token= 鉴权），必须在 media 路由之后也不冲突
    app.include_router(rescue_router)
    app.include_router(qa_router)
    app.include_router(qa_v2_router)
    app.include_router(session_router)
    app.include_router(settings_router)
    # 内存与模型状态（只读诊断 / 一键释放 / 本机 LM Studio 卸载）
    app.include_router(memory_router)
    # 存储盘点与分类清理（设置页「存储」卡；任务在跑时 409）
    app.include_router(storage_router)
    app.include_router(collections_router)
    app.include_router(ai_router)
    app.include_router(structure_router)
    app.include_router(reshape_router)
    app.include_router(alt_review_router)
    app.include_router(translations_router)
    app.include_router(ws_workspace_router)
    app.include_router(ui_bridge_router)
    # 本机 TTS 的音频流走 /media/tts/*（?token= 鉴权），必须在 media 路由之后也不冲突
    app.include_router(tts_router)

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "version": API_VERSION}

    @app.get("/api/assets/versions", dependencies=[Depends(require_token)])
    def asset_versions() -> dict:
        from core import glossary as glossary_store
        from core import lexicon as lexicon_store
        from core import prompts as prompt_store
        from core import translation_style as style_store

        return {
            "versions": {
                "lexicon": _asset_file_fingerprint(lexicon_store.default_path()),
                "style": _asset_file_fingerprint(style_store.default_path()),
                "prompts": _asset_file_fingerprint(prompt_store.default_prompts_path(config.settings_path)),
                "glossary_global": _asset_file_fingerprint(glossary_store.global_store_path(config.output_dir)),
            }
        }

    @app.get("/api/config", dependencies=[Depends(require_token)])
    def runtime_config() -> dict:
        """前端启动时拉一次的运行期信息（对应旧界面的 `device_banner`）。

        引擎列表来自 `core.engines` 注册表，带上 installed/enabled，工具栏据此
        只显示用户启用的引擎；`size` 字段特意不算（目录遍历留给设置页）。
        """
        from core import engines as engine_registry
        from core import memory
        from core import settings as settings_store

        current = settings_store.load_settings(config.settings_path)
        # 内核按需预热：`app.state.device` 可能还没被赋值。`ensure_device()` 在
        # torch 已加载时当场检测，否则给 Apple Silicon 的零开销预估——
        # 绝不能让界面显示 `unknown`（那会被读成「没有硬件加速」）。
        device = warmup_mod.ensure_device(app)
        return {
            "version": API_VERSION,
            "device": device,
            "device_pending": not warmup_mod.torch_loaded(),
            "total_ram_gb": memory.total_ram_gb(),
            "models_dir": str(MODELS_DIR),
            "output_dir": str(config.output_dir),
            # 字幕实际落盘目录（设置页可改）；output_dir 仍存放日志/质检/代理。
            "export_dir": str(
                settings_store.resolve_export_dir(current, Path(config.output_dir))
            ),
            "video_export_dir": str(
                settings_store.resolve_video_export_dir(current, Path(config.output_dir))
            ),
            "settings_path": str(config.settings_path),
            "formats": ["SRT", "VTT", "TXT"],
            "engines": [
                {**item, "desc": item["description"]}
                for item in engine_registry.describe(
                    enabled_keys=current.get("enabled_engines") or [],
                    include_size=False,
                )
            ],
            "settings": current,
        }

    return app


def media_paths_for_import(raw: str) -> Path:
    """导入路径的轻量规范化，供 CLI / Electron 复用。"""
    return Path(raw).expanduser().resolve()
