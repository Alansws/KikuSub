"""媒体资源注册表：本地文件 → 稳定 id，并缓存时长 / 波形包络 / 编码信息。

桌面端的「导入」不是上传：Electron 拿到的就是本地绝对路径，3 GB 的 MKV 没有任何
理由复制一份走 HTTP。所以 `POST /api/media` 收的是路径，只做校验与元数据探测。

id 取「解析后绝对路径」的哈希，因此重复导入同一文件是幂等的——前端刷新、窗口
重开都不会产生重复条目。
"""

from __future__ import annotations

import hashlib
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core import audio_cache, export_container, keyframes as keyframes_mod, proxy, thumbnails, video_export
from core.paths import OUTPUT_DIR, ffprobe_bin
from core.procutil import CommandCancelled, CommandTimeout, run_command

log = logging.getLogger(__name__)

# 与 core.paths / desktop 导入入口保持一致；这里只做快速失败，真正的解码能力由 ffmpeg 决定。
# `.aif` 是 `.aiff` 的常见同义后缀（AIFF 有大小端两种写法），桌面端文件框两组都列了。
MEDIA_SUFFIXES = {
    ".mkv", ".mp4", ".mov", ".m4v", ".webm", ".avi", ".ts", ".flv",
    ".wmv", ".mpg", ".mpeg", ".ogv",
    ".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".aiff", ".aif",
}

# Chromium 能直接解的视频容器；其余走代理（阶段 4 接上自动压制）。
WEB_SAFE_SUFFIXES = {".mp4", ".m4v", ".webm"}
WEB_SAFE_CODECS = {"h264", "vp8", "vp9", "av1"}
# 手动导入的监看画面：视频容器或一张封面图。
VIDEO_SUFFIXES = {
    ".mkv", ".mp4", ".mov", ".m4v", ".webm", ".avi", ".ts", ".flv", ".wmv", ".mpg", ".mpeg", ".ogv",
}
# 图片不校验可解码性（浏览器会兜底），但校验文件存在与可读。
VISUAL_VIDEO_SUFFIXES = VIDEO_SUFFIXES
VISUAL_IMAGE_SUFFIXES = proxy.IMAGE_SUFFIXES
# 高于这个码率即使容器/编码都能播，拖动也会很卡（典型蓝光 H.264 原盘）。
# 它不是「能不能播」的判断，而是「要不要建议压一份监看代理」的阈值；界面仍可手动压制。
HIGH_BITRATE_BPS = 25_000_000

FFPROBE_TIMEOUT_S = 30.0


class MediaError(RuntimeError):
    """导入失败（文件不存在 / 格式不支持 / 探测失败）。"""


@dataclass(slots=True)
class MediaInfo:
    id: str
    path: Path
    name: str
    size: int
    duration: float = 0.0
    video_codec: str = ""
    audio_codec: str = ""
    video_width: int = 0
    video_height: int = 0
    video_bitrate: int = 0
    # 源视频平均帧率（avg_frame_rate 优先，r_frame_rate 兜底）。纯音频 / 未知为 0。
    video_fps: float = 0.0
    # 旋转角（Display Matrix / tags.rotate）；video_width / video_height 为转正后的显示尺寸。
    video_rotation: int = 0
    pix_fmt: str = ""
    color_space: str = ""
    color_transfer: str = ""
    color_primaries: str = ""
    is_hdr: bool = False
    hdr_format: str = ""
    # 全部音轨（E9）：`[{index, codec, lang, title, channels, bitrate}]`。
    # 单音轨影片界面上不会因此多一行，只有 ≥2 条时才露出「音轨」选择。
    audio_streams: list = field(default_factory=list)
    has_video: bool = False
    # 是否已经存在压好的 480p 监看代理。由 MediaStore 在探测时刷新。
    proxy_ready: bool = False
    # 代理文件版本（大小 + mtime_ns）：重新导入代理后 URL 上的 `v` 会变，
    # 浏览器不会继续拿旧代理的缓存。空串表示没有代理。
    proxy_version: str = ""
    # 用户指定的监看文件（「导入代理」选的原片 / 任意本地视频）。只记指针，
    # 不复制、不链接：`web_proxies/` 里只会出现软件自己压出来的缓存。
    external_source: Path | None = None
    # 反映「核对台此刻真正在放哪个文件」的绝对路径，供 Finder 定位用。
    monitor_path: str = ""
    # 「监看画面」的两个正交轴（2026-12-12 重设计）：
    # `monitor_visual` 决定舞台上是 <video> 还是一张封面图；`monitor_fit` 只管图片怎么摆。
    # 指针 v2 里持久化，重启后 fit 不丢（v1 指针按后缀推断 visual、fit 缺省 contain）。
    monitor_visual: str = "video"
    monitor_fit: str = "contain"
    # 封面图的**显示**尺寸（已按 EXIF 方向校正）；只在 `monitor_visual == "image"`
    # 时有值。核对台的画框要按原图比例铺满（D3），导出规划也要用它算偶化尺寸，
    # 所以后端探测一次、前端直接用，不必等 `<img>` 的 onload。
    cover_width: int = 0
    cover_height: int = 0
    # 磁盘上是否有 480p 缓存代理 + 它多大：即使当前挂着封面图也要能看到
    # 「已就绪 · 86 MB」，否则用户会以为代理没了。
    cached_proxy_ready: bool = False
    cached_proxy_size: int = 0

    @property
    def suffix(self) -> str:
        return self.path.suffix.lower()

    @property
    def proxy_reason(self) -> str:
        """为什么建议代理：container / codec / bitrate；空串表示能直接播。"""
        if not self.has_video:
            return ""
        if self.suffix not in WEB_SAFE_SUFFIXES:
            return "container"
        if self.video_codec and self.video_codec not in WEB_SAFE_CODECS:
            return "codec"
        if self.video_bitrate >= HIGH_BITRATE_BPS:
            return "bitrate"
        return ""

    @property
    def monitor_label(self) -> str:
        """顶栏胶囊与面板里的「当前画面」文案：原始画面 / 480p 代理 / 自选视频 / 封面图 / 纯音频。"""
        if self.monitor_visual == "image":
            return "封面图"
        if not self.has_video:
            return "纯音频"
        if self.monitor_kind == "external":
            return "自选视频"
        if self.monitor_kind == "proxy":
            return "480p 代理"
        return "原始画面"

    @property
    def needs_proxy(self) -> bool:
        """Chromium 直接播可能黑屏或拖动卡顿；前端据此给手动压制代理的建议（不自动压）。"""
        return bool(self.proxy_reason)

    @property
    def monitor_kind(self) -> str:
        """`external` 用户指定 / `proxy` 软件压的缓存 / `source` 原片。"""
        if self.external_source is not None:
            return "external"
        return "proxy" if self.proxy_ready else "source"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "path": str(self.path),
            "size": self.size,
            "duration": self.duration,
            "video_codec": self.video_codec,
            "audio_codec": self.audio_codec,
            "video_width": self.video_width,
            "video_height": self.video_height,
            "video_bitrate": self.video_bitrate,
            "video_fps": self.video_fps,
            "video_rotation": self.video_rotation,
            "pix_fmt": self.pix_fmt,
            "color_space": self.color_space,
            "color_transfer": self.color_transfer,
            "color_primaries": self.color_primaries,
            "is_hdr": self.is_hdr,
            "hdr_format": self.hdr_format,
            "audio_streams": list(self.audio_streams),
            "has_video": self.has_video,
            "needs_proxy": self.needs_proxy,
            "proxy_reason": self.proxy_reason,
            "proxy_ready": self.proxy_ready,
            "proxy_version": self.proxy_version,
            "monitor_path": self.monitor_path or str(self.path),
            "monitor_kind": self.monitor_kind,
            "monitor_visual": self.monitor_visual,
            "monitor_fit": self.monitor_fit,
            "cover_width": self.cover_width,
            "cover_height": self.cover_height,
            "monitor_label": self.monitor_label,
            "cached_proxy_ready": self.cached_proxy_ready,
            "cached_proxy_size": self.cached_proxy_size,
        }


def media_id_for(path: Path) -> str:
    return hashlib.sha1(path.as_posix().encode("utf-8")).hexdigest()[:16]


def _ffprobe_json(path: Path) -> dict:
    import json

    try:
        proc = run_command(
            [
                ffprobe_bin(), "-v", "error",
                "-show_entries",
                "format=duration,bit_rate:"
                "stream=codec_type,codec_name,width,height,bit_rate,avg_frame_rate,r_frame_rate,"
                "pix_fmt,color_space,color_transfer,color_primaries,channels:"
                "stream_tags=rotate,language,title:stream_side_data=rotation",
                "-of", "json", str(path),
            ],
            timeout=FFPROBE_TIMEOUT_S,
        )
    except FileNotFoundError as exc:
        # 从访达启动的 app 只拿到 /usr/bin:/bin:/usr/sbin:/sbin，
        # Homebrew 的 ffprobe 不在里面。这条错误必须说清楚，否则用户只看到 500。
        raise MediaError(
            "找不到 ffprobe。请安装 ffmpeg（brew install ffmpeg），"
            "或用环境变量 KIKUSUB_FFMPEG_DIR 指向它所在目录。"
        ) from exc
    except OSError as exc:
        raise MediaError(f"无法执行 ffprobe：{exc}") from exc

    try:
        return json.loads(proc.stdout or "{}")
    except ValueError:
        return {}


def _parse_frame_rate(raw: object) -> float:
    """把 ffprobe 的帧率字符串（``24000/1001`` / ``25``）转成浮点。

    非法字符串、分母为 0、超出 1–240 的异常值一律返回 0，交给调用方退回
    ``r_frame_rate`` 或前端 30fps 兜底。不要在探测阶段猜一个帧率——猜错会让
    逐帧步进整体偏移。
    """

    text = str(raw or "").strip()
    if not text:
        return 0.0
    try:
        if "/" in text:
            num_text, den_text = text.split("/", 1)
            num = float(num_text)
            den = float(den_text)
            value = num / den if den else 0.0
        else:
            value = float(text)
    except (TypeError, ValueError):
        return 0.0
    if not (1.0 <= value <= 240.0):
        return 0.0
    return round(value, 6)


@dataclass
class _PeaksEntry:
    duration: float
    bins: int
    values: list[float] = field(default_factory=list)


class MediaStore:
    """进程内媒体表。线程安全：所有读写都走同一把锁。"""

    def __init__(
        self,
        max_peaks_entries: int = 16,
        output_dir: Path | None = None,
        project_registry: Any = None,
    ) -> None:
        self._lock = threading.RLock()
        self._output_dir = Path(output_dir) if output_dir else OUTPUT_DIR
        self._project_registry = project_registry
        self._items: dict[str, MediaInfo] = {}
        self._peaks: dict[tuple[str, int], _PeaksEntry] = {}
        self._max_peaks_entries = max_peaks_entries
        self._keyframes: dict[tuple[str, str], tuple[float, list[float], str]] = {}
        self._max_keyframes_entries = 16

    def _project_dir_for(self, media_path: Path) -> Path | None:
        if self._project_registry is None:
            return None
        entry = self._project_registry.find_by_media_path(media_path)
        if entry is None:
            return None
        return self._project_registry.project_dir(entry.project_id)

    # -- 注册 ---------------------------------------------------------------

    def register(self, raw_path: str | Path) -> MediaInfo:
        path = Path(raw_path).expanduser()
        try:
            path = path.resolve(strict=True)
        except OSError as exc:
            raise MediaError(f"文件不存在或不可读：{path}") from exc
        if not path.is_file():
            raise MediaError(f"不是普通文件：{path}")
        if path.suffix.lower() not in MEDIA_SUFFIXES:
            raise MediaError(f"不支持的文件格式：{path.suffix or '（无扩展名）'}")

        media_id = media_id_for(path)
        with self._lock:
            existing = self._items.get(media_id)
            if existing is not None:
                return existing

            info = MediaInfo(
                id=media_id,
                path=path,
                name=path.name,
                size=path.stat().st_size,
            )
            self._probe(info)
            pdir = self._project_dir_for(info.path)
            if (
                not info.has_video
                and info.path.suffix.lower() not in VIDEO_SUFFIXES
                and proxy.read_monitor_meta(info.path, self._output_dir, project_dir=pdir) is None
            ):
                sibling = proxy.find_sibling_cover_meta(
                    info.path,
                    self._output_dir,
                    audio_suffixes=MEDIA_SUFFIXES - VIDEO_SUFFIXES,
                )
                if sibling is not None:
                    try:
                        proxy.write_monitor_source(
                            info.path,
                            sibling["source"],
                            self._output_dir,
                            visual="image",
                            fit=sibling["fit"],
                            project_dir=pdir,
                        )
                    except (OSError, ValueError) as exc:
                        log.info("同目录封面自动继承失败 | %s | %s", info.path, exc)
            self._refresh_proxy(info)
            self._items[media_id] = info
            return info

    def _probe(self, info: MediaInfo) -> None:
        data = _ffprobe_json(info.path)
        fmt = data.get("format") or {}
        try:
            info.duration = max(0.0, float(fmt.get("duration") or 0.0))
        except (TypeError, ValueError):
            info.duration = 0.0

        for stream in data.get("streams") or []:
            kind = stream.get("codec_type")
            codec = str(stream.get("codec_name") or "")
            if kind == "video" and not info.has_video:
                info.video_codec = codec
                info.has_video = True
                info.video_fps = _parse_frame_rate(
                    stream.get("avg_frame_rate")
                ) or _parse_frame_rate(stream.get("r_frame_rate"))
                info.video_rotation = video_export.extract_rotation(stream)
                info.pix_fmt = str(stream.get("pix_fmt") or "")
                info.color_space = str(stream.get("color_space") or "")
                info.color_transfer = str(stream.get("color_transfer") or "")
                info.color_primaries = str(stream.get("color_primaries") or "")
                info.is_hdr = video_export.is_hdr_stream(
                    info.color_transfer, info.color_primaries, info.color_space, info.pix_fmt
                )
                info.hdr_format = video_export.hdr_format_label(
                    info.color_transfer, info.color_primaries, info.color_space
                )
                try:
                    raw_w = int(stream.get("width") or 0)
                    raw_h = int(stream.get("height") or 0)
                    info.video_width, info.video_height = video_export.display_dimensions(
                        raw_w, raw_h, info.video_rotation
                    )
                except (TypeError, ValueError):
                    pass
                try:
                    info.video_bitrate = int(stream.get("bit_rate") or 0)
                except (TypeError, ValueError):
                    info.video_bitrate = 0
            elif kind == "audio" and not info.audio_codec:
                info.audio_codec = codec
        info.audio_streams = export_container.collect_audio_streams(data.get("streams") or [])
        if info.video_bitrate <= 0:
            try:
                info.video_bitrate = int(fmt.get("bit_rate") or 0)
            except (TypeError, ValueError):
                info.video_bitrate = 0

    # -- 查询 ---------------------------------------------------------------

    def cached_proxy_path(self, info: MediaInfo) -> Path | None:
        """软件自己压出来的 480p 缓存代理；没有则 None。

        每次都问一遍磁盘（而不是缓存）：压制任务在另一个线程里写文件，
        缓存会让前端永远看不到「刚压好」这个状态。
        """
        try:
            return proxy.get_existing_proxy(info.path, self._output_dir)
        except Exception:
            return None

    def proxy_path(self, info: MediaInfo) -> Path | None:
        """监看画面实际要读的文件来源。

        用户指定优先（外部视频 / 原片 / 封面图都算合法），其次才是缓存代理；两者都
        没有才是 None（前端继续播原片）。指针每次都重读：它是**唯一的**外部画面
        记录，缓存它会让「清除监看覆盖」永远不生效。
        """
        external = proxy.read_monitor_source(
            info.path,
            self._output_dir,
            project_dir=self._project_dir_for(info.path),
        )
        info.external_source = external
        if external is not None:
            return external
        return self.cached_proxy_path(info)

    def _refresh_proxy(self, info: MediaInfo) -> Path | None:
        """刷新监看画面的全部派生字段，返回当前来源。

        `proxy_version` 取文件大小 + `mtime_ns`：换一份监看画面后前端把它拼到
        `?proxy=1&v=…` 上，`<video>` / `<img>` 才会真正换源，而不是继续读旧缓存。

        **`proxy_ready` 的语义扩展为「`?proxy=1` 有内容可读」**（图片也算），
        所以所有依赖它的判定必须同时看 `monitor_visual`，否则会把封面图
        当成「代理已就绪」的可播视频（`lib/videoFallback.ts` 已按这条改）。
        """
        meta = proxy.read_monitor_meta(
            info.path,
            self._output_dir,
            project_dir=self._project_dir_for(info.path),
        )
        info.external_source = meta["source"] if meta else None
        info.monitor_visual = meta["visual"] if meta else "video"
        info.monitor_fit = meta["fit"] if meta else "contain"
        info.cover_width, info.cover_height = 0, 0
        if meta is not None and meta["visual"] == "image":
            try:
                info.cover_width, info.cover_height = thumbnails.probe_image_size(
                    meta["source"]
                )
            except thumbnails.ThumbnailError as exc:
                # 图能选中但解不出来（极少见）：画框退回 16:9，前端 onload 再校正。
                log.info("封面图尺寸探测失败 | %s | %s", meta["source"], exc)

        cached = self.cached_proxy_path(info)
        info.cached_proxy_ready = cached is not None
        info.cached_proxy_size = 0
        if cached is not None:
            try:
                info.cached_proxy_size = cached.stat().st_size
            except OSError:
                # 文件恰好在这两次 stat 之间被换掉：先报 ready，下一次 describe 会修正。
                pass

        found = info.external_source if info.external_source is not None else cached
        info.proxy_ready = found is not None
        info.proxy_version = ""
        info.monitor_path = str(found or info.path)
        if found is not None:
            try:
                stat = found.stat()
                info.proxy_version = f"{stat.st_size}-{stat.st_mtime_ns}"
            except OSError:
                pass
        return found

    def attach_proxy(
        self,
        media_id: str,
        source_path: str | Path,
        *,
        fit: str | None = None,
    ) -> MediaInfo:
        """指定核对台的监看画面放哪个文件（视频 / 一张封面图）。

        **只写指针**（`{stem}.monitor.json`），源文件一个字节都不碰：
        用户选原片、选代理、选任意本地视频、选一张封面图都是合法选择
        （2026-11-27 用户要求「画面放什么完全由用户决定」）。

        视频与图片走同一个入口，区别只在指针里的 `visual`（按后缀推断）：
        图片不解码校验（浏览器兜底），只校验存在与可读。`fit` 只对图片有意义，
        切换 `[适应 | 铺满]` 时用同一份 `path` 再调一次即可。
        """
        info = self.get(media_id)
        source = Path(source_path).expanduser()
        try:
            source = source.resolve(strict=True)
        except OSError as exc:
            raise MediaError(f"监看画面不存在：{source_path}") from exc
        if not source.is_file():
            raise MediaError(f"不是普通文件：{source}")
        suffix = source.suffix.lower()
        if suffix not in VISUAL_VIDEO_SUFFIXES and suffix not in VISUAL_IMAGE_SUFFIXES:
            raise MediaError(
                f"监看画面必须是视频或图片：{suffix or '（无扩展名）'}"
            )
        try:
            proxy.write_monitor_source(
                info.path,
                source,
                self._output_dir,
                fit=fit,
                project_dir=self._project_dir_for(info.path),
            )
        except (OSError, ValueError) as exc:
            raise MediaError(f"切换监看画面失败：{exc}") from exc
        self._refresh_proxy(info)
        return info

    def detach_proxy(self, media_id: str) -> MediaInfo:
        """丢掉用户指定的监看文件，回到缓存代理 / 原片。

        只删指针 json：`web_proxies/` 的缓存与用户的原片 / 外部视频都不动。
        """
        info = self.get(media_id)
        proxy.clear_monitor_source(
            info.path,
            self._output_dir,
            project_dir=self._project_dir_for(info.path),
        )
        self._refresh_proxy(info)
        return info

    def describe(self, media_id: str) -> dict:
        """对外描述：带上实时的 proxy_ready 与 proxy_version。"""
        info = self.get(media_id)
        self._refresh_proxy(info)
        return info.to_dict()

    def get(self, media_id: str) -> MediaInfo:
        with self._lock:
            info = self._items.get(media_id)
        if info is None:
            raise MediaError(f"未知媒体 id：{media_id}")
        if not info.path.exists():
            raise MediaError("媒体文件已不存在，请重新导入。")
        return info

    def list(self) -> list[MediaInfo]:
        with self._lock:
            return list(self._items.values())

    def drop(self, media_id: str) -> None:
        with self._lock:
            self._items.pop(media_id, None)
            for key in [k for k in self._peaks if k[0] == media_id]:
                self._peaks.pop(key, None)
            for key in [k for k in self._keyframes if k[0] == media_id]:
                self._keyframes.pop(key, None)

    # -- 波形 ---------------------------------------------------------------

    def peaks(self, media_id: str, bins: int) -> tuple[float, list[float]]:
        """返回 `(duration, 归一化包络)`。

        按 `(id, bins)` 做进程内缓存：前端缩放时按 LOD 换 bins，换档只算一次；
        同一档位来回缩放是纯内存命中，这是规划 §5 指标 2「< 16 ms」的前提。
        """
        info = self.get(media_id)
        bins = max(1, min(int(bins), 400_000))
        key = (media_id, bins)
        with self._lock:
            hit = self._peaks.get(key)
        if hit is not None:
            return hit.duration, list(hit.values)

        try:
            wav_path = audio_cache.ensure_wav(info.path, loudnorm=False)
            duration, values = audio_cache.peaks(wav_path, bins)
        except (CommandTimeout, CommandCancelled) as exc:
            raise MediaError(f"解码音频超时或已取消：{exc}") from exc
        except Exception as exc:  # ffmpeg 缺失 / 无音轨 / 文件损坏
            raise MediaError(f"无法生成波形：{exc}") from exc

        if duration <= 0:
            duration = info.duration
        self._remember_peaks(key, duration, values)
        return duration, list(values)

    def peaks_window(
        self, media_id: str, start_s: float, end_s: float, bins: int
    ) -> tuple[float, list[float]]:
        """窗口波形：只解码 `[start_s, end_s)` 这一段。

        核对台缩放/平移时按可视窗口取点，放大到几秒区间也能保持锐利。
        不缓存——窗口组合是连续的，缓存命中率低，而窗口读取本身只要几毫秒。
        """
        info = self.get(media_id)
        bins = max(8, min(int(bins), 20_000))
        try:
            wav_path = audio_cache.ensure_wav(info.path, loudnorm=False)
            return audio_cache.peaks_window(wav_path, start_s, end_s, bins)
        except (CommandTimeout, CommandCancelled) as exc:
            raise MediaError(f"解码音频超时或已取消：{exc}") from exc
        except Exception as exc:
            raise MediaError(f"无法生成波形：{exc}") from exc

    def _remember_peaks(self, key: tuple[str, int], duration: float, values: list[float]) -> None:
        with self._lock:
            if len(self._peaks) >= self._max_peaks_entries:
                # 简单的 FIFO 淘汰：波形缓存只服务当前会话的少量档位，
                # 不值得引入 LRU 计数开销。
                self._peaks.pop(next(iter(self._peaks)), None)
            self._peaks[key] = _PeaksEntry(duration=duration, bins=key[1], values=list(values))

    # -- 关键帧索引 ----------------------------------------------------------

    def keyframes(self, media_id: str, *, use_proxy: bool = False) -> tuple[float, list[float], str]:
        """返回 `(duration, keyframes, source)`。提取期间不持锁。"""
        info = self.get(media_id)
        if use_proxy:
            cand = self.proxy_path(info)
            if cand is not None and cand.suffix.lower() not in VISUAL_IMAGE_SUFFIXES and cand.exists():
                target = cand
            elif info.has_video:
                target = info.path
            else:
                return info.duration, [], "none"
        else:
            if not info.has_video:
                return info.duration, [], "none"
            target = info.path

        try:
            st = target.stat()
            file_sig = f"{target}:{st.st_size}:{st.st_mtime_ns}"
        except OSError:
            return info.duration, [], "error"

        cache_key = (media_id, file_sig)
        with self._lock:
            hit = self._keyframes.get(cache_key)
        if hit is not None:
            return hit[0], list(hit[1]), hit[2]

        values, source = keyframes_mod.load_or_extract_keyframes(
            target, self._output_dir / "keyframes"
        )
        if values or source != "error":
            with self._lock:
                if len(self._keyframes) >= self._max_keyframes_entries:
                    self._keyframes.pop(next(iter(self._keyframes)), None)
                self._keyframes[cache_key] = (info.duration, list(values), source)
        return info.duration, values, source
