"""本地 LM Studio 的模型上下文档位与加载/重载。

只服务「单句判定」的本地模型覆盖：前端点「加载 / 重载本地模型」时，先按
LM Studio REST v1 卸载该模型的已加载实例，再以指定 ``context_length`` 重新加载。
**绝不在每次单句判定请求里重载模型**——27B 的加载要数秒并吃满内存。

约束：
- 只接受 loopback 地址（127.0.0.1 / localhost / ::1）；远程 API 或局域网服务
  不执行任何加载操作，返回可读错误。
- 只认 LM Studio 的 ``/api/v1/models``；普通 OpenAI 兼容服务返回 404 时视为
  「不是 LM Studio」，不做任何猜测。
- 不依赖 FastAPI，``ai_client`` 仍然只负责 OpenAI 兼容的 chat/completions。
"""

from __future__ import annotations

import ipaddress
import json
import logging
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger(__name__)

CONTEXT_CHOICES = (2048, 4096, 8192)
DEFAULT_CONTEXT = 2048


class LocalModelError(RuntimeError):
    """本地模型加载失败；消息可直接展示给用户（不包含密钥/大段响应）。"""


def _root(base_url: str) -> str:
    parsed = urllib.parse.urlparse((base_url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise LocalModelError("Base URL 必须以 http:// 或 https:// 开头")
    return f"{parsed.scheme}://{parsed.netloc}"


def is_loopback(base_url: str) -> bool:
    """只有本机 LM Studio 才允许被 KikuSub 重载。"""
    try:
        host = (urllib.parse.urlparse((base_url or "").strip()).hostname or "").lower()
    except ValueError:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _request_json(
    method: str, url: str, payload: dict | None = None, timeout: float = 5.0
) -> dict:
    body = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - 读不到响应体不影响状态码
            detail = ""
        detail = detail.strip().replace("\n", " ")[:240]
        raise LocalModelError(f"LM Studio 返回 {exc.code}{('：' + detail) if detail else ''}") from exc
    except urllib.error.URLError as exc:
        raise LocalModelError(f"连不上 LM Studio：{getattr(exc, 'reason', exc)}") from exc
    except TimeoutError as exc:
        raise LocalModelError("LM Studio 响应超时") from exc
    except OSError as exc:
        raise LocalModelError(f"LM Studio 网络错误：{exc}") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise LocalModelError("LM Studio 返回的不是 JSON") from exc
    if not isinstance(data, dict):
        raise LocalModelError("LM Studio 返回格式不正确")
    return data


def _models(base_url: str, timeout: float = 4.0) -> list[dict]:
    data = _request_json("GET", f"{_root(base_url)}/api/v1/models", timeout=timeout)
    rows = data.get("models")
    if not isinstance(rows, list):
        raise LocalModelError("这个地址不是 LM Studio（缺少 models 列表）")
    return [row for row in rows if isinstance(row, dict)]


def _find_model(rows: list[dict], model: str) -> dict | None:
    wanted = (model or "").strip()
    for row in rows:
        if str(row.get("key") or "") == wanted or str(row.get("id") or "") == wanted:
            return row
    return None


def _loaded_context(row: dict) -> tuple[bool, int | None]:
    instances = row.get("loaded_instances")
    if not isinstance(instances, list) or not instances:
        return False, None
    for instance in instances:
        if not isinstance(instance, dict):
            continue
        config = instance.get("config")
        if isinstance(config, dict):
            value = config.get("context_length")
            if isinstance(value, int) and not isinstance(value, bool):
                return True, value
    return True, None


def _vision_capability(row: dict) -> bool | None:
    """从 LM Studio `/api/v1/models` 条目读取视觉能力（无字段时返回 None）。"""
    caps = row.get("capabilities")
    if isinstance(caps, dict) and isinstance(caps.get("vision"), bool):
        return caps["vision"]
    if isinstance(row.get("vision"), bool):
        return row["vision"]
    return None


def status(base_url: str, model: str) -> dict:
    """只读探测：是否 LM Studio、模型是否已加载、当前 context 与视觉能力。"""
    if not is_loopback(base_url):
        return {"available": False, "reason": "not_local"}
    try:
        rows = _models(base_url)
    except LocalModelError as exc:
        return {"available": False, "reason": "not_lmstudio", "error": exc.args[0]}
    row = _find_model(rows, model)
    if row is None:
        return {
            "available": False,
            "reason": "model_missing",
            "error": f"LM Studio 里没有模型 {model or '(未填写)'}",
        }
    loaded, context_length = _loaded_context(row)
    max_context = row.get("max_context_length")
    return {
        "available": True,
        "loopback": True,
        "model": str(row.get("key") or model),
        "loaded": loaded,
        "context_length": context_length,
        "max_context_length": max_context if isinstance(max_context, int) else None,
        "vision": _vision_capability(row),
    }


def loaded_instance_ids(row: dict) -> list[str]:
    """某个模型条目里已加载实例的 id 列表（无实例返回空表）。"""
    instances = row.get("loaded_instances")
    if not isinstance(instances, list):
        return []
    out: list[str] = []
    for instance in instances:
        if not isinstance(instance, dict):
            continue
        instance_id = str(instance.get("id") or "").strip()
        if instance_id:
            out.append(instance_id)
    return out


def unload(
    base_url: str,
    model: str = "",
    *,
    instance_ids: list[str] | None = None,
    timeout: float = 15.0,
) -> dict:
    """卸载本机 LM Studio 里已加载的模型实例（**释放联动内存的唯一出口**）。

    为什么必须有它（2026-12-12 现场取证）：KikuSub 会自动用 27B 模型加载
    `--ctx-size 2048`（LM Studio 带 `--load-mode mmap+mlock`），而全仓库原本
    只有 `load()`——于是那 16.16 GB 被 `mlock` 钉死在物理内存里，**彻底退出
    KikuSub 也不释放**。`vm_stat` 的 `Pages wired down` 会一直是 20 GB 级别。

    语义：
    - `instance_ids` 给了就只卸这些实例（退出时的 `managed_only=True` 走这条，
      绝不误杀用户在 KikuSub 之外自己加载的模型）；
    - 否则按 `model` 定位该模型的所有已加载实例；
    - 两者都空 = 卸载**所有**模型的已加载实例（设置页「强制释放」）。
    - LM Studio 没启动 / 连接被拒：返回 `reason="not_running"` 的**成功**结果，
      绝不抛错——退出路径上任何异常都会变成「⌘Q 卡住」。
    """
    if not is_loopback(base_url):
        raise LocalModelError("只有本机 LM Studio 支持卸载模型；远程地址不会执行该操作")
    wanted = [str(item).strip() for item in (instance_ids or []) if str(item).strip()]
    try:
        rows = _models(base_url, timeout=min(4.0, max(0.5, timeout)))
    except LocalModelError as exc:
        return {
            "ok": True,
            "unloaded": [],
            "already_unloaded": True,
            "reason": "not_running",
            "error": exc.args[0] if exc.args else "",
        }

    targets: list[tuple[str, str]] = []  # (model_key, instance_id)
    if wanted:
        for row in rows:
            key = str(row.get("key") or row.get("id") or "")
            for instance_id in loaded_instance_ids(row):
                if instance_id in wanted:
                    targets.append((key, instance_id))
        # 实例不在列表里（LM Studio 刚被别人卸掉）也算「已经卸载」。
        missing = [item for item in wanted if item not in {tid for _k, tid in targets}]
    else:
        missing = []
        scope = [row for row in rows if not model.strip() or _find_model([row], model) is not None]
        if model.strip() and not scope:
            return {
                "ok": True,
                "unloaded": [],
                "already_unloaded": True,
                "reason": "model_missing",
                "error": f"LM Studio 里没有模型 {model.strip()}",
            }
        for row in scope:
            key = str(row.get("key") or row.get("id") or "")
            for instance_id in loaded_instance_ids(row):
                targets.append((key, instance_id))

    unloaded: list[str] = []
    failed: list[dict] = []
    for key, instance_id in targets:
        try:
            _request_json(
                "POST",
                f"{_root(base_url)}/api/v1/models/unload",
                {"instance_id": instance_id},
                timeout=max(1.0, timeout),
            )
        except LocalModelError as exc:
            failed.append({"model": key, "instance_id": instance_id, "error": exc.args[0] if exc.args else ""})
            continue
        unloaded.append(instance_id)

    result: dict = {
        "ok": not failed,
        "unloaded": unloaded,
        "already_unloaded": not targets,
        "model": model.strip(),
    }
    if missing:
        result["missing"] = missing
    if failed:
        result["failed"] = failed
        result["error"] = failed[0]["error"]
    return result


def load(base_url: str, model: str, context: int) -> dict:
    """卸载并重载本地模型到指定 context；已在该档位且已加载时直接返回。"""
    if context not in CONTEXT_CHOICES:
        raise LocalModelError(f"上下文档位只能是 {', '.join(map(str, CONTEXT_CHOICES))}")
    if not is_loopback(base_url):
        raise LocalModelError("只有本机 LM Studio 支持重载模型；远程地址不会执行该操作")
    rows = _models(base_url)

    row = _find_model(rows, model)
    if row is None:
        raise LocalModelError(f"LM Studio 里没有模型 {model or '(未填写)'}")
    loaded, current = _loaded_context(row)
    if loaded and current == context:
        _note_managed(base_url, str(row.get("key") or model))
        return {
            "ok": True,
            "reloaded": False,
            "model": str(row.get("key") or model),
            "context_length": context,
        }

    instances = row.get("loaded_instances")
    if isinstance(instances, list):
        for instance in instances:
            if not isinstance(instance, dict):
                continue
            instance_id = str(instance.get("id") or "").strip()
            if not instance_id:
                continue
            _request_json(
                "POST",
                f"{_root(base_url)}/api/v1/models/unload",
                {"instance_id": instance_id},
                timeout=30.0,
            )

    response = _request_json(
        "POST",
        f"{_root(base_url)}/api/v1/models/load",
        {"model": model.strip(), "context_length": context},
        timeout=180.0,
    )
    if response.get("error"):
        error = response.get("error")
        message = ""
        if isinstance(error, dict):
            message = str(error.get("message") or "")
        raise LocalModelError(message or "LM Studio 加载模型失败")

    after = status(base_url, model)
    if after.get("available") and after.get("context_length") not in (None, context):
        raise LocalModelError(
            f"模型已加载，但 LM Studio 报告的 context 是 {after.get('context_length')}，不是 {context}"
        )
    load_time = response.get("load_time_seconds")
    _note_managed(base_url, str(row.get("key") or model))
    return {
        "ok": True,
        "reloaded": True,
        "model": str(row.get("key") or model),
        "context_length": context,
        "load_time_seconds": load_time if isinstance(load_time, (int, float)) else None,
    }


def _note_managed(base_url: str, model: str) -> None:
    """把「这个模型是 KikuSub 加载/在用的」记进托管表。

    退出时只卸托管模型，所以这一笔必须由 `load()` 自己记——所有调用方
    （设置页重载 / 本地短批 / 看图前 ensure_context）都不必各自记得调。
    延迟 import 是为了避免 `local_model_idle` ↔ `ai_local_model` 的循环导入。
    """
    try:
        from .local_model_idle import TRACKER

        TRACKER.note_loaded(base_url, model)
    except Exception:  # noqa: BLE001 - 登记失败不影响加载本身
        log.debug("登记托管模型失败（忽略）", exc_info=True)
