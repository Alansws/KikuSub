"""本机 LM Studio 模型卸载与托管登记（内存生命周期专项 Phase 0）。

守的是「16.16 GB 联动内存必须能被卸掉」这条：现场取证时 `llama-server` 常驻
34 小时、`vm_stat` 的 `Pages wired down` 高达 20.24 GB，根因是全仓库只有
`/api/v1/models/load` 而没有 unload。这组用例用 mock 的 LM Studio REST v1 把
四条语义钉死：

1. `unload()` 能按模型卸载它的全部已加载实例；
2. 给了 `instance_ids` 就只卸这些（退出时的 `managed_only=True` 走这条，
   绝不误杀用户在 LM Studio 里自己跑的别的模型）；
3. LM Studio 没启动时优雅返回 `not_running`，**绝不抛错**（退出路径不能卡）；
4. 托管表的空闲超时 / 租约 / 重任务让路 / 退出卸载各自成立。
"""

from __future__ import annotations

import pytest

from core import ai_local_model, local_model_idle

BASE = "http://127.0.0.1:1234/v1"


class FakeLmStudio:
    """最小 LM Studio REST v1 假件：只实现 models / load / unload。"""

    def __init__(self, models: dict[str, list[str]] | None = None) -> None:
        # model_key -> [instance_id, ...]
        self.models = dict(models or {})
        self.unload_calls: list[str] = []
        self.load_calls: list[dict] = []
        self.offline = False

    def request(self, method, url, payload=None, timeout=5.0):  # noqa: ARG002 - 与真实签名一致
        if self.offline:
            raise ai_local_model.LocalModelError("连不上 LM Studio：Connection refused")
        if method == "GET" and url.endswith("/api/v1/models"):
            return {
                "models": [
                    {
                        "key": key,
                        "id": key,
                        "max_context_length": 8192,
                        "loaded_instances": [
                            {"id": instance_id, "config": {"context_length": 2048}}
                            for instance_id in instances
                        ],
                    }
                    for key, instances in self.models.items()
                ]
            }
        if method == "POST" and url.endswith("/api/v1/models/unload"):
            instance_id = str((payload or {}).get("instance_id") or "")
            self.unload_calls.append(instance_id)
            for key, instances in list(self.models.items()):
                if instance_id in instances:
                    instances.remove(instance_id)
            return {"ok": True}
        if method == "POST" and url.endswith("/api/v1/models/load"):
            model = str((payload or {}).get("model") or "")
            self.load_calls.append(dict(payload or {}))
            self.models.setdefault(model, []).append(f"{model}-inst-1")
            return {"load_time_seconds": 3.5}
        raise ai_local_model.LocalModelError(f"unexpected {method} {url}")


@pytest.fixture()
def lm(monkeypatch):
    fake = FakeLmStudio({"qwen3-27b": ["qwen3-27b:1", "qwen3-27b:2"], "llama-8b": ["llama-8b:1"]})
    monkeypatch.setattr(ai_local_model, "_request_json", fake.request)
    return fake


# ---------------------------------------------------------------- unload 语义


def test_unload_removes_every_instance_of_the_model(lm):
    result = ai_local_model.unload(BASE, "qwen3-27b")
    assert result["ok"] is True
    assert result["already_unloaded"] is False
    assert sorted(result["unloaded"]) == ["qwen3-27b:1", "qwen3-27b:2"]
    # 别的模型一个都不许碰
    assert lm.unload_calls and "llama-8b:1" not in lm.unload_calls
    assert lm.models["llama-8b"] == ["llama-8b:1"]


def test_unload_with_instance_ids_only_touches_those(lm):
    result = ai_local_model.unload(BASE, "", instance_ids=["qwen3-27b:2"])
    assert result["unloaded"] == ["qwen3-27b:2"]
    assert lm.models["qwen3-27b"] == ["qwen3-27b:1"]


def test_unload_without_target_clears_everything(lm):
    result = ai_local_model.unload(BASE)
    assert result["ok"] is True
    assert sorted(result["unloaded"]) == ["llama-8b:1", "qwen3-27b:1", "qwen3-27b:2"]
    assert lm.models == {"qwen3-27b": [], "llama-8b": []}


def test_unload_reports_already_unloaded_when_model_is_not_loaded(lm):
    lm.models["qwen3-27b"] = []
    result = ai_local_model.unload(BASE, "qwen3-27b")
    assert result["ok"] is True
    assert result["already_unloaded"] is True
    assert result["unloaded"] == []


def test_unload_is_graceful_when_lm_studio_is_not_running(lm):
    lm.offline = True
    result = ai_local_model.unload(BASE, "qwen3-27b")
    assert result["ok"] is True
    assert result["reason"] == "not_running"
    assert result["unloaded"] == []


def test_unload_rejects_remote_hosts():
    with pytest.raises(ai_local_model.LocalModelError):
        ai_local_model.unload("http://192.168.1.20:1234/v1", "qwen3-27b")


def test_unload_reports_missing_model(lm):
    result = ai_local_model.unload(BASE, "not-installed")
    assert result["ok"] is True
    assert result["reason"] == "model_missing"


def test_load_registers_the_model_as_managed(lm, monkeypatch):
    tracker = local_model_idle.LocalModelIdleTracker(autostart=False)
    monkeypatch.setattr(local_model_idle, "TRACKER", tracker)

    lm.models["qwen3-27b"] = []
    ai_local_model.load(BASE, "qwen3-27b", 2048)

    assert tracker.models() == ["qwen3-27b"]


# ---------------------------------------------------------------- 托管表语义


def _tracker(**kwargs):
    calls: list[tuple[str, str]] = []

    def unload(base_url, model):
        calls.append((base_url, model))
        return {"ok": True, "unloaded": [f"{model}:1"]}

    tracker = local_model_idle.LocalModelIdleTracker(autostart=False, unload=unload, **kwargs)
    return tracker, calls


def test_idle_sweep_unloads_after_timeout():
    now = [1000.0]
    tracker, calls = _tracker(idle_seconds=30.0, clock=lambda: now[0])
    tracker.note_loaded(BASE, "qwen3-27b")

    now[0] += 10
    assert tracker.sweep() == []
    assert calls == []

    now[0] += 25
    done = tracker.sweep()
    assert [item["model"] for item in done] == ["qwen3-27b"]
    assert calls == [("http://127.0.0.1:1234", "qwen3-27b")]
    # 卸完就从表里消失，不会重复卸
    assert tracker.sweep() == []


def test_hold_lease_blocks_every_unload_path():
    now = [1000.0]
    tracker, calls = _tracker(idle_seconds=30.0, clock=lambda: now[0])
    tracker.note_loaded(BASE, "qwen3-27b")

    with tracker.hold(BASE, "qwen3-27b"):
        now[0] += 600
        assert tracker.sweep() == []
        assert tracker.release_now("手动") == []
        assert tracker.release_before_heavy("重型任务") == []
        assert calls == []

    # 租约退出后空闲窗口重新计时
    assert tracker.sweep() == []
    now[0] += 31
    assert [item["model"] for item in tracker.sweep()] == ["qwen3-27b"]


def test_release_before_heavy_yields_memory_to_asr():
    tracker, calls = _tracker()
    tracker.note_loaded(BASE, "qwen3-27b")
    done = tracker.release_before_heavy("整片转写启动")
    assert [item["model"] for item in done] == ["qwen3-27b"]
    assert calls == [("http://127.0.0.1:1234", "qwen3-27b")]


def test_unload_managed_only_touches_registered_models():
    tracker, calls = _tracker()
    tracker.note_loaded(BASE, "qwen3-27b")
    # 用户在 KikuSub 之外自己加载的模型：不在托管表里
    result = tracker.unload_managed(timeout=1.0)
    assert result["ok"] is True
    assert result["unloaded"] == ["qwen3-27b"]
    assert calls == [("http://127.0.0.1:1234", "qwen3-27b")]
    # 第二次已经没有托管模型了
    assert tracker.unload_managed(timeout=1.0)["already_unloaded"] is True


def test_unload_managed_honours_timeout():
    import threading

    release = threading.Event()

    def slow_unload(base_url, model):  # noqa: ARG001
        release.wait(2.0)
        return {"ok": True}

    tracker = local_model_idle.LocalModelIdleTracker(autostart=False, unload=slow_unload)
    tracker.note_loaded(BASE, "qwen3-27b")
    try:
        result = tracker.unload_managed(timeout=0.05)
        assert result["ok"] is False
        assert result["reason"] == "timeout"
    finally:
        release.set()


def test_tracker_ignores_unregistered_models_on_touch():
    tracker, calls = _tracker()
    # 没登记过的模型 touch 一次不该凭空出现在托管表里（否则会误杀用户的模型）
    tracker.touch(BASE, "user-own-model")
    assert tracker.models() == []
    assert tracker.release_now("手动") == []
    assert calls == []


def test_entries_report_idle_countdown():
    now = [500.0]
    tracker, _ = _tracker(idle_seconds=60.0, clock=lambda: now[0])
    tracker.note_loaded(BASE, "qwen3-27b")
    now[0] += 20
    rows = tracker.entries()
    assert len(rows) == 1
    assert rows[0]["idle_s"] == pytest.approx(20.0)
    assert rows[0]["idle_remaining_s"] == pytest.approx(40.0)
    assert rows[0]["in_use"] == 0


def test_disabled_tracker_never_sweeps():
    now = [0.0]
    tracker, calls = _tracker(idle_seconds=30.0, clock=lambda: now[0], enabled=False)
    tracker.note_loaded(BASE, "qwen3-27b")
    now[0] += 3600
    assert tracker.sweep() == []
    assert calls == []


def test_configure_from_settings_can_turn_idle_unload_off():
    tracker, _ = _tracker()
    out = local_model_idle.configure_from_settings(
        {"local_llm_idle_seconds": 0, "auto_unload_local_llm_on_quit": False}, tracker
    )
    assert out["enabled"] is False
    assert out["unload_on_quit"] is False
    assert tracker.unload_on_quit is False

    out = local_model_idle.configure_from_settings({"local_llm_idle_seconds": 120}, tracker)
    assert out["enabled"] is True
    assert out["idle_seconds"] == 120.0
    assert out["unload_on_quit"] is False
    assert tracker.unload_on_quit is False


def test_unload_managed_respects_policy_when_enabled():
    tracker, calls = _tracker()
    local_model_idle.configure_from_settings({"auto_unload_local_llm_on_quit": False}, tracker)
    tracker.note_loaded(BASE, "qwen3-27b")

    result = tracker.unload_managed(timeout=1.0, respect_policy=True)
    assert result["ok"] is True
    assert result["skipped"] is True
    assert result["reason"] == "disabled_by_setting"
    assert result["unloaded"] == []
    assert calls == []
    assert tracker.models() == ["qwen3-27b"]


def test_hold_starts_idle_thread_and_sweeps_after_release():
    import time

    now = [1000.0]
    calls: list[tuple[str, str]] = []

    def spy(base_url, model):
        calls.append((base_url, model))
        return {"ok": True, "unloaded": [f"{model}:1"]}

    tracker = local_model_idle.LocalModelIdleTracker(
        idle_seconds=30.0,
        poll_seconds=0.5,
        clock=lambda: now[0],
        unload=spy,
        autostart=True,
    )
    try:
        with tracker.hold(BASE, "qwen3-27b"):
            pass
        assert tracker._thread is not None and tracker._thread.is_alive()
        now[0] += 31.0
        deadline = time.monotonic() + 2.0
        while not calls and time.monotonic() < deadline:
            time.sleep(0.05)
        assert calls == [("http://127.0.0.1:1234", "qwen3-27b")]
    finally:
        tracker.stop()
