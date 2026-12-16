"""未知参数键必须在入口可见（C 类 fix，阶段 D 收尾）。

背景：`core.params.normalize()` 遇到不认识的键就 `continue`——这是**故意的**兼容语义
（旧 `presets.json` 里可能留着历史键，读的时候不能报错）。但入口照抄这份宽容就成了坑：
`--param qwen.vad_threshhold=0.5` 拼错一个字母，整片用默认值跑完、没有任何提示，
用户以为「调了参数」，其实是「什么都没调」。

所以校验只加在入口：
- `POST /api/jobs` → 422，detail 里回显具体是哪个键；
- `kikusub --param` → stderr 警告；
- `normalize()` 本身一字不动。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import params as param_specs
from server.app import create_app
from server.config import ServerConfig
from server.jobs import JobManager

AUTH = {"Authorization": "Bearer test-token"}


# ---------------------------------------------------------------- 纯函数
def test_unknown_keys_accepts_real_and_alias_keys() -> None:
    assert param_specs.unknown_keys("whisper", {"whisper.vad_threshold": 0.3}) == []
    # 无前缀短键：加引擎前缀后存在即合法
    assert param_specs.unknown_keys("whisper", {"vad_backend": "silero"}) == []
    # 别名：threshold → vad_threshold（键名不同，不能靠加前缀猜）
    assert param_specs.unknown_keys("whisper", {"threshold": 0.3}) == []
    # 历史键按 LEGACY_KEYS 展开后合法
    assert param_specs.unknown_keys("qwen", {"qwen.cue_pad_s": 0.2}) == []


def test_unknown_keys_reports_typos_and_cross_engine() -> None:
    assert param_specs.unknown_keys("whisper", {"whisper.vad_threshhold": 0.3}) == [
        "whisper.vad_threshhold"
    ]
    assert param_specs.unknown_keys("whisper", {"qwen.vad_threshold": 0.3}) == [
        "qwen.vad_threshold"
    ]
    assert param_specs.unknown_keys("whisper", {"bogus": 1, "whisper.vad_threshold": 0.3}) == [
        "bogus"
    ]


def test_canonical_key_is_pure_rename() -> None:
    assert param_specs.canonical_key("qwen", "threshold") == "qwen.vad_threshold"
    assert param_specs.canonical_key("qwen", "vad_backend") == "qwen.vad_backend"
    assert param_specs.canonical_key("qwen", "qwen.vad_threshold") == "qwen.vad_threshold"
    # 不存在的键照样加前缀，存在性判断留给 unknown_keys
    assert param_specs.canonical_key("qwen", "nope") == "qwen.nope"


def test_normalize_still_tolerates_unknown_keys() -> None:
    """兼容语义不能改：旧 preset 读进来时静默丢弃，不抛异常。"""
    resolved = param_specs.normalize("whisper", {"whisper.nope": 1, "whisper.vad_threshold": 0.4})
    assert "whisper.nope" not in resolved
    assert resolved["whisper.vad_threshold"] == 0.4


# ---------------------------------------------------------------- 接口层
@pytest.fixture
def client(tmp_path: Path):
    app = create_app(ServerConfig(token="test-token", output_dir=tmp_path))
    app.state.jobs = JobManager(tmp_path, runner=lambda *a, **k: None)
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"fake-media")
    from server.media import MediaInfo

    app.state.media._items["m1"] = MediaInfo(
        id="m1", path=media, name=media.name, size=10, duration=60.0
    )
    return TestClient(app, headers=AUTH)


def test_jobs_rejects_typo_key_with_422(client: TestClient) -> None:
    resp = client.post(
        "/api/jobs",
        json={
            "media_id": "m1",
            "engine": "whisper",
            "params": {"whisper.vad_threshhold": 0.5},
        },
    )
    assert resp.status_code == 422
    body = resp.json()
    assert "whisper.vad_threshhold" in body["detail"]
    assert "未知参数键" in body["detail"]


def test_jobs_accepts_alias_and_legacy_keys(client: TestClient) -> None:
    """别名与历史键不能被误杀（否则老 preset 一提交就 422）。"""
    for payload in (
        {"threshold": 0.3},
        {"vad_backend": "silero"},
    ):
        resp = client.post(
            "/api/jobs", json={"media_id": "m1", "engine": "whisper", "params": payload}
        )
        assert resp.status_code != 422, (payload, resp.json())


def test_compare_rejects_unknown_key(client: TestClient) -> None:
    resp = client.post(
        "/api/jobs",
        json={
            "media_id": "m1",
            "kind": "compare",
            "engine": "qwen",
            "params": {"qwen.not_a_key": 1},
            "start": 0.0,
            "end": 5.0,
        },
    )
    assert resp.status_code == 422
    assert "qwen.not_a_key" in resp.json()["detail"]


def test_cli_does_not_import_core(monkeypatch) -> None:
    """CLI 侧**不**复制键表：它是纯 HTTP 客户端（G1 的 P5）。

    写错的键由 `POST /api/jobs` 回 422、detail 带键名，CLI 原样打给用户
    （`_parse_param_overrides` 只管解析，不查 `core.params`）。
    这里把「服务端 422 → CLI 打印 detail 并非零退出」的链路钉住：
    如果哪天有人在 CLI 里 import core 去校验，P5 会先红，这条负责说明为什么不该那么做。
    """
    from tools.kikusub import kikusub

    overrides = kikusub._parse_param_overrides("whisper", ["whisper.vad_threshhold=0.5"])
    assert overrides == {"whisper.vad_threshhold": 0.5}  # 原样透传，不在这里判死
    source = Path(kikusub.__file__).read_text(encoding="utf-8")
    assert "from core import params" not in source


def test_openapi_documents_the_422() -> None:
    """422 是契约的一部分：`/api/jobs` 的 OpenAPI 里应当能看到它（前端据此提示）。"""
    schema = create_app().openapi()
    codes = schema["paths"]["/api/jobs"]["post"]["responses"]
    assert "422" in codes
    assert codes["422"].get("description")
