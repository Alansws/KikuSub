"""ZONOS3-Mini 极速零样本克隆引擎（Apple Silicon MLX · 独立轻量 worker 进程）。

设计原则（方案 A1）：

- **主进程零 MLX / 零 torch 导入**：本模块只用标准库 + ``core.procutil``，
  启动与只读查询完全不碰 MLX 或 PyTorch；
- **按需拉起独立子进程**：首次合成才启动 ``sidecar --zonos3-worker``（开发态为
  ``python -m core.tts.zonos3_worker``），热启动保持 ~0.4–1.0 秒/句；
- **卸载即 100% 归零内存**：空闲 5 分钟 / 转写或导出启动 / 手动释放内存 /
  切换回 OmniVoice 时直接关闭子进程，权重与 Metal 缓存全部由 macOS 瞬间回收；
- **共用音色库**：直接读取 ``outputs/voices/<id>/ref.wav``，声纹向量缓存到
  同目录的 ``zonos3_emb.npy``（仅 ~1 KB），与 OmniVoice 的 ``prompt.pt`` 互不干扰。
"""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import platform
import sys
import threading
from pathlib import Path
from subprocess import PIPE, TimeoutExpired
from typing import Any

from core.paths import MODELS_DIR, ffmpeg_bin
from core.procutil import (
    CommandCancelled,
    spawn_managed_process,
    terminate_process,
    unregister_process,
)

from .base import EngineUnavailable, TTSVoice, TTSError, clean_text
from .voice_manager import VoiceStore

log = logging.getLogger(__name__)

REPO_ID = "Zyphra/ZONOS3-Mini"
REQUIRED_FILES = (
    "backbone-ptq.gguf",
    "zac-keep2.gguf",
    "spk-encoder.gguf",
)
DOWNLOAD_PATTERNS = (
    "gguf/backbone-ptq.gguf",
    "gguf/zac-keep2.gguf",
    "gguf/spk-encoder.gguf",
    "gguf/steer.gguf",
)
FALLBACK_BYTES = int(1.12 * 1024**3)
MAX_TEXT_CHARS = 300
WORKER_READY_TIMEOUT_S = 90.0
WORKER_SYNTH_TIMEOUT_S = 120.0


def default_zonos3_model_dir() -> Path:
    raw = (os.environ.get("KIKUSUB_ZONOS3_MODEL_DIR") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return MODELS_DIR / "zonos3-mini"


def _find_weight(root: Path, name: str) -> Path | None:
    """兼容扁平目录（models/zonos3-mini/backbone-ptq.gguf）与 gguf 子目录。"""
    for candidate in (root / name, root / "gguf" / name):
        try:
            if candidate.is_file() and candidate.stat().st_size > 0:
                return candidate
        except OSError:
            continue
    return None


def missing_zonos3_files(model_dir: Path | None = None) -> list[str]:
    root = model_dir or default_zonos3_model_dir()
    return [name for name in REQUIRED_FILES if _find_weight(root, name) is None]


def zonos3_model_installed(model_dir: Path | None = None) -> bool:
    return not missing_zonos3_files(model_dir)


def is_apple_silicon() -> bool:
    return sys.platform == "darwin" and platform.machine().lower() in {"arm64", "aarch64"}


def package_installed() -> bool:
    if not is_apple_silicon():
        return False
    for mod in ("mlx", "gguf", "zonos3", "zonos3_mlx"):
        try:
            if importlib.util.find_spec(mod) is None:
                return False
        except (ImportError, ValueError):
            return False
    return True


def _worker_command(model_dir: Path) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--zonos3-worker", "--model-dir", str(model_dir)]
    return [sys.executable, "-m", "core.tts.zonos3_worker", "--model-dir", str(model_dir)]


def _readline_timeout(stream, timeout_s: float) -> str | None:
    """带超时的单行读取（用守护线程避免阻塞死锁）。"""
    box: list[str | None] = [None]
    err: list[BaseException] = []

    def _read() -> None:
        try:
            box[0] = stream.readline()
        except BaseException as exc:  # noqa: BLE001
            err.append(exc)

    t = threading.Thread(target=_read, daemon=True)
    t.start()
    t.join(timeout=timeout_s)
    if t.is_alive():
        return None
    if err:
        raise err[0]
    return box[0]


class Zonos3Engine:
    key = "zonos3"
    label = "ZONOS3-Mini 极速克隆"

    def __init__(
        self,
        model_dir: Path | None = None,
        voices: VoiceStore | None = None,
    ) -> None:
        self.model_dir = Path(model_dir or default_zonos3_model_dir())
        self.voices = voices
        self._lock = threading.RLock()
        self._proc: Any = None
        self._stderr_tail: list[str] = []
        self.last_error = ""

    # -- 状态 ---------------------------------------------------------------

    @property
    def loaded(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    @property
    def device(self) -> str:
        return "mlx" if is_apple_silicon() else "unsupported"

    def model_installed(self) -> bool:
        return zonos3_model_installed(self.model_dir)

    def available(self) -> bool:
        return package_installed() and self.model_installed()

    def status(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "short_label": "ZONOS3 极速",
            "tier": "fast",
            "speed_hint": "~1 秒/句",
            "summary": "极速克隆 · Apple Silicon MLX",
            "repo": REPO_ID,
            "model_dir": str(self.model_dir),
            "approx_label": "约 1.1 GB",
            "min_ram_gb": 8.0,
            "downloadable": is_apple_silicon(),
            "package_installed": package_installed(),
            "installed": self.model_installed(),
            "loaded": self.loaded,
            "device": self.device,
            "steps": 0,
            "error": self.last_error,
        }

    # -- 生命周期 -----------------------------------------------------------

    def _drain_stderr(self, stream) -> None:
        try:
            for line in stream:
                cleaned = line.rstrip()
                if cleaned:
                    self._stderr_tail.append(cleaned)
                    if len(self._stderr_tail) > 40:
                        self._stderr_tail.pop(0)
        except Exception:  # noqa: BLE001
            pass

    def _stderr_summary(self) -> str:
        return "\n".join(self._stderr_tail[-8:]).strip()

    def load(self) -> None:
        with self._lock:
            if self.loaded:
                return
            if not is_apple_silicon():
                raise EngineUnavailable(
                    "ZONOS3-Mini 极速引擎仅支持 Apple Silicon（M 系列芯片）Mac",
                    code="platform_unsupported",
                )
            if not package_installed():
                raise EngineUnavailable(
                    "当前环境缺少 ZONOS3-Mini / MLX 依赖，无法启用极速克隆引擎",
                    code="package_missing",
                )
            if not self.model_installed():
                raise EngineUnavailable(
                    f"ZONOS3-Mini 模型还没下载（{self.model_dir}）。"
                    "可在「设置 → 朗读与音色」下载极速克隆模型（约 1.1 GB）。",
                    code="model_missing",
                )
            self._stderr_tail.clear()
            env = dict(os.environ)
            env["ZONOS3_FFMPEG"] = ffmpeg_bin()
            env.setdefault("PYTHONUNBUFFERED", "1")
            cmd = _worker_command(self.model_dir)
            try:
                proc = spawn_managed_process(
                    cmd,
                    stdin=PIPE,
                    stdout=PIPE,
                    stderr=PIPE,
                    env=env,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                )
            except CommandCancelled as exc:
                raise EngineUnavailable("应用正在退出，已取消启动 ZONOS3-Mini") from exc
            except OSError as exc:
                self.last_error = f"启动 ZONOS3-Mini worker 失败：{exc}"
                raise TTSError(self.last_error) from exc

            assert proc.stdout is not None and proc.stderr is not None
            threading.Thread(
                target=self._drain_stderr,
                args=(proc.stderr,),
                name="kikusub-zonos3-stderr",
                daemon=True,
            ).start()

            line = _readline_timeout(proc.stdout, WORKER_READY_TIMEOUT_S)
            if not line:
                terminate_process(proc, grace_s=1.5)
                unregister_process(proc)
                detail = self._stderr_summary() or "启动超时或提前退出"
                self.last_error = f"ZONOS3-Mini 加载失败：{detail}"
                raise TTSError(self.last_error)

            try:
                handshake = json.loads(line)
            except ValueError as exc:
                terminate_process(proc, grace_s=1.5)
                unregister_process(proc)
                self.last_error = f"ZONOS3-Mini 握手响应异常：{line[:200]}"
                raise TTSError(self.last_error) from exc

            if handshake.get("event") != "ready":
                terminate_process(proc, grace_s=1.5)
                unregister_process(proc)
                err_msg = str(handshake.get("error") or self._stderr_summary() or "未知错误")
                self.last_error = f"ZONOS3-Mini 加载失败：{err_msg}"
                raise TTSError(self.last_error)

            self._proc = proc
            self.last_error = ""
            log.info("ZONOS3-Mini worker 已就绪 | pid=%s model_dir=%s", proc.pid, self.model_dir)

    def unload(self) -> bool:
        """关闭 worker 进程，100% 回收 MLX / Metal 统一内存。"""
        with self._lock:
            proc = self._proc
            self._proc = None
        if proc is None:
            return False
        was_alive = proc.poll() is None
        try:
            if was_alive and proc.stdin is not None:
                try:
                    proc.stdin.write(json.dumps({"op": "shutdown"}) + "\n")
                    proc.stdin.flush()
                    proc.stdin.close()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=2.0)
                except TimeoutExpired:
                    terminate_process(proc, grace_s=1.5)
            else:
                terminate_process(proc, grace_s=1.0)
        finally:
            unregister_process(proc)
        if was_alive:
            log.info("ZONOS3-Mini worker 已关闭，统一内存已释放")
        return was_alive

    def drop_prompt(self, voice_id: str) -> None:
        """音色参考音频变更时通知运行中的 worker 清掉内存声纹缓存。"""
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None or proc.stdin is None or proc.stdout is None:
                return
            try:
                proc.stdin.write(json.dumps({"op": "drop_cache", "voice_id": voice_id}) + "\n")
                proc.stdin.flush()
                _readline_timeout(proc.stdout, 5.0)
            except Exception:  # noqa: BLE001
                self.unload()

    # -- 合成 ---------------------------------------------------------------

    def synthesize(self, text: str, voice: TTSVoice, speed: float, out_path: Path) -> None:
        spoken = clean_text(text, limit=MAX_TEXT_CHARS)
        if not spoken:
            raise TTSError("这句字幕没有可朗读的文本", status=422)
        speed = max(0.5, min(2.0, float(speed or 1.0)))
        assert self.voices is not None
        ref = self.voices.ref_path(voice.id)
        if not ref.is_file():
            raise TTSError(f"音色「{voice.name}」的参考音频丢失", status=404)
        emb_cache = self.voices.zonos3_emb_path(voice.id)

        with self._lock:
            self.load()
            proc = self._proc
            if proc is None or proc.stdin is None or proc.stdout is None:
                raise TTSError("ZONOS3-Mini worker 不可用")
            req = {
                "op": "synthesize",
                "text": spoken,
                "ref_wav": str(ref),
                "emb_cache": str(emb_cache),
                "speed": speed,
                "out_wav": str(out_path),
                "language": "ja",
            }
            try:
                proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
                proc.stdin.flush()
                raw = _readline_timeout(proc.stdout, WORKER_SYNTH_TIMEOUT_S)
            except OSError as exc:
                self.unload()
                self.last_error = f"ZONOS3-Mini 通信中断：{exc}"
                raise TTSError(self.last_error) from exc

            if not raw:
                detail = self._stderr_summary() or "推理超时或进程异常退出"
                self.unload()
                self.last_error = f"ZONOS3-Mini 合成失败：{detail}"
                raise TTSError(self.last_error)

            try:
                resp = json.loads(raw)
            except ValueError as exc:
                self.unload()
                self.last_error = f"ZONOS3-Mini 响应异常：{raw[:200]}"
                raise TTSError(self.last_error) from exc

            if not resp.get("ok"):
                err_msg = str(resp.get("error") or "未知错误")
                self.last_error = err_msg
                raise TTSError(f"ZONOS3-Mini 合成失败：{err_msg}")
            if not out_path.is_file() or out_path.stat().st_size <= 44:
                raise TTSError("ZONOS3-Mini 没有生成有效音频")
            self.last_error = ""
