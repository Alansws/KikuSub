"""个人词库原片原声切片（P4，2026-12-15）。

用 ffmpeg 现场合成一段 2 秒测试 wav，验证：

- 裁剪时长（前后 0.15s 留白）、单句 ≤ 8s 硬上限、0300/0600 权限；
- 编码确实是 Opus/Ogg，能解析出有效时长；
- 路径穿越（`../`、绝对路径、非法字符）全部 404；
- 删卡后切片先登记、不立刻删；宽限期过后才回收，撤销（引用还在）时自动保留。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from core import lexicon, lexicon_audio

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="需要系统 ffmpeg 合成测试音频")


def _synth(path: Path, seconds: float = 2.0) -> Path:
    subprocess.run(
        [
            shutil.which("ffmpeg") or "ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
            "-ac", "1", "-ar", "16000", str(path),
        ],
        check=True,
    )
    return path


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "lexicon_audio"
    monkeypatch.setenv("KIKUSUB_LEXICON_AUDIO_DIR", str(root))
    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    lexicon._HIT_DELTAS.clear()
    return root


def test_plan_range_pads_clamps_and_caps() -> None:
    assert lexicon_audio.plan_range(1.0, 2.0) == (0.85, 2.15)
    assert lexicon_audio.plan_range(0.0, 1.0) == (0.0, 1.15)
    lo, hi = lexicon_audio.plan_range(10.0, 30.0)
    assert (hi - lo) == pytest.approx(lexicon_audio.MAX_CLIP_S)
    with pytest.raises(lexicon_audio.LexiconAudioError):
        lexicon_audio.plan_range(2.0, 1.0)


def test_clip_audio_is_opus_0600_and_resolvable(env: Path, tmp_path: Path) -> None:
    media = _synth(tmp_path / "source.wav")
    result = lexicon_audio.clip_audio(media, 0.4, 1.4, card_id="lex_abc")
    path = env / result["audio_clip"]
    assert path.is_file() and path.stat().st_size > 500
    assert path.stat().st_mode & 0o777 == 0o600
    assert env.stat().st_mode & 0o777 == 0o700
    assert 0.9 <= lexicon_audio.clip_duration(path) <= 1.8
    assert lexicon_audio.resolve_clip(result["audio_clip"]) == path.resolve()
    # 幂等：同卡同范围重复裁得到同一个文件名与内容
    again = lexicon_audio.clip_audio(media, 0.4, 1.4, card_id="lex_abc")
    assert again["audio_clip"] == result["audio_clip"]


@pytest.mark.parametrize("bad", ["../lexicon.json", "/etc/passwd", "lex_zzzzzzzz_zzzzzz.ogg", "a.ogg", ""])
def test_resolve_clip_blocks_traversal(env: Path, bad: str) -> None:
    assert lexicon_audio.resolve_clip(bad) is None


def test_sweep_orphans_waits_for_grace_and_respects_undo(env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    media = _synth(tmp_path / "source.wav")
    card = lexicon.Card(id="lex_a", term="まだ", examples=[{"jp": "まだ", "source": "A 00:00:01"}])
    result = lexicon_audio.clip_audio(media, 0.4, 1.4, card_id=card.id)
    card.examples[0]["audio_clip"] = result["audio_clip"]
    lexicon.upsert_card(card.to_dict())
    # 写盘时引用还在 → 切片保留
    sweep = lexicon_audio.sweep_orphans([])
    assert sweep["marked"] == 1 and sweep["removed"] == 0
    # 宽限期到：清理掉不再被引用的孤儿
    removed = lexicon_audio.sweep_orphans([], now=10**12, grace_s=0)
    assert removed["removed"] == 1
    assert not (env / result["audio_clip"]).exists()
    # 撤销恢复引用（重新写回带 audio_clip 的卡）后切片不会被误删
    second = lexicon_audio.clip_audio(media, 0.4, 1.4, card_id=card.id)
    kept = lexicon_audio.sweep_orphans([card], now=10**12 + 1, grace_s=0)
    assert kept["removed"] == 0 and (env / second["audio_clip"]).exists()


def test_upsert_example_dedupes_but_keeps_audio_clip(env: Path, tmp_path: Path) -> None:
    media = _synth(tmp_path / "source.wav")
    clip = lexicon_audio.clip_audio(media, 0.4, 1.4, card_id="lex_dup")["audio_clip"]
    first = lexicon.upsert_card({
        "term": "まだ",
        "examples": [{"jp": "まだまだ", "source": "A 00:01:00", "audio_clip": clip}],
    })
    second = lexicon.upsert_card({"term": "まだ", "examples": [{"jp": "まだまだ", "source": "A 00:01:00"}]})
    stored = lexicon.load_cards()
    assert stored[0].examples[0].get("audio_clip") == clip
    assert first["id"] == second["id"]


def test_audio_routes_token_auth_traversal_and_sweep(env: Path, tmp_path: Path) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    from fastapi.testclient import TestClient

    from server.app import create_app
    from server.config import ServerConfig

    token = "audio-tok"
    auth = {"Authorization": f"Bearer {token}"}
    app = create_app(ServerConfig(token=token, output_dir=tmp_path, settings_path=tmp_path / "settings.json"))
    client = TestClient(app)

    # 1. 未加载媒体时 capture-clip 返回 409
    no_media = client.post("/api/lexicon/capture-clip", headers=auth, json={"start": 0.2, "end": 1.0})
    assert no_media.status_code == 409

    # 2. 注入媒体后可裁剪并经 ?token= 读取；无 token 401；路径穿越 404
    media = _synth(tmp_path / "film.wav")
    app.state.sessions.get("s1").media_path = str(media)
    s_auth = {**auth, "X-Kikusub-Session": "s1"}
    clipped = client.post("/api/lexicon/capture-clip", headers=s_auth, json={"start": 0.3, "end": 1.2, "card_id": "c1"})
    assert clipped.status_code == 200, clipped.text
    name = clipped.json()["audio_clip"]

    assert client.get(f"/api/lexicon/audio/{name}").status_code == 401
    stream = client.get(f"/api/lexicon/audio/{name}", params={"token": token})
    assert stream.status_code == 200
    assert stream.headers["content-type"].startswith("audio/ogg")
    assert len(stream.content) > 500
    assert client.get("/api/lexicon/audio/not-a-valid-clip.ogg", params={"token": token}).status_code == 404

    # 3. stats 与手动 sweep
    stats = client.get("/api/lexicon/audio-stats", headers=auth).json()
    assert stats["clips"] == 1 and stats["orphans"] == 1
    swept = client.post("/api/lexicon/audio-sweep", headers=auth).json()
    assert swept["removed"] == 1 and swept["clips"] == 0
