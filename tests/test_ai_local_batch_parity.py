"""黄金快照测试：锁死 core/ai_local_batch.py 5 个 runner 的行为契约（Package 1 Step 1.0）。

覆盖 5 个 runner × 3 种场景（共 15 组）：
1. normal：正常完成，校验输出结构、metrics 事件字段、batch_stats；
2. retry_and_split：首次 JSON 不合规 → 严格提示重试 / 连续不合规二分折半恢复（若该 runner 支持）；
3. cancel_partial：完成第 1 批/条后触发取消 + allow_partial=True，保留已完成结果并标记 cancelled=True。
"""

from __future__ import annotations

import threading
from typing import Any

import pytest

from core import ai_client, ai_local_batch
from core.subtitles import SubtitleCue


def _make_cfg() -> ai_client.AiConfig:
    return ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="local-test-model",
        api_key="",
        allow_no_key=True,
    )


def _sample_cues(n: int = 4) -> list[SubtitleCue]:
    return [
        SubtitleCue(start=float(i * 2), end=float(i * 2 + 1.5), text=f"テスト{i + 1}")
        for i in range(n)
    ]


# ---------------------------------------------------------------- 1. polish
def test_parity_polish_normal(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    metrics: list[dict[str, Any]] = []
    progress: list[tuple[int, int, str]] = []

    def fake_chat(cfg, system, user, **kwargs):
        calls.append(user)
        return {"edits": [{"i": 1, "t": "修正1", "n": "同音"}]}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    proposal, warnings, stats = ai_local_batch.run_local_polish(
        ["テスト1", "テスト2", "テスト3", "テスト4"],
        _make_cfg(),
        batch_size=2,
        ensure_context=False,
        on_progress=lambda d, t, s: progress.append((d, t, s)),
        on_metrics=metrics.append,
    )
    assert len(calls) == 2
    assert proposal["kind"] == "polish"
    assert [it["after"] for it in proposal["items"]] == ["修正1", "テスト2", "テスト3", "テスト4"]
    assert stats["completed_batches"] == 2
    assert stats["batch_count"] == 2
    assert stats["split_recoveries"] == 0
    assert stats["failed_indices"] == []
    assert stats["changed"] == 1
    assert stats["changed_indices"] == [1]
    assert stats["cancelled"] is False
    assert [m["phase"] for m in metrics] == ["batch_start", "batch_done", "batch_start", "batch_done"]
    assert len(progress) == 2


def test_parity_polish_retry_and_split(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    metrics: list[dict[str, Any]] = []

    def fake_chat(cfg, system, user, **kwargs):
        nonlocal calls
        calls += 1
        # 前 2 次故意返回非 edits 结构，触发 batch_size=2 -> 1+1 折半恢复
        if calls <= 2:
            return {"bad": True}
        return {"edits": []}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    proposal, warnings, stats = ai_local_batch.run_local_polish(
        ["テスト1", "テスト2"],
        _make_cfg(),
        batch_size=2,
        ensure_context=False,
        on_metrics=metrics.append,
    )
    assert calls == 4
    assert stats["split_recoveries"] == 1
    assert stats["failed_indices"] == []
    assert stats["completed_batches"] == 2
    assert any(m["phase"] == "split_recovery" for m in metrics)
    assert [it["after"] for it in proposal["items"]] == ["テスト1", "テスト2"]


def test_parity_polish_cancel_partial(monkeypatch: pytest.MonkeyPatch) -> None:
    ev = threading.Event()

    def fake_chat(cfg, system, user, **kwargs):
        if not ev.is_set():
            ev.set()
            return {"edits": [{"i": 1, "t": "修正1", "n": "同音"}]}
        raise AssertionError("should not call second batch after cancel")

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    proposal, warnings, stats = ai_local_batch.run_local_polish(
        ["テスト1", "テスト2", "テスト3", "テスト4"],
        _make_cfg(),
        batch_size=2,
        ensure_context=False,
        cancel=ev,
        allow_partial=True,
    )
    assert stats["cancelled"] is True
    assert stats["completed_batches"] == 1
    assert stats["changed"] == 1
    assert proposal["items"][0]["after"] == "修正1"
    assert proposal["items"][2]["after"] == "テスト3"


# ---------------------------------------------------------------- 2. translate
def test_parity_translate_normal(monkeypatch: pytest.MonkeyPatch) -> None:
    metrics: list[dict[str, Any]] = []

    def fake_chat(cfg, system, user, **kwargs):
        if '"i":1' in user:
            return {"items": [[1, "测试1"], [2, "测试2"]]}
        return {"items": [[3, "测试3"], [4, "测试4"]]}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    proposal, warnings, stats = ai_local_batch.run_local_translate(
        ["テスト1", "テスト2", "テスト3", "テスト4"],
        _make_cfg(),
        dst_lang="zh-Hans",
        batch_size=2,
        ensure_context=False,
        on_metrics=metrics.append,
    )
    assert proposal["kind"] == "translate"
    assert [it["after"] for it in proposal["items"]] == ["测试1", "测试2", "测试3", "测试4"]
    assert stats["completed_batches"] == 2
    assert stats["changed"] == 4
    assert stats["changed_indices"] == [1, 2, 3, 4]
    assert stats["split_recoveries"] == 0
    assert stats["failed_indices"] == []
    assert [m["phase"] for m in metrics] == ["batch_start", "batch_done", "batch_start", "batch_done"]


def test_parity_translate_retry_and_split(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    metrics: list[dict[str, Any]] = []

    def fake_chat(cfg, system, user, **kwargs):
        nonlocal calls
        calls += 1
        if calls <= 2:
            return {"items": [[1, "只给一条"]]}  # 缺条 #2，触发重试+折半
        if '"i":1' in user:
            return {"items": [[1, "测试1"]]}
        return {"items": [[2, "测试2"]]}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    proposal, warnings, stats = ai_local_batch.run_local_translate(
        ["テスト1", "テスト2"],
        _make_cfg(),
        dst_lang="zh-Hans",
        batch_size=2,
        ensure_context=False,
        on_metrics=metrics.append,
    )
    assert calls == 4
    assert stats["split_recoveries"] == 1
    assert stats["completed_batches"] == 2
    assert any(m["phase"] == "split_recovery" for m in metrics)
    assert [it["after"] for it in proposal["items"]] == ["测试1", "测试2"]


def test_parity_translate_cancel_partial(monkeypatch: pytest.MonkeyPatch) -> None:
    ev = threading.Event()

    def fake_chat(cfg, system, user, **kwargs):
        ev.set()
        return {"items": [[1, "测试1"], [2, "测试2"]]}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    proposal, warnings, stats = ai_local_batch.run_local_translate(
        ["テスト1", "テスト2", "テスト3", "テスト4"],
        _make_cfg(),
        dst_lang="zh-Hans",
        batch_size=2,
        ensure_context=False,
        cancel=ev,
        allow_partial=True,
    )
    assert stats["cancelled"] is True
    assert stats["completed_batches"] == 1
    assert stats["changed"] == 2
    assert [it["after"] for it in proposal["items"]] == ["测试1", "测试2", "", ""]


# ---------------------------------------------------------------- 3. anomaly_scan
def test_parity_anomaly_scan_normal(monkeypatch: pytest.MonkeyPatch) -> None:
    metrics: list[dict[str, Any]] = []

    def fake_chat(cfg, system, user, **kwargs):
        if '"i":1' in user:
            return {"anomalies": [{"i": 2, "kind": "garbled", "severity": "high"}]}
        return {"anomalies": []}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    anomalies, warnings, stats = ai_local_batch.run_local_anomaly_scan(
        ["テスト1", "テスト2", "テスト3", "テスト4"],
        _make_cfg(),
        batch_size=2,
        ensure_context=False,
        on_metrics=metrics.append,
    )
    assert anomalies == [{"i": 2, "kind": "garbled", "severity": "high"}]
    assert warnings == []
    assert stats["completed_batches"] == 2
    assert stats["changed"] == 1
    assert [m["phase"] for m in metrics] == ["batch_start", "batch_done", "batch_start", "batch_done"]


def test_parity_anomaly_scan_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def fake_chat(cfg, system, user, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"wrong": []}
        return {"anomalies": [{"i": 1, "kind": "repetition", "severity": "low"}]}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    anomalies, warnings, stats = ai_local_batch.run_local_anomaly_scan(
        ["テスト1", "テスト2"],
        _make_cfg(),
        batch_size=2,
        ensure_context=False,
    )
    assert calls == 2
    assert anomalies == [{"i": 1, "kind": "repetition", "severity": "low"}]
    assert stats["batch_stats"][0]["retries"] == 1


def test_parity_anomaly_scan_cancel_partial(monkeypatch: pytest.MonkeyPatch) -> None:
    ev = threading.Event()

    def fake_chat(cfg, system, user, **kwargs):
        ev.set()
        return {"anomalies": [{"i": 1, "kind": "fragment", "severity": "medium"}]}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    anomalies, warnings, stats = ai_local_batch.run_local_anomaly_scan(
        ["テスト1", "テスト2", "テスト3", "テスト4"],
        _make_cfg(),
        batch_size=2,
        ensure_context=False,
        cancel=ev,
        allow_partial=True,
    )
    assert stats["cancelled"] is True
    assert stats["completed_batches"] == 1
    assert len(anomalies) == 1


# ---------------------------------------------------------------- 4. arbitrate
def test_parity_arbitrate_normal(monkeypatch: pytest.MonkeyPatch) -> None:
    metrics: list[dict[str, Any]] = []

    calls = 0

    def fake_chat(cfg, system, user, **kwargs):
        nonlocal calls
        calls += 1
        return {"text": "修正1" if calls == 1 else "修正2", "note": "同音"}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    results, warnings, stats = ai_local_batch.run_local_arbitrate(
        ["テスト1", "テスト2"],
        [1, 2],
        _make_cfg(),
        b_refs={1: "修正1", 2: "修正2"},
        ensure_context=False,
        on_metrics=metrics.append,
    )
    assert len(results) == 2
    assert stats["completed_batches"] == 2
    assert stats["changed"] == 2
    assert stats["changed_indices"] == [1, 2]
    assert [m["phase"] for m in metrics] == ["batch_start", "batch_done", "batch_start", "batch_done"]


def test_parity_arbitrate_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def fake_chat(cfg, system, user, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"bad": 1}
        return {"text": "テスト1", "note": ""}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    results, warnings, stats = ai_local_batch.run_local_arbitrate(
        ["テスト1"],
        [1],
        _make_cfg(),
        ensure_context=False,
    )
    assert calls == 2
    assert results[0]["after"] == "テスト1"
    assert stats["batch_stats"][0]["retries"] == 1


def test_parity_arbitrate_cancel_partial(monkeypatch: pytest.MonkeyPatch) -> None:
    ev = threading.Event()

    def fake_chat(cfg, system, user, **kwargs):
        ev.set()
        return {"text": "修正1", "note": "同音"}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    results, warnings, stats = ai_local_batch.run_local_arbitrate(
        ["テスト1", "テスト2"],
        [1, 2],
        _make_cfg(),
        b_refs={1: "修正1", 2: "修正2"},
        ensure_context=False,
        cancel=ev,
        allow_partial=True,
    )
    assert stats["cancelled"] is True
    assert stats["completed_batches"] == 1
    assert len(results) == 1


# ---------------------------------------------------------------- 5. structure
def test_parity_structure_normal(monkeypatch: pytest.MonkeyPatch) -> None:
    metrics: list[dict[str, Any]] = []

    def fake_chat(cfg, system, user, **kwargs):
        return {"ops": [{"op": "replace_text", "i": 1, "after": "修正1", "reason": "孤尾"}]}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    result, warnings, stats = ai_local_batch.run_local_structure(
        _sample_cues(2),
        _make_cfg(),
        windows=[(1, 2)],
        ensure_context=False,
        on_metrics=metrics.append,
    )
    assert result["skipped"] is False
    assert stats["ops_count"] == 1
    assert stats["completed_batches"] == 1
    assert [m["phase"] for m in metrics] == ["batch_start", "batch_done"]


def test_parity_structure_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def fake_chat(cfg, system, user, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"bad": []}
        return {"ops": []}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    result, warnings, stats = ai_local_batch.run_local_structure(
        _sample_cues(2),
        _make_cfg(),
        windows=[(1, 2)],
        ensure_context=False,
    )
    assert calls == 2
    assert stats["batch_stats"][0]["retries"] == 1
    assert stats["ops_count"] == 0


def test_parity_structure_cancel_partial(monkeypatch: pytest.MonkeyPatch) -> None:
    ev = threading.Event()

    def fake_chat(cfg, system, user, **kwargs):
        ev.set()
        return {"ops": []}

    monkeypatch.setattr(ai_client, "chat_json", fake_chat)
    result, warnings, stats = ai_local_batch.run_local_structure(
        _sample_cues(4),
        _make_cfg(),
        windows=[(1, 2), (3, 4)],
        ensure_context=False,
        cancel=ev,
        allow_partial=True,
    )
    assert stats["cancelled"] is True
    assert stats["completed_batches"] == 1
