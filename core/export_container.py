"""容器 / 音轨 / 音频编码的决策（E9，纯逻辑，零 I/O 依赖服务层）。

为什么单独成模块：`core/video_export.py` 顶在 3145 行预算上（红线 11），而这三件事
都是「输入若干枚举 → 输出参数列表」的纯决策，`node`/`pytest` 都能毫秒级覆盖。

三条背景：

1. **MKV + ASS 是字幕工作台刚需**：MP4 的 `mov_text` 会丢掉字体、描边、阴影与
   双语主副行字号差异；MKV 能无损封装 KikuSub 已经做好的 ASS 样式字幕
   （`core/ass.py`），IINA / mpv / PotPlayer 里 100% 还原。
2. **多音轨选轨**：双语影片常见「日语原声 + 国语配音」，`-map 0:a:0?` 只给第一条，
   想留日语轨就只能事后 remux。这里按用户选择给 `-map`。
3. **音频编码档位**：能直通就直通（`-c:a copy`，不损音质、不耗时）；不能直通时给
   AAC 192k / 128k 两档，或直接 `-an` 静音。

**默认值全部等于旧行为**：`container=auto` / `audio_track=auto`（主音轨）/
`audio_codec=auto`（可直通则直通），老请求与历史快照一个字节都不变。
"""

from __future__ import annotations

from pathlib import Path

# 容器（`auto` = 按模式与编码组合自动，等于历史行为）
CONTAINERS: dict[str, dict] = {
    "auto": {"label": "自动", "hint": "烧录 / 软字幕用 MP4；仅封装遇到不兼容编码时自动转 MKV。"},
    "mp4": {"label": "MP4", "hint": "兼容性最好，QuickTime / 手机都能播；软字幕只能是 mov_text（丢样式）。"},
    "mkv": {"label": "MKV", "hint": "可封 ASS 样式软字幕（保留字体/描边/双语排版）；QuickTime 打不开。"},
}

# 音轨（`auto` = 只留主音轨，与旧版一致）
AUDIO_TRACKS: dict[str, dict] = {
    "auto": {"label": "主音轨", "hint": "只保留第一条音轨（与旧版一致）。"},
    "all": {"label": "全部音轨", "hint": "保留所有音轨，播放器里可切换。"},
    "none": {"label": "无音轨", "hint": "不输出音频（纯画面交付）。"},
}

# 音频编码档位
AUDIO_CODECS: dict[str, dict] = {
    "auto": {"label": "自动", "hint": "源是 AAC/MP3/AC3 等可直接封装时直通，否则转 AAC 192k。"},
    "aac192": {"label": "AAC 192k", "hint": "强制重编成 AAC 192k（兼容性最好）。"},
    "aac128": {"label": "AAC 128k", "hint": "强制重编成 AAC 128k（更省体积）。"},
    "none": {"label": "不要音频", "hint": "等同「无音轨」。"},
}

DEFAULT_CONTAINER = "auto"
DEFAULT_AUDIO_TRACK = "auto"
DEFAULT_AUDIO_CODEC = "auto"

# MP4 能直接装的编码；其余组合封 MP4 会失败或播放器打不开。
_MP4_VIDEO = {"h264", "hevc", "av1"}
_MP4_AUDIO = {"aac", "mp3", "ac3", "eac3", "alac"}


def copy_container(
    video_codec: str,
    audio_codec: str,
    has_audio: bool,
    *,
    audio_codecs: list[str] | None = None,
) -> tuple[str, str]:
    """不重编码时的容器：优先 MP4，编解码组合不兼容才退回 MKV。"""
    video_ok = str(video_codec or "") in _MP4_VIDEO
    if audio_codecs is not None:
        audio_ok = (not has_audio) or all(
            str(codec or "").strip().lower() in _MP4_AUDIO for codec in audio_codecs
        )
    else:
        audio_ok = (not has_audio) or str(audio_codec or "") in _MP4_AUDIO
    return ("mp4", ".mp4") if (video_ok and audio_ok) else ("mkv", ".mkv")


def resolve_container(
    mode: str,
    requested: str,
    *,
    video_codec: str = "",
    audio_codec: str = "",
    has_audio: bool = False,
    audio_codecs: list[str] | None = None,
) -> tuple[str, str, list[str]]:
    """`(container, ext, warnings)`。

    * `auto`：历史行为（copy 走编码兼容性判断，其余 MP4）；
    * `mkv`：尊重用户选择，任何模式都能封 MKV；
    * `mp4`：copy 模式下若编码装不进 MP4，**降级成 MKV 并给一条明确警告**，
      而不是产出一个播放器打不开的文件。
    """
    want = str(requested or DEFAULT_CONTAINER).strip().lower()
    if want not in CONTAINERS:
        want = DEFAULT_CONTAINER
    if want == "auto":
        if mode == "copy":
            return (*copy_container(video_codec, audio_codec, has_audio, audio_codecs=audio_codecs), [])
        return "mp4", ".mp4", []
    if want == "mkv":
        return "mkv", ".mkv", []
    # 显式 MP4
    if mode == "copy":
        container, ext = copy_container(video_codec, audio_codec, has_audio, audio_codecs=audio_codecs)
        if container == "mkv":
            return (
                "mkv",
                ".mkv",
                ["所选编码装不进 MP4，已改用 MKV 容器（画面仍是原样复制）。"],
            )
    return "mp4", ".mp4", []


def subtitle_codec(container: str) -> str:
    """内嵌字幕的编码器：MKV 用 `ass`（保留样式），MP4 只能 `mov_text`。"""
    return "ass" if str(container or "").lower() == "mkv" else "mov_text"


def subtitle_suffix(container: str) -> str:
    """内嵌字幕的中间文件名后缀（仅临时文件，最终交付的 SRT 另写）。"""
    return ".ass" if str(container or "").lower() == "mkv" else ".srt"


def audio_map_args(track: str, stream_count: int = 0, *, input_index: int = 0) -> list[str]:
    """`-map` 参数。`auto` = 主音轨（旧行为），`all` = 全部，`none` = 不要音频。

    数字形式（`"1"` / `"a:2"`）也给：用户想只留日语轨时直接选流序号。

    ``input_index`` 是音频所在的**输入序号**：静态封面管线把封面图放在 0 号输入、
    音频放到 1 号，音轨映射必须整体 +1，否则会去图片里找音轨。
    """
    mode = str(track or DEFAULT_AUDIO_TRACK).strip().lower()
    prefix = str(int(input_index))
    if mode in ("none", "no", "mute"):
        return ["-map", f"-{prefix}:a"]
    if mode in ("all", "keep"):
        return ["-map", f"{prefix}:a?"]
    if mode.isdigit():
        return ["-map", f"{prefix}:a:{int(mode)}?"]
    return ["-map", f"{prefix}:a:0?"]


def audio_codec_args(codec: str, *, copy_ok: bool, bitrate: int = 0) -> list[str]:
    """`-c:a` 参数。`auto` 时能直通就直通（旧行为），否则 AAC 192k。"""
    mode = str(codec or DEFAULT_AUDIO_CODEC).strip().lower()
    if mode in ("none", "no"):
        return ["-an"]
    if mode in ("aac128", "aac192"):
        kbps = 128_000 if mode == "aac128" else 192_000
        return ["-c:a", "aac", "-b:a", str(kbps)]
    if copy_ok:
        return ["-c:a", "copy"]
    return ["-c:a", "aac", "-b:a", str(bitrate or 128_000)]


def collect_audio_streams(streams: list[dict]) -> list[dict]:
    """从 ffprobe 的 `streams` 里挑出音轨清单（`probe_source` 用）。

    只留界面要显示 / 要选轨的字段：序号（`0:a:N` 的 N）、编码、语言、声道数、标题。
    """
    out: list[dict] = []
    for stream in streams or []:
        if str(stream.get("codec_type") or "") != "audio":
            continue
        index = len(out)
        channels = stream.get("channels")
        out.append(
            {
                "index": index,
                "codec": str(stream.get("codec_name") or ""),
                "lang": str((stream.get("tags") or {}).get("language") or ""),
                "title": str((stream.get("tags") or {}).get("title") or ""),
                "channels": int(channels) if isinstance(channels, int) else 0,
                "bitrate": int(stream.get("bit_rate") or 0),
            }
        )
    return out


def audio_label(stream: dict) -> str:
    """音轨的一行人话：`#1 日本語 AAC 2ch`。"""
    parts = [f"#{int(stream.get('index', 0)) + 1}"]
    if stream.get("title"):
        parts.append(str(stream["title"]))
    if stream.get("lang"):
        parts.append(str(stream["lang"]))
    if stream.get("codec"):
        parts.append(str(stream["codec"]).upper())
    if stream.get("channels"):
        parts.append(f"{stream['channels']}ch")
    return " ".join(parts)


def write_subtitle_sidecar(
    directory: Path,
    name: str,
    *,
    container: str,
    srt_text: str,
    ass_text: str = "",
) -> Path:
    """写内嵌字幕用的中间文件：MKV 用 ASS（保样式），MP4 用 SRT。

    目录 / 文件名由调用方给（临时目录），这里只负责「按容器选格式」。
    """
    suffix = subtitle_suffix(container)
    path = Path(directory) / f"{name}{suffix}"
    path.write_text(ass_text if suffix == ".ass" and ass_text else srt_text, encoding="utf-8")
    return path


def lang_code(lang: str, track: str) -> str:
    """字幕 / 音轨的 ISO 639-2 语言码（写进容器 metadata）。"""
    if track == "source":
        return "jpn"
    value = (lang or "").lower()
    if value.startswith("zh-hant") or value.startswith("zh-tw"):
        return "chi"
    if value.startswith("zh"):
        return "zho"
    if value.startswith("en"):
        return "eng"
    if value.startswith("ko"):
        return "kor"
    if value.startswith("ja"):
        return "jpn"
    return "und"
