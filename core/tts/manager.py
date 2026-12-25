"""TTS 管理器：音色列表、双克隆引擎路由、缓存、懒加载/空闲卸载、切片建音色的唯一入口。

服务层只跟这个类打交道。它把四个关注点收在一处：

- **音色共用**：``outputs/voices/<id>/ref.wav`` 建一次即可同时供 ZONOS3-Mini 与 OmniVoice 复用；
- **双引擎路由与内存互斥**：``voice_id`` 决定「系统语音 vs 克隆音色」，``clone_engine``
  （默认 ``zonos3`` 极速，可切 ``omnivoice`` 高保真）决定底层推理引擎；切换克隆引擎时
  自动先卸载另一套，绝不同时驻留两套权重；
- **缓存**：按「引擎 + 音色指纹 + 文本 + 速度」哈希，两套克隆引擎结果互不覆盖；
- **资源**：克隆模型首次真正合成时才加载，空闲 5 分钟卸载，转写/导出启动或手动释放内存时
  由 ``release()`` 统一回收（ZONOS3 直接关闭独立子进程 100% 归零内存）。
"""

from __future__ import annotations

import hashlib
import logging
import os
import sys
import threading
import time
from pathlib import Path

from .base import (
    EngineUnavailable,
    TTSVoice,
    TTSError,
    VoiceNotFound,
    clean_text,
)
from .clone_engine import (
    MAX_TEXT_CHARS,
    OmniVoiceEngine,
    REPO_ID as OMNIVOICE_REPO_ID,
    default_model_dir,
    missing_model_files,
)
from .loudness import CACHE_TAG as LOUDNESS_CACHE_TAG
from .loudness import normalize_file
from .mac_say import MacSayEngine
from .model_store import FALLBACK_BYTES as OMNIVOICE_FALLBACK_BYTES
from .model_store import ModelDownloader
from .voice_manager import VoiceStore
from .zonos3_engine import (
    DOWNLOAD_PATTERNS as ZONOS3_DOWNLOAD_PATTERNS,
    FALLBACK_BYTES as ZONOS3_FALLBACK_BYTES,
    REPO_ID as ZONOS3_REPO_ID,
    Zonos3Engine,
    default_zonos3_model_dir,
    missing_zonos3_files,
)

log = logging.getLogger(__name__)

DEFAULT_IDLE_SECONDS = 300.0
CACHE_LIMIT = 240
CACHE_NAME_RE_FMT = r"^[0-9a-f]{24}\.wav$"
CLONE_ENGINE_ORDER = ("zonos3", "omnivoice")
DEFAULT_CLONE_ENGINE = "zonos3"


def _ref_fingerprint(ref: Path) -> str:
    try:
        stat = ref.stat()
        return f"{stat.st_mtime_ns}:{stat.st_size}"
    except OSError:
        return "missing"


class TTSManager:
    def __init__(
        self,
        output_dir: Path | str,
        *,
        model_dir: Path | str | None = None,
        zonos3_model_dir: Path | str | None = None,
        idle_seconds: float | None = None,
        default_clone_engine: str = DEFAULT_CLONE_ENGINE,
    ) -> None:
        self.output_dir = Path(output_dir).expanduser()
        self.cache_dir = self.output_dir / "tts_cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.voices = VoiceStore(self.output_dir / "voices")
        self.say = MacSayEngine()

        # 测试传入显式 model_dir 隔离真实权重时，若未单独传 zonos3_model_dir，
        # 自动派生同父目录下的隔离路径，防止单测误读仓库里的真实模型。
        omni_dir = Path(model_dir) if model_dir else default_model_dir()
        if zonos3_model_dir is not None:
            z3_dir = Path(zonos3_model_dir)
        elif model_dir is not None:
            z3_dir = omni_dir.parent / f"{omni_dir.name}-zonos3"
        else:
            z3_dir = default_zonos3_model_dir()

        self.clone = OmniVoiceEngine(omni_dir, self.voices)
        self.zonos3 = Zonos3Engine(z3_dir, self.voices)
        self.clone_engines: dict[str, OmniVoiceEngine | Zonos3Engine] = {
            "zonos3": self.zonos3,
            "omnivoice": self.clone,
        }
        self.default_clone_engine = (
            default_clone_engine if default_clone_engine in self.clone_engines else DEFAULT_CLONE_ENGINE
        )

        self.downloader = ModelDownloader(
            self.clone.model_dir,
            repo_id=OMNIVOICE_REPO_ID,
            label="OmniVoice",
            fallback_bytes=OMNIVOICE_FALLBACK_BYTES,
            missing_fn=missing_model_files,
        )
        self.zonos3_downloader = ModelDownloader(
            self.zonos3.model_dir,
            repo_id=ZONOS3_REPO_ID,
            label="ZONOS3-Mini",
            fallback_bytes=ZONOS3_FALLBACK_BYTES,
            missing_fn=missing_zonos3_files,
            allow_patterns=ZONOS3_DOWNLOAD_PATTERNS,
            flatten_subdir="gguf",
        )
        self.downloaders: dict[str, ModelDownloader] = {
            "zonos3": self.zonos3_downloader,
            "omnivoice": self.downloader,
        }

        self._cache_lock = threading.Lock()
        self._synth_lock = threading.Lock()
        # 连点不同句子时，排队中的旧请求在轮到它时直接作废：前端本来就会丢掉
        # 过期结果，这里再省掉一次无意义推理。
        self._synth_epoch = 0
        self._stop = threading.Event()
        self._idle_thread: threading.Thread | None = None
        self._last_used = 0.0
        raw_idle = idle_seconds
        if raw_idle is None:
            try:
                raw_idle = float(os.environ.get("KIKUSUB_TTS_IDLE_SECONDS") or DEFAULT_IDLE_SECONDS)
            except ValueError:
                raw_idle = DEFAULT_IDLE_SECONDS
        self.idle_seconds = max(30.0, float(raw_idle))

    # -- 生命周期 -----------------------------------------------------------

    def _any_clone_loaded(self) -> bool:
        return any(engine.loaded for engine in self.clone_engines.values())

    def loaded_clone_engines(self) -> list[str]:
        return [key for key in CLONE_ENGINE_ORDER if self.clone_engines[key].loaded]

    def close(self) -> None:
        self._stop.set()
        for engine in self.clone_engines.values():
            engine.unload()

    def _resolve_clone_key(self, engine: str = "omnivoice") -> str:
        key = (engine or "omnivoice").strip().lower()
        if key not in self.clone_engines:
            raise TTSError(f"未知克隆引擎：{key}", code="unknown_engine", status=422)
        return key

    def verify_model(self, engine: str = "omnivoice") -> dict:
        """只读校验指定克隆引擎权重；用于设置页「校验文件」不弹下载确认。"""
        key = self._resolve_clone_key(engine)
        return {
            **self.downloaders[key].verify(),
            "engine": key,
            "package_installed": self.clone_engines[key].status()["package_installed"],
        }

    def start_model_download(self, engine: str = "omnivoice") -> dict:
        key = self._resolve_clone_key(engine)
        return {**self.downloaders[key].start(), "engine": key}

    def model_download_status(self, engine: str = "omnivoice") -> dict:
        key = self._resolve_clone_key(engine)
        return {**self.downloaders[key].status(), "engine": key}

    def uninstall_model(self, engine: str = "omnivoice") -> dict:
        """先卸载内存中的权重/worker，再清理磁盘模型文件。"""
        key = self._resolve_clone_key(engine)
        with self._synth_lock:
            self.clone_engines[key].unload()
            try:
                result = self.downloaders[key].uninstall()
            except RuntimeError as exc:
                raise TTSError(str(exc), code="download_running", status=409) from exc
            except OSError as exc:
                raise TTSError(f"卸载模型失败：{exc}", code="uninstall_failed", status=500) from exc
        return {**result, "engine": key}

    def _ensure_idle_thread(self) -> None:
        if self._idle_thread is not None and self._idle_thread.is_alive():
            return
        self._idle_thread = threading.Thread(
            target=self._idle_loop, name="kikusub-tts-idle", daemon=True
        )
        self._idle_thread.start()

    def _idle_loop(self) -> None:
        while not self._stop.wait(15.0):
            if not self._any_clone_loaded():
                return
            idle_for = time.monotonic() - self._last_used
            if idle_for >= self.idle_seconds:
                self.release(reason=f"空闲 {int(idle_for)}s")
                return

    def release(self, reason: str = "") -> None:
        """主动卸载所有已加载的克隆模型（转写/导出前调用；也用于空闲回收）。"""
        loaded = self.loaded_clone_engines()
        if not loaded:
            return
        log.info("释放 TTS 模型 | engines=%s | %s", ",".join(loaded), reason or "manual")
        for key in loaded:
            self.clone_engines[key].unload()

    # -- 音色 ---------------------------------------------------------------

    def _system_voices(self) -> list[TTSVoice]:
        return self.say.list_voices()

    def _custom_voices(self) -> list[TTSVoice]:
        return self.voices.list()

    def any_clone_available(self) -> bool:
        return any(engine.available() for engine in self.clone_engines.values())

    def preferred_clone_engine(self, requested: str = "") -> str:
        """解析本次克隆应使用的引擎键。

        - 显式传了 ``zonos3`` / ``omnivoice`` 时严格按用户选择走（未安装时给出对应引擎的明确报错）；
        - 没显式传时，按 ``default_clone_engine``（默认 ``zonos3`` 极速）优先，不可用再回退另一套已就绪引擎。
        """
        req = (requested or "").strip().lower()
        if req:
            if req not in self.clone_engines:
                raise TTSError(f"未知克隆引擎：{req}", code="unknown_engine", status=422)
            return req
        if self.clone_engines[self.default_clone_engine].available():
            return self.default_clone_engine
        for key in CLONE_ENGINE_ORDER:
            if self.clone_engines[key].available():
                return key
        return self.default_clone_engine

    def default_voice_id(self) -> str:
        """默认永远是系统语音（Kyoko 等），克隆音色必须由用户主动选择。"""
        name = self.say.default_voice_name()
        if name:
            return f"system:{name}"
        custom = self._custom_voices()
        if custom and self.any_clone_available():
            return custom[0].id
        return ""

    def _find_system(self, name: str) -> TTSVoice | None:
        for voice in self._system_voices():
            if voice.name == name:
                return voice
        return None

    def resolve_voice(self, voice_id: str = "") -> TTSVoice:
        raw = (voice_id or "").strip()
        if not raw:
            raw = self.default_voice_id()
        if not raw:
            raise EngineUnavailable("本机没有可用音色", code="no_voice")
        if raw.startswith("clone:"):
            return self.voices.get(raw)
        if raw.startswith("system:"):
            name = raw[len("system:") :]
            voice = self._find_system(name)
            if voice is None:
                raise VoiceNotFound(f"本机没有这个日语语音：{name}")
            return voice
        # 兼容旧接口 / 旧 localStorage：裸 voice 名按系统音色处理。
        voice = self._find_system(raw)
        if voice is None:
            raise VoiceNotFound(f"未知音色：{raw}")
        return voice

    def _engine_payload(self, key: str) -> dict:
        info = self.clone_engines[key].status()
        info["download"] = self.downloaders[key].status()
        info["max_chars"] = MAX_TEXT_CHARS
        return info

    def list_voices(self) -> dict:
        system = self._system_voices()
        custom = self._custom_voices()
        engines = {key: self._engine_payload(key) for key in CLONE_ENGINE_ORDER}
        # 保留旧顶层 `engine` 字段：默认指向当前主/活跃引擎，但若两者都未装且兼容旧测试，
        # 仍保持结构完整（含 installed / download / model_dir / repo）。
        active_key = self.preferred_clone_engine()
        legacy_engine = engines[active_key] if self.any_clone_available() else engines["omnivoice"]
        default = self.default_voice_id()
        default_name = ""
        if default:
            try:
                default_name = self.resolve_voice(default).name
            except TTSError:
                default_name = ""
        return {
            "available": bool(system) or (bool(custom) and self.any_clone_available()),
            "platform": sys.platform,
            "max_chars": MAX_TEXT_CHARS,
            "say_max_chars": 600,
            "default": default,
            "default_name": default_name,
            "voices_dir": str(self.voices.root),
            "system": [voice.to_dict() for voice in system],
            "custom": [voice.to_dict() for voice in custom],
            # 旧字段：老前端/旧测试仍按 voices + default(名称) 读，保留兼容。
            "voices": [voice.to_dict() for voice in system],
            "speeds": [0.8, 1.0, 1.2],
            "engine": legacy_engine,
            "engines": engines,
            "clone_engine_order": list(CLONE_ENGINE_ORDER),
            "default_clone_engine": self.default_clone_engine,
            "active_clone_engine": active_key,
            "say": {
                "available": bool(system),
                "default": self.say.default_voice_name(),
                "platform": sys.platform,
            },
        }

    # -- 合成 ---------------------------------------------------------------

    def _cache_key(self, engine: str, voice: TTSVoice, text: str, speed: float) -> str:
        if voice.is_clone:
            ref = _ref_fingerprint(self.voices.ref_path(voice.id))
            tag = f"{ref}|{voice.ref_text}" if engine == "omnivoice" else ref
        else:
            tag = voice.name
        payload = (
            f"{engine}\0{voice.id}\0{tag}\0{speed:.3f}\0{LOUDNESS_CACHE_TAG}\0{text}"
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:24]

    def _prune(self) -> None:
        with self._cache_lock:
            try:
                files = sorted(
                    self.cache_dir.glob("*.wav"),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
            except OSError:
                return
            for old in files[CACHE_LIMIT:]:
                try:
                    old.unlink()
                except OSError:
                    pass

    def synthesize(
        self,
        text: str,
        voice_id: str = "",
        speed: float = 1.0,
        *,
        clone_engine: str = "",
    ) -> dict:
        voice = self.resolve_voice(voice_id)
        if voice.is_clone:
            engine_key = self.preferred_clone_engine(clone_engine)
            engine = self.clone_engines[engine_key]
        else:
            engine_key = self.say.key
            engine = self.say

        limit = MAX_TEXT_CHARS if voice.is_clone else 600
        spoken = clean_text(text, limit=limit)
        if not spoken:
            raise TTSError("这句字幕没有可朗读的文本", status=422)
        speed = max(0.5, min(2.0, float(speed or 1.0)))

        if voice.is_clone and not engine.available():
            if engine_key == "zonos3":
                raise EngineUnavailable(
                    "克隆模型还没就绪：先在「设置 → 朗读与音色」下载 ZONOS3-Mini（约 1.1 GB），"
                    "或改用「系统语音」零显存朗读",
                    code="clone_unavailable",
                )
            raise EngineUnavailable(
                "克隆模型还没就绪：先下载 OmniVoice（约 3.3 GB），"
                "或改用「系统语音」零显存朗读",
                code="clone_unavailable",
            )

        digest = self._cache_key(engine.key, voice, spoken, speed)
        target = self.cache_dir / f"{digest}.wav"
        if target.exists() and target.stat().st_size > 44:
            return self._result(target, voice, engine_key=engine.key, cached=True, elapsed=0.0)

        started = time.perf_counter()
        self._synth_epoch += 1
        epoch = self._synth_epoch
        with self._synth_lock:
            if target.exists() and target.stat().st_size > 44:
                return self._result(target, voice, engine_key=engine.key, cached=True, elapsed=0.0)
            if epoch != self._synth_epoch:
                raise TTSError(
                    "已经被更新的朗读请求取代", code="superseded", status=409
                )
            # 内存互斥：切到另一套克隆引擎前，先释放已驻留的克隆模型，绝不双开吃满统一内存。
            if voice.is_clone:
                for other_key, other_engine in self.clone_engines.items():
                    if other_key != engine_key and other_engine.loaded:
                        log.info("切换克隆引擎 %s → %s，先卸载前者释放内存", other_key, engine_key)
                        other_engine.unload()

            temp = self.cache_dir / (
                f".{digest}.{os.getpid()}.{time.time_ns()}.wav"
            )
            try:
                engine.synthesize(spoken, voice, speed, temp)
                try:
                    normalize_file(temp)
                except Exception:  # noqa: BLE001 —— 音量为增强项，失败也要能朗读
                    log.warning(
                        "TTS 响度归一化失败，保留引擎原始音量 | engine=%s",
                        engine.key,
                        exc_info=True,
                    )
                os.replace(temp, target)
            finally:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass
            self._last_used = time.monotonic()
            if voice.is_clone:
                self._ensure_idle_thread()
            self._prune()

        elapsed = time.perf_counter() - started
        log.info(
            "TTS 合成 | engine=%s voice=%s chars=%s speed=%.2f %.1fs",
            engine.key,
            voice.name,
            len(spoken),
            speed,
            elapsed,
        )
        return self._result(target, voice, engine_key=engine.key, cached=False, elapsed=elapsed)

    def _result(
        self,
        path: Path,
        voice: TTSVoice,
        *,
        engine_key: str,
        cached: bool,
        elapsed: float,
    ) -> dict:
        duration = 0.0
        try:
            import soundfile as sf

            info = sf.info(str(path))
            if info.samplerate:
                duration = float(info.frames) / float(info.samplerate)
        except Exception:  # noqa: BLE001
            pass
        return {
            "filename": path.name,
            "voice_id": voice.id,
            "voice_name": voice.name,
            "engine": engine_key,
            "cached": cached,
            "duration": round(duration, 3),
            "elapsed": round(elapsed, 3),
        }

    # -- 音色管理 -----------------------------------------------------------

    def _drop_all_prompts(self, voice_id: str) -> None:
        for engine in self.clone_engines.values():
            engine.drop_prompt(voice_id)

    def extract_voice_from_media(
        self,
        media_path: Path | str,
        *,
        start: float,
        end: float,
        name: str,
        ref_text: str = "",
        pad: float = 0.2,
        source: dict | None = None,
    ) -> dict:
        voice = self.voices.create_from_media(
            Path(media_path),
            start=start,
            end=end,
            name=name,
            ref_text=ref_text,
            pad=pad,
            source=source,
        )
        self._drop_all_prompts(voice.id)
        return voice.to_dict()

    def create_voice_from_file(
        self, path: Path | str, *, name: str, ref_text: str = ""
    ) -> dict:
        voice = self.voices.create_from_file(Path(path), name=name, ref_text=ref_text)
        self._drop_all_prompts(voice.id)
        return voice.to_dict()

    def rename_voice(self, voice_id: str, name: str) -> dict:
        return self.voices.rename(voice_id, name).to_dict()

    def delete_voice(self, voice_id: str) -> None:
        self.voices.delete(voice_id)
        self._drop_all_prompts(voice_id)

    def update_voice_ref_text(self, voice_id: str, ref_text: str) -> dict:
        voice = self.voices.update_ref_text(voice_id, ref_text)
        self._drop_all_prompts(voice_id)
        return voice.to_dict()

    def status(self, engine: str = "") -> dict:
        if engine:
            key = self._resolve_clone_key(engine)
            return self._engine_payload(key)
        engines = {key: self._engine_payload(key) for key in CLONE_ENGINE_ORDER}
        active = self.preferred_clone_engine()
        base = dict(engines[active] if self.any_clone_available() else engines["omnivoice"])
        base["engines"] = engines
        base["default_clone_engine"] = self.default_clone_engine
        base["active_clone_engine"] = active
        return base
