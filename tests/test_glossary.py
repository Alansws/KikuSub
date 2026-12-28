"""项目级专名词表 v2（`core.glossary` + `/api/glossary` + 通道分轨注入）回归。

## 这个文件在守什么（Q1-S1 的验收门禁，2026-12-13）

v1 的核心缺陷是「一张表被三条通道共用」，实测三种填法全坏（调研 Q1.3 病根 1）。
所以这里不看「存进去能读出来」，而逐条钉死**通道之间的隔离**：

1. ``test_v1_folds_by_dst_like_img3939``：`IMG_3939` 那 5 条重复记录折叠成 1 张卡；
2. ``test_polish_projection_never_leaks_chinese``：日语润色提示词里**不许出现**中文译名；
3. ``test_translate_projection_carries_aliases``：翻译通道必须带别名（否则原文轨漏改的
   那几处别名，译文轨照样译错）；
4. ``test_series_scope_shares_across_tracks`` / ``test_generic_root_falls_back_to_media``：
   同目录系列共享、`Downloads` 这类大根目录自动退回单片；
5. ``test_api_roundtrip_keeps_entities_and_scope``：接口层不丢字段、作用域可切换。
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import ai_client, ai_polish, ai_translate, glossary  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "test-token-glossary"


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    cfg = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path,
        settings_path=tmp_path / "settings.json",
    )
    return TestClient(create_app(cfg))


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


# --------------------------------------------------------------------------- v1 → v2 折叠


def test_v1_folds_by_dst_like_img3939(tmp_path: Path):
    """`IMG_3939` 实证：为了改一个词被迫录 5 条，v2 必须折成 1 张卡。"""
    m1 = tmp_path / "IMG_3939.MOV"
    m1.write_bytes(b"mov")
    glossary.save_glossary(
        tmp_path,
        m1,
        [
            {"src": "ARCADE", "dst": "Orchestrator"},
            {"src": "OXYGEN", "dst": "Orchestrator"},
            {"src": "OXYTRIGHT", "dst": "Orchestrator"},
            {"src": "OXYTRADE", "dst": "Orchestrator"},
            {"src": "OXYGEN RATE", "dst": "Orchestrator"},
        ],
    )
    entities = glossary.load_entities(tmp_path, m1)
    assert len(entities) == 1
    assert entities[0].canonical == "Orchestrator"
    assert entities[0].aliases == [
        "ARCADE",
        "OXYGEN",
        "OXYTRIGHT",
        "OXYTRADE",
        "OXYGEN RATE",
    ]


def test_v1_folds_japanese_name_to_translation(tmp_path: Path):
    """`千尋 → 千寻` 在 v1 里是唯一勉强能用的填法，折叠后语义必须等价。"""
    entities = glossary.migrate_v1_entries(
        [{"src": "千尋", "dst": "千寻", "note": "女主"}, {"src": "ハク", "dst": "白龙"}]
    )
    assert [e.canonical for e in entities] == ["千尋", "ハク"]
    assert entities[0].target == "千寻"
    assert entities[0].aliases == []
    assert entities[1].target == "白龙"


def test_v1_folds_kana_src_as_alias_not_translation():
    """`きおう → 気圧`：纯假名 src 只能是原文纠错，不能是译文。

    反过来判的话，`気圧`（汉字）会被当成中文译名塞进日语润色提示词——那正是
    「中文写进日语轨」这条老 bug 的入口。
    """
    entity = glossary.migrate_v1_entries([{"src": "きおう", "dst": "気圧"}])[0]
    assert entity.canonical == "気圧"
    assert entity.aliases == ["きおう"]
    assert entity.target == ""


def test_v1_roundtrip_keeps_old_api_shape(tmp_path: Path):
    """v1 视图接口（CLI / 旧调用方）继续可用，且只投影 `aliases → canonical`。"""
    m1 = tmp_path / "ep01.mp4"
    m1.write_bytes(b"ep1")
    glossary.save_glossary(
        tmp_path,
        m1,
        [{"src": "千尋", "dst": "千寻", "note": "女主"}, {"src": "ハク", "dst": "白龙"}],
    )
    # 日文 → 中文是翻译口径：v1 视图里没有它（译文通道不该走 v1）。
    assert [e.to_dict() for e in glossary.load_glossary(tmp_path, m1)] == []

    glossary.save_glossary(tmp_path, m1, [{"src": "甘夏", "dst": "カンナ"}])
    loaded = glossary.load_glossary(tmp_path, m1)
    assert [e.to_dict() for e in loaded] == [{"src": "甘夏", "dst": "カンナ", "note": ""}]


# --------------------------------------------------------------------------- 通道分轨


def test_polish_projection_never_leaks_chinese():
    """日语润色 / 重排通道**只**能拿 `aliases → canonical`，绝不带中文 target。"""
    entities = [
        {
            "id": "ent_kanna",
            "kind": "person",
            "canonical": "カンナ",
            "reading": "かんな",
            "target": "环奈",
            "aliases": ["甘夏", "栞菜", "叶"],
        }
    ]
    block = glossary.format_prompt_block(entities, kind="polish")
    assert "甘夏、栞菜、叶 → カンナ" in block
    assert "环奈" not in block
    fixed = glossary.format_fixed_block(entities, kind="polish")
    assert "甘夏、栞菜、叶 => カンナ" in fixed
    assert "环奈" not in fixed
    # JSON 形状的通道也必须一致（`ai_polish.build_user_prompt` 用这个投影）。
    projected = glossary.project_entities(entities, kind="polish")
    assert all("target" not in item for item in projected)


def test_translate_projection_carries_aliases():
    """翻译通道必须同时给 canonical 与别名：原文轨漏改的那几处也得译对。"""
    entities = [
        {
            "id": "ent_kanna",
            "kind": "person",
            "canonical": "カンナ",
            "target": "环奈",
            "aliases": ["甘夏", "栞菜"],
            "note": "看守",
        }
    ]
    projected = glossary.project_entities(entities, kind="translate")
    assert projected == [
        {"canonical": "カンナ", "target": "环奈", "aliases": ["甘夏", "栞菜"], "note": "看守"}
    ]
    block = glossary.format_prompt_block(entities, kind="translate")
    assert "カンナ（含：甘夏、栞菜） → 环奈（看守）" in block
    assert glossary.format_prompt_block(entities, kind="polish").count("环奈") == 0


def test_asr_projection_sends_only_canonical():
    """热词偏置只送规范写法：把错词送进 ASR 等于教它认错。"""
    entities = [
        {"canonical": "カンナ", "aliases": ["甘夏"], "asr_hint": True},
        {"canonical": "エリ", "aliases": ["エリー"], "asr_hint": False},
    ]
    projected = glossary.project_entities(entities, kind="asr")
    assert projected == [{"canonical": "カンナ"}]


def test_format_prompt_block_keeps_both_headers():
    """两块法条的抬头是用户可见的语义边界，不许合并成一个。"""
    entries = [{"src": "ハク", "dst": "白龙", "note": "男主"}]
    assert "【专名词表（译文必须严格统一）】" in glossary.format_prompt_block(
        entries, kind="translate"
    )
    assert "【专名词表（人名与术语必须按以下写法统一）】" in glossary.format_prompt_block(
        [{"src": "きおう", "dst": "気圧"}], kind="polish"
    )


def test_parse_bulk_text_and_merge():
    parsed = glossary.parse_bulk_text(
        """
        # 注释行
        千尋 -> 千寻 | 主角
        ハク = 白龙
        湯婆婆：汤婆婆
        カオナシ\t无脸男\t配角
        """
    )
    assert [(e.canonical, e.target, e.note) for e in parsed] == [
        ("千尋", "千寻", "主角"),
        ("ハク", "白龙", ""),
        ("湯婆婆", "汤婆婆", ""),
        ("カオナシ", "无脸男", "配角"),
    ]

    merged = glossary.merge_glossaries(
        [{"src": "千尋", "dst": "荻野千寻"}],
        [{"src": "千尋", "dst": "千寻"}, {"src": "ハク", "dst": "白龙"}],
    )
    assert merged == [
        {"src": "千尋", "dst": "荻野千寻"},
        {"src": "ハク", "dst": "白龙"},
    ]


def test_entities_cannot_share_an_alias():
    """同一个错词只能归一个角色：两条法条打架时批量替换会互相抵消。"""
    entities = glossary.normalize_entities(
        [
            {"canonical": "カンナ", "aliases": ["甘夏", "栞菜"]},
            {"canonical": "エリ", "aliases": ["甘夏", "エリー"]},
        ]
    )
    assert entities[0].aliases == ["甘夏", "栞菜"]
    assert entities[1].aliases == ["エリー"]


# --------------------------------------------------------------------------- 提示词注入


def test_polish_prompt_and_translate_user_glossary():
    chunk = ai_polish.Chunk(index=1, start=0, end=1)
    no_gl = json.loads(ai_polish.build_user_prompt(["テスト"], chunk, 0))
    assert "glossary" not in no_gl

    with_gl = json.loads(
        ai_polish.build_user_prompt(
            ["テスト"], chunk, 0, glossary=[{"src": "甘夏", "dst": "カンナ"}]
        )
    )
    # 润色通道：别名 → 规范名，且**没有** target 字段。
    assert with_gl["glossary"] == [{"aliases": ["甘夏"], "canonical": "カンナ"}]

    cfg = ai_client.AiConfig(base_url="http://localhost", model="mock", api_key="k")
    captured: list[dict] = []

    def fake_chat(_cfg, _sys, user, cancel=None):
        captured.append(json.loads(user))
        return {"items": [{"i": 1, "text": "白龙你好", "note": ""}]}

    with patch("core.ai_client.chat_json", side_effect=fake_chat):
        proposal, warnings, gl = ai_translate.run_translate(
            ["ハクこんにちは"],
            cfg,
            dst_lang="zh-Hans",
            chunk_cues=50,
            user_glossary=[{"src": "千尋", "dst": "千寻"}],
        )
    assert not warnings
    assert gl == [{"src": "千尋", "dst": "千寻"}]
    # 翻译通道：canonical → target（别名/备注按需附带）。
    assert captured[0]["glossary"] == [{"canonical": "千尋", "target": "千寻"}]
    assert proposal["items"][0]["after"] == "白龙你好"


# --------------------------------------------------------------------------- 作用域


def test_series_scope_shares_across_tracks(tmp_path: Path):
    """`RJ01737618/WAV/TRACK1~5` 共享同一对角色：切轨不该归零。"""
    series = tmp_path / "RJ01737618" / "WAV"
    series.mkdir(parents=True)
    track1 = series / "TRACK1.wav"
    track2 = series / "TRACK2.wav"
    track1.write_bytes(b"t1")
    track2.write_bytes(b"t2")

    glossary.save_entities(
        tmp_path, track1, [{"canonical": "カンナ", "target": "环奈"}], scope="series"
    )
    assert glossary.store_path(tmp_path, track1) == glossary.store_path(tmp_path, track2)
    # 换一条轨也能读到同一份词表。
    assert [e.canonical for e in glossary.load_entities(tmp_path, track2)] == ["カンナ"]


def test_generic_root_falls_back_to_media(tmp_path: Path):
    """媒体直接躺在 `Downloads` 里时按单片隔离，否则不同散片会互相串词表。"""
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    movie = downloads / "散片.mp4"
    movie.write_bytes(b"x")

    assert glossary.resolve_scope(movie)[0] == "media"
    other = downloads / "另一部.mp4"
    other.write_bytes(b"y")
    glossary.save_entities(tmp_path, movie, [{"canonical": "A", "target": "甲"}])
    assert glossary.load_entities(tmp_path, other) == []


def test_media_scope_overrides_series(tmp_path: Path):
    series = tmp_path / "作品"
    series.mkdir()
    one = series / "01.mp4"
    two = series / "02.mp4"
    one.write_bytes(b"1")
    two.write_bytes(b"2")
    glossary.save_entities(tmp_path, one, [{"canonical": "A", "target": "甲"}], scope="media")
    assert glossary.load_entities(tmp_path, two) == []


def test_series_scope_falls_back_to_media_sidecar(tmp_path: Path):
    """v1 的単片边车升上来的那一刻，用户体感必须是「人名还在」。"""
    series = tmp_path / "作品"
    series.mkdir()
    media = series / "01.mp4"
    media.write_bytes(b"1")
    # 先按 v1 单片语义写一份（老用户盘上就是这个形状）。
    glossary.save_entities(
        tmp_path, media, [{"canonical": "カンナ", "aliases": ["甘夏"]}], scope="media"
    )
    legacy_path = glossary.store_path(tmp_path, media, scope="media")
    assert legacy_path.is_file()
    assert not glossary.store_path(tmp_path, media, scope="series").exists()
    # 默认走系列作用域读取时，必须回落到这份单片边车。
    assert [e.canonical for e in glossary.load_entities(tmp_path, media)] == ["カンナ"]


# --------------------------------------------------------------------------- 接口层


def test_api_roundtrip_keeps_entities_and_scope(client: TestClient, tmp_path: Path):
    headers = _headers()
    r = client.get("/api/glossary", headers=headers)
    assert r.status_code == 200
    assert r.json()["count"] == 0
    assert r.json()["scope"] in {"series", "media"}

    entity = {
        "id": "ent_kanna",
        "kind": "person",
        "canonical": "カンナ",
        "reading": "かんな",
        "target": "环奈",
        "aliases": ["甘夏", "栞菜"],
        "note": "看守",
        "asr_hint": True,
    }
    r = client.post("/api/glossary", headers=headers, json={"entities": [entity]})
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 1
    saved = body["entities"][0]
    assert saved["canonical"] == "カンナ"
    assert saved["aliases"] == ["甘夏", "栞菜"]
    assert saved["reading"] == "かんな"
    assert saved["asr_hint"] is True

    # 再读一次也不丢（落盘的是 v2 JSON，不是内存对象）。
    again = client.get("/api/glossary", headers=headers).json()
    assert again["entities"][0]["aliases"] == ["甘夏", "栞菜"]


def test_api_accepts_legacy_v1_entries(client: TestClient):
    """CLI 与老前端仍在传 `{src, dst}`：接口必须照收并折叠。"""
    r = client.post(
        "/api/glossary",
        headers=_headers(),
        json={"entries": [{"src": "ARCADE", "dst": "Orchestrator"}]},
    )
    assert r.status_code == 200
    saved = r.json()["entities"][0]
    assert saved["canonical"] == "Orchestrator"
    assert saved["aliases"] == ["ARCADE"]


def test_glossary_api_and_prompt_injection(client: TestClient, tmp_path: Path):
    headers = _headers()
    r = client.post(
        "/api/glossary",
        headers=headers,
        json={
            "entities": [
                {"canonical": "千尋", "target": "千寻", "note": "主角", "kind": "person"}
            ]
        },
    )
    assert r.status_code == 200
    assert r.json()["count"] == 1

    srt_file = tmp_path / "sample.srt"
    srt_file.write_text(
        "1\n00:00:00,500 --> 00:00:02,000\n千尋、おはよう\n\n2\n00:00:02,500 --> 00:00:04,000\nありがとう\n",
        encoding="utf-8",
    )
    r = client.post("/api/cues/import", headers=headers, json={"path": str(srt_file)})
    assert r.status_code == 200

    translate = client.get("/api/ai/prompt?kind=translate", headers=headers).json()
    assert translate["glossary_count"] == 1
    assert "千尋 → 千寻（主角）" in translate["prompt"]

    # 润色通道拿到的是**原文侧**法条；这条卡没有别名，所以块为空——
    # 关键是提示词里绝不许出现中文译名。
    polish = client.get("/api/ai/prompt?kind=polish", headers=headers).json()
    assert polish["glossary_count"] == 1
    assert "千寻" not in polish["prompt"]

    gap = client.get("/api/ai/prompt?kind=translate&indices=1", headers=headers)
    assert gap.status_code == 200
    assert "千尋 → 千寻（主角）" in gap.json()["prompt"]

    reshape = client.get("/api/ai/reshape/prompt", headers=headers)
    assert reshape.status_code == 200
    assert reshape.json()["glossary_count"] == 1
    assert "千寻" not in reshape.json()["prompt"]


# --------------------------------------------------------------------------- 全局总库与 0-token 匹配


def test_global_glossary_roundtrip_and_starter_seed(tmp_path: Path):
    assert glossary.load_global_glossary(tmp_path) == []
    assert not glossary.global_store_path(tmp_path).exists()

    seeded = glossary.load_global_glossary(tmp_path, seed_if_missing=True)
    assert len(seeded) == len(glossary.STARTER_GLOBAL_ENTITIES)
    assert glossary.global_store_path(tmp_path).is_file()
    assert any(item["canonical"] == "高橋" for item in seeded)

    # 显式清空后再次读取，不应被重新自动灌入种子。
    cleared = glossary.save_global_glossary(tmp_path, [])
    assert cleared == []
    assert glossary.load_global_glossary(tmp_path, seed_if_missing=True) == []


def test_promote_to_global_merges_aliases_and_fills_missing_fields(tmp_path: Path):
    glossary.save_global_glossary(
        tmp_path,
        [{"canonical": "雪野", "reading": "", "target": "雪野", "aliases": ["雪乃"], "note": ""}],
    )
    res = glossary.promote_to_global(
        tmp_path,
        [
            {"canonical": "雪野", "reading": "yukino", "target": "雪野老师", "aliases": ["由乃", "雪乃"], "note": "古文老师"},
            {"canonical": "孝雄", "reading": "takao", "target": "孝雄", "aliases": ["高尾"], "note": "男主"},
        ],
    )
    assert res["added"] == 1
    assert res["updated"] == 1
    assert res["total"] == 2
    by_name = {item["canonical"]: item for item in res["entities"]}
    assert by_name["雪野"]["aliases"] == ["雪乃", "由乃"]
    # 已有非空 target 保留不覆盖；缺失的 reading / note 补全。
    assert by_name["雪野"]["target"] == "雪野"
    assert by_name["雪野"]["reading"] == "yukino"
    assert by_name["雪野"]["note"] == "古文老师"
    assert by_name["孝雄"]["target"] == "孝雄"


def test_match_global_entities_zero_token_and_skips_existing():
    global_entities = [
        {"canonical": "高橋", "target": "高桥", "aliases": ["高桥"]},
        {"canonical": "佐藤", "target": "佐藤", "aliases": []},
        {"canonical": "雪野", "target": "雪野", "aliases": ["雪乃"]},
        {"canonical": "林", "target": "林", "aliases": []},  # len < 2 跳过
    ]
    cues = [
        {"index": 1, "text": "高橋さん、おはよう"},
        {"index": 2, "text": "高橋と佐藤が来た"},
        {"index": 3, "text": "高橋は先生だ"},
        {"index": 4, "text": "高橋も一緒だよ"},
        {"index": 5, "text": "雪乃先生！"},
        {"index": 6, "text": "林の中を歩く"},
    ]
    matches = glossary.match_global_entities(
        cues,
        global_entities,
        existing_canonicals={"佐藤"},
    )
    names = [m["entity"]["canonical"] for m in matches]
    assert names == ["高橋", "雪野"]
    assert matches[0]["hit_count"] == 4
    assert len(matches[0]["samples"]) == 3
    assert matches[1]["hit_count"] == 1
    assert matches[1]["samples"] == ["雪乃先生！"]


def test_global_glossary_falls_back_to_bak_and_does_not_resurrect_missing(tmp_path: Path):
    glossary.save_global_glossary(tmp_path, [{"canonical": "高橋", "target": "高桥"}])
    glossary.save_global_glossary(
        tmp_path,
        [{"canonical": "高橋", "target": "高桥"}, {"canonical": "雪野", "target": "雪野"}],
    )
    g_path = glossary.global_store_path(tmp_path)
    assert g_path.with_name(f"{g_path.name}.bak").is_file()

    # 主文件损坏 → 回退 .bak
    g_path.write_text("{broken json", encoding="utf-8")
    loaded = glossary.load_global_glossary(tmp_path)
    assert [e["canonical"] for e in loaded] == ["高橋"]

    # 主文件删除 → 不复活 .bak
    g_path.unlink()
    assert glossary.load_global_glossary(tmp_path) == []


def test_delete_collection_glossary_cleans_files_and_rejects_traversal(tmp_path: Path):
    cid = "col_abc123"
    glossary.save_entities(
        tmp_path,
        "",
        [{"canonical": "雪野", "target": "雪野"}],
        scope="collection",
        collection_id=cid,
    )
    glossary.save_entities(
        tmp_path,
        "",
        [{"canonical": "雪野", "target": "雪野"}, {"canonical": "孝雄", "target": "孝雄"}],
        scope="collection",
        collection_id=cid,
    )
    target = glossary.store_path(tmp_path, "", scope="collection", collection_id=cid)
    backup = target.with_name(f"{target.name}.bak")
    backup.write_text(target.read_text(encoding="utf-8"), encoding="utf-8")
    assert target.is_file() and backup.is_file()

    # 非法/穿越 ID 必须被拒绝
    outside = tmp_path / "secret.json"
    outside.write_text("keep", encoding="utf-8")
    assert glossary.delete_collection_glossary(tmp_path, "../secret") is False
    assert glossary.delete_collection_glossary(tmp_path, "a/b") is False
    assert glossary.delete_collection_glossary(tmp_path, "") is False
    assert outside.is_file()

    assert glossary.delete_collection_glossary(tmp_path, cid) is True
    assert not target.exists()
    assert not backup.exists()
    assert glossary.delete_collection_glossary(tmp_path, cid) is False


def test_global_glossary_route_aligns_snapshot_root_with_custom_output_dir(
    tmp_path: Path, monkeypatch
):
    from fastapi.testclient import TestClient

    from core import asset_snapshots as snaps
    from server.app import create_app
    from server.config import ServerConfig

    monkeypatch.delenv(snaps.ENV_SNAPSHOTS_DIR, raising=False)
    app_data = tmp_path / "app_data"
    custom_out = tmp_path / "custom_outputs"
    settings_file = app_data / "settings.json"
    cfg = ServerConfig(token="tok-snap", output_dir=custom_out, settings_path=settings_file)
    client = TestClient(create_app(cfg))
    headers = {"Authorization": "Bearer tok-snap"}

    # seed_starter 分支（走 promote_to_global）
    r1 = client.post("/api/glossary/global", headers=headers, json={"seed_starter": True})
    assert r1.status_code == 200, r1.text
    # 再覆盖一次，触发写前自动快照（避免 coalesce，直接调保存并传新内容）
    r2 = client.post(
        "/api/glossary/global",
        headers=headers,
        json={"entities": [{"canonical": "カスタム", "target": "自定义"}]},
    )
    assert r2.status_code == 200, r2.text

    expected_root = app_data / "asset_snapshots"
    assert len(snaps.list_snapshots("glossary_global", root=expected_root)) == 1
    assert snaps.list_snapshots("glossary_global", root=custom_out / "asset_snapshots") == []
