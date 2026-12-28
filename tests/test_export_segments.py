"""多章节导出：相邻归并、跨章拼接、按章拆分三条路。

用户口径（D1）是「默认合并为 1 个成片，可选按章拆成多个文件」。这里不看 ffmpeg
退出码，而是用 `ffprobe` / `ffmpeg -f srt` 读回**容器里真实存在的**时长、字幕与章节，
逐项核对重排后的时间轴：

- 相邻两章（间隔 ≤ 0.5s）在**合并导出**时必须被归并成一段直切，产物时长 = 两段之和；
  但在**按章拆分**时禁止归并（首尾相接也要各出一个文件）；
- 跨章（第 1 + 第 3 章）必须逐段编码后无损拼接，字幕时间按累计偏移顺延、章节同步平移；
- 按章拆分必须产出 N 个独立成片 + N 份 SRT，且每份字幕都从 0 起算。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "export-segments-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

# 12 秒片子切成三章：0–4、4–8、8–12。第 1 章与第 2 章相邻（可归并），第 3 章跨开。
DURATION = 12.0
MARKS = [
    {"id": "ch1", "start": 0.0, "end": 4.0, "title": "第一章"},
    {"id": "ch2", "start": 4.0, "end": 8.0, "title": "第二章"},
    {"id": "ch3", "start": 8.0, "end": 12.0, "title": "第三章"},
]
CUES = [
    {"start": 0.5, "end": 1.5, "text": "第一章第一句"},
    {"start": 2.0, "end": 3.0, "text": "第一章第二句"},
    {"start": 4.5, "end": 5.5, "text": "第二章第一句"},
    {"start": 6.5, "end": 7.5, "text": "第二章第二句"},
    {"start": 8.5, "end": 9.5, "text": "第三章第一句"},
    {"start": 10.5, "end": 11.5, "text": "第三章第二句"},
]


def _ffmpeg_available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


pytestmark = [
    pytest.mark.needs_ffmpeg,
    pytest.mark.skipif(not _ffmpeg_available(), reason="需要 ffmpeg/ffprobe"),
]


@pytest.fixture()
def ctx(tmp_path: Path):
    video = tmp_path / "segments.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"color=c=0x203040:size=640x360:rate=24:duration={DURATION}",
            "-f", "lavfi", "-i", f"sine=frequency=300:duration={DURATION}",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", "-shortest", str(video),
        ],
        check=True,
    )
    client = TestClient(
        create_app(
            ServerConfig(
                token=TOKEN,
                output_dir=tmp_path,
                settings_path=tmp_path / "settings.json",
            )
        )
    )
    media = client.post("/api/media", headers=AUTH, json={"path": str(video)}).json()
    client.post("/api/session/bind", headers=AUTH, json={"media_id": media["id"]})
    assert client.post("/api/cues", headers=AUTH, json={"cues": CUES}).status_code == 200
    assert (
        client.post(
            "/api/chapters", headers=AUTH, json={"marks": MARKS, "label": "建三章"}
        ).status_code
        == 200
    )
    return client, media, tmp_path


def _wait(client: TestClient, job_id: str, timeout: float = 120) -> dict:
    deadline = time.time() + timeout
    snap: dict = {}
    while time.time() < deadline:
        snap = client.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        if snap["status"] in {"done", "error", "cancelled"}:
            return snap
        time.sleep(0.05)
    raise AssertionError(f"导出任务超时：{snap}")


def _probe_duration(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(out.stdout.strip())


def _subtitle_text(path: str) -> str:
    """把成片里的字幕轨（mov_text）抽出来当 srt 文本，用于核对时间与内容。"""
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", path, "-map", "0:s:0", "-f", "srt", "-"],
        capture_output=True,
        text=True,
    )
    return out.stdout


def _srt_entries(path: str) -> list[tuple[float, float, str]]:
    text = _subtitle_text(path)
    entries: list[tuple[float, float, str]] = []
    for block in text.strip().split("\n\n"):
        lines = [line for line in block.strip().splitlines() if line.strip()]
        if len(lines) < 3 or "-->" not in lines[1]:
            continue
        start, _, end = lines[1].partition("-->")
        entries.append(
            (
                _srt_clock(start.strip()),
                _srt_clock(end.strip()),
                " ".join(lines[2:]),
            )
        )
    return entries


def _srt_clock(value: str) -> float:
    parts = value.replace(",", ".").split(":")
    return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])


def _chapters(path: str) -> list[dict]:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_chapters", "-of", "json", path],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(probe.stdout or "{}").get("chapters", [])


def _export(client: TestClient, media: dict, mode: str, **extra) -> dict:
    body = {
        "media_id": media["id"],
        "mode": mode,
        "track": "source",
        "resolution": "480p",
        "preset": "small",
        "export_srt": True,
        **extra,
    }
    created = client.post("/api/export", headers=AUTH, json=body)
    assert created.status_code == 201, created.text
    snap = _wait(client, created.json()["id"])
    assert snap["status"] == "done", snap
    return snap["result"]


# --------------------------------------------------------------------------- 规划


def test_plan_reports_segment_count_and_outputs(ctx) -> None:
    client, media, _ = ctx
    res = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "soft",
            "segments": [
                {"start": 0.0, "end": 4.0, "label": "第一章", "chapter_id": "ch1"},
                {"start": 8.0, "end": 12.0, "label": "第三章", "chapter_id": "ch3"},
            ],
            "split_by_chapter": False,
        },
    )
    assert res.status_code == 200, res.text
    plan = res.json()["plan"]
    assert len(plan["segments"]) == 2
    assert plan["output_count"] == 1
    assert plan["duration"] == pytest.approx(8.0, abs=0.05)
    assert plan["pipeline_hint"]

    split = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "soft",
            "segments": [
                {"start": 0.0, "end": 4.0, "label": "第一章", "chapter_id": "ch1"},
                {"start": 8.0, "end": 12.0, "label": "第三章", "chapter_id": "ch3"},
            ],
            "split_by_chapter": True,
        },
    )
    assert split.status_code == 200, split.text
    assert split.json()["plan"]["output_count"] == 2


def test_plan_coalesces_adjacent_chapters_into_single_segment(ctx) -> None:
    """相邻归并**只服务合并导出**：显式 split_by_chapter=False 才归并。"""
    client, media, _ = ctx
    res = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "soft",
            "segments": [
                {"start": 0.0, "end": 4.0, "label": "第一章", "chapter_id": "ch1"},
                {"start": 4.0, "end": 8.0, "label": "第二章", "chapter_id": "ch2"},
            ],
            "split_by_chapter": False,
        },
    )
    assert res.status_code == 200, res.text
    plan = res.json()["plan"]
    # 相邻两章被归并：规划里不再有 2 段，走单段直切的零拼接开销路径。
    assert plan["segments"] == []
    assert plan["duration"] == pytest.approx(8.0, abs=0.05)


def test_plan_split_reports_two_outputs_for_adjacent(ctx) -> None:
    """首尾相接的两章 + 按章拆分 → 规划必须报 2 段 / 2 个产物。"""
    client, media, _ = ctx
    res = client.post(
        "/api/export/plan",
        headers=AUTH,
        json={
            "media_id": media["id"],
            "mode": "soft",
            "segments": [
                {"start": 0.0, "end": 4.0, "label": "第一章", "chapter_id": "ch1"},
                {"start": 4.0, "end": 8.0, "label": "第二章", "chapter_id": "ch2"},
            ],
            "split_by_chapter": True,
        },
    )
    assert res.status_code == 200, res.text
    plan = res.json()["plan"]
    assert len(plan["segments"]) == 2
    assert plan["output_count"] == 2
    assert plan["duration"] == pytest.approx(8.0, abs=0.05)


# --------------------------------------------------------------------------- 跨章合并


def test_soft_cross_chapter_merge_concatenates_and_shifts_timeline(ctx) -> None:
    client, media, tmp_path = ctx
    result = _export(
        client,
        media,
        "soft",
        segments=[
            {"start": 0.0, "end": 4.0, "label": "第一章", "chapter_id": "ch1"},
            {"start": 8.0, "end": 12.0, "label": "第三章", "chapter_id": "ch3"},
        ],
    )
    assert _probe_duration(result["path"]) == pytest.approx(8.0, abs=0.15)
    entries = _srt_entries(result["path"])
    texts = [text for _, _, text in entries]
    assert texts == [
        "第一章第一句",
        "第一章第二句",
        "第三章第一句",
        "第三章第二句",
    ]
    # 第二段被顺延到 4s 之后：原片 8.5s 的句子落在成片 4.5s。
    assert entries[2][0] == pytest.approx(4.5, abs=0.1)
    assert entries[3][1] == pytest.approx(7.5, abs=0.15)
    chapters = _chapters(result["path"])
    assert [c["tags"]["title"] for c in chapters] == ["第一章", "第三章"]
    assert float(chapters[1]["start_time"]) == pytest.approx(4.0, abs=0.15)
    # 随片 SRT 一并产出
    assert Path(result["srt_path"]).is_file()


def test_copy_cross_chapter_merge_is_fast_and_lossless(ctx) -> None:
    client, media, _ = ctx
    result = _export(
        client,
        media,
        "copy",
        segments=[
            {"start": 0.0, "end": 4.0, "label": "第一章", "chapter_id": "ch1"},
            {"start": 8.0, "end": 12.0, "label": "第三章", "chapter_id": "ch3"},
        ],
    )
    duration = _probe_duration(result["path"])
    # 仅封装按关键帧切片：接缝允许数秒内偏差，但整体长度必须接近 8s。
    assert duration == pytest.approx(8.0, abs=2.5)
    texts = [text for _, _, text in _srt_entries(result["path"])]
    assert texts[0] == "第一章第一句"
    assert texts[-1] == "第三章第二句"


# --------------------------------------------------------------------------- 按章拆分


def test_split_by_chapter_writes_one_file_per_chapter(ctx) -> None:
    client, media, _ = ctx
    result = _export(
        client,
        media,
        "soft",
        segments=[
            {"start": 0.0, "end": 4.0, "label": "第一章", "chapter_id": "ch1"},
            {"start": 8.0, "end": 12.0, "label": "第三章", "chapter_id": "ch3"},
        ],
        split_by_chapter=True,
    )
    outputs = result["outputs"]
    assert len(outputs) == 2
    assert result["output_count"] == 2
    assert [item["label"] for item in outputs] == ["第一章", "第三章"]
    assert len({item["path"] for item in outputs}) == 2
    # 章序前缀：`{stem}.{NN}-{章节}-{范围}…`，访达里天然按章排序，不靠标题字典序
    names = [Path(item["path"]).name for item in outputs]
    assert ".01-" in names[0], names
    assert ".02-" in names[1], names
    for item in outputs:
        assert Path(item["path"]).is_file()
        assert _probe_duration(item["path"]) == pytest.approx(4.0, abs=0.2)
        assert Path(item["srt_path"]).is_file()
    # 每章字幕都各自从 0 起算（不是 8.5 → 4.5 那种全局偏移）
    third = _srt_entries(outputs[1]["path"])
    assert third[0][0] == pytest.approx(0.5, abs=0.12)
    assert third[0][2] == "第三章第一句"


def test_split_by_chapter_keeps_adjacent_chapters_separate(ctx) -> None:
    """首尾相接的两章按章拆分：必须出 2 个文件，各 4s，SRT 各自从 0 起算。"""
    client, media, _ = ctx
    result = _export(
        client,
        media,
        "soft",
        segments=[
            {"start": 0.0, "end": 4.0, "label": "第一章", "chapter_id": "ch1"},
            {"start": 4.0, "end": 8.0, "label": "第二章", "chapter_id": "ch2"},
        ],
        split_by_chapter=True,
    )
    outputs = result["outputs"]
    assert len(outputs) == 2
    assert result["output_count"] == 2
    assert [item["label"] for item in outputs] == ["第一章", "第二章"]
    for item in outputs:
        assert _probe_duration(item["path"]) == pytest.approx(4.0, abs=0.2)
        assert Path(item["srt_path"]).is_file()
    second = _srt_entries(outputs[1]["path"])
    assert second[0][0] == pytest.approx(0.5, abs=0.12)
    assert second[0][2] == "第二章第一句"


def test_split_by_chapter_names_do_not_overwrite(ctx) -> None:
    client, media, _ = ctx
    first = _export(
        client,
        media,
        "soft",
        segments=[
            {"start": 0.0, "end": 4.0, "label": "第一章", "chapter_id": "ch1"},
            {"start": 8.0, "end": 12.0, "label": "第三章", "chapter_id": "ch3"},
        ],
        split_by_chapter=True,
    )
    second = _export(
        client,
        media,
        "soft",
        segments=[
            {"start": 0.0, "end": 4.0, "label": "第一章", "chapter_id": "ch1"},
            {"start": 8.0, "end": 12.0, "label": "第三章", "chapter_id": "ch3"},
        ],
        split_by_chapter=True,
    )
    assert {item["path"] for item in first["outputs"]}.isdisjoint(
        {item["path"] for item in second["outputs"]}
    )


# --------------------------------------------------------------------------- 字幕侧


def test_subtitle_export_accepts_segments_and_shifts(ctx) -> None:
    client, _, _ = ctx
    res = client.post(
        "/api/cues/export",
        headers=AUTH,
        json={
            "format": "SRT",
            "segments": [
                {"start": 0.0, "end": 4.0, "label": "第一章"},
                {"start": 8.0, "end": 12.0, "label": "第三章"},
            ],
        },
    )
    assert res.status_code == 200, res.text
    text = res.json()["text"]
    assert "第一章第一句" in text
    assert "第二章第一句" not in text
    assert "第三章第一句" in text
    # 重排后第三章从 4s 起算
    assert "00:00:04,500" in text


def test_subtitle_segments_keep_absolute_exports_only_in_range_with_source_timestamps(ctx) -> None:
    """W1-3：多段 + keep_absolute_timeline 时只导范围内字幕，且保留原片绝对时间。

    回归的是前端面板 Bug：旧实现在「保持原片」时把 clipStart/clipEnd 传成 0/0，
    服务端 clip_window() 返回 None → 静默导出全片。这里锁定服务端契约：只要区间
    （单段 clip_start/end 或多段 segments）传进来，即便 keep_absolute=True 也必须先
    按区间筛句，再保留原片时间戳。
    """
    client, _, _ = ctx
    res = client.post(
        "/api/cues/export",
        headers=AUTH,
        json={
            "format": "SRT",
            "segments": [
                {"start": 0.0, "end": 4.0, "label": "第一章"},
                {"start": 8.0, "end": 12.0, "label": "第三章"},
            ],
            "keep_absolute_timeline": True,
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["timeline"] == "absolute"
    assert data["count"] == 4, "只导第 1 + 第 3 章的 4 句，第二章两句必须排除"
    text = data["text"]
    assert "第一章第一句" in text and "第一章第二句" in text
    assert "第三章第一句" in text and "第三章第二句" in text
    assert "第二章第一句" not in text and "第二章第二句" not in text
    # 原片绝对时间：第一章首句仍在 00:00:00.5，第三章首句仍在 00:00:08.5，
    # 没有被平移到拼接坐标 4.5s（那是 clip_relative 才做的事）。
    assert "00:00:00,500" in text
    assert "00:00:08,500" in text


def test_merged_export_writes_shifted_chapters_into_container(ctx) -> None:
    """跨章合并后，容器里必须是**顺延后的**两章（0–4 / 4–8），不是原片时间。"""
    client, media, _ = ctx
    result = _export(
        client,
        media,
        "soft",
        segments=[
            {"start": 0.0, "end": 4.0, "label": "第一章", "chapter_id": "ch1"},
            {"start": 8.0, "end": 12.0, "label": "第三章", "chapter_id": "ch3"},
        ],
    )
    chapters = _chapters(result["path"])
    assert [c["tags"]["title"] for c in chapters] == ["第一章", "第三章"]
    assert float(chapters[0]["start_time"]) == pytest.approx(0.0, abs=0.15)
    assert float(chapters[0]["end_time"]) == pytest.approx(4.0, abs=0.15)
    assert float(chapters[1]["start_time"]) == pytest.approx(4.0, abs=0.15)
    assert float(chapters[1]["end_time"]) == pytest.approx(8.0, abs=0.2)
    assert result["chapters"] == 2


def test_estimate_output_size_samples_only_selected_segments(tmp_path: Path, monkeypatch) -> None:
    """多段 CQ 估算采样点必须全部落在所选分段内，不得采样片头或段间空隙。"""
    from subprocess import CompletedProcess

    from core import video_export_plan as vep
    from core.clip_range import ClipSegment

    source = vep.SourceInfo(
        width=1280,
        height=720,
        duration=60.0,
        has_video=True,
        has_audio=True,
        video_codec="h264",
        audio_codec="aac",
        fps=30.0,
    )
    options = vep.ExportOptions(
        mode="soft",
        track="source",
        rate_control="quality",
        quality=40,
        segments=[
            ClipSegment(start=40.0, end=44.0, label="A"),
            ClipSegment(start=50.0, end=54.0, label="B"),
        ],
    )
    plan = vep.plan_export(source, options)
    captured: list[tuple[float, float]] = []

    def fake_run(cmd, timeout=240.0):
        ss = float(cmd[cmd.index("-ss") + 1])
        dur = float(cmd[cmd.index("-t") + 1])
        captured.append((ss, dur))
        Path(cmd[-1]).write_bytes(b"x" * 2048)
        return CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(vep, "run_command", fake_run)
    res = vep.estimate_output_size(tmp_path / "dummy.mp4", source, options, plan)
    assert res["method"] == "sample"
    assert len(captured) == vep.ESTIMATE_SAMPLES
    for ss, dur in captured:
        end = ss + dur
        assert ss >= 40.0
        in_seg1 = 40.0 <= ss and end <= 44.0 + 1e-6
        in_seg2 = 50.0 <= ss and end <= 54.0 + 1e-6
        assert in_seg1 or in_seg2, f"采样超出分段区间: ({ss}, {end})"


def test_merged_export_mkv_container_and_output_name(ctx) -> None:
    """多段合并 MKV 容器后缀正确且自定义 output_name 生效。"""
    client, media, _ = ctx
    result = _export(
        client,
        media,
        "soft",
        container="mkv",
        output_name="custom_merged",
        segments=[
            {"start": 0.0, "end": 4.0, "label": "第一章", "chapter_id": "ch1"},
            {"start": 8.0, "end": 12.0, "label": "第三章", "chapter_id": "ch3"},
        ],
    )
    assert result["container"] == "mkv"
    assert result["name"].endswith(".mkv")
    assert Path(result["path"]).name.startswith("custom_merged")
    assert _probe_duration(result["path"]) == pytest.approx(8.0, abs=0.2)


def test_merged_export_empty_first_segment_soft_and_burn(ctx) -> None:
    """第一段无字幕的合并导出（soft 与 burn）均不报错且成片时长正确。"""
    client, media, _ = ctx
    assert (
        client.post(
            "/api/cues",
            headers=AUTH,
            json={"cues": [{"start": 5.0, "end": 7.0, "text": "后半句"}]},
        ).status_code
        == 200
    )
    segs = [
        {"start": 0.0, "end": 2.0, "label": "片头"},
        {"start": 4.0, "end": 8.0, "label": "正片"},
    ]
    for mode in ("soft", "burn"):
        result = _export(client, media, mode, segments=segs)
        assert _probe_duration(result["path"]) == pytest.approx(6.0, abs=0.25)
        assert result["subtitle_count"] == 1


def test_merged_export_target_and_both_sidecar_srt(ctx) -> None:
    """target 轨侧车 SRT 带语种后缀且写译文；both 轨每语种一条 cue 无换行合并行。"""
    client, media, _ = ctx
    texts = ["译一", "译二", "译三", "译四", "译五", "译六"]
    assert (
        client.post(
            "/api/translations",
            headers=AUTH,
            json={"lang": "zh-Hans", "texts": texts},
        ).status_code
        == 201
    )
    segs = [
        {"start": 0.0, "end": 4.0, "label": "第一章", "chapter_id": "ch1"},
        {"start": 8.0, "end": 12.0, "label": "第三章", "chapter_id": "ch3"},
    ]
    tgt = _export(client, media, "soft", track="target", lang="zh-Hans", segments=segs)
    tgt_srt = Path(tgt["srt_path"])
    assert ".zh-Hans." in tgt_srt.name
    tgt_content = tgt_srt.read_text(encoding="utf-8")
    assert "译一" in tgt_content and "译五" in tgt_content
    assert "第一章第一句" not in tgt_content

    both = _export(client, media, "soft", track="both", lang="zh-Hans", segments=segs)
    both_srt = Path(both["srt_path"])
    blocks = [b for b in both_srt.read_text(encoding="utf-8").strip().split("\n\n") if b.strip()]
    # 4 条源句 × 2 语种 = 8 条独立 cue，每块只有 3 行（序号、时间轴、单行文本）
    assert len(blocks) == 8, blocks
    for block in blocks:
        assert len(block.splitlines()) == 3, block


