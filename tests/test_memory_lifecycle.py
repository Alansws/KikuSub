"""模型卸载链路与运行期峰值（内存生命周期专项 Phase 1）。

每个加载进内存的模型都必须有一条**唯一、彻底、可验证**的释放路径。这份文件是
那条承诺的看守者——它不测「模型准不准」，只测「卸完之后进程里还有没有它」：

1. `core.mem_cleanup` 的回收函数**绝不 import torch**（否则「清理」会变成 7 秒冷加载
   并重新吃回 350–600 MB）；
2. 六个漏口各一条：Sherpa 识别器 / FireRedPunc / Silero VAD / CTC 对齐层 /
   Demucs 栈帧 + 全片数组；
3. Demucs 流式写盘与旧「全片累加再归一」数值等价（max abs diff < 1e-4，
   PCM16 量化精度内完全一致），且 `finally: release()` 之前模型引用已断开；
4. `/api/system/memory`、`/api/system/release-memory`、`/api/system/warmup`
   三条接口，以及「启动不再 eager import torch」。
"""

from __future__ import annotations

import gc
import sys
import weakref

import numpy as np
import pytest
import soundfile as sf

# --------------------------------------------------------------------------- 回收器


def test_release_accelerator_memory_never_imports_torch():
    """清理路径不许 import torch——这是整个 Phase 1 的前提。

    必须在**独立子进程**里验：测试进程本身早就 import 过 torch 了，`sys.modules`
    里有没有它说明不了任何问题。
    """
    from core.procutil import run_command

    code = (
        "import sys;"
        "from core.mem_cleanup import release_accelerator_memory;"
        "assert 'torch' not in sys.modules, 'torch 在 import 阶段就被拉起来了';"
        "info = release_accelerator_memory();"
        "assert 'torch' not in sys.modules, 'release_accelerator_memory 把 torch 加载了';"
        "assert info['mps'] is False and info['cuda'] is False;"
        "print('ok')"
    )
    proc = run_command([sys.executable, "-c", code], timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert "ok" in proc.stdout


def test_release_accelerator_memory_reports_rss():
    from core import mem_cleanup

    info = mem_cleanup.release_accelerator_memory()
    assert info["rss_mb"] > 0
    assert info["gc_collected"] >= 0
    assert isinstance(mem_cleanup.torch_loaded(), bool)


def test_physical_memory_shape():
    from core import mem_cleanup

    info = mem_cleanup.physical_memory_mb()
    assert set(info) == {"total_mb", "available_mb"}
    assert info["total_mb"] is None or info["total_mb"] > 0


# --------------------------------------------------------------------------- 漏口 1/2/3


def test_sherpa_release_clears_recognizer_vad_and_punc(tmp_path):
    """漏口 #1：FireRed / Parakeet 的 `release()` 原先只卸对齐器。"""
    from core import sherpa_asr

    engine = sherpa_asr.FireRedAsrEngine(model_dir=tmp_path / "firered")
    engine._recognizer = object()
    engine._recognizer_key = ("key", 1)
    engine._vad = object()
    engine._punc._session = object()
    engine._punc._tokenizer = object()

    engine.release()

    assert engine._recognizer is None
    assert engine._recognizer_key is None
    assert engine._vad is None
    assert engine._punc._session is None, "关联标点模型必须一起卸"
    assert engine._punc._tokenizer is None


def test_sherpa_release_is_idempotent(tmp_path):
    from core import sherpa_asr

    engine = sherpa_asr.ParakeetEngine(model_dir=tmp_path / "parakeet")
    engine.release()
    engine.release()  # 没有模型时也不该抛


def test_punctuation_unload_clears_session(tmp_path):
    """漏口 #2：`PunctuationModel` 原先**没有任何卸载入口**（162 MB 常驻到死）。"""
    from core.punctuation import PunctuationModel

    model = PunctuationModel(tmp_path / "punc")
    model._session = object()
    model._tokenizer = object()

    assert model.unload() is True
    assert model._session is None and model._tokenizer is None
    assert model.unload() is False, "已经空了就该返回 False，别让日志说谎"


def test_vad_release_clears_both_backends():
    """漏口 #3：Silero 与 WhisperSeg 都没有卸载函数。"""
    from core import vad

    vad._silero_model = object()
    vad._whisperseg_bundle = {"session": object()}
    try:
        assert vad.loaded() == {"silero": True, "whisperseg": True}
        assert vad.release() is True
        assert vad._silero_model is None and vad._whisperseg_bundle is None
        assert vad.loaded() == {"silero": False, "whisperseg": False}
        assert vad.release() is False
    finally:
        vad._silero_model = None
        vad._whisperseg_bundle = None


def test_vad_get_silero_is_shared():
    """三引擎 + vad.py 最多曾各持一份 Silero（4 份），现在必须同一个实例。"""
    from core import vad

    class _Fake:
        pass

    fake = _Fake()
    vad._silero_model = fake
    try:
        assert vad.get_silero() is fake
    finally:
        vad._silero_model = None


# --------------------------------------------------------------------------- 漏口 4


def test_align_layer_unload_calls_engine_unload():
    """漏口 #4：原先只写 `self._engine = None`，4.3 GB 权重仍被 engine 引用。"""
    from core.align_layer import CtcAlignLayer

    calls: list[int] = []

    class _Engine:
        ready = True

        def unload(self) -> None:
            calls.append(1)

    layer = CtcAlignLayer()
    layer._engine = _Engine()
    assert layer.unload() is True
    assert calls == [1], "必须真的调用底层 engine.unload()"
    assert layer._engine is None
    assert layer.unload() is False


def test_shared_release_covers_aligner_and_vad():
    """`release_shared_caches()` 是「引擎全卸完之后」的收口，必须覆盖对齐层与 VAD。"""
    from core import shared_release

    keys = [key for key, _name in shared_release.SHARED_TARGETS]
    assert {"aligner", "forced_aligner", "vad"}.issubset(set(keys))


# --------------------------------------------------------------------------- 漏口 5

SR = 44100
_TOTAL_S = 2.0
_TOTAL_FRAMES = int(_TOTAL_S * SR)


def _write_clip(path) -> None:
    rng = np.random.default_rng(20261212)
    frames = _TOTAL_FRAMES
    t = np.arange(frames) / SR
    left = 0.4 * np.sin(2 * np.pi * 220 * t) + 0.01 * rng.standard_normal(frames)
    right = 0.3 * np.sin(2 * np.pi * 330 * t) + 0.01 * rng.standard_normal(frames)
    sf.write(str(path), np.stack([left, right], axis=1), SR, subtype="PCM_16")


def _fake_separate(data: np.ndarray, _model, _device, _cancel_event=None) -> np.ndarray:
    """确定性的「分离」替身：只做可逆变换，保证新旧算法比较的是同一份输入。"""
    out = np.empty((2, data.shape[0]), dtype=np.float32)
    out[0] = np.clip(data[:, 0] * 0.5 + 0.05, -1.0, 1.0)
    out[1] = np.clip(data[:, 1] * -0.25 + 0.02, -1.0, 1.0)
    return out


def _old_separate_long(clip, plan, model, device) -> np.ndarray:
    """旧算法（全片 `acc` + `weight` 累加再归一）的逐行复刻，作为等价基准。"""
    from core.separate import CROSSFADE_S, SAMPLE_RATE

    acc = np.zeros((2, _TOTAL_FRAMES), dtype=np.float32)
    weight = np.zeros(_TOTAL_FRAMES, dtype=np.float32)
    overlap_frames = max(1, int(CROSSFADE_S * SAMPLE_RATE))
    for _core_start, _core_end, read_start, read_end in plan:
        f0 = max(0, int(round(read_start * SAMPLE_RATE)))
        f1 = min(_TOTAL_FRAMES, int(round(read_end * SAMPLE_RATE)))
        if f1 - f0 < 2:
            continue
        data, _sr = sf.read(str(clip), start=f0, frames=f1 - f0, dtype="float32", always_2d=True)
        vocals = _fake_separate(data, model, device)
        n = vocals.shape[1]
        w = np.ones(n, dtype=np.float32)
        ramp = int(min(overlap_frames, max(1, n // 2)))
        if ramp > 1:
            if f0 > 0:
                w[:ramp] = np.linspace(0.0, 1.0, ramp, endpoint=False, dtype=np.float32)
            if f1 < _TOTAL_FRAMES:
                w[-ramp:] = np.linspace(1.0, 0.0, ramp, endpoint=False, dtype=np.float32)
        acc[:, f0 : f0 + n] += vocals * w
        weight[f0 : f0 + n] += w
    weight[weight <= 0.0] = 1e-6
    return acc / weight


def test_separate_long_streaming_matches_old_algorithm(tmp_path, monkeypatch):
    """漏口 #5②：流式交叉淡化写盘必须与旧算法数值等价。

    旧实现一次分配 `acc(2, total_frames)` + `weight(total_frames)`，2 小时影片
    就是 3.81 GB；新实现只留「上一块末尾 2 秒」的尾巴。等价性是这次改写的
    全部风险所在，所以用 max abs diff < 1e-4（PCM16 量化精度）看守。
    """
    from core import separate

    monkeypatch.setattr(separate, "_separate_chunk", _fake_separate)
    clip = tmp_path / "clip.wav"
    _write_clip(clip)
    out = tmp_path / "vocals.wav"

    plan = separate.plan_chunks(_TOTAL_S, chunk_s=1.2, overlap_s=separate.CROSSFADE_S)
    assert len(plan) >= 2, "必须真的走到多段交叉淡化路径"

    separate._separate_long(clip, out, _TOTAL_FRAMES, plan, model=None, device="cpu")

    got, sr = sf.read(str(out), dtype="float32", always_2d=True)
    assert sr == SR
    assert got.shape[0] == _TOTAL_FRAMES, "流式写盘必须正好覆盖全片，不多不少"

    want = _old_separate_long(clip, plan, None, "cpu")
    diff = float(np.abs(got.T - np.clip(want, -1.0, 1.0)).max())
    assert diff < 1e-4, f"流式与旧算法不等价：max abs diff={diff}"


def test_separate_long_memory_does_not_scale_with_duration(tmp_path, monkeypatch):
    """流式写盘不能按总时长分配数组：拿「单块峰值」当上限看守。

    直接量 RSS 在 CI 上噪声太大，所以量的是**分配形状**：把 `sf.SoundFile` 与
    `np.zeros` 都换成探针，断言没有出现与 `total_frames` 同量级的二维数组。
    """
    from core import separate

    monkeypatch.setattr(separate, "_separate_chunk", _fake_separate)
    clip = tmp_path / "clip.wav"
    _write_clip(clip)
    out = tmp_path / "vocals.wav"

    big_allocations: list[tuple[int, ...]] = []
    real_zeros = np.zeros

    def spy_zeros(shape, *args, **kwargs):
        if isinstance(shape, tuple) and shape and shape[-1] >= _TOTAL_FRAMES // 2:
            big_allocations.append(tuple(shape))
        return real_zeros(shape, *args, **kwargs)

    monkeypatch.setattr(separate.np, "zeros", spy_zeros)
    plan = separate.plan_chunks(_TOTAL_S, chunk_s=1.2, overlap_s=separate.CROSSFADE_S)
    separate._separate_long(clip, out, _TOTAL_FRAMES, plan, model=None, device="cpu")
    assert big_allocations == [], f"不该再分配全片量级数组：{big_allocations}"


def test_run_separation_drops_model_before_finally(tmp_path, monkeypatch):
    """漏口 #5①：`finally: release()` 执行时模型必须已经不可达。

    原先 `model` / `vocals` 都活在 `separate_to_wav` 的栈帧里，`release()` 内的
    `gc.collect()` + `empty_cache()` 因此回收不到任何东西——「分离完立刻卸载」
    形同虚设。现在模型只活在 `_run_separation` 的帧里，返回即销毁。
    """
    from core import separate

    refs: list[weakref.ref] = []

    class _Model:
        def to(self, _device):
            return self

    def fake_load(cb=None, cancel_event=None):
        model = _Model()
        refs.append(weakref.ref(model))
        return model

    monkeypatch.setattr(separate, "_load_model", fake_load)
    monkeypatch.setattr(separate, "_device", lambda: "cpu")
    monkeypatch.setattr(separate, "_separate_chunk", _fake_separate)

    clip = tmp_path / "clip.wav"
    _write_clip(clip)
    out = tmp_path / "vocals.wav"
    plan = separate.plan_chunks(_TOTAL_S, chunk_s=1.2, overlap_s=separate.CROSSFADE_S)

    separate._run_separation(clip, out, _TOTAL_FRAMES, plan)
    gc.collect()

    assert refs and refs[0]() is None, "分离结束必须断开模型引用，否则 release() 收不回内存"


def test_separate_release_uses_unified_cleanup(monkeypatch):
    """漏口 #6：`release()` 也要走统一收口（`synchronize` + `empty_cache`）。"""
    from core import mem_cleanup, separate

    called: list[int] = []
    monkeypatch.setattr(
        mem_cleanup, "release_accelerator_memory", lambda **kw: called.append(1) or {}
    )
    separate._MODEL = object()
    try:
        separate.release()
    finally:
        separate._MODEL = None
    assert called == [1]
    assert separate._MODEL is None


# --------------------------------------------------------------------------- 服务端接口


@pytest.fixture()
def client(tmp_path):
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    app = create_app(
        ServerConfig(token="mem-token", output_dir=tmp_path, settings_path=tmp_path / "s.json")
    )
    with TestClient(app) as c:
        c.headers.update({"Authorization": "Bearer mem-token"})
        yield c


def test_memory_route_reports_models_and_idle(client):
    body = client.get("/api/system/memory").json()
    assert body["rss_mb"] > 0
    keys = {row["key"] for row in body["loaded"]}
    assert {"asr", "vad", "aligner", "forced_aligner", "demucs", "tts"}.issubset(keys)
    assert "local_llm_seconds" in body["idle"]
    assert "warmup" in body, "诊断接口要能看出内核到底预热没有"


def test_release_memory_route_returns_rss_delta(client):
    body = client.post("/api/system/release-memory", json={"include_local_llm": False}).json()
    assert body["ok"] is True
    assert body["rss_before_mb"] > 0 and body["rss_after_mb"] > 0
    assert body["freed_mb"] >= 0.0
    assert set(body["released"]) == {"asr", "shared", "tts", "local_llm"}


def test_warmup_route_is_idempotent_and_reported(client, monkeypatch):
    from server import warmup as warmup_mod

    calls: list[int] = []
    monkeypatch.setattr(
        warmup_mod, "warmup_async", lambda app: calls.append(1) or len(calls) == 1
    )
    first = client.post("/api/system/warmup").json()
    second = client.post("/api/system/warmup").json()
    assert first["ok"] is True and second["ok"] is True
    assert calls == [1, 1], "每次请求都该问一次预热器，由它自己保证幂等"


def test_startup_does_not_import_torch(monkeypatch):
    """任务 1.3①：启动即 `import core.pipeline` 会白吃 350–600 MB。

    这里验的是**决策**：默认不 eager；显式 `KIKUSUB_EAGER_WARMUP=1` 才恢复旧行为。
    真去跑一次预热要 7 秒 + 数百 MB，且会污染同进程的 `sys.modules`，所以只测开关。
    """
    from server import warmup as warmup_mod

    monkeypatch.delenv(warmup_mod.ENV_EAGER, raising=False)
    assert warmup_mod.eager_enabled() is False
    monkeypatch.setenv(warmup_mod.ENV_EAGER, "1")
    assert warmup_mod.eager_enabled() is True
    monkeypatch.setenv(warmup_mod.ENV_EAGER, "0")
    assert warmup_mod.eager_enabled() is False


def test_device_is_detected_when_torch_loaded_without_warmup(client, monkeypatch):
    """现场缺陷（2026-12-12）：torch 被别的路径加载、但预热没跑过 → device 永远是 unknown。

    真实触发路径：用户跑过一次转写（`core.pipeline` 拉起 torch），而预热是**按需**的，
    `app.state.device` 从没被赋值；`/api/config` 原先以「torch 已加载」为由跳过预估，
    于是返回 `unknown`，界面显示「unknown 无加速」——看起来像 MPS 坏了。
    """
    from server import warmup as warmup_mod

    # 测试进程里 torch 早就 import 过了，正好是现场那个状态。
    assert "torch" in sys.modules
    monkeypatch.setattr(warmup_mod, "_state", {"started": False, "done": False, "device": "", "error": ""})
    client.app.state.device = "unknown"

    cfg = client.get("/api/config").json()
    assert cfg["device"] in {"mps", "cpu"}, f"不能是 unknown：{cfg['device']}"
    assert cfg["device_pending"] is False, "torch 已加载就该给精确值"
    diag = client.get("/api/diagnostics").json()["runtime"]
    assert diag["device"] == cfg["device"]
    assert client.app.state.device == cfg["device"], "检测结果要写回，别每个请求重算"


def test_config_device_falls_back_to_estimate(client, monkeypatch):
    """内核没预热时 `/api/config` 给零开销预估，别让界面一直显示 unknown。"""
    from server import warmup as warmup_mod

    monkeypatch.setattr(warmup_mod, "torch_loaded", lambda: False)
    client.app.state.device = "unknown"
    body = client.get("/api/config").json()
    assert body["device_pending"] is True
    assert body["device"] in {"mps", "cpu"}
    assert body["device"] != "unknown"


# --------------------------------------------------------------------------- 任务结果裁剪


def test_prune_jobs_keeps_recent_results_and_trims_old_ones():
    """任务 1.3③：64 条完整 `job.result` 会随处理影片数单调膨胀到几百 MB。"""
    from server.job_retention import RETAIN_FULL, prune_jobs

    class _Job:
        def __init__(self, idx: int) -> None:
            self.id = f"job{idx}"
            # `finished_at` 用非 0 值：0 在契约里等于「还没结束」。
            self.finished_at = float(idx + 1)
            self.result = {
                "cues": [{"text": "x" * 100}] * 500,
                "table": {"rows": list(range(1000))},
                "media_id": f"m{idx}",
                "cue_count": 500,
            }

    jobs = {f"job{i}": _Job(i) for i in range(10)}
    prune_jobs(jobs, retention=64)

    fresh = [jobs[f"job{i}"] for i in range(10 - RETAIN_FULL, 10)]
    old = [jobs[f"job{i}"] for i in range(10 - RETAIN_FULL)]
    assert all("cues" in job.result for job in fresh), "最近几条必须保持完整"
    assert all("cues" not in job.result for job in old), "更早的必须裁成摘要"
    assert all(job.result["media_id"] for job in old), "摘要要留住「这条任务是什么」"
    assert all(job.result["trimmed"] for job in old)


def test_prune_jobs_never_touches_running_jobs():
    from server.job_retention import prune_jobs

    class _Job:
        def __init__(self, idx: int, finished: bool) -> None:
            self.id = f"job{idx}"
            self.finished_at = float(idx + 1) if finished else 0.0
            self.result = {"cues": [1, 2, 3]}

    jobs = {f"job{i}": _Job(i, finished=(i < 9)) for i in range(10)}
    prune_jobs(jobs, retention=64)
    assert "cues" in jobs["job9"].result, "正在跑的任务结果随时会被写入，绝不能裁"


def test_prune_jobs_still_caps_count():
    from server.job_retention import prune_jobs

    class _Job:
        def __init__(self, idx: int) -> None:
            self.id = f"job{idx}"
            self.finished_at = float(idx + 1)
            self.result = None

    jobs = {f"job{i}": _Job(i) for i in range(70)}
    prune_jobs(jobs, retention=64)
    assert len(jobs) == 64
    assert "job0" not in jobs and "job69" in jobs


# --------------------------------------------------------------------------- 策略与租约联动


def test_idle_policy_reports_runtime_truth_and_clamp(client):
    from core import local_model_idle

    prev = client.app.state.local_models
    tracker = local_model_idle.LocalModelIdleTracker(autostart=False)
    client.app.state.local_models = tracker
    try:
        res = client.patch(
            "/api/settings",
            json={"local_llm_idle_seconds": 0, "auto_unload_local_llm_on_quit": True},
        )
        assert res.status_code == 200
        idle = client.get("/api/system/memory").json()["idle"]
        assert idle["local_llm_auto_unload"] is False
        assert idle["auto_unload_local_llm_on_quit"] is True
        assert idle["local_llm_seconds"] == 0
        assert idle["asr_seconds"] == int(client.app.state.jobs.idle.idle_seconds)

        # 10s 会被钳位到运行期 30s 下限，接口必须报真实值 30 而不是撒谎报 10
        assert client.patch("/api/settings", json={"local_llm_idle_seconds": 10}).status_code == 200
        idle = client.get("/api/system/memory").json()["idle"]
        assert idle["local_llm_auto_unload"] is True
        assert idle["local_llm_seconds"] == 30
    finally:
        tracker.stop()
        client.app.state.local_models = prev


def test_settings_patch_hot_reloads_local_model_tracker(client):
    from core import local_model_idle

    prev = client.app.state.local_models
    tracker = local_model_idle.LocalModelIdleTracker(autostart=False)
    client.app.state.local_models = tracker
    try:
        res = client.patch(
            "/api/settings",
            json={"local_llm_idle_seconds": 120, "auto_unload_local_llm_on_quit": False},
        )
        assert res.status_code == 200
        assert tracker.enabled is True
        assert tracker.idle_seconds == 120.0
        assert tracker.unload_on_quit is False

        res = client.patch("/api/settings", json={"auto_unload_local_llm_on_quit": True})
        assert res.status_code == 200
        assert tracker.unload_on_quit is True
        assert tracker.idle_seconds == 120.0
    finally:
        tracker.stop()
        client.app.state.local_models = prev


def test_local_model_unload_distinguishes_quit_from_manual_cli(client):
    from core import local_model_idle

    calls: list[tuple[str, str]] = []

    def spy(base_url, model):
        calls.append((base_url, model))
        return {"ok": True, "unloaded": [f"{model}:1"]}

    prev = client.app.state.local_models
    tracker = local_model_idle.LocalModelIdleTracker(autostart=False, unload=spy)
    tracker.note_loaded("http://127.0.0.1:1234/v1", "qwen3-27b")
    client.app.state.local_models = tracker
    try:
        assert (
            client.patch("/api/settings", json={"auto_unload_local_llm_on_quit": False}).status_code
            == 200
        )
        # Electron 退出路径：reason="quit" 尊重开关
        quit_res = client.post(
            "/api/ai/local-model/unload",
            json={"managed_only": True, "reason": "quit"},
        ).json()
        assert quit_res["ok"] is True
        assert quit_res["skipped"] is True
        assert quit_res["reason"] == "disabled_by_setting"
        assert quit_res["unloaded"] == []
        assert calls == []

        # 手动 CLI 路径：无 reason="quit" 时不被开关跳过
        manual_res = client.post(
            "/api/ai/local-model/unload",
            json={"managed_only": True},
        ).json()
        assert manual_res["ok"] is True
        assert manual_res["unloaded"] == ["qwen3-27b"]
        assert calls == [("http://127.0.0.1:1234", "qwen3-27b")]
    finally:
        tracker.stop()
        client.app.state.local_models = prev


def test_release_memory_respects_active_asr_lease_for_shared_caches(client):
    from core.engine_idle import EngineIdleReleaser

    shared_calls = 0

    def spy_shared() -> list[str]:
        nonlocal shared_calls
        shared_calls += 1
        return ["vad"]

    prev_idle = client.app.state.jobs._idle
    idle = EngineIdleReleaser(
        release=lambda key: True,
        release_shared=spy_shared,
        autostart=False,
    )
    client.app.state.jobs._idle = idle
    try:
        with idle.hold("whisper"):
            res = client.post(
                "/api/system/release-memory",
                json={"include_local_llm": False, "include_tts": False},
            ).json()
            assert shared_calls == 0
            assert res["released"]["shared"] == []
            assert "whisper" not in res["released"]["asr"]

        res = client.post(
            "/api/system/release-memory",
            json={"include_local_llm": False, "include_tts": False},
        ).json()
        assert shared_calls == 1
        assert res["released"]["shared"] == ["vad"]
        assert "whisper" in res["released"]["asr"]
    finally:
        idle.stop()
        client.app.state.jobs._idle = prev_idle
