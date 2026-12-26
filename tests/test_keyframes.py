"""关键帧索引提取（MP4 原生解析 + ffprobe 兜底 + 磁盘缓存 + API）单测。"""

from __future__ import annotations

import os
import struct
import subprocess
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from core import keyframes as kf
from server.app import create_app


def _box(box_type: bytes, payload: bytes, *, large: bool = False) -> bytes:
    if large:
        return struct.pack(">I4sQ", 1, box_type, 16 + len(payload)) + payload
    return struct.pack(">I4s", 8 + len(payload), box_type) + payload


def _build_minimal_mp4(
    *,
    mvhd_timescale: int = 1000,
    mdhd_timescale: int = 24000,
    elst_media_time: int | None = 1000,
    elst_empty_dur: int = 0,
    stts_entries: list[tuple[int, int]] | None = None,
    ctts_entries: list[tuple[int, int]] | None = None,
    stss_entries: list[int] | None = None,
    large_moov: bool = False,
) -> bytes:
    stts_entries = stts_entries or [(6, 1000)]
    stss_entries = [1, 4] if stss_entries is None else stss_entries

    # mvhd v0
    mvhd_payload = struct.pack(">IIII", 0, 0, 0, mvhd_timescale) + b"\x00" * 84
    mvhd = _box(b"mvhd", mvhd_payload)

    # edts/elst v0
    edts = b""
    if elst_media_time is not None:
        entries = []
        if elst_empty_dur > 0:
            entries.append(struct.pack(">IiHH", elst_empty_dur, -1, 1, 0))
        entries.append(struct.pack(">IiHH", 6000, elst_media_time, 1, 0))
        elst_payload = struct.pack(">II", 0, len(entries)) + b"".join(entries)
        edts = _box(b"edts", _box(b"elst", elst_payload))

    # mdhd v0
    mdhd_payload = struct.pack(">IIII", 0, 0, 0, mdhd_timescale) + b"\x00" * 8
    mdhd = _box(b"mdhd", mdhd_payload)

    # hdlr: vide
    hdlr_payload = struct.pack(">II4s", 0, 0, b"vide") + b"\x00" * 12
    hdlr = _box(b"hdlr", hdlr_payload)

    # stts
    stts_body = b"".join(struct.pack(">II", c, d) for c, d in stts_entries)
    stts = _box(b"stts", struct.pack(">II", 0, len(stts_entries)) + stts_body)

    # ctts (optional)
    ctts = b""
    if ctts_entries is not None:
        ctts_body = b"".join(struct.pack(">Ii", c, o) for c, o in ctts_entries)
        ctts = _box(b"ctts", struct.pack(">II", 1, len(ctts_entries)) + ctts_body)

    # stss
    stss_body = b"".join(struct.pack(">I", s) for s in stss_entries)
    stss = _box(b"stss", struct.pack(">II", 0, len(stss_entries)) + stss_body)

    stbl = _box(b"stbl", stts + ctts + stss)
    minf = _box(b"minf", stbl)
    mdia = _box(b"mdia", mdhd + hdlr + minf)
    trak = _box(b"trak", edts + mdia)
    moov = _box(b"moov", mvhd + trak, large=large_moov)
    ftyp = _box(b"ftyp", b"isom\x00\x00\x02\x00isom")
    mdat = _box(b"mdat", b"\x00" * 32)
    return ftyp + mdat + moov


def test_mp4_parser_with_elst_ctts_and_no_ffprobe(tmp_path: Path):
    mp4 = tmp_path / "sample.mp4"
    # 24fps (timescale=24000, dur=1000).
    # Sample 1: dts=0, ctts=1000, elst media_time=1000 => pts = (0+1000)/24000 - 1000/24000 = 0.0
    # Sample 4: dts=3000, ctts=1000, elst media_time=1000 => pts = (3000+1000)/24000 - 1000/24000 = 0.125
    mp4.write_bytes(
        _build_minimal_mp4(
            elst_media_time=1000,
            stts_entries=[(6, 1000)],
            ctts_entries=[(6, 1000)],
            stss_entries=[1, 4],
        )
    )
    with patch("core.keyframes.run_command") as mock_cmd:
        values, source = kf.load_or_extract_keyframes(mp4, cache_dir=tmp_path / "cache")
    mock_cmd.assert_not_called()
    assert source == "mp4"
    assert values == [0.0, 0.125]


def test_mp4_parser_supports_64bit_moov_box(tmp_path: Path):
    mp4 = tmp_path / "large.mp4"
    mp4.write_bytes(
        _build_minimal_mp4(
            elst_media_time=0,
            stts_entries=[(10, 1000)],
            stss_entries=[1, 6],
            large_moov=True,
        )
    )
    values, source = kf.extract_keyframes(mp4)
    assert source == "mp4"
    assert values == [0.0, round(5000 / 24000, 6)]


def test_empty_stss_falls_back_to_ffprobe_and_filters_k_flag(tmp_path: Path):
    mp4 = tmp_path / "frag.mp4"
    mp4.write_bytes(_build_minimal_mp4(stss_entries=[]))
    fake_out = "\n".join(
        [
            "0.000000,0.000000,K__",
            "0.041667,0.041667,___",
            "N/A,2.500000,K__",
            "2.500000,2.500000,K__",  # duplicate
            "5.000000,5.000000,___",
            "4.250000,4.200000,K__",  # out of order
        ]
    )
    completed = subprocess.CompletedProcess(args=[], returncode=0, stdout=fake_out, stderr="")
    with patch("core.keyframes.run_command", return_value=completed) as mock_cmd:
        values, source = kf.load_or_extract_keyframes(mp4, cache_dir=tmp_path / "cache")

    called_cmd = mock_cmd.call_args.args[0]
    assert "-skip_frame" not in called_cmd
    assert "packet=pts_time,dts_time,flags" in called_cmd
    assert source == "ffprobe"
    assert values == [0.0, 2.5, 4.25]


def test_cache_hit_invalidation_and_error_not_cached(tmp_path: Path):
    cache_dir = tmp_path / "cache"
    mkv = tmp_path / "clip.mkv"
    mkv.write_bytes(b"fake")

    ok_proc = subprocess.CompletedProcess(
        args=[], returncode=0, stdout="0.0,0.0,K__\n3.0,3.0,K__\n", stderr=""
    )
    with patch("core.keyframes.run_command", return_value=ok_proc) as mock_cmd:
        vals1, src1 = kf.load_or_extract_keyframes(mkv, cache_dir=cache_dir)
        vals2, src2 = kf.load_or_extract_keyframes(mkv, cache_dir=cache_dir)
    assert (vals1, src1) == ([0.0, 3.0], "ffprobe")
    assert (vals2, src2) == ([0.0, 3.0], "cache")
    assert mock_cmd.call_count == 1

    # Bump mtime_ns -> invalidate cache
    st = mkv.stat()
    os.utime(mkv, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
    err_proc = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="boom")
    with patch("core.keyframes.run_command", return_value=err_proc) as mock_err:
        vals_err, src_err = kf.load_or_extract_keyframes(mkv, cache_dir=cache_dir)
    assert (vals_err, src_err) == ([], "error")
    assert mock_err.call_count == 1

    # Error must not overwrite cache with empty list; retry runs ffprobe again
    with patch("core.keyframes.run_command", return_value=ok_proc) as mock_retry:
        vals_retry, src_retry = kf.load_or_extract_keyframes(mkv, cache_dir=cache_dir)
    assert (vals_retry, src_retry) == ([0.0, 3.0], "ffprobe")
    assert mock_retry.call_count == 1


def test_keyframes_api_auth_and_payload(tmp_path: Path):
    mp4 = tmp_path / "video.mp4"
    mp4.write_bytes(_build_minimal_mp4(elst_media_time=0, stss_entries=[1, 4]))

    from server.config import ServerConfig

    app = create_app(ServerConfig(token="secret-tok", output_dir=tmp_path / "out"))
    client = TestClient(app)

    # Unauthenticated -> 401
    r_unauth = client.get("/api/media/missing/keyframes")
    assert r_unauth.status_code == 401

    headers = {"Authorization": "Bearer secret-tok"}
    # Register via store directly to avoid ffprobe dependency in unit test
    from server.media import MediaInfo

    media_id = "test-vid-1"
    app.state.media._items[media_id] = MediaInfo(
        id=media_id,
        path=mp4,
        name=mp4.name,
        size=mp4.stat().st_size,
        duration=10.0,
        has_video=True,
    )

    resp = client.get(f"/api/media/{media_id}/keyframes", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == media_id
    assert body["source"] == "mp4"
    assert body["proxy"] is False
    assert body["keyframes"] == [0.0, 0.125]
    assert body["duration"] == 10.0

    resp_proxy = client.get(f"/api/media/{media_id}/keyframes?proxy=1", headers=headers)
    assert resp_proxy.status_code == 200
    assert resp_proxy.json()["proxy"] is True
