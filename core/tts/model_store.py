"""克隆 TTS 权重下载与卸载：后台线程 + 目录大小进度 + 安全清理。

支持多套克隆模型（OmniVoice / ZONOS3-Mini）共用同一套下载、校验与卸载机制：
不占用转写/导出的单槽任务队列，独立守护线程执行，重启后靠 ``installed()`` 重新判定。
"""

from __future__ import annotations

import logging
import shutil
import threading
from pathlib import Path
from typing import Callable, Sequence

from .clone_engine import REPO_ID, missing_model_files

log = logging.getLogger(__name__)

# 拿不到远端文件清单时的兜底期望值（OmniVoice: model 2.45GB + tokenizer 0.8GB）。
FALLBACK_BYTES = int(3.3 * 1024**3)
POLL_SECONDS = 1.0


def _dir_size(root: Path) -> int:
    total = 0
    try:
        for path in root.rglob("*"):
            if path.is_file():
                try:
                    total += path.stat().st_size
                except OSError:
                    continue
    except OSError:
        return total
    return total


class ModelDownloader:
    def __init__(
        self,
        model_dir: Path | str,
        *,
        repo_id: str = REPO_ID,
        label: str = "OmniVoice",
        fallback_bytes: int = FALLBACK_BYTES,
        missing_fn: Callable[[Path], list[str]] | None = None,
        allow_patterns: Sequence[str] | None = None,
        flatten_subdir: str = "",
    ) -> None:
        self.model_dir = Path(model_dir).expanduser()
        self.repo_id = repo_id
        self.label = label
        self.fallback_bytes = int(fallback_bytes)
        self._missing_fn = missing_fn or missing_model_files
        self.allow_patterns = tuple(allow_patterns) if allow_patterns else None
        self.flatten_subdir = flatten_subdir.strip("/ ")
        # RLock：``start()`` 在锁内会回读 ``status()``（同样加锁），普通 Lock 会死锁。
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._status: dict = {
            "status": "idle",
            "percent": 0,
            "stage": "",
            "error": "",
            "bytes": 0,
            "total": 0,
        }
        if self.installed():
            self._status.update(status="done", percent=100, stage="模型已就绪")

    def installed(self) -> bool:
        return not self.missing_files()

    def missing_files(self) -> list[str]:
        return list(self._missing_fn(self.model_dir))

    def verify(self) -> dict:
        """只读校验：不下载、不占任务槽，给设置页「校验 / 补齐」用。"""
        missing = self.missing_files()
        return {
            "installed": not missing,
            "missing": missing,
            "model_dir": str(self.model_dir),
            "repo": self.repo_id,
            "bytes": _dir_size(self.model_dir),
        }

    def status(self) -> dict:
        with self._lock:
            payload = dict(self._status)
        payload["installed"] = self.installed()
        payload["missing"] = self.missing_files()
        payload["model_dir"] = str(self.model_dir)
        payload["repo"] = self.repo_id
        if payload["installed"]:
            payload["status"] = "done"
            payload["percent"] = 100
        elif payload["status"] == "done":
            # 文件被卸载或手动移除后回落到 idle
            payload["status"] = "idle"
            payload["percent"] = 0
            payload["stage"] = ""
        return payload

    def start(self) -> dict:
        with self._lock:
            if self.installed():
                self._status.update(status="done", percent=100, stage="模型已就绪")
                return self.status()
            if self._thread is not None and self._thread.is_alive():
                return self.status()
            self._status.update(
                status="running", percent=0, stage="连接 Hugging Face…", error=""
            )
            self._thread = threading.Thread(
                target=self._run, name=f"kikusub-tts-dl-{self.label}", daemon=True
            )
            self._thread.start()
        return self.status()

    def uninstall(self) -> dict:
        """删除模型目录里的权重文件释放磁盘；正在下载时拒绝。"""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise RuntimeError(f"{self.label} 正在下载中，请稍后再卸载")
            freed = _dir_size(self.model_dir)
            if self.model_dir.exists():
                shutil.rmtree(self.model_dir, ignore_errors=False)
            self._status.update(
                status="idle",
                percent=0,
                stage="",
                error="",
                bytes=0,
                total=0,
            )
        log.info("已卸载 TTS 模型 | label=%s freed=%.1fMB dir=%s", self.label, freed / (1024 * 1024), self.model_dir)
        return {
            "ok": True,
            "freed_bytes": freed,
            "model_dir": str(self.model_dir),
            "installed": self.installed(),
        }

    # -- 内部 ---------------------------------------------------------------

    def _set(self, **fields) -> None:
        with self._lock:
            self._status.update(fields)

    def _remote_total(self) -> int:
        try:
            from huggingface_hub import HfApi

            info = HfApi().model_info(self.repo_id, files_metadata=True)
            siblings = info.siblings or []
            if self.allow_patterns:
                wanted = set(self.allow_patterns)
                total = sum(int(item.size or 0) for item in siblings if item.rfilename in wanted)
            else:
                total = sum(int(item.size or 0) for item in siblings)
            return total or self.fallback_bytes
        except Exception:  # noqa: BLE001 —— 进度兜底，不影响下载本身
            return self.fallback_bytes

    def _poll(self, stop: threading.Event, total: int) -> None:
        while not stop.wait(POLL_SECONDS):
            size = _dir_size(self.model_dir)
            percent = min(99, int(size * 100 / max(1, total)))
            with self._lock:
                if self._status["status"] != "running":
                    return
                self._status["bytes"] = size
                self._status["total"] = total
                self._status["percent"] = max(self._status["percent"], percent)
                self._status["stage"] = f"正在下载 {self.label} 权重…"

    def _flatten_if_needed(self) -> None:
        if not self.flatten_subdir:
            return
        sub = self.model_dir / self.flatten_subdir
        if not sub.is_dir():
            return
        for child in list(sub.iterdir()):
            dest = self.model_dir / child.name
            if child.is_file():
                if dest.exists():
                    dest.unlink()
                child.replace(dest)
        try:
            sub.rmdir()
        except OSError:
            pass

    def _run(self) -> None:
        total = self._remote_total()
        self._set(total=total, stage=f"正在下载 {self.label} 权重…")
        stop = threading.Event()
        poller = threading.Thread(
            target=self._poll,
            args=(stop, total),
            name=f"kikusub-tts-dl-poll-{self.label}",
            daemon=True,
        )
        poller.start()
        try:
            from huggingface_hub import snapshot_download

            self.model_dir.mkdir(parents=True, exist_ok=True)
            kwargs: dict = {
                "repo_id": self.repo_id,
                "local_dir": str(self.model_dir),
                "max_workers": 2,
            }
            if self.allow_patterns:
                kwargs["allow_patterns"] = list(self.allow_patterns)
            else:
                kwargs["ignore_patterns"] = ["*.md", ".gitattributes"]
            snapshot_download(**kwargs)
            self._flatten_if_needed()
            if not self.installed():
                missing = self.missing_files()
                raise RuntimeError("下载完成但缺少文件：" + "、".join(missing))
            self._set(
                status="done",
                percent=100,
                stage="模型已就绪",
                bytes=_dir_size(self.model_dir),
            )
            log.info("%s 模型下载完成 | %s", self.label, self.model_dir)
        except Exception as exc:  # noqa: BLE001
            self._set(status="error", stage="下载失败", error=f"{type(exc).__name__}: {exc}")
            log.warning("%s 模型下载失败：%s", self.label, exc)
        finally:
            stop.set()
            with self._lock:
                self._status["total"] = total
