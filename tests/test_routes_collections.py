from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core import glossary as glossary_store  # noqa: E402
from core import translation_style as style_store  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "test-token-collections"


def _headers(project_id: str = "") -> dict[str, str]:
    out = {"Authorization": f"Bearer {TOKEN}"}
    if project_id:
        out["X-Kikusub-Project"] = project_id
    return out


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("KIKUSUB_STYLE_MEMORY_PATH", str(tmp_path / "style_memory.json"))
    cfg = ServerConfig(
        token=TOKEN,
        output_dir=tmp_path / "outputs",
        settings_path=tmp_path / "settings.json",
    )
    return TestClient(create_app(cfg))


def _make_media(tmp_path: Path, name: str) -> Path:
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"RIFF0000WAVEfmt ")
    return p


def test_collections_crud_validation_and_purge(client: TestClient, tmp_path: Path) -> None:
    m1 = _make_media(tmp_path, "album/01.wav")
    m2 = _make_media(tmp_path, "album/02.wav")
    m3 = _make_media(tmp_path, "album/03.wav")

    # 不存在的媒体路径返回 404
    bad = client.post(
        "/api/collections",
        headers=_headers(),
        json={"name": "Bad", "media_paths": [str(tmp_path / "missing.wav")]},
    )
    assert bad.status_code == 404

    # 创建作品集 + 新建风格分组（含 inherit_default=True）
    res = client.post(
        "/api/collections",
        headers=_headers(),
        json={
            "name": "RJ01589730",
            "media_paths": [str(m1), str(m2)],
            "create_style_profile": {
                "name": "RJ01589730",
                "inherit_default": True,
                "description": "测试风格",
            },
            "notes": "假台本在特典",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["style_profile_created"] is True
    assert body["style_profile"]["inherit_default"] is True
    assert body["created_count"] == 2
    col = body["collection"]
    cid = col["collection_id"]
    pid1, pid2 = col["project_ids"]

    # 大小写不敏感复用同名风格分组
    res_dup = client.post(
        "/api/collections",
        headers=_headers(),
        json={
            "name": "RJ01589730-B",
            "create_style_profile": {"name": "rj01589730"},
        },
    )
    assert res_dup.status_code == 200
    assert res_dup.json()["style_profile_created"] is False
    assert res_dup.json()["collection"]["style_profile_id"] == col["style_profile_id"]

    # GET /api/projects 支持 collection_id 筛选并带 collection_id 字段
    projs = client.get(f"/api/projects?collection_id={cid}", headers=_headers())
    assert projs.status_code == 200
    assert {item["project_id"] for item in projs.json()["items"]} == {pid1, pid2}
    assert all(item["collection_id"] == cid for item in projs.json()["items"])

    # 追加成员
    add_res = client.post(
        f"/api/collections/{cid}/members",
        headers=_headers(),
        json={"media_paths": [str(m3)]},
    )
    assert add_res.status_code == 200
    assert add_res.json()["added_count"] == 1
    assert len(add_res.json()["collection"]["project_ids"]) == 3
    pid3 = add_res.json()["collection"]["project_ids"][2]

    # 移出单个成员
    rem = client.delete(f"/api/collections/{cid}/members/{pid3}", headers=_headers())
    assert rem.status_code == 200
    assert rem.json()["collection"]["project_ids"] == [pid1, pid2]

    # 删除工程联动从作品集移除
    purge = client.post(
        "/api/projects/purge",
        headers=_headers(),
        json={"media_path": str(m2), "mode": "delete"},
    )
    assert purge.status_code == 200
    detail = client.get(f"/api/collections/{cid}", headers=_headers())
    assert detail.status_code == 200
    assert detail.json()["collection"]["project_ids"] == [pid1]

    # 解散作品集不删工程
    dres = client.delete(f"/api/collections/{cid}", headers=_headers())
    assert dres.status_code == 200
    assert client.get(f"/api/collections/{cid}", headers=_headers()).status_code == 404
    all_projs = client.get("/api/projects", headers=_headers()).json()["items"]
    p1_row = next(it for it in all_projs if it["project_id"] == pid1)
    assert p1_row["collection_id"] == ""


def test_collection_shared_glossary_and_style_profile_resolution(
    client: TestClient, tmp_path: Path
) -> None:
    m1 = _make_media(tmp_path, "sub_a/01.wav")
    m2 = _make_media(tmp_path, "sub_b/02.wav")

    res = client.post(
        "/api/collections",
        headers=_headers(),
        json={
            "name": "共享测试集",
            "media_paths": [str(m1), str(m2)],
            "create_style_profile": {"name": "WorkStyle", "inherit_default": False},
        },
    )
    assert res.status_code == 200
    col = res.json()["collection"]
    pid1, pid2 = col["project_ids"]
    work_pf_id = col["style_profile_id"]

    # 为 WorkStyle 添加一条禁译词与一条示范，并开启 forbid_mid_ellipsis
    style_store.upsert_profile(
        {
            "id": work_pf_id,
            "name": "WorkStyle",
            "banned_zh": ["不要用这个词"],
            "forbid_mid_ellipsis": True,
        }
    )
    style_store.upsert_example(
        {
            "jp": "おはよう",
            "good_zh": "早安喵",
            "profile": work_pf_id,
            "pinned": True,
        }
    )

    srt_file = tmp_path / "sample.srt"
    srt_file.write_text("1\n00:00:00,500 --> 00:00:02,000\nおはよう…ねえ\n", encoding="utf-8")

    # 给两条工程各自导入字幕与疑难句
    for pid, media in ((pid1, m1), (pid2, m2)):
        # 触发会话水合并导入字幕
        imp = client.post(
            "/api/cues/import",
            headers=_headers(pid),
            json={"path": str(srt_file)},
        )
        assert imp.status_code == 200, imp.text

    # 1) 在 pid1 保存词表，pid2 应自动读到 scope="collection" 的同一份词表
    save_gl = client.post(
        "/api/glossary",
        headers=_headers(pid1),
        json={
            "scope": "series",
            "entities": [{"kind": "person", "canonical": "ミオ", "target": "澪"}],
        },
    )
    assert save_gl.status_code == 200
    assert save_gl.json()["scope"] == "collection"
    assert save_gl.json()["group"] == col["collection_id"]

    get_gl2 = client.get("/api/glossary", headers=_headers(pid2))
    assert get_gl2.status_code == 200
    assert get_gl2.json()["scope"] == "collection"
    assert [e["canonical"] for e in get_gl2.json()["entities"]] == ["ミオ"]

    # 2) 全局 active_profile 仍为 default，但 pid2 的 manual prompt / uncertain / clean-punct / qa final 自动命中 WorkStyle
    prompt_auto = client.get(
        "/api/ai/prompt",
        headers=_headers(pid2),
        params={"kind": "translate", "lang": "zh-Hans", "style_profile": "auto"},
    )
    assert prompt_auto.status_code == 200
    assert prompt_auto.json()["style_profile"] == work_pf_id
    assert "早安喵" in prompt_auto.json()["prompt"]

    # 显式传 style_profile="" 仍关闭风格注入
    prompt_off = client.get(
        "/api/ai/prompt",
        headers=_headers(pid2),
        params={"kind": "translate", "lang": "zh-Hans", "style_profile": ""},
    )
    assert prompt_off.status_code == 200
    assert prompt_off.json()["style_profile"] == ""
    assert prompt_off.json()["style_count"] == 0

    # 写入含句中省略号与禁译词的译文
    tr_save = client.post(
        "/api/translations",
        headers=_headers(pid2),
        json={"lang": "zh-Hans", "texts": ["不要用这个词……呢"]},
    )
    assert tr_save.status_code == 201, tr_save.text

    # clean-punct 自动命中 WorkStyle 的 forbid_mid_ellipsis=True（清理译文句中省略号）
    cp = client.post(
        "/api/cues/clean-punct",
        headers=_headers(pid2),
        json={"mid": "delete", "ellipsis": "trailing", "target_ellipsis": "auto"},
    )
    assert cp.status_code == 200, cp.text
    tr_after = client.get("/api/translations", headers=_headers(pid2)).json()
    assert "……" not in tr_after["items"][0]["texts"][0]

    # uncertain?include_rules=true 命中 WorkStyle
    unc = client.get(
        "/api/cues/uncertain",
        headers=_headers(pid2),
        params={"include_rules": True},
    )
    assert unc.status_code == 200
    assert unc.json()["style_rules"]["profile_id"] == work_pf_id

    # qa final 自动命中 WorkStyle 的禁译词检查
    qa_final = client.get("/api/qa/final", headers=_headers(pid2), params={"lang": "zh-Hans"})
    assert qa_final.status_code == 200
    assert len(qa_final.json()["checks"]["translation_and_style"]["style_warnings"]) >= 1


def test_purge_last_project_auto_prunes_empty_collection(
    client: TestClient, tmp_path: Path
) -> None:
    m1 = _make_media(tmp_path, "album_prune/01.wav")
    m2 = _make_media(tmp_path, "album_prune/02.wav")

    res = client.post(
        "/api/collections",
        headers=_headers(),
        json={
            "name": "待自动清理作品",
            "media_paths": [str(m1), str(m2)],
            "create_style_profile": {"name": "PruneSafeStyle", "inherit_default": False},
        },
    )
    assert res.status_code == 200
    col = res.json()["collection"]
    cid = col["collection_id"]
    style_profile_id = col["style_profile_id"]
    assert style_profile_id

    style_store.upsert_example(
        {
            "jp": "こんにちは",
            "good_zh": "你好呀",
            "profile": style_profile_id,
            "pinned": True,
        }
    )
    out_dir = tmp_path / "outputs"
    glossary_store.save_entities(
        out_dir,
        "",
        [{"canonical": "雪野", "target": "雪野"}],
        scope="collection",
        collection_id=cid,
    )
    col_glossary = glossary_store.store_path(out_dir, "", scope="collection", collection_id=cid)
    assert col_glossary.is_file()

    # 删除第一个工程：作品集仍有 1 轨，不触发自动清理
    purge1 = client.post(
        "/api/projects/purge",
        headers=_headers(),
        json={"media_path": str(m1), "mode": "delete"},
    )
    assert purge1.status_code == 200, purge1.text
    assert purge1.json()["pruned_collections"] == []
    assert col_glossary.is_file()

    col_mid = client.get(f"/api/collections/{cid}", headers=_headers())
    assert col_mid.status_code == 200
    assert col_mid.json()["collection"]["track_count"] == 1

    # 删除最后一个工程：自动清理变成 0 轨的空作品集外壳
    purge2 = client.post(
        "/api/projects/purge",
        headers=_headers(),
        json={"media_path": str(m2), "mode": "delete"},
    )
    assert purge2.status_code == 200, purge2.text
    assert purge2.json()["pruned_collections"] == [cid]
    assert not col_glossary.exists()

    assert client.get(f"/api/collections/{cid}", headers=_headers()).status_code == 404
    listed = client.get("/api/collections", headers=_headers())
    assert listed.status_code == 200
    assert listed.json()["total"] == 0
    assert listed.json()["items"] == []

    # 原媒体与绑定风格分组及样本完全不受影响
    assert m1.is_file()
    assert m2.is_file()
    loaded_style = style_store.load_store()
    assert any(p.get("id") == style_profile_id for p in loaded_style.get("profiles", []))
    assert any(
        ex.get("profile") == style_profile_id and ex.get("good_zh") == "你好呀"
        for ex in loaded_style.get("examples", [])
    )


def test_delete_collection_removes_collection_glossary(
    client: TestClient, tmp_path: Path
) -> None:
    created = client.post("/api/collections", headers=_headers(), json={"name": "待解散合集"})
    assert created.status_code == 200
    cid = created.json()["collection"]["collection_id"]
    out_dir = tmp_path / "outputs"
    glossary_store.save_entities(
        out_dir,
        "",
        [{"canonical": "高橋", "target": "高桥"}],
        scope="collection",
        collection_id=cid,
    )
    target = glossary_store.store_path(out_dir, "", scope="collection", collection_id=cid)
    assert target.is_file()

    deleted = client.delete(f"/api/collections/{cid}", headers=_headers())
    assert deleted.status_code == 200
    assert not target.exists()
