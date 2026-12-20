"""OpenAI 兼容的 `chat/completions` 客户端（纯标准库，不引 SDK）。

为什么不用 `openai` 包：sidecar 是 PyInstaller 打包的，少一个依赖就少一份体积和
版本冲突；而我们要的能力只有一个 POST（见开发文档 §5.3.1）。

**安全约束（改这个文件前必须读）**

- `api_key` 只在一次请求的内存里出现，**绝不**写日志、绝不进异常文本、绝不落盘；
  落盘/解密由 Electron 的 `safeStorage` 负责（§5.2.1）。
- 日志只允许出现 host、model、状态码、耗时、prompt 长度。
- 错误详情最多回传 ``DETAIL_LIMIT`` 个字符，避免把整段 prompt 回显到界面上。
"""

from __future__ import annotations

import base64
import http.client
import ipaddress
import json
import logging
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urlparse

log = logging.getLogger(__name__)

# 回给界面的错误详情上限。模型服务 4xx 时常常把整段请求体回显出来，不能原样透传。
DETAIL_LIMIT = 300
# 重试等待（秒）。取消令牌在等待期间也能生效。
RETRY_BACKOFF = (1.0, 3.0)
# 建立 TCP 连接的超时（秒）。连不上要很快知道，而不是占满整个请求预算。
_CONNECT_TIMEOUT_S = 15.0
# 取消轮询间隔（秒）：**这就是「点停止 → 真断连」的延迟上限**。
# 100ms 足够让人感觉是瞬时的，又不会为一次请求空转几千次。
_CANCEL_POLL_S = 0.1


class AiError(RuntimeError):
    """AI 调用失败。``retryable`` 表示"换一次可能就好"（429/5xx/网络）。

    ``kind`` 是给接口层映射稳定错误码用的**机器可读**标签（``timeout`` /
    ``auth`` / ``rate`` / ``upstream`` / ``bad_output``）。不用 message 文本判断，
    改文案时不会连带把错误码弄错。
    """

    def __init__(
        self,
        message: str,
        *,
        status: int = 0,
        retryable: bool = False,
        detail: str = "",
        kind: str = "",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.retryable = retryable
        self.detail = (detail or "")[:DETAIL_LIMIT]
        self.kind = kind


@dataclass
class AiConfig:
    """一次调用需要的全部参数。key 用 ``repr=False`` 防止被顺手打进日志。"""

    base_url: str = ""
    model: str = ""
    api_key: str = field(default="", repr=False)
    timeout_s: float = 120.0
    # 本机 / 局域网的 OpenAI 兼容服务通常不校验 Key。路由层用 is_local_url()
    # 决定是否放行；默认 False 保持云端「必须先配 Key」的旧行为。
    allow_no_key: bool = False

    def ensure_ready(self) -> None:
        scheme = urlparse(self.base_url.strip()).scheme
        if scheme not in ("http", "https"):
            raise AiError("Base URL 必须以 http:// 或 https:// 开头")
        if not self.model.strip():
            raise AiError("还没有填写模型名")
        if not self.api_key.strip() and not self.allow_no_key:
            raise AiError("还没有配置 API Key", status=401)


# 严格重问默认提醒（内容非 JSON 或校验失败时追加到 user 末尾，保持 system 字节不变以命中 KV Prefix Cache）
DEFAULT_STRICT_JSON_HINT = (
    "\n\n上一次输出不符合 JSON 格式要求。请只返回一个合法的 JSON 对象，"
    "不要输出任何解释、不要使用 markdown 代码块。"
)


def is_loopback_url(base_url: str) -> bool:
    """这个地址是否指向本机 loopback（127.0.0.1 / localhost / ::1）。

    本地多模态看图默认只允许发往 loopback，防止敏感帧在无意中通过远程 API 泄露。
    """
    try:
        host = (urlparse((base_url or "").strip()).hostname or "").lower()
    except ValueError:
        return False
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return bool(ipaddress.ip_address(host).is_loopback)
    except ValueError:
        return False


def should_no_think(model: str) -> bool:
    """判断模型名是否属于需要 `/no_think` 软开关的推理系模型（如 Qwen3 / Think 系列）。"""
    lower = (model or "").strip().lower()
    return "qwen" in lower or "think" in lower


def _apply_no_think(text: str, enabled: bool) -> str:
    cleaned = (text or "").rstrip()
    if not enabled:
        return cleaned
    if cleaned.endswith("/no_think"):
        return cleaned
    return f"{cleaned}\n\n/no_think" if cleaned else "/no_think"


def is_local_url(base_url: str) -> bool:
    """这个地址是否指向本机 / 局域网（本地模型不需要 Key）。

    覆盖 LM Studio / Ollama / llama.cpp 常见的监听地址：loopback、RFC1918
    私网、链路本地、`.local` 与 Docker 的 host 别名。解析不出 host 的一律
    当作远程，让 401 的旧保护继续生效。
    """
    try:
        host = (urlparse((base_url or "").strip()).hostname or "").lower()
    except ValueError:
        return False
    if not host:
        return False
    if host in {"localhost", "host.docker.internal"} or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return bool(ip.is_loopback or ip.is_private or ip.is_link_local)


def endpoint(base_url: str) -> str:
    """把「Base URL」补成完整的 chat/completions 地址。

    也接受用户直接粘贴完整端点，避免他们把 `/v1` 写重了。
    """
    url = (base_url or "").strip().rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    return f"{url}/chat/completions"


def _host(base_url: str) -> str:
    try:
        return urlparse(base_url).netloc or "(未知)"
    except ValueError:
        return "(未知)"


# --------------------------------------------------------------------------- 传输


def _note_local_use(cfg: AiConfig) -> None:
    """本机 loopback 请求就是心跳。

    内存生命周期专项（2026-12-12）：本机 LM Studio 的托管模型空闲 300 秒会被自动
    卸载。一次长批处理可能跑几十分钟，期间只有 HTTP 请求能证明「还在用」——
    每次请求都刷新一次空闲计时，空闲巡检就不会把正在推理的 27B 中途卸掉
    （卸掉之后下一次请求直接报「模型未加载」）。
    """
    try:
        if not is_loopback_url(cfg.base_url):
            return
        from .local_model_idle import TRACKER

        TRACKER.touch(cfg.base_url, cfg.model)
    except Exception:  # noqa: BLE001 - 心跳失败绝不能影响真正的请求
        return


def _post(url: str, payload: dict, cfg: AiConfig) -> tuple[int, str]:
    """发一次请求，返回 (状态码, 响应文本)。网络错误统一转成 AiError。"""
    _note_local_use(cfg)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    # 这一行是唯一携带 key 的地方；不要把它复制到日志里。
    # 本地无 Key 服务连空 Authorization 都不发，避免个别网关把空 Bearer 当鉴权失败。
    if cfg.api_key.strip():
        request.add_header("Authorization", f"Bearer {cfg.api_key.strip()}")

    try:
        with urllib.request.urlopen(request, timeout=cfg.timeout_s) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - 读不到响应体不影响上报状态码
            detail = ""
        return exc.code, detail
    except urllib.error.URLError as exc:
        raise AiError(
            f"连不上模型服务：{getattr(exc, 'reason', exc)}", retryable=True, kind="network"
        ) from exc
    except TimeoutError as exc:
        raise AiError("模型服务超时", retryable=True, kind="timeout") from exc
    except OSError as exc:
        raise AiError(f"网络错误：{exc}", retryable=True, kind="network") from exc


def _post_cancelable(
    url: str,
    payload: dict,
    cfg: AiConfig,
    *,
    cancel=None,
) -> tuple[int, str]:
    """发一次请求，**支持中途秒断**。

    为什么不能继续用 ``urllib.request.urlopen``（清单 §2.1 根因 1）：
    urlopen 是「阻塞整读」，`resp.read()` 期间没有任何办法从外面把它停下来。
    用户在界面上点「停止」，代码只能等这块 200 条的请求自己返回 —— 最坏 120 秒，
    体感等同「取消不了」。

    这里的做法是 **http.client + 一个监视线程**：

    - 连接与 ``getresponse()`` 都设置 socket 超时，但按 **0.2 秒切片轮询**取消令牌，
      所以真正生效的是轮询间隔，不是 120 秒总超时；
    - 取消时对 socket 调 ``shutdown(SHUT_RDWR)``：阻塞中的 ``read()`` 会立刻抛
      ``OSError``，连接当场断掉（实测 < 100ms），不依赖服务端配合；
    - 这条路径**不需要服务端流式输出**，所以对任何 OpenAI 兼容网关都成立。

    返回与 :func:`_post` 相同的 ``(状态码, 响应文本)``；4xx/5xx 也照常返回文本，
    由上层决定「是内容问题还是传输问题」。
    """

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise AiError("Base URL 必须以 http:// 或 https:// 开头")
    _note_local_use(cfg)
    host = parsed.hostname or ""
    if not host:
        raise AiError("Base URL 缺少主机名")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    target = parsed.path or "/"
    if parsed.query:
        target = f"{target}?{parsed.query}"

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Content-Length": str(len(body)),
    }
    # 这一行是唯一携带 key 的地方；它不进日志、不进异常文本。
    if cfg.api_key.strip():
        headers["Authorization"] = f"Bearer {cfg.api_key.strip()}"

    connection_cls = (
        http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    )
    conn = connection_cls(host, port, timeout=_CONNECT_TIMEOUT_S)
    stop = threading.Event()

    def _watch() -> None:
        # 轮询间隔就是「点停止 → 真断连」的延迟上限。
        while not stop.wait(_CANCEL_POLL_S):
            if cancel is not None and cancel.is_set():
                _shutdown_socket(conn)
                return

    watcher = None
    if cancel is not None:
        watcher = threading.Thread(target=_watch, name="kikusub-ai-cancel", daemon=True)
        watcher.start()
    try:
        _check_cancel(cancel)
        try:
            conn.connect()
        except OSError as exc:
            _check_cancel(cancel)
            raise AiError(f"连不上模型服务：{exc}", retryable=True) from exc

        # 连接建立后把读超时放宽到调用方的总预算：慢模型可能 60 秒才吐第一个字节。
        _set_socket_timeout(conn, cfg.timeout_s)
        try:
            conn.request("POST", target, body=body, headers=headers)
            resp = conn.getresponse()
        except OSError as exc:
            _check_cancel(cancel)
            raise AiError(f"网络错误：{exc}", retryable=True) from exc

        try:
            raw = resp.read()
        except OSError as exc:
            _check_cancel(cancel)
            raise AiError("连接被中断", retryable=True) from exc
        text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
        return resp.status, text
    finally:
        stop.set()
        if watcher is not None:
            watcher.join(timeout=1.0)
        try:
            conn.close()
        except Exception:  # noqa: BLE001 - 关闭失败不能覆盖真正的错误
            pass


def _shutdown_socket(conn: http.client.HTTPConnection) -> None:
    """把连接底层 socket 直接 shutdown：让阻塞中的 read() 抛 OSError。"""
    sock = getattr(conn, "sock", None)
    if sock is None:
        return
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _set_socket_timeout(conn: http.client.HTTPConnection, timeout_s: float) -> None:
    sock = getattr(conn, "sock", None)
    if sock is None:
        return
    try:
        sock.settimeout(max(1.0, float(timeout_s)))
    except OSError:
        pass


def _wait(seconds: float, cancel) -> None:
    if cancel is None:
        time.sleep(seconds)
        return
    # CancelToken 自带 wait：取消时立刻返回，不用睡满
    cancel.wait(seconds)


def _check_cancel(cancel) -> None:
    if cancel is not None and cancel.is_set():
        raise AiCancelled()


class AiCancelled(RuntimeError):
    """用户取消。与失败区分开：取消不写提案、不报错给用户。"""


# --------------------------------------------------------------------------- 解析


_THINK_RE = re.compile(r"<think\b[^>]*>.*?</think\s*>", re.IGNORECASE | re.DOTALL)
_FENCE_RE = re.compile(r"```[A-Za-z0-9_+.-]*[ \t]*\r?\n?(.*?)```", re.DOTALL)
_SPECIAL_TOKEN_RE = re.compile(r"<\|[^|>]*\|>")
# 有些本地模型会把推理写进 `<think>` 后输出 JSON，但没有闭合标签。JSON 仍以 `{`
# 开始，所以兜底逻辑照常；这里只处理有闭合标签的常见情况，避免误删正文。


def _strip_reasoning(text: str) -> str:
    """剥掉 `qwen3` / `deepseek-r1` 一类模型外露的 `<think>…</think>`。"""
    cleaned = _THINK_RE.sub("", text)
    cleaned = _SPECIAL_TOKEN_RE.sub("", cleaned)
    return cleaned


def _strip_code_fences(text: str) -> str:
    """剥掉 Markdown ```json 围栏；支持围栏前后还有说明文字。"""
    match = _FENCE_RE.search(text)
    if match:
        return match.group(1)
    cleaned = re.sub(r"^\s*```[A-Za-z0-9_+.-]*[ \t]*", "", text)
    return re.sub(r"```\s*$", "", cleaned)


_TRAILING_COMMA_RE = re.compile(r",\s*([\]}])")
_STRAY_INDEX_BRACKET_RE = re.compile(r'\[(\d+)\],\s*"')


def _parse_prefilled_json(assistant_prefill: str, content: str) -> dict:
    """把 assistant 前缀与模型续写拼接并解析为 JSON 对象。

    真实本地模型在 ``{"items":[`` 或 ``{"edits":[`` 前缀下续写紧凑嵌套数组
    ``[[i,"译文"],...]`` 时，偶发出现以下确定性收尾残缺：
    - 闭合内层 ``]`` 后直接写了 ``}``，漏掉外层数组闭合 ``]``（``...]}`` 而非 ``...]]}``）；
    - 闭合外层 ``]`` 后漏掉外层 ``}``（``...]]`` 或 ``...]``）；
    - 末项之后多了一个尾随逗号（``,]}``）。

    这里只做严格可验证的结构收尾补全（必须通过 ``json.loads`` 校验且为 ``dict``），
    绝不猜测性改写正文内容。
    """
    stripped = content.lstrip()
    prefill_l = assistant_prefill.lstrip()
    if prefill_l and stripped.startswith(prefill_l):
        try:
            return json_from_text(content)
        except AiError:
            joined = content
    else:
        joined = assistant_prefill + content
    candidates: list[str] = [joined]
    no_comma = _TRAILING_COMMA_RE.sub(r"\1", joined)
    if no_comma != joined:
        candidates.append(no_comma)

    if prefill_l.startswith("{"):
        for base in list(candidates):
            r = base.rstrip()
            if r.endswith("]}"):
                # 嵌套数组收尾漏了一个外层 `]`：`{"items":[[1,"a"],[2,"b"]}` → `...]]}`
                candidates.append(r[:-1] + "]}")
            elif r.endswith("]"):
                candidates.append(r + "}")
                candidates.append(r + "]}")
            elif r.endswith("}"):
                # 括号计数明确差一个 `]`（例如 `{"items":[...}`）
                if r.count("[") == r.count("]") + 1:
                    candidates.append(r[:-1] + "]}")

    seen: set[str] = set()
    for cand in candidates:
        if cand in seen:
            continue
        seen.add(cand)
        try:
            return json_from_text(cand)
        except AiError:
            continue
    if prefill_l.startswith("{"):
        for cand in candidates:
            if not _STRAY_INDEX_BRACKET_RE.search(cand):
                continue
            fixed = _STRAY_INDEX_BRACKET_RE.sub(r'[\1,"', cand)
            if fixed in seen:
                continue
            seen.add(fixed)
            try:
                return json_from_text(fixed)
            except AiError:
                continue
    return json_from_text(content)


def json_from_text(text: str) -> dict:
    """从模型输出里取出 JSON 对象。

    真实模型经常包一层 ```json 围栏、外露 `<think>` 推理，或在前后加一句"好的"。
    这里依次剥掉围栏 / 推理块 / 特殊 token，再做一次 `{…}` 兜底；仍失败就抛
    AiError——**不做猜测性修复**，宁可让上层重试。
    """
    raw = _strip_code_fences(_strip_reasoning((text or "").strip().lstrip("\ufeff"))).strip()
    try:
        data = json.loads(raw)
    except ValueError:
        start, end = raw.find("{"), raw.rfind("}")
        if start < 0 or end <= start:
            raise AiError("模型返回的内容不是 JSON")
        try:
            data = json.loads(raw[start : end + 1])
        except ValueError as exc:
            raise AiError("模型返回的内容不是 JSON") from exc
    if not isinstance(data, dict):
        raise AiError("模型应返回一个 JSON 对象")
    return data


def _extract_response_parts(body: str) -> tuple[str, str, dict | None]:
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise AiError("模型服务返回的不是 JSON", detail=body) from exc
    choices = data.get("choices") if isinstance(data, dict) else None
    if not choices:
        raise AiError("模型服务没有返回 choices", detail=body)
    message = choices[0].get("message") or {}
    raw_content = message.get("content")
    if isinstance(raw_content, list):  # 少数网关把内容拆成 parts
        raw_content = "".join(
            part.get("text", "") for part in raw_content if isinstance(part, dict)
        )
    reasoning = message.get("reasoning_content")
    reasoning_str = reasoning if isinstance(reasoning, str) else ""
    content = raw_content if isinstance(raw_content, str) else ""
    if not content.strip() and reasoning_str.strip():
        # 少数推理模型（Qwen3 / R1 一类）把最终答案也写进 reasoning_content，
        # content 留空。这里兜底读一次；如果里面没有 JSON，上层仍会重问/报错。
        content = reasoning_str
    if not content.strip():
        raise AiError("模型返回了空内容")
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else None
    return content, reasoning_str, usage


def _extract_content(body: str) -> str:
    content, _reasoning, _usage = _extract_response_parts(body)
    return content


def _emit_exchange(
    on_exchange: Callable[[dict[str, Any]], None] | None,
    record: dict[str, Any],
) -> None:
    if on_exchange is None:
        return
    try:
        on_exchange(record)
    except Exception:  # noqa: BLE001 - 观察者回调异常绝不影响主链路
        log.warning("AI 交互留痕回调异常", exc_info=True)


# --------------------------------------------------------------------------- 对外


def _dispatch_json(
    cfg: AiConfig,
    messages: list[dict[str, Any]],
    *,
    cancel=None,
    retries: int = 2,
    temperature: float = 0.2,
    assistant_prefill: str = "",
    max_tokens: int | None = None,
    seed: int | None = None,
    use_response_format: bool = True,
    prompt_chars: int = 0,
    image_count: int = 0,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    images_bytes: list[bytes] | tuple[bytes, ...] | None = None,
    trace_meta: dict[str, Any] | None = None,
) -> dict:
    """统一发送 chat/completions 请求并解析为 JSON 对象。

    日志只记录 host / model / 耗时 / 字符数 / 图片数，绝不记录密钥、正文或图片字节。
    若调用方显式传入 ``on_exchange``（仅用于本机 LM Studio 留痕），则把单次完整往返
    移交给留痕器，仍绝不传递 ``api_key``。
    """
    cfg.ensure_ready()
    url = endpoint(cfg.base_url)
    final_messages = list(messages)
    if assistant_prefill:
        # 本地 Qwen 一类推理模型在“自由生成”时会把答案全写进 reasoning_content，
        # content 为空；用 assistant 前缀把回复钉死在 JSON 上，模型会直接续写。
        final_messages.append({"role": "assistant", "content": assistant_prefill})
    payload: dict[str, Any] = {
        "model": cfg.model,
        "messages": final_messages,
        "temperature": temperature,
        "stream": False,
    }
    if use_response_format and not assistant_prefill:
        payload["response_format"] = {"type": "json_object"}
    if max_tokens is not None and int(max_tokens) > 0:
        payload["max_tokens"] = int(max_tokens)
    if seed is not None:
        payload["seed"] = int(seed)

    started = time.perf_counter()
    last: AiError | None = None
    plain_tried = False

    def _trace(
        *,
        ok: bool,
        attempt_idx: int,
        http_status: int | None = None,
        raw_content: str = "",
        reasoning_content: str = "",
        parsed_obj: dict | None = None,
        usage: dict | None = None,
        error: str = "",
    ) -> None:
        _emit_exchange(
            on_exchange,
            {
                "host": _host(cfg.base_url),
                "model": cfg.model,
                "messages": final_messages,
                "assistant_prefill": assistant_prefill,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "http_status": http_status,
                "ok": ok,
                "attempt": attempt_idx,
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
                "raw_content": raw_content,
                "reasoning_content": reasoning_content,
                "parsed": parsed_obj,
                "usage": usage,
                "error": error,
                "images_bytes": list(images_bytes) if images_bytes else [],
                "trace_meta": dict(trace_meta or {}),
            },
        )

    for attempt in range(retries + 1):
        _check_cancel(cancel)
        try:
            # 可中断传输：取消时立刻断 socket，不再等整块读完（清单 §2.1）。
            # 走模块级名字查找（而不是直接引用局部符号），测试才能继续用替身挡网络。
            status, body = _post_cancelable(url, payload, cfg, cancel=cancel)
        except AiError as exc:
            last = exc
            if not exc.retryable or attempt >= retries:
                _trace(ok=False, attempt_idx=attempt, http_status=exc.status or None, error=exc.message)
                raise
            _wait(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)], cancel)
            continue

        # 兼容网关 / 本地推理服务对 response_format 的支持不一致：DeepSeek 只要求
        # prompt 里出现 json，LM Studio / llama.cpp / 部分网关直接 400/404/422。
        # 先去掉该字段重发一次，不占重试次数；若错误另有原因，下一次会如实上报。
        if (
            status in (400, 404, 422)
            and not plain_tried
            and "response_format" in payload
        ):
            plain_tried = True
            payload.pop("response_format", None)
            log.info(
                "首次请求被拒，已去掉 response_format 重试 | host=%s | %s",
                _host(cfg.base_url),
                (body or "").strip()[:120],
            )
            continue

        if status == 429 or status >= 500:
            last = AiError(
                f"模型服务暂时不可用（{status}）",
                status=status,
                retryable=True,
                detail=body,
                kind="rate" if status == 429 else "upstream",
            )
            if attempt >= retries:
                _trace(ok=False, attempt_idx=attempt, http_status=status, raw_content=body, error=last.message)
                raise last
            _wait(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)], cancel)
            continue

        if status >= 400:
            kind = "auth" if status in (401, 403) else "rate" if status == 429 else "upstream"
            err = AiError(
                f"模型服务拒绝了请求（{status}）", status=status, detail=body, kind=kind
            )
            _trace(
                ok=False,
                attempt_idx=attempt,
                http_status=status,
                raw_content=body,
                error=f"{err.message}{('：' + err.detail) if err.detail else ''}",
            )
            raise err

        try:
            content, reasoning_content, usage = _extract_response_parts(body)
        except AiError as exc:
            _trace(ok=False, attempt_idx=attempt, http_status=status, raw_content=body, error=exc.message)
            raise

        try:
            if assistant_prefill:
                parsed = _parse_prefilled_json(assistant_prefill, content)
            else:
                parsed = json_from_text(content)
        except AiError as exc:
            _trace(
                ok=False,
                attempt_idx=attempt,
                http_status=status,
                raw_content=content,
                reasoning_content=reasoning_content,
                usage=usage,
                error=exc.message,
            )
            raise

        _trace(
            ok=True,
            attempt_idx=attempt,
            http_status=status,
            raw_content=content,
            reasoning_content=reasoning_content,
            parsed_obj=parsed,
            usage=usage,
        )
        if image_count > 0:
            log.info(
                "AI 视觉调用成功 | host=%s | model=%s | %.1fs | prompt=%d 字 | images=%d",
                _host(cfg.base_url),
                cfg.model,
                time.perf_counter() - started,
                prompt_chars,
                image_count,
            )
        else:
            log.info(
                "AI 调用成功 | host=%s | model=%s | %.1fs | prompt=%d 字",
                _host(cfg.base_url),
                cfg.model,
                time.perf_counter() - started,
                prompt_chars,
            )
        return parsed

    raise last or AiError("AI 调用失败")


def chat_json(
    cfg: AiConfig,
    system: str,
    user: str,
    *,
    cancel=None,
    retries: int = 2,
    temperature: float = 0.2,
    assistant_prefill: str = "",
    no_think: bool = False,
    max_tokens: int | None = None,
    seed: int | None = None,
    use_response_format: bool = True,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    trace_meta: dict[str, Any] | None = None,
) -> dict:
    """发一次对话请求并要求返回 JSON 对象。

    ``retries`` 只覆盖**传输层**失败（429 / 5xx / 网络）。JSON 结构不对属于内容问题，
    由调用方决定要不要重问（`core.ai_polish` 会带上更严格的提醒重试一次）。
    保持 ``system`` 原样不变以利于本机 LM Studio 命中 KV Prefix Cache。
    """
    final_user = _apply_no_think(user, no_think)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": final_user},
    ]
    return _dispatch_json(
        cfg,
        messages,
        cancel=cancel,
        retries=retries,
        temperature=temperature,
        assistant_prefill=assistant_prefill,
        max_tokens=max_tokens,
        seed=seed,
        use_response_format=use_response_format,
        prompt_chars=len(system) + len(final_user),
        on_exchange=on_exchange,
        trace_meta=trace_meta,
    )


def chat_vision_json(
    cfg: AiConfig,
    system: str,
    user_text: str,
    images: list[bytes] | tuple[bytes, ...],
    *,
    mime_type: str = "image/jpeg",
    image_detail: str = "auto",
    allow_remote: bool = False,
    cancel=None,
    retries: int = 1,
    temperature: float = 0.1,
    assistant_prefill: str = "",
    no_think: bool = False,
    max_tokens: int | None = None,
    seed: int | None = None,
    use_response_format: bool = True,
    strict_retry: bool = True,
    strict_hint: str = "",
    validator: Callable[[dict], Any] | None = None,
    on_exchange: Callable[[dict[str, Any]], None] | None = None,
    trace_meta: dict[str, Any] | None = None,
) -> dict:
    """发一次本地多模态（Vision）对话请求并要求返回 JSON 对象。

    - **安全门**：默认只允许发往本机 loopback 地址（127.0.0.1 / localhost / ::1），
      防止敏感帧误发远程 API；仅在调用方显式传入 ``allow_remote=True`` 时放行非本机地址。
    - **Prefix Cache 友好**：固定 ``system`` 字节不变，且将文本指令放在图片块之前、
      重问提示追加在 user 文本末尾。
    - **严格重问**：``strict_retry=True`` 时，若首次回复不是合法 JSON 或未通过
      ``validator`` 校验，自动附加 ``strict_hint`` 严格重问一次；若仍失败则抛出异常。
    """
    cfg.ensure_ready()
    if not allow_remote and not is_loopback_url(cfg.base_url):
        raise AiError(
            "本地视觉分析仅允许连接本机地址（127.0.0.1 / localhost），已拦截发往远程地址的帧数据",
            status=403,
        )
    if not images:
        raise AiError("缺少待分析的图片数据")

    image_parts: list[dict[str, Any]] = []
    safe_mime = (mime_type or "image/jpeg").strip() or "image/jpeg"
    for raw in images:
        if not isinstance(raw, (bytes, bytearray)) or not raw:
            raise AiError("图片数据为空或格式不正确")
        encoded = base64.b64encode(bytes(raw)).decode("ascii")
        img_obj: dict[str, Any] = {"url": f"data:{safe_mime};base64,{encoded}"}
        if image_detail:
            img_obj["detail"] = image_detail
        image_parts.append({"type": "image_url", "image_url": img_obj})

    base_text = (user_text or "").rstrip()
    hint = strict_hint or DEFAULT_STRICT_JSON_HINT
    attempts = 2 if strict_retry else 1
    last_exc: Exception | None = None

    for attempt in range(attempts):
        text_for_try = base_text if attempt == 0 else (base_text + hint)
        final_text = _apply_no_think(text_for_try, no_think)
        user_content: list[dict[str, Any]] = [
            {"type": "text", "text": final_text},
            *image_parts,
        ]
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_content},
        ]
        try:
            parsed = _dispatch_json(
                cfg,
                messages,
                cancel=cancel,
                retries=retries,
                temperature=temperature,
                assistant_prefill=assistant_prefill,
                max_tokens=max_tokens,
                seed=seed,
                use_response_format=use_response_format,
                prompt_chars=len(system) + len(final_text),
                image_count=len(image_parts),
                on_exchange=on_exchange,
                images_bytes=images,
                trace_meta=trace_meta,
            )
            if validator is not None:
                validator(parsed)
            return parsed
        except AiCancelled:
            raise
        except AiError as exc:
            # HTTP 4xx/5xx 或网络错误属于传输/服务层问题，不走内容层严格重问
            if exc.status != 0 or exc.retryable:
                raise
            last_exc = exc
        except ValueError as exc:
            last_exc = exc

        if attempt + 1 < attempts:
            log.warning("视觉模型输出未通过解析/校验，准备严格重问一次：%s", last_exc)

    if isinstance(last_exc, AiError):
        raise last_exc
    raise AiError(f"视觉模型输出不符合要求：{last_exc}") from last_exc


def test_connection(cfg: AiConfig) -> dict:
    """设置页的「测试连接」：一次最小往返，返回耗时供用户判断网络。"""
    started = time.perf_counter()
    chat_json(
        cfg,
        "You output JSON only.",
        '收到就只回这个 JSON，不要别的内容：{"ok": true}',
        retries=0,
    )
    return {
        "ok": True,
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "model": cfg.model,
        "host": _host(cfg.base_url),
    }


def _models_urls(base_url: str) -> list[str]:
    url = (base_url or "").strip().rstrip("/")
    if url.endswith("/chat/completions"):
        url = url[: -len("/chat/completions")]
    if not url:
        return []
    candidates = [f"{url}/models"]
    if not url.endswith("/v1"):
        candidates.append(f"{url}/v1/models")
    return candidates


def list_models(base_url: str, api_key: str = "", provider: str = "") -> dict:
    """拉取 OpenAI 兼容 /models 列表（5 秒超时，过滤排序，严禁记录 api_key）。"""
    del provider  # 预留扩展位，当前统一走 OpenAI-compatible /models
    urls = _models_urls(base_url)
    if not urls:
        raise AiError("请先填写服务地址", retryable=False, kind="config")
    last_err: AiError | None = None
    for idx, url in enumerate(urls):
        request = urllib.request.Request(
            url,
            method="GET",
            headers={"Accept": "application/json"},
        )
        if api_key.strip():
            request.add_header("Authorization", f"Bearer {api_key.strip()}")
        try:
            with urllib.request.urlopen(request, timeout=5.0) as resp:
                raw = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and idx + 1 < len(urls):
                continue
            if exc.code in (401, 403):
                raise AiError("鉴权失败，请检查 API Key", status=exc.code, retryable=False, kind="auth") from exc
            raise AiError(f"拉取模型列表失败（HTTP {exc.code}）", status=exc.code, retryable=False, kind="http") from exc
        except urllib.error.URLError as exc:
            last_err = AiError(f"连不上模型服务：{getattr(exc, 'reason', exc)}", retryable=True, kind="network")
            break
        except TimeoutError:
            last_err = AiError("拉取模型列表超时（5s）", retryable=True, kind="timeout")
            break
        except OSError as exc:
            last_err = AiError(f"网络错误：{exc}", retryable=True, kind="network")
            break

        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise AiError("模型列表响应不是合法 JSON", retryable=False, kind="parse") from exc

        items = data.get("data") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise AiError("模型列表响应缺少 data 数组", retryable=False, kind="parse")
        ids = sorted({
            str(item.get("id") or "").strip()
            for item in items
            if isinstance(item, dict) and str(item.get("id") or "").strip()
        })
        return {"models": ids, "host": _host(base_url)}

    if last_err is not None:
        raise last_err
    raise AiError("未找到可用的 /models 接口", retryable=False, kind="http")
