#!/usr/bin/env python
"""导出性能基准：soft/burn × H.264/H.265 × quiet/balanced/max。

默认生成一段 12 秒 1080p 测试片，不读取或覆盖用户素材；可用 --media 指定现有视频。
结果同时写 JSON 与 Markdown，便于保留优化前后的机器实测记录。
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import threading
import time
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import video_export
from core.paths import ffmpeg_bin
from core.procutil import run_command
from core.subtitles import SubtitleCue


def _cpu_sampler(stop: threading.Event, peak: list[float]) -> None:
    try:
        import psutil
    except ImportError:
        return
    process = psutil.Process(os.getpid())
    while not stop.wait(0.2):
        try:
            children = process.children(recursive=True)
            total = sum(child.cpu_percent(None) for child in children if child.is_running())
            peak[0] = max(peak[0], total)
        except (psutil.Error, OSError):
            continue


def _markdown(rows: list[dict]) -> str:
    lines = [
        "# Export benchmark",
        "",
        f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S %z')}",
        "",
        "| Mode | Codec | Profile | Wall (s) | Speed (×) | Peak CPU (%) | Bytes | Status |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for row in rows:
        lines.append(
            "| {mode} | {codec} | {profile} | {wall_s:.2f} | {speed_x:.2f} | "
            "{peak_cpu_percent:.0f} | {size_bytes} | {status} |".format(**row)
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media", type=Path, help="已有视频；默认生成临时 1080p 片段")
    parser.add_argument("--duration", type=float, default=12.0)
    parser.add_argument("--out", type=Path, default=Path("outputs/eval/export-bench"))
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="kikusub-bench-") as temp:
        source = args.media
        if source is None:
            source = Path(temp) / "synthetic-1080p.mp4"
            run_command(
                [
                    ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=size=1920x1080:rate=30:duration={args.duration}",
                    "-f", "lavfi", "-i", f"sine=frequency=330:duration={args.duration}",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(source),
                ],
                timeout=max(120, args.duration * 8),
            )
        source = source.expanduser().resolve()
        info = video_export.probe_source(source)
        duration = min(args.duration, info.duration) if args.media else info.duration
        cues = [
            SubtitleCue(start=float(t), end=min(duration, float(t) + 0.45), text=f"Benchmark cue {i:04d}")
            for i, t in enumerate(range(0, max(1, int(duration)), 1))
            if t + 0.05 < duration
        ]
        for repeat in range(max(1, args.repeat)):
            for mode in ("soft", "burn"):
                for codec in ("h264", "hevc"):
                    for profile in ("quiet", "balanced", "max"):
                        target = args.out / f"run-{repeat + 1}-{mode}-{codec}-{profile}"
                        target.mkdir(parents=True, exist_ok=True)
                        options = video_export.ExportOptions(
                            mode=mode,
                            track="source",
                            resolution="1080p",
                            preset="balanced",
                            codec=codec,
                            performance=profile,
                            export_srt=False,
                            write_chapters=False,
                        )
                        stop = threading.Event()
                        peak = [0.0]
                        sampler = threading.Thread(target=_cpu_sampler, args=(stop, peak), daemon=True)
                        sampler.start()
                        started = time.perf_counter()
                        status, error, result = "ok", "", None
                        try:
                            result = video_export.run_export(source, cues, info, options, target)
                        except Exception as exc:  # record unsupported codec/font as data, keep matrix running
                            status, error = "error", str(exc)
                        finally:
                            wall = time.perf_counter() - started
                            stop.set()
                            sampler.join(timeout=1)
                        size = int(result.get("size", 0)) if result else 0
                        rows.append(
                            {
                                "repeat": repeat + 1,
                                "mode": mode,
                                "codec": codec,
                                "profile": profile,
                                "wall_s": wall,
                                "speed_x": duration / wall if wall > 0 else 0.0,
                                "peak_cpu_percent": peak[0],
                                "size_bytes": size,
                                "status": status,
                                "error": error,
                                "duration_s": duration,
                                "output": result.get("path", "") if result else "",
                            }
                        )
                        print(f"{mode:4} {codec:4} {profile:8} {duration / wall:6.2f}× {wall:7.2f}s {status}")

    payload = {"media": str(args.media.resolve()) if args.media else "synthetic-1080p", "rows": rows}
    (args.out / "benchmark.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (args.out / "benchmark.md").write_text(_markdown(rows), encoding="utf-8")
    return 0 if all(row["status"] == "ok" for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
