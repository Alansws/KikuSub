"""全局用户资产持久化快照与可逆回滚引擎（零框架依赖）。

纳管 4 类跨影片用户资产：
- ``lexicon``：个人词库（``lexicon.json``）
- ``style``：翻译风格校准库（``translation_style.json``）
- ``prompts``：提示词模板库（``prompts.json``）
- ``glossary_global``：全局专名词表（``outputs/glossary/global.glossary.json``）

只依赖 Python 标准库 + ``core.paths`` / ``core.textio``，不反向依赖 ``server/`` 或 ``tools/``。
快照索引与 ``.json.gz`` 正文均以 ``0600`` 权限原子落盘，索引仅存元数据与轻量 ``summary`` 计数
（不含任何台词/词条正文），天然满足敏感模式零泄露口径。
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import paths
from .textio import write_text_atomic

log = logging.getLogger(__name__)

DOMAINS: tuple[str, ...] = ("lexicon", "style", "prompts", "glossary_global")
SOURCES: tuple[str, ...] = ("auto", "manual", "pre_restore")
MAX_AUTO_PER_DOMAIN = 30
MAX_PINNED_PER_DOMAIN = 20
AUTO_COALESCE_SECONDS = 300.0
ENV_SNAPSHOTS_DIR = "KIKUSUB_ASSET_SNAPSHOTS_DIR"
_INDEX_NAME = "index.json"

_LOCK = threading.RLock()


def chmod_private(path: Path) -> None:
    """将文件收紧为 0600（仅当前用户可读写）；失败时静默忽略。"""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _validate_domain(domain: str) -> str:
    key = str(domain or "").strip()
    if key not in DOMAINS:
        raise ValueError(f"不支持的资产域：{key!r}（可选：{', '.join(DOMAINS)}）")
    return key


def snapshots_root(base_dir: Path | None = None) -> Path:
    """返回快照库根目录；优先读取 ``KIKUSUB_ASSET_SNAPSHOTS_DIR``。"""
    env = (os.environ.get(ENV_SNAPSHOTS_DIR) or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    if base_dir is not None:
        return Path(base_dir).expanduser().resolve() / "asset_snapshots"
    return paths.SETTINGS_PATH.parent / "asset_snapshots"


def _is_under(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def resolve_root_for_source(source_path: Path, *, root: Path | None = None) -> Path:
    """为写前自动快照解析目标根目录（防 ``glossary_global`` 读写分裂 + 保证测试隔离）。"""
    if root is not None:
        return Path(root).expanduser().resolve()
    env = (os.environ.get(ENV_SNAPSHOTS_DIR) or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    resolved = Path(source_path).expanduser().resolve()
    data_dir = paths.SETTINGS_PATH.parent.resolve()
    output_dir = paths.OUTPUT_DIR.resolve()
    if _is_under(resolved, data_dir) or _is_under(resolved, output_dir):
        return data_dir / "asset_snapshots"
    if resolved.parent.name == "glossary":
        return resolved.parent.parent / "asset_snapshots"
    return resolved.parent / "asset_snapshots"


def _domain_dir(domain: str, root: Path) -> Path:
    return root / _validate_domain(domain)


def _index_path(domain: str, root: Path) -> Path:
    return _domain_dir(domain, root) / _INDEX_NAME


def _blob_path(domain: str, snapshot_id: str, root: Path) -> Path:
    sid = str(snapshot_id or "").strip()
    if not sid or "/" in sid or "\\" in sid or ".." in sid or sid.startswith("."):
        raise ValueError(f"非法的快照 ID：{snapshot_id!r}")
    base = _domain_dir(domain, root).resolve()
    candidate = (base / f"{sid}.json.gz").resolve()
    if not candidate.is_relative_to(base):
        raise ValueError(f"快照路径越界：{snapshot_id!r}")
    return candidate


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    chmod_private(path)


def _load_index(domain: str, root: Path) -> list[dict]:
    idx_path = _index_path(domain, root)
    if not idx_path.exists():
        return []
    try:
        raw = json.loads(idx_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("资产快照索引损坏，视为空列表 | %s", idx_path)
        return []
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict) and item.get("id")]


def _save_index(domain: str, root: Path, entries: list[dict]) -> None:
    idx_path = _index_path(domain, root)
    idx_path.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(idx_path, json.dumps(entries, ensure_ascii=False, indent=2) + "\n")
    chmod_private(idx_path)


def summarize_payload(domain: str, data: Any) -> dict[str, int]:
    """生成不含正文内容的轻量计数摘要，满足敏感模式零泄露。"""
    key = _validate_domain(domain)
    if not isinstance(data, dict):
        return {}
    if key == "lexicon":
        cards = data.get("cards") if isinstance(data.get("cards"), list) else []
        fillers = data.get("fillers") if isinstance(data.get("fillers"), dict) else {}
        extra = fillers.get("extra") if isinstance(fillers.get("extra"), list) else []
        muted = fillers.get("muted") if isinstance(fillers.get("muted"), list) else []
        return {"cards": len(cards), "fillers_extra": len(extra), "fillers_muted": len(muted)}
    if key == "style":
        profiles = data.get("profiles") if isinstance(data.get("profiles"), list) else []
        examples = data.get("examples") if isinstance(data.get("examples"), list) else []
        term_prefs = data.get("term_prefs") if isinstance(data.get("term_prefs"), list) else []
        return {
            "profiles": len(profiles),
            "examples": len(examples),
            "term_prefs": len(term_prefs),
        }
    if key == "prompts":
        templates = data.get("templates") if isinstance(data.get("templates"), list) else []
        return {"templates": len(templates)}
    if key == "glossary_global":
        entities = data.get("entities") if isinstance(data.get("entities"), list) else []
        return {"entities": len(entities)}
    return {}


def _is_empty_summary(summary: dict[str, int]) -> bool:
    return not summary or sum(int(v) for v in summary.values()) == 0


def _sorted_entries(entries: list[dict]) -> list[dict]:
    return sorted(
        entries,
        key=lambda item: (float(item.get("created_at") or 0.0), str(item.get("id") or "")),
        reverse=True,
    )


def _prune_entries(domain: str, root: Path, entries: list[dict]) -> list[dict]:
    auto_items = _sorted_entries([e for e in entries if e.get("source") == "auto"])
    pinned_items = _sorted_entries([e for e in entries if e.get("source") != "auto"])
    keep_auto = auto_items[:MAX_AUTO_PER_DOMAIN]
    keep_pinned = pinned_items[:MAX_PINNED_PER_DOMAIN]
    drop_items = auto_items[MAX_AUTO_PER_DOMAIN:] + pinned_items[MAX_PINNED_PER_DOMAIN:]
    for item in drop_items:
        snap_id = str(item.get("id") or "")
        if snap_id:
            try:
                _blob_path(domain, snap_id, root).unlink(missing_ok=True)
            except (OSError, ValueError):
                pass
    return _sorted_entries(keep_auto + keep_pinned)


def _resolve_snapshot_id(domain: str, snapshot_id: str, entries: list[dict]) -> str:
    wanted = str(snapshot_id or "").strip()
    if not wanted:
        raise KeyError(f"快照 ID 不能为空（域：{domain}）")
    if wanted == "latest":
        ordered = _sorted_entries(entries)
        if not ordered:
            raise KeyError(f"域 {domain} 暂无任何快照")
        return str(ordered[0]["id"])
    for item in entries:
        if item.get("id") == wanted:
            return wanted
    raise KeyError(f"未找到快照：{domain}/{wanted}")


def create_snapshot(
    domain: str,
    source_path: str | Path,
    *,
    source: str = "manual",
    label: str = "",
    root: Path | None = None,
) -> dict | None:
    """为指定资产文件创建一份落盘 gzip 快照。

    - ``auto`` 模式下遇到空库或损坏 JSON 会静默跳过（返回 ``None``），避免污染有效基线；
    - ``manual`` / ``pre_restore`` 允许为空库打点；损坏 JSON 抛 ``ValueError``。
    """
    key = _validate_domain(domain)
    src = str(source or "manual").strip()
    if src not in SOURCES:
        raise ValueError(f"不支持的快照来源：{src!r}")
    path = Path(source_path)
    if not path.exists() or not path.is_file():
        return None
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError:
        if src == "auto":
            return None
        raise
    try:
        parsed = json.loads(raw_text)
    except ValueError as exc:
        if src == "auto":
            log.warning("资产文件 JSON 损坏，跳过自动快照 | %s", path)
            return None
        raise ValueError(f"资产文件 JSON 无法解析：{path}") from exc

    summary = summarize_payload(key, parsed)
    if src == "auto" and _is_empty_summary(summary):
        return None

    raw_bytes = raw_text.encode("utf-8")
    digest = hashlib.sha256(raw_bytes).hexdigest()
    now = time.time()
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now))
    snap_id = f"snap_{stamp}_{secrets.token_hex(3)}"
    target_root = Path(root).expanduser().resolve() if root is not None else snapshots_root()

    compressed = gzip.compress(raw_bytes, compresslevel=6)
    entry = {
        "id": snap_id,
        "domain": key,
        "created_at": now,
        "source": src,
        "label": str(label or "").strip()[:120],
        "sha256": digest,
        "size_bytes": len(compressed),
        "summary": summary,
        "pinned": src != "auto",
    }

    with _LOCK:
        _write_bytes_atomic(_blob_path(key, snap_id, target_root), compressed)
        entries = _load_index(key, target_root)
        entries.append(entry)
        pruned = _prune_entries(key, target_root, entries)
        _save_index(key, target_root, pruned)
    return dict(entry)


def capture_before_write(
    domain: str,
    source_path: str | Path,
    *,
    label: str = "",
    root: Path | None = None,
    coalesce_seconds: float = AUTO_COALESCE_SECONDS,
) -> dict | None:
    """写前自动兜底钩子：内容去重 + 5 分钟突发合并；任何异常仅记录告警绝不阻断写盘。"""
    try:
        key = _validate_domain(domain)
        path = Path(source_path)
        if not path.exists() or not path.is_file():
            return None
        target_root = resolve_root_for_source(path, root=root)
        raw_bytes = path.read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        now = time.time()
        with _LOCK:
            entries = _sorted_entries(_load_index(key, target_root))
            latest = entries[0] if entries else None
            if latest is not None:
                if latest.get("sha256") == digest:
                    return None
                if latest.get("source") == "auto":
                    age = now - float(latest.get("created_at") or 0.0)
                    if age < coalesce_seconds:
                        return None
            return create_snapshot(key, path, source="auto", label=label, root=target_root)
    except Exception as exc:  # noqa: BLE001 - 快照失败绝不能阻断正常资产落盘
        log.warning("写前自动快照失败（已跳过） | domain=%s | path=%s | err=%s", domain, source_path, exc)
        return None


def list_snapshots(
    domain: str = "all",
    *,
    limit: int = 50,
    root: Path | None = None,
) -> list[dict]:
    """按 ``created_at`` 倒序返回元数据列表；支持 ``domain='all'`` 跨 4 域汇总。"""
    target_root = Path(root).expanduser().resolve() if root is not None else snapshots_root()
    selected = DOMAINS if str(domain or "all").strip() == "all" else (_validate_domain(domain),)
    items: list[dict] = []
    with _LOCK:
        for key in selected:
            items.extend(_load_index(key, target_root))
    ordered = _sorted_entries(items)
    cap = max(0, int(limit))
    return [dict(item) for item in ordered[:cap]]


def read_snapshot_raw(
    domain: str,
    snapshot_id: str,
    *,
    root: Path | None = None,
) -> str:
    """解压并校验指定快照，返回原始 JSON 文本（支持 ``snapshot_id='latest'``）。"""
    key = _validate_domain(domain)
    target_root = Path(root).expanduser().resolve() if root is not None else snapshots_root()
    with _LOCK:
        entries = _load_index(key, target_root)
        resolved_id = _resolve_snapshot_id(key, snapshot_id, entries)
        blob = _blob_path(key, resolved_id, target_root)
        if not blob.exists():
            raise KeyError(f"快照文件缺失：{key}/{resolved_id}")
        raw = gzip.decompress(blob.read_bytes()).decode("utf-8")
    return raw


def delete_snapshot(
    domain: str,
    snapshot_id: str,
    *,
    root: Path | None = None,
) -> bool:
    """删除指定快照元数据与对应 ``.json.gz`` 文件。"""
    key = _validate_domain(domain)
    wanted = str(snapshot_id or "").strip()
    if not wanted:
        return False
    target_root = Path(root).expanduser().resolve() if root is not None else snapshots_root()
    with _LOCK:
        entries = _load_index(key, target_root)
        kept = [item for item in entries if item.get("id") != wanted]
        if len(kept) == len(entries):
            return False
        _save_index(key, target_root, _sorted_entries(kept))
        try:
            _blob_path(key, wanted, target_root).unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
    return True


def restore_snapshot(
    domain: str,
    snapshot_id: str,
    target_path: str | Path,
    *,
    root: Path | None = None,
    apply_fn: Callable[[Any], None] | None = None,
) -> dict:
    """可逆恢复快照：先强制打 ``pre_restore`` 备份，再安全写回目标快照。"""
    key = _validate_domain(domain)
    target_root = Path(root).expanduser().resolve() if root is not None else snapshots_root()
    dest = Path(target_path)

    with _LOCK:
        entries = _load_index(key, target_root)
        resolved_id = _resolve_snapshot_id(key, snapshot_id, entries)
        blob = _blob_path(key, resolved_id, target_root)
        if not blob.exists():
            raise KeyError(f"快照文件缺失：{key}/{resolved_id}")
        raw_text = gzip.decompress(blob.read_bytes()).decode("utf-8")
        try:
            parsed = json.loads(raw_text)
        except ValueError as exc:
            raise ValueError(f"快照内容损坏：{key}/{resolved_id}") from exc

        pre_id: str | None = None
        if dest.exists() and dest.is_file():
            try:
                pre_entry = create_snapshot(
                    key,
                    dest,
                    source="pre_restore",
                    label=f"恢复 {resolved_id} 前自动备份",
                    root=target_root,
                )
                pre_id = pre_entry["id"] if pre_entry else None
            except (ValueError, OSError) as exc:
                log.warning(
                    "恢复前现网资产文件损坏，跳过 pre_restore 快照并继续恢复 | domain=%s | path=%s | err=%s",
                    key,
                    dest,
                    exc,
                )

    # 锁顺序不变式：必须先释放 asset_snapshots._LOCK 再调用 apply_fn，
    # 避免 apply_fn 获取 lexicon/style 等域锁时与正常写路径形成 AB-BA 死锁。
    if apply_fn is not None:
        apply_fn(parsed)
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(dest, raw_text)
        chmod_private(dest)

    return {
        "ok": True,
        "domain": key,
        "restored_id": resolved_id,
        "pre_restore_id": pre_id,
        "summary": summarize_payload(key, parsed),
    }


__all__ = [
    "DOMAINS",
    "SOURCES",
    "MAX_AUTO_PER_DOMAIN",
    "MAX_PINNED_PER_DOMAIN",
    "AUTO_COALESCE_SECONDS",
    "ENV_SNAPSHOTS_DIR",
    "chmod_private",
    "snapshots_root",
    "resolve_root_for_source",
    "summarize_payload",
    "create_snapshot",
    "capture_before_write",
    "list_snapshots",
    "read_snapshot_raw",
    "delete_snapshot",
    "restore_snapshot",
]
