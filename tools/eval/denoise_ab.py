#!/usr/bin/env python3
"""T5 / Phase 5A：雨声·风声·街噪等**宽带环境噪声**的降噪 AB 实测台。

对标 `tools/eval/sep_ab.py`（那台测的是 Demucs 人声分离，只适用于强 BGM / 歌曲）。
这台测的是 `sherpa-onnx` 内置的神经语音增强（DNS Challenge 系）：

- `DPDFNet`（`dpdfnet4.onnx` / `dpdfnet8.onnx`）：原生带 `attenuation_limit_db`
  （抑制深度上限）。给 12–18 dB 温和降噪送 ASR，避免「过度抹零」啃掉日语清辅音；
  设 0 = 不设上限，人声轮廓最干净，适合 VAD 切分或人耳试听；
- `GTCRN`（`gtcrn_simple.onnx`，约 500 KB）：极低算力备选；
- `hp85`：纯 ffmpeg 高通，只切低频轰鸣（不伤人声基频）。

零新增 Python 依赖：`sherpa_onnx` 早已随 sidecar 打包（2.0.1 起带 OfflineSpeechDenoiser）。

## 用法

    # 1) 只做声学矩阵（秒级，先看降噪到底压了多少）
    python tools/eval/denoise_ab.py --media /path/to.mp4 --from 197 --to 299

    # 2) 连 ASR 一起跑（真正回答「有没有找回被雨声淹没的漏句」）
    python tools/eval/denoise_ab.py --media /path/to.mp4 --from 197 --to 299 \
        --asr qwen --variants plain,hp85,dpdfnet4-12,dpdfnet4-0,gtcrn

素材不随仓库，路径自行传。产物落 `outputs/eval/denoise/`（wav + srt + report.json）。
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import wave
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.paths import ffmpeg_bin  # noqa: E402
from core.procutil import CommandTimeout, run_command  # noqa: E402

MODELS_DIR = REPO_ROOT / "models" / "denoise"
SAMPLE_RATE = 16000

# 名称 → (模型文件, 抑制上限 dB)；None 表示不走神经降噪
VARIANTS: dict[str, tuple[str, float] | None] = {
    "plain": None,
    "hp85": None,
    "dpdfnet4-12": ("dpdfnet4.onnx", 12.0),
    "dpdfnet4-18": ("dpdfnet4.onnx", 18.0),
    "dpdfnet4-0": ("dpdfnet4.onnx", 0.0),
    "dpdfnet8-12": ("dpdfnet8.onnx", 12.0),
    "gtcrn": ("gtcrn_simple.onnx", 0.0),
}


def _extract_wav(media: Path, start: float, end: float, out: Path, *, highpass_hz: float) -> None:
    cmd = [
        ffmpeg_bin(),
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, start):.3f}",
        "-t",
        f"{max(0.1, end - start):.3f}",
        "-i",
        str(media),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-c:a",
        "pcm_s16le",
    ]
    if highpass_hz > 0:
        cmd += ["-af", f"highpass=f={highpass_hz:.0f}"]
    cmd += ["-y", str(out)]
    try:
        res = run_command(cmd, timeout=180)
    except CommandTimeout as exc:
        raise RuntimeError(f"抽音轨超时：{out.name}") from exc
    if res.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        detail = (res.stderr or "").strip().splitlines()
        raise RuntimeError(f"抽音轨失败：{detail[-1] if detail else 'ffmpeg 无输出'}")


def _read_wav(path: Path) -> "list[float]":
    with wave.open(str(path), "rb") as fh:
        assert fh.getframerate() == SAMPLE_RATE, f"采样率不是 {SAMPLE_RATE}：{fh.getframerate()}"
        raw = fh.readframes(fh.getnframes())
    import array

    ints = array.array("h")
    ints.frombytes(raw)
    return [v / 32768.0 for v in ints]


def _write_wav(path: Path, samples: "list[float]") -> None:
    import array

    ints = array.array("h", (max(-32768, min(32767, int(round(v * 32767.0)))) for v in samples))
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(SAMPLE_RATE)
        fh.writeframes(ints.tobytes())


def _denoise(samples: "list[float]", model_file: str, limit_db: float) -> "list[float]":
    import numpy as np
    import sherpa_onnx

    model_path = MODELS_DIR / model_file
    if not model_path.is_file():
        raise FileNotFoundError(f"缺少权重：{model_path}（从 k2-fsa/sherpa-onnx speech-enhancement-models 下载）")
    if model_file.startswith("dpdfnet"):
        cfg = sherpa_onnx.OfflineSpeechDenoiserModelConfig(
            dpdfnet=sherpa_onnx.OfflineSpeechDenoiserDpdfNetModelConfig(
                model=str(model_path), attenuation_limit_db=float(limit_db)
            ),
            num_threads=2,
            provider="cpu",
        )
    else:
        cfg = sherpa_onnx.OfflineSpeechDenoiserModelConfig(
            gtcrn=sherpa_onnx.OfflineSpeechDenoiserGtcrnModelConfig(model=str(model_path)),
            num_threads=2,
            provider="cpu",
        )
    denoiser = sherpa_onnx.OfflineSpeechDenoiser(
        sherpa_onnx.OfflineSpeechDenoiserConfig(model=cfg)
    )
    audio = np.asarray(samples, dtype=np.float32)
    out = denoiser.run(audio, SAMPLE_RATE)
    return [float(v) for v in out.samples]


def _dbfs(samples: "list[float]", start_s: float, end_s: float) -> float:
    import numpy as np

    lo = max(0, int(start_s * SAMPLE_RATE))
    hi = min(len(samples), int(end_s * SAMPLE_RATE))
    if hi <= lo:
        return -120.0
    chunk = np.asarray(samples[lo:hi], dtype=np.float64)
    rms = float(np.sqrt(float((chunk * chunk).mean())))
    return 20.0 * math.log10(max(rms, 1e-6))


def _windows(specs: list[str]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for spec in specs:
        a, _, b = spec.partition(":")
        out.append((float(a), float(b)))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--media", required=True, help="素材路径")
    parser.add_argument("--from", dest="start", type=float, required=True, help="选区起点（秒）")
    parser.add_argument("--to", dest="end", type=float, required=True, help="选区终点（秒）")
    parser.add_argument(
        "--variants",
        default=",".join(VARIANTS),
        help=f"逗号分隔的对照项，可选：{','.join(VARIANTS)}",
    )
    parser.add_argument(
        "--noise-window",
        action="append",
        default=None,
        help="纯噪声窗口（**相对选区起点**的秒数，a:b）。默认 2:8（雨声段）",
    )
    parser.add_argument(
        "--speech-window",
        action="append",
        default=None,
        help="人声窗口（相对选区起点）。默认 19:27 与 51:58（两段采访）",
    )
    parser.add_argument("--highpass-hz", type=float, default=85.0, help="hp85 与降噪前级的高通频率（默认 85）")
    parser.add_argument("--asr", choices=("", "qwen", "whisper"), default="", help="跑 ASR 对照（默认不跑）")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "outputs" / "eval" / "denoise")
    args = parser.parse_args(argv)

    media = Path(args.media).expanduser().resolve()
    if not media.is_file():
        print(f"错误：素材不存在：{media}", file=sys.stderr)
        return 2
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    noise_windows = _windows(args.noise_window or ["2:8"])
    speech_windows = _windows(args.speech_window or ["19:27", "51:58"])
    wanted = [v.strip() for v in args.variants.split(",") if v.strip()]
    unknown = [v for v in wanted if v not in VARIANTS]
    if unknown:
        print(f"错误：未知对照项 {unknown}", file=sys.stderr)
        return 2

    print(f"素材：{media.name} ｜ 区间 {args.start:.1f}–{args.end:.1f}s ｜ 输出：{out_dir}")
    print(f"噪声窗口 {noise_windows} ｜ 人声窗口 {speech_windows}")
    print()

    report: dict[str, dict] = {}
    for name in wanted:
        spec = VARIANTS[name]
        wav_path = out_dir / f"{name}.wav"
        started = time.perf_counter()
        # plain 不加高通；其余（含 hp85）都先过 hp85 前级，隔离「高通 vs 神经降噪」的贡献
        _extract_wav(
            media,
            args.start,
            args.end,
            wav_path,
            highpass_hz=0.0 if name == "plain" else args.highpass_hz,
        )
        samples = _read_wav(wav_path)
        if spec is not None:
            model_file, limit_db = spec
            samples = _denoise(samples, model_file, limit_db)
            _write_wav(wav_path, samples)
        elapsed = time.perf_counter() - started

        noise = [_dbfs(samples, a, b) for a, b in noise_windows]
        speech = [_dbfs(samples, a, b) for a, b in speech_windows]
        noise_med = sorted(noise)[len(noise) // 2]
        speech_med = sorted(speech)[len(speech) // 2]
        row = {
            "noise_dbfs": [round(v, 2) for v in noise],
            "speech_dbfs": [round(v, 2) for v in speech],
            "snr_db": round(speech_med - noise_med, 2),
            "elapsed_s": round(elapsed, 2),
            "wav": str(wav_path),
        }
        report[name] = row
        print(
            f"[{name:12s}] 噪声 {noise_med:7.2f} dBFS ｜ 人声 {speech_med:7.2f} dBFS ｜ "
            f"SNR {row['snr_db']:+6.2f} dB ｜ {elapsed:5.2f}s"
        )

    if args.asr:
        from core import pipeline

        print()
        for name in wanted:
            wav_path = out_dir / f"{name}.wav"
            started = time.perf_counter()
            result = pipeline.run_transcription(
                pipeline.TranscribeRequest(
                    media_path=wav_path,
                    engine_key=args.asr,
                    output_format="SRT",
                    keep_absolute_timeline=False,
                    write_audit=False,
                ),
                output_dir=out_dir,
            )
            srt_path = out_dir / f"{name}.{args.asr}.srt"
            cues = list(getattr(result, "cues", []) or [])
            srt_path.write_text(
                "\n".join(
                    f"{i}\n{_srt_tc(c.start)} --> {_srt_tc(c.end)}\n{c.text}\n"
                    for i, c in enumerate(cues, start=1)
                ),
                encoding="utf-8",
            )
            chars = sum(len(c.text.strip()) for c in cues)
            report[name]["asr"] = {
                "engine": args.asr,
                "cues": len(cues),
                "chars": chars,
                "elapsed_s": round(time.perf_counter() - started, 2),
                "srt": str(srt_path),
            }
            print(f"[{name:12s}] ASR {args.asr}: {len(cues)} 条 / {chars} 字 → {srt_path.name}")

    report_path = out_dir / "report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告：{report_path}")
    return 0


def _srt_tc(seconds: float) -> str:
    total = max(0.0, float(seconds))
    h = int(total // 3600)
    m = int((total - h * 3600) // 60)
    s = total - h * 3600 - m * 60
    return f"{h:02d}:{m:02d}:{s:06.3f}".replace(".", ",")


if __name__ == "__main__":
    raise SystemExit(main())
