#!/usr/bin/env python
"""导出画质基准：CQ / CRF / ABR × 硬编 / 软编 × VideoToolbox 选项（Wave 5 · W5-1）。

为什么要有这一支：导出参数里的每一个数字都必须来自本机实测，不能拍脑袋。
`bench_export.py` 量的是**速度**，这一支量的是**画质与体积**：

- 统一用同一段无损参考（FFV1）逐帧对拍，编码器看到的画面完全一致；
- 用 FFmpeg 自带的 `libvmaf` 算 VMAF（感知画质），顺带取 SSIM；
- 同时记录倍速、体积、实际码率与 `bpp`（每像素每帧比特），后者是 ABR 防呆的锚点。

默认只跑「矩阵」而不是整个应用导出流程：它回答的是「q=74 大概等于 CRF 多少」，
而不是「导出页点了按钮会不会崩」。应用侧的速度表由 `bench_export.py` 更新。

用法：

    python tools/eval/bench_export_quality.py --media <1080p 源片> --start 600 --duration 20
    python tools/eval/bench_export_quality.py --media … --only vt_hevc,vtx264   # 只跑两组

结果写 `outputs/eval/export-quality/`（JSON + Markdown）。中断时已完成的用例会保留。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.paths import ffmpeg_bin, ffprobe_bin
from core.procutil import run_command


# --------------------------------------------------------------------------- 探测 / 素材


def probe(path: Path) -> dict:
    proc = run_command(
        [
            ffprobe_bin(), "-v", "error",
            "-select_streams", "v:0",
            "-show_entries",
            "stream=width,height,avg_frame_rate,bit_rate,pix_fmt,codec_name,"
            "color_transfer,color_primaries:format=duration,bit_rate",
            "-of", "json", str(path),
        ],
        timeout=30,
    )
    data = json.loads(proc.stdout or "{}")
    stream = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}
    num, _, den = str(stream.get("avg_frame_rate") or "0/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0.0
    rate = int(stream.get("bit_rate") or 0) or int(fmt.get("bit_rate") or 0)
    return {
        "width": int(stream.get("width") or 0),
        "height": int(stream.get("height") or 0),
        "fps": round(fps, 3),
        "bitrate": rate,
        "pix_fmt": str(stream.get("pix_fmt") or ""),
        "codec": str(stream.get("codec_name") or ""),
        "duration": float(fmt.get("duration") or 0.0),
    }


def make_reference(media: Path, start: float, duration: float, out: Path) -> Path:
    """切一段无损参考（FFV1），后续所有编码都从它出发，保证逐帧同源。"""
    cmd = [
        ffmpeg_bin(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(media),
        "-an", "-sn", "-dn",
        "-c:v", "ffv1", "-level", "3", "-g", "1",
        "-pix_fmt", "yuv420p10le",
        str(out),
    ]
    run_command(cmd, timeout=300)
    return out


# --------------------------------------------------------------------------- 编码矩阵


def _vt_common() -> list[str]:
    return ["-allow_sw", "0", "-realtime", "0"]


def encode_cases(source: dict) -> list[dict]:
    """返回待测用例；每个用例自带 `family`，便于分组输出。"""
    w, h, fps = source["width"], source["height"], source["fps"] or 30.0
    src_rate = source["bitrate"] or 8_000_000
    cases: list[dict] = []

    def add(family, label, args, *, extra=None):
        cases.append({"family": family, "label": label, "args": args, "note": extra or {}})

    # ---- 1. hevc_videotoolbox：q × spatial_aq × 8/10-bit，另测 prio_speed ----
    for aq in (0, 1):
        for ten_bit in (False, True):
            for q in (55, 62, 68, 74, 80):
                args = ["-c:v", "hevc_videotoolbox", "-tag:v", "hvc1", "-q:v", str(q)]
                if ten_bit:
                    args += ["-profile:v", "main10", "-pix_fmt", "p010le"]
                else:
                    args += ["-profile:v", "main", "-pix_fmt", "yuv420p"]
                if aq:
                    args += ["-spatial_aq", "1"]
                args += [*_vt_common()]
                label = f"q{q}" + ("+aq" if aq else "") + ("+10bit" if ten_bit else "")
                add("vt_hevc", label, args, extra={"q": q, "aq": bool(aq), "tenbit": ten_bit})
    for q in (68, 74):
        args = [
            "-c:v", "hevc_videotoolbox", "-tag:v", "hvc1", "-q:v", str(q),
            "-profile:v", "main", "-pix_fmt", "yuv420p",
            "-spatial_aq", "1", "-prio_speed", "1", *_vt_common(),
        ]
        add("vt_hevc", f"q{q}+aq+prio", args, extra={"q": q, "aq": True, "prio": True})

    # ---- 2. hevc_videotoolbox ABR：0.7 / 1.0 / 1.3 × 原片码率 + spatial_aq ----
    for ratio in (0.7, 1.0, 1.3):
        target = int(src_rate * ratio)
        args = [
            "-c:v", "hevc_videotoolbox", "-tag:v", "hvc1",
            "-b:v", str(target), "-maxrate", str(int(target * 1.45)),
            "-bufsize", str(int(target * 2.5)),
            "-profile:v", "main", "-pix_fmt", "yuv420p",
            "-spatial_aq", "1", *_vt_common(),
        ]
        add("vt_hevc_abr", f"{ratio:.1f}x", args, extra={"ratio": ratio, "target": target})

    # ---- 3. h264_videotoolbox：q + spatial_aq + cabac，对比 ABR ----
    for q in (58, 65, 72, 78):
        args = [
            "-c:v", "h264_videotoolbox", "-profile:v", "high", "-q:v", str(q),
            "-pix_fmt", "yuv420p", "-spatial_aq", "1", "-coder", "cabac", *_vt_common(),
        ]
        add("vt_h264", f"q{q}+aq+cabac", args, extra={"q": q})
    for ratio in (0.7, 1.0, 1.3):
        target = int(src_rate * ratio)
        args = [
            "-c:v", "h264_videotoolbox", "-profile:v", "high",
            "-b:v", str(target), "-maxrate", str(int(target * 1.45)),
            "-bufsize", str(int(target * 2.5)),
            "-pix_fmt", "yuv420p", "-spatial_aq", "1", "-coder", "cabac", *_vt_common(),
        ]
        add("vt_h264_abr", f"{ratio:.1f}x", args, extra={"ratio": ratio, "target": target})

    # ---- 4/5. CPU 软编（CRF × preset）----
    for codec, family, crfs in (
        ("libx264", "x264", (24, 22, 20, 18, 16)),
        ("libx265", "x265", (26, 24, 22, 20, 18)),
    ):
        for preset in ("fast", "medium"):
            for crf in crfs:
                args = ["-c:v", codec, "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p"]
                if codec == "libx265":
                    args += ["-tag:v", "hvc1"]
                add(family, f"crf{crf}/{preset}", args, extra={"crf": crf, "preset": preset})

    _ = (w, h, fps)
    return cases


# --------------------------------------------------------------------------- 指标


def _normalized(fps: float) -> str:
    """按帧序号重写 PTS。

    **这一步不能省**：MKV 的时间戳按毫秒取整，MP4 是 1/24000 精确值。两个输入各按自己
    的时间戳走 `framesync` 时，每隔几帧就会「谁快了一点」，逐帧对拍会错开一帧——实测
    VMAF 从 99 掉到 48、PSNR 在 45dB 与 17dB 之间来回跳。按 `N/帧率` 重写后两边完全同拍。
    """
    if fps <= 0:
        fps = 30.0
    return f"settb=AVTB,setpts=N/({fps:.6f})/TB"


def _vmaf(encoded: Path, reference: Path, log_path: Path, fps: float) -> tuple[float, float]:
    """返回 `(vmaf_mean, ssim_mean)`；算不出来就给 0（由调用方标记 failed）。"""
    if log_path.exists():
        log_path.unlink()
    norm = _normalized(fps)
    threads = max(1, (os.cpu_count() or 4) // 2)
    cmd = [
        ffmpeg_bin(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-i", str(encoded), "-i", str(reference),
        "-lavfi",
        f"[0:v]format=yuv420p,{norm}[d];[1:v]format=yuv420p,{norm}[r];"
        f"[d][r]libvmaf=log_fmt=json:log_path={log_path}:n_threads={threads}",
        "-f", "null", "-",
    ]
    try:
        run_command(cmd, timeout=600)
    except Exception:  # noqa: BLE001 - VMAF 失败不该让整轮基准中断
        return 0.0, 0.0
    try:
        data = json.loads(log_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0.0, 0.0
    pooled = data.get("pooled_metrics") or {}
    vmaf = float((pooled.get("vmaf") or {}).get("mean") or 0.0)
    # libvmaf v3 默认模型不含 SSIM，所以单独跑一遍 ssim 滤镜（比 VMAF 便宜得多）。
    ssim = 0.0
    try:
        proc = run_command(
            [
                ffmpeg_bin(), "-y", "-nostdin", "-hide_banner",
                "-i", str(encoded), "-i", str(reference),
                "-lavfi", f"[0:v]format=yuv420p,{norm}[d];[1:v]format=yuv420p,{norm}[r];[d][r]ssim",
                "-f", "null", "-",
            ],
            timeout=600,
        )
        for line in reversed((proc.stderr or proc.stdout or "").splitlines()):
            if "SSIM" in line and "All:" in line:
                ssim = float(line.split("All:")[1].split()[0])
                break
    except Exception:  # noqa: BLE001
        ssim = 0.0
    return round(vmaf, 3), round(ssim, 5)


def measure(encoded: Path, reference: Path, reference_seconds: float, wall: float, source: dict) -> dict:
    size = encoded.stat().st_size
    bitrate = int(size * 8 / reference_seconds) if reference_seconds > 0 else 0
    pixels = max(1, source["width"] * source["height"]) * max(1.0, source["fps"] or 30.0)
    return {
        "wall_s": round(wall, 2),
        "speed_x": round(reference_seconds / wall, 2) if wall > 0 else 0.0,
        "bytes": size,
        "bitrate": bitrate,
        "bpp": round(bitrate / pixels, 4),
    }


# --------------------------------------------------------------------------- 输出


def markdown(results: list[dict], source: dict, media: Path, start: float, duration: float) -> str:
    lines = [
        "## 画质基准（W5-1 实测）",
        "",
        f"素材：`{media.name}` 从 {start:.0f}s 起 {duration:.0f}s；"
        f"源 {source['width']}×{source['height']} @ {source['fps']:.2f}fps · "
        f"{source['bitrate'] / 1_000_000:.2f} Mbps · {source['pix_fmt']}。",
        "参考为同段 FFV1 无损，VMAF 由 FFmpeg `libvmaf` 逐帧对拍（同源同帧）。",
        "",
    ]
    groups = [
        ("vt_hevc", "1. hevc_videotoolbox CQ（q × spatial_aq × 8/10-bit）"),
        ("vt_hevc_abr", "2. hevc_videotoolbox ABR（原片码率倍数）"),
        ("vt_h264", "3. h264_videotoolbox CQ（+spatial_aq +cabac）"),
        ("vt_h264_abr", "4. h264_videotoolbox ABR"),
        ("x264", "5. libx264 CRF × preset"),
        ("x265", "6. libx265 CRF × preset"),
    ]
    for family, title in groups:
        rows = [r for r in results if r["family"] == family]
        if not rows:
            continue
        lines += [
            f"### {title}",
            "",
            "| 用例 | VMAF | SSIM | 码率 Mbps | bpp | 体积 MB | 倍速 |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for r in rows:
            lines.append(
                f"| {r['label']} | {r['vmaf']:.2f} | {r['ssim']:.4f} | "
                f"{r['bitrate'] / 1_000_000:.2f} | {r['bpp']:.4f} | "
                f"{r['bytes'] / 1_000_000:.1f} | {r['speed_x']:.2f}× |"
            )
        lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--media", type=Path, required=True, help="真实片源（1080p 建议）")
    parser.add_argument("--start", type=float, default=600.0)
    parser.add_argument("--duration", type=float, default=20.0)
    parser.add_argument("--out", type=Path, default=Path("outputs/eval/export-quality"))
    parser.add_argument("--only", default="", help="逗号分隔的 family 过滤（vt_hevc,x264,...）")
    args = parser.parse_args()

    media = args.media.expanduser()
    if not media.is_file():
        print(f"找不到素材：{media}", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    source = probe(media)
    if not source["width"]:
        print("probe 解不出视频流", file=sys.stderr)
        return 2
    only = {part.strip() for part in args.only.split(",") if part.strip()}

    results_path = args.out / "export-quality.json"
    results: list[dict] = []
    if results_path.is_file():
        try:
            results = json.loads(results_path.read_text(encoding="utf-8")).get("results") or []
        except ValueError:
            results = []
    done = {(r["family"], r["label"]) for r in results}

    with tempfile.TemporaryDirectory(prefix="kikusub-quality-") as tmp:
        tmp_dir = Path(tmp)
        reference = make_reference(media, args.start, args.duration, tmp_dir / "reference.mkv")
        ref_info = probe(reference)
        seconds = float(ref_info["duration"] or args.duration)
        cases = [
            case for case in encode_cases(source)
            if (not only or case["family"] in only) and (case["family"], case["label"]) not in done
        ]
        print(f"参考 {ref_info['width']}×{ref_info['height']} · {seconds:.2f}s · {len(cases)} 个用例")
        for index, case in enumerate(cases, 1):
            encoded = tmp_dir / f"case{index}.mp4"
            cmd = [
                ffmpeg_bin(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                "-i", str(reference), "-an", "-sn",
                *case["args"], str(encoded),
            ]
            started = time.time()
            try:
                run_command(cmd, timeout=1800)
            except Exception as exc:  # noqa: BLE001
                print(f"[{index}/{len(cases)}] {case['family']}/{case['label']} 失败：{exc}")
                continue
            wall = time.time() - started
            if not encoded.is_file() or encoded.stat().st_size < 1024:
                print(f"[{index}/{len(cases)}] {case['family']}/{case['label']} 没有产物")
                continue
            vmaf, ssim = _vmaf(encoded, reference, tmp_dir / f"vmaf{index}.json", source["fps"])
            row = {
                "family": case["family"],
                "label": case["label"],
                "note": case["note"],
                "vmaf": vmaf,
                "ssim": ssim,
                **measure(encoded, reference, seconds, wall, source),
            }
            results.append(row)
            results_path.write_text(
                json.dumps(
                    {
                        "generated": time.strftime("%Y-%m-%d %H:%M:%S %z"),
                        "media": str(media),
                        "start": args.start,
                        "duration": args.duration,
                        "source": source,
                        "results": results,
                    },
                    ensure_ascii=False,
                    indent=1,
                ),
                encoding="utf-8",
            )
            print(
                f"[{index}/{len(cases)}] {case['family']:<12} {case['label']:<20} "
                f"VMAF {vmaf:6.2f} · {row['bitrate'] / 1_000_000:6.2f} Mbps · "
                f"{row['bytes'] / 1_000_000:6.1f} MB · {row['speed_x']:5.2f}×"
            )

    text = markdown(results, source, media, args.start, args.duration)
    (args.out / "export-quality.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
