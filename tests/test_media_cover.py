"""纯音频工程的封面图绑定闭环（2026-12-13 · D2 断点①②③）。

三条断点各自对应一组用例：

1. `GET /api/media/thumb` 必须认「用户给这个工程挂的封面图」——改造前它直接把
   音频丢给视频抽帧，纯音频必然 404，导入页小框永远是胶片图标；
2. `POST /api/media/recent-status` 要透出 `cover_version`——没有它，缩略图 URL
   在换封面后一字不变，被 `Cache-Control: max-age=86400` 锁在旧结果上；
3. `POST /api/media/relink` 要迁移 `monitor/*.monitor.json` 与 `.workspace.json`
   ——改造前音频改名/挪目录重连后，封面绑定与工作区快照一起丢。
"""

from __future__ import annotations

import json
import struct
import sys
import unicodedata
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import proxy  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "cover-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _write_wav(path: Path, seconds: float = 0.2) -> Path:
    """写一段真能被 ffprobe 认出来的静音 WAV（8kHz / 16bit / 单声道）。"""
    rate = 8000
    frames = int(rate * seconds)
    data = b"\x00\x00" * frames
    header = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt "
    header += struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
    header += b"data" + struct.pack("<I", len(data))
    path.write_bytes(header + data)
    return path


def _write_cover(path: Path, size: tuple[int, int] = (640, 480)) -> Path:
    from PIL import Image

    Image.new("RGB", size, (200, 40, 90)).save(path)
    return path


@pytest.fixture()
def ctx(tmp_path: Path):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    app = create_app(
        ServerConfig(
            token=TOKEN,
            output_dir=out_dir,
            settings_path=tmp_path / "settings.json",
        )
    )
    return TestClient(app), out_dir, tmp_path


def _open_media(client: TestClient, path: Path) -> dict:
    res = client.post("/api/media", headers=AUTH, json={"path": str(path)})
    assert res.status_code == 200, res.text
    return res.json()


def test_audio_thumb_without_cover_is_404(ctx) -> None:
    """纯音频没有视频轨也没有封面：仍然 404，前端退回占位图标（不回归）。"""
    client, _out, tmp = ctx
    wav = _write_wav(tmp / "ep01.wav")
    res = client.get("/api/media/thumb", params={"path": str(wav), "token": TOKEN})
    assert res.status_code == 404


def test_audio_thumb_prefers_bound_cover(ctx) -> None:
    client, _out, tmp = ctx
    wav = _write_wav(tmp / "ep01.wav")
    cover = _write_cover(tmp / "cover.png")
    info = _open_media(client, wav)
    assert info["cover_width"] == 0 and info["cover_height"] == 0

    attached = client.post(
        f"/api/media/{info['id']}/proxy",
        headers=AUTH,
        json={"path": str(cover), "fit": "cover"},
    )
    assert attached.status_code == 200, attached.text
    body = attached.json()
    assert body["monitor_visual"] == "image"
    assert (body["cover_width"], body["cover_height"]) == (640, 480)
    assert body["proxy_version"]

    thumb = client.get("/api/media/thumb", params={"path": str(wav), "token": TOKEN})
    assert thumb.status_code == 200, thumb.text
    assert thumb.headers["content-type"] == "image/jpeg"
    assert len(thumb.content) > 0


def test_recent_status_reports_cover_version(ctx) -> None:
    client, _out, tmp = ctx
    wav = _write_wav(tmp / "ep01.wav")
    cover = _write_cover(tmp / "cover.png")
    info = _open_media(client, wav)

    before = client.post(
        "/api/media/recent-status", headers=AUTH, json={"paths": [str(wav)]}
    ).json()["items"][str(wav)]
    assert before["has_cover"] is False
    assert before["cover_version"] == ""

    client.post(
        f"/api/media/{info['id']}/proxy",
        headers=AUTH,
        json={"path": str(cover)},
    )
    after = client.post(
        "/api/media/recent-status", headers=AUTH, json={"paths": [str(wav)]}
    ).json()["items"][str(wav)]
    assert after["has_cover"] is True
    assert after["cover_version"] == f"{cover.stat().st_size}-{cover.stat().st_mtime_ns}"

    # 换一张封面：版本号必须变，否则缩略图 URL 不变、浏览器一直读旧缓存。
    _write_cover(cover, (320, 320))
    replaced = client.post(
        "/api/media/recent-status", headers=AUTH, json={"paths": [str(wav)]}
    ).json()["items"][str(wav)]
    assert replaced["cover_version"] != after["cover_version"]


def test_relink_migrates_cover_pointer_and_workspace(ctx) -> None:
    client, out_dir, tmp = ctx
    wav = _write_wav(tmp / "ep01.wav")
    cover = _write_cover(tmp / "cover.png")
    info = _open_media(client, wav)
    client.post(
        f"/api/media/{info['id']}/proxy",
        headers=AUTH,
        json={"path": str(cover)},
    )
    old_marker = proxy.monitor_path(wav, out_dir)
    assert old_marker.is_file()

    # 顺手放一份工作区快照（真实命名：`{stem}.{媒体指纹}.workspace.json`），
    # 验证 relink 会一起搬走
    from server.sessions import media_cache_key

    old_key = media_cache_key(wav)
    workspace = out_dir / f"ep01.{old_key}.workspace.json"
    workspace.write_text(
        json.dumps({"version": 1, "cues": [{"start": 0, "end": 1, "text": "おはよう"}]}),
        encoding="utf-8",
    )

    moved = tmp / "ep01_renamed.wav"
    wav.rename(moved)
    res = client.post(
        "/api/media/relink",
        headers=AUTH,
        json={"old_path": str(wav), "new_path": str(moved)},
    )
    assert res.status_code == 200, res.text
    migrated = res.json()["migrated"]
    assert any(name.endswith(".monitor.json") for name in migrated), migrated
    assert any(name.endswith(".workspace.json") for name in migrated), migrated

    new_marker = proxy.monitor_path(moved, out_dir)
    assert new_marker.is_file()
    payload = json.loads(new_marker.read_text(encoding="utf-8"))
    # `media_path` 必须改写：否则新工程读指针时「不是这部片」，封面等于没绑。
    assert payload["media_path"] == moved.resolve().as_posix()
    assert payload["source"] == cover.resolve().as_posix()

    # 重连后缩略图仍然给封面
    thumb = client.get("/api/media/thumb", params={"path": str(moved), "token": TOKEN})
    assert thumb.status_code == 200


# ---------------------------------------------------------------------------
# P7（2026-12-14）：导入页批量绑封面 + 纯音频判定 + 缓存头
# ---------------------------------------------------------------------------


def test_recent_status_flags_audio_and_cover_path(ctx) -> None:
    """`recent_status` 要能告诉导入页「这是纯音频」以及「当前封面在哪」。"""
    client, _out, tmp = ctx
    wav = _write_wav(tmp / "track1.wav")
    cover = _write_cover(tmp / "cover.png")
    client.post("/api/media/cover", headers=AUTH, json={"paths": [str(wav)], "cover_path": str(cover)})

    item = client.post(
        "/api/media/recent-status", headers=AUTH, json={"paths": [str(wav)]}
    ).json()["items"][str(wav)]
    assert item["is_audio"] is True
    assert item["has_cover"] is True
    assert item["cover_path"] == str(cover.resolve())

    # 视频文件不是纯音频
    mp4 = tmp / "clip.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    video_item = client.post(
        "/api/media/recent-status", headers=AUTH, json={"paths": [str(mp4)]}
    ).json()["items"][str(mp4)]
    assert video_item["is_audio"] is False


def test_bind_cover_without_opening_media(ctx) -> None:
    """同专辑多轨：TRACK2..5 没被打开过也要能一次写掉封面指针。"""
    client, out_dir, tmp = ctx
    tracks = [_write_wav(tmp / f"TRACK{i}.wav") for i in range(1, 6)]
    cover = _write_cover(tmp / "cover.png")
    # TRACK1 走「打开工程 + 核对台设封面」的老链路（用户在核对台给它挂的图）
    info = _open_media(client, tracks[0])
    assert client.post(
        f"/api/media/{info['id']}/proxy",
        headers=AUTH,
        json={"path": str(cover), "fit": "cover"},
    ).status_code == 200

    res = client.post(
        "/api/media/cover",
        headers=AUTH,
        json={"paths": [str(p) for p in tracks[1:]], "cover_path": str(cover), "fit": "cover"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(body["written"]) == 4 and body["skipped"] == []

    # 五条轨道全部有封面指针，且缩略图都能出图
    for track in tracks:
        meta = proxy.read_monitor_meta(track, out_dir)
        assert meta is not None and meta["visual"] == "image", track
        thumb = client.get("/api/media/thumb", params={"path": str(track), "token": TOKEN})
        assert thumb.status_code == 200, (track, thumb.text)


def test_bind_cover_rejects_non_image_and_missing(ctx) -> None:
    client, _out, tmp = ctx
    wav = _write_wav(tmp / "track.wav")
    fake = tmp / "notes.txt"
    fake.write_text("not an image", encoding="utf-8")

    bad_type = client.post(
        "/api/media/cover", headers=AUTH, json={"paths": [str(wav)], "cover_path": str(fake)}
    )
    assert bad_type.status_code == 400, bad_type.text
    missing = client.post(
        "/api/media/cover",
        headers=AUTH,
        json={"paths": [str(wav)], "cover_path": str(tmp / "nope.png")},
    )
    assert missing.status_code == 400, missing.text
    # 整体拒绝：一条指针都不许写
    assert proxy.read_monitor_meta(wav, tmp / "out") is None


def test_thumb_cache_header_is_short(ctx) -> None:
    """带 `v=` 版本号的缩略图不需要 24 小时强缓存（清封面后会读旧图）。"""
    client, _out, tmp = ctx
    wav = _write_wav(tmp / "track.wav")
    cover = _write_cover(tmp / "cover.png")
    client.post("/api/media/cover", headers=AUTH, json={"paths": [str(wav)], "cover_path": str(cover)})
    thumb = client.get("/api/media/thumb", params={"path": str(wav), "token": TOKEN})
    assert thumb.status_code == 200
    cache = thumb.headers["cache-control"]
    assert "max-age=300" in cache and "must-revalidate" in cache


def test_bind_cover_include_siblings(ctx) -> None:
    """`include_siblings` 一次把同目录其它音频写掉，视频文件不受影响。"""
    client, out_dir, tmp = ctx
    album = tmp / "WAV"
    album.mkdir()
    tracks = [_write_wav(album / f"TRACK{i}.wav") for i in range(1, 4)]
    video = album / "bonus.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    cover = _write_cover(tmp / "cover.png")

    res = client.post(
        "/api/media/cover",
        headers=AUTH,
        json={"paths": [str(tracks[0])], "cover_path": str(cover), "include_siblings": True},
    )
    assert res.status_code == 200, res.text
    written = {Path(p).name for p in res.json()["written"]}
    assert written == {"TRACK1.wav", "TRACK2.wav", "TRACK3.wav"}, written

    for track in tracks:
        meta = proxy.read_monitor_meta(track, out_dir)
        assert meta is not None and meta["visual"] == "image", track
    # 同目录的视频不许被顺手改成封面
    assert proxy.read_monitor_meta(video, out_dir) is None


def test_monitor_path_and_meta_normalize_nfd_nfc(tmp_path: Path) -> None:
    """NFD 与 NFC 路径算出同一 `.monitor.json` 指针，读写清理完全互通。"""
    out_dir = tmp_path / "out"
    album = tmp_path / "Succubus_Series"
    album.mkdir()
    nfc_name = unicodedata.normalize("NFC", "2.レベルドレイン.wav")
    nfd_name = unicodedata.normalize("NFD", "2.レベルドレイン.wav")
    nfc_wav = _write_wav(album / nfc_name)
    nfd_wav = album / nfd_name
    cover = _write_cover(tmp_path / unicodedata.normalize("NFC", "カバー.png"))

    assert proxy.monitor_path(nfc_wav, out_dir) == proxy.monitor_path(nfd_wav, out_dir)

    marker = proxy.write_monitor_source(nfd_wav, cover, out_dir, visual="image", fit="cover")
    assert unicodedata.is_normalized("NFC", marker.name)
    meta_nfc = proxy.read_monitor_meta(nfc_wav, out_dir)
    meta_nfd = proxy.read_monitor_meta(nfd_wav, out_dir)
    assert meta_nfc == {"source": cover.resolve(), "visual": "image", "fit": "cover"}
    assert meta_nfd == meta_nfc

    assert proxy.clear_monitor_source(nfd_wav, out_dir) is True
    assert proxy.read_monitor_meta(nfc_wav, out_dir) is None


def test_read_monitor_meta_reads_legacy_nfd_pointer_and_cleans_it(tmp_path: Path) -> None:
    """旧版 NFD 指针仍可读出（严格 3 键），覆写或清除时自动清理旧 NFD 重复文件。"""
    out_dir = tmp_path / "out"
    album = tmp_path / "album"
    album.mkdir()
    nfc_wav = _write_wav(album / unicodedata.normalize("NFC", "3.ぱふぱふ.wav"))
    nfd_wav = album / unicodedata.normalize("NFD", "3.ぱふぱふ.wav")
    cover = _write_cover(tmp_path / "cover.png")

    legacy_nfd = proxy.monitor_path(nfd_wav, out_dir, _norm="NFD")
    legacy_nfd.parent.mkdir(parents=True, exist_ok=True)
    legacy_nfd.write_text(
        json.dumps(
            {
                "version": 2,
                "media_path": unicodedata.normalize("NFD", nfc_wav.resolve().as_posix()),
                "source": cover.resolve().as_posix(),
                "visual": "image",
                "fit": "contain",
                "at": 1.0,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    meta = proxy.read_monitor_meta(nfc_wav, out_dir)
    assert meta == {"source": cover.resolve(), "visual": "image", "fit": "contain"}
    assert set(meta.keys()) == {"source", "visual", "fit"}

    # 重新写入 NFC 指针时自动清理旧 NFD 重复文件
    nfc_marker = proxy.write_monitor_source(nfc_wav, cover, out_dir, visual="image", fit="cover")
    assert nfc_marker.is_file()
    assert not legacy_nfd.exists()

    # 再造一个旧 NFD 指针，验证 clear_monitor_source 能彻底清掉
    legacy_nfd.write_text(nfc_marker.read_text(encoding="utf-8"), encoding="utf-8")
    assert proxy.clear_monitor_source(nfc_wav, out_dir) is True
    assert not nfc_marker.exists()
    assert not legacy_nfd.exists()


@pytest.mark.skipif(sys.platform != "darwin", reason="APFS NFD/NFC path aliasing is macOS-specific")
def test_cover_nfd_nfc_http_interoperability(ctx) -> None:
    """macOS APFS 上 NFD 路径调用 include_siblings=True 不产生双份 .monitor.json，且 NFD/NFC 查询全命中。"""
    client, out_dir, tmp = ctx
    album = tmp / "Succubus"
    album.mkdir()
    t2_nfc = _write_wav(album / unicodedata.normalize("NFC", "2.レベルドレイン.wav"))
    t3_nfc = _write_wav(album / unicodedata.normalize("NFC", "3.ぱふぱふ.wav"))
    t2_nfd = album / unicodedata.normalize("NFD", "2.レベルドレイン.wav")
    t3_nfd = album / unicodedata.normalize("NFD", "3.ぱふぱふ.wav")
    cover = _write_cover(tmp / "cover.png")

    res = client.post(
        "/api/media/cover",
        headers=AUTH,
        json={"paths": [str(t2_nfd)], "cover_path": str(cover), "fit": "contain", "include_siblings": True},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(body["written"]) == 2, body

    markers = list((out_dir / proxy.MONITOR_DIR).glob("*.monitor.json"))
    assert len(markers) == 2, markers

    for track in (t2_nfd, t2_nfc, t3_nfd, t3_nfc):
        assert proxy.read_monitor_meta(track, out_dir) == {
            "source": cover.resolve(),
            "visual": "image",
            "fit": "contain",
        }
        thumb = client.get("/api/media/thumb", params={"path": str(track), "token": TOKEN})
        assert thumb.status_code == 200

    status_res = client.post(
        "/api/media/recent-status",
        headers=AUTH,
        json={"paths": [str(t2_nfd), str(t3_nfc)]},
    )
    assert status_res.status_code == 200
    items = status_res.json()["items"]
    assert items[str(t2_nfd)]["has_cover"] is True
    assert items[str(t2_nfd)]["cover_fit"] == "contain"
    assert items[str(t3_nfc)]["has_cover"] is True
    assert items[str(t3_nfc)]["cover_fit"] == "contain"


def test_audio_register_auto_inherits_sibling_cover_in_series_dir(ctx) -> None:
    """非通用子目录中打开纯音频时自动继承同目录封面与 fit；通用目录与坏视频文件不继承。"""
    client, _out, tmp = ctx
    series = tmp / "Succubus_Series"
    series.mkdir()
    t1 = _write_wav(series / "track1.wav")
    t2 = _write_wav(series / "track2.wav")
    broken_mp4 = series / "broken.mp4"
    broken_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    cover = _write_cover(tmp / "cover.png")

    client.post(
        "/api/media/cover",
        headers=AUTH,
        json={"paths": [str(t1)], "cover_path": str(cover), "fit": "contain"},
    )

    t2_info = _open_media(client, t2)
    assert t2_info["monitor_visual"] == "image"
    assert t2_info["monitor_fit"] == "contain"
    assert t2_info["monitor_path"] == str(cover.resolve())

    # 同目录空壳/坏视频文件绝不自动继承封面
    mp4_info = _open_media(client, broken_mp4)
    assert mp4_info["monitor_visual"] == "video"

    # 通用目录（Downloads）下绝不自动继承
    dl = tmp / "Downloads"
    dl.mkdir()
    dl1 = _write_wav(dl / "dl1.wav")
    dl2 = _write_wav(dl / "dl2.wav")
    client.post(
        "/api/media/cover",
        headers=AUTH,
        json={"paths": [str(dl1)], "cover_path": str(cover), "fit": "cover"},
    )
    dl2_info = _open_media(client, dl2)
    assert dl2_info["monitor_visual"] == "video"


def test_bind_cover_include_siblings_blocks_generic_root(ctx) -> None:
    """在通用目录（Downloads）下调用 include_siblings=True 时只写目标轨并拦截同目录扫描。"""
    client, out_dir, tmp = ctx
    dl = tmp / "Downloads"
    dl.mkdir()
    t1 = _write_wav(dl / "track1.wav")
    t2 = _write_wav(dl / "track2.wav")
    cover = _write_cover(tmp / "cover.png")

    res = client.post(
        "/api/media/cover",
        headers=AUTH,
        json={"paths": [str(t1)], "cover_path": str(cover), "include_siblings": True},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["written"] == [str(t1)]
    assert body["siblings_blocked"] == [str(t1)]
    assert proxy.read_monitor_meta(t1, out_dir) is not None
    assert proxy.read_monitor_meta(t2, out_dir) is None


def test_recent_status_reports_cover_fit(ctx) -> None:
    """recent_status 透出 cover_fit，且封面文件丢失时 has_cover=False 且 cover_fit=''。"""
    client, _out, tmp = ctx
    wav = _write_wav(tmp / "track.wav")
    cover = _write_cover(tmp / "cover.png")

    client.post(
        "/api/media/cover",
        headers=AUTH,
        json={"paths": [str(wav)], "cover_path": str(cover), "fit": "contain"},
    )
    item = client.post(
        "/api/media/recent-status", headers=AUTH, json={"paths": [str(wav)]}
    ).json()["items"][str(wav)]
    assert item["has_cover"] is True
    assert item["cover_fit"] == "contain"

    cover.unlink()
    missing_item = client.post(
        "/api/media/recent-status", headers=AUTH, json={"paths": [str(wav)]}
    ).json()["items"][str(wav)]
    assert missing_item["has_cover"] is False
    assert missing_item["cover_fit"] == ""
    assert missing_item["cover_path"] == ""
