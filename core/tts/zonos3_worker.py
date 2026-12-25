"""ZONOS3-Mini 独立 MLX 推理 worker 进程（按需拉起，卸载即彻底归零内存）。

协议（stdin/stdout 按行 JSON；所有日志写 stderr，确保 stdout 100% 纯净）::

    启动完成后 stdout 首行：
        {"event": "ready", "sample_rate": 44100}

    请求（主进程写入 stdin）：
        {"op": "synthesize", "text": "...", "ref_wav": "...", "emb_cache": "...",
         "speed": 1.0, "out_wav": "...", "language": "ja"}
        {"op": "drop_cache", "emb_cache": "..."}
        {"op": "shutdown"}

    响应（worker 写入 stdout）：
        {"ok": true, "duration": 2.47, "sample_rate": 44100}
        {"ok": false, "error": "..."}

父进程退出或关闭 stdin 管道时，循环自然结束并停掉调度器，不会留下孤儿进程。
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

log = logging.getLogger("kikusub.zonos3_worker")


def _emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _resolve_backbone(model_dir: Path) -> Path:
    for candidate in (
        model_dir / "backbone-ptq.gguf",
        model_dir / "gguf" / "backbone-ptq.gguf",
    ):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"找不到 ZONOS3-Mini 主权重 backbone-ptq.gguf（{model_dir}）")


def _load_embedding(engine, ref_wav: Path, emb_cache: Path | None, mem_cache: dict[str, object]):
    import numpy as np
    from zonos3_mlx.audio_io import decode_pcm

    if not ref_wav.is_file():
        raise FileNotFoundError(f"参考音频不存在：{ref_wav}")

    stat = ref_wav.stat()
    cache_key = f"{ref_wav}:{stat.st_mtime_ns}:{stat.st_size}"
    cached = mem_cache.get(cache_key)
    if cached is not None:
        return cached

    if (
        emb_cache is not None
        and emb_cache.is_file()
        and emb_cache.stat().st_size > 0
        and emb_cache.stat().st_mtime_ns >= stat.st_mtime_ns
    ):
        try:
            emb = np.load(str(emb_cache)).astype(np.float32)
            if emb.ndim == 1 and emb.size > 0 and np.isfinite(emb).all():
                mem_cache[cache_key] = emb
                return emb
        except Exception:  # noqa: BLE001 —— 损坏缓存自动重建
            log.warning("读取 ZONOS3 声纹缓存失败，重新提取：%s", emb_cache, exc_info=True)

    if engine.speaker_encoder is None:
        raise RuntimeError("ZONOS3-Mini 缺少声纹编码器（spk-encoder.gguf）")

    pcm = decode_pcm(ref_wav.read_bytes())
    emb = engine.speaker_encoder.embed(pcm).astype(np.float32)
    if emb_cache is not None:
        try:
            emb_cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = emb_cache.with_name(f".{emb_cache.name}.{os.getpid()}.tmp.npy")
            np.save(str(tmp), emb)
            os.replace(tmp, emb_cache)
        except Exception:  # noqa: BLE001 —— 写缓存失败不影响合成
            log.debug("写入 ZONOS3 声纹缓存失败：%s", emb_cache, exc_info=True)
    mem_cache[cache_key] = emb
    return emb


def _synthesize_one(engine, scheduler, req: dict, mem_cache: dict[str, object]) -> dict:
    import soundfile as sf
    from zonos3.generation import SAMPLE_RATE
    from zonos3.tts.plan import Speaker

    text = str(req.get("text") or "").strip()
    if not text:
        raise ValueError("合成文本为空")
    ref_wav = Path(str(req.get("ref_wav") or ""))
    emb_raw = str(req.get("emb_cache") or "").strip()
    emb_cache = Path(emb_raw) if emb_raw else None
    out_wav = Path(str(req.get("out_wav") or ""))
    language = str(req.get("language") or "ja")
    speed = max(0.5, min(2.0, float(req.get("speed") or 1.0)))

    emb = _load_embedding(engine, ref_wav, emb_cache, mem_cache)
    gen_req: dict = {
        "text": text,
        "language": language,
        "speaker_mode": "embedding",
        "stream": False,
    }
    # 1.0x 走模型自然语速；偏离 1.0x 时用 speaking_rate 条件桶调节（中位约 15 bytes/s）。
    if abs(speed - 1.0) >= 0.05:
        rate = max(6.5, min(29.0, round(15.0 * speed, 2)))
        gen_req["condition_values"] = {"speaking_rate": rate}

    result = scheduler.synthesize(gen_req, speaker=Speaker("embedding", embedding=emb))
    pcm = result.pcm
    if pcm is None or len(pcm) == 0:
        raise RuntimeError("ZONOS3-Mini 没有生成音频")

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_wav), pcm, SAMPLE_RATE, subtype="PCM_16")
    duration = float(len(pcm)) / float(SAMPLE_RATE)
    return {"ok": True, "duration": round(duration, 3), "sample_rate": SAMPLE_RATE}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kikusub-zonos3-worker")
    parser.add_argument("--model-dir", required=True, help="ZONOS3-Mini GGUF 权重目录")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s [zonos3-worker] %(message)s",
    )

    try:
        from zonos3.generation import SAMPLE_RATE
        from zonos3.tokenizer.textnorm import load_normalizer
        from zonos3_mlx.engine import Engine
        from zonos3_mlx.scheduler import Scheduler

        backbone = _resolve_backbone(Path(args.model_dir).expanduser())
        normalizer = None
        try:
            normalizer = load_normalizer()
        except Exception:  # noqa: BLE001 —— 文本规范化失败不挡合成
            log.warning("zyphra_textnorm 加载失败，跳过文本规范化", exc_info=True)
        engine = Engine.load(backbone, normalizer=normalizer)
        scheduler = Scheduler(engine, batch=2)
        scheduler.start(warmup=False)
    except Exception as exc:  # noqa: BLE001
        _emit({"event": "error", "error": f"{type(exc).__name__}: {exc}"})
        return 1

    mem_cache: dict[str, object] = {}
    _emit({"event": "ready", "sample_rate": SAMPLE_RATE})

    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except ValueError as exc:
                _emit({"ok": False, "error": f"无效请求 JSON：{exc}"})
                continue
            op = str(req.get("op") or "")
            if op == "shutdown":
                _emit({"ok": True})
                break
            if op == "drop_cache":
                mem_cache.clear()
                _emit({"ok": True})
                continue
            if op == "synthesize":
                try:
                    resp = _synthesize_one(engine, scheduler, req, mem_cache)
                except Exception as exc:  # noqa: BLE001
                    log.warning("ZONOS3 合成异常：%s", exc, exc_info=True)
                    resp = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
                _emit(resp)
                continue
            _emit({"ok": False, "error": f"未知操作：{op}"})
    finally:
        try:
            scheduler.stop()
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
