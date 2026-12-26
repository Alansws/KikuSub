"""时间轴 11 类质检内核、REST 接口、一键对齐与 CLI 回归测试。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from core import timeline_qa
from core.chapters import ChapterMark
from core.subtitles import SubtitleCue
from tools.kikusub import kikusub
from tests.cli_test_helpers import _Handler, _assert_auth, _runtime

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402
from server.sessions import TranslationTrack  # noqa: E402

TOKEN = "timeline-qa-token"
SID = "timeline-qa-session"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-KikuSub-Session": SID}


def _cue(
    start: float,
    end: float,
    text: str,
    *,
    cue_id: str | None = None,
    confidence: float | None = None,
) -> SubtitleCue:
    return SubtitleCue(start=start, end=end, text=text, id=cue_id, confidence=confidence)


# ────────────────────────────────────────────────────────────────────
# 1. core/timeline_qa.py 纯内核测试
# ────────────────────────────────────────────────────────────────────


def test_core_timeline_qa_cold_import_is_lightweight():
    """core/timeline_qa.py 冷启动不得拉入 torch / fastapi / server。"""
    code = (
        "import sys, core.timeline_qa; "
        "bad = [m for m in ('torch', 'fastapi', 'starlette', 'server') if m in sys.modules]; "
        "assert not bad, f'unexpected heavy imports: {bad}'"
    )
    res = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr or res.stdout


def test_js_round_parity_with_half_integers():
    """Python _js_round 与 JS Math.round 在 *.5 边界完全一致（向 +inf 舍入），min_gap_ms 为 2 帧。"""
    assert timeline_qa._js_round(0.5) == 1
    assert timeline_qa._js_round(2.5) == 3
    assert timeline_qa._js_round(3.5) == 4
    assert timeline_qa._js_round(4.5) == 5
    # 2 帧：24fps -> 83ms，25fps -> 80ms，30fps -> 67ms，未知按 24fps -> 83ms
    assert timeline_qa.min_gap_ms(24.0) == 83
    assert timeline_qa.min_gap_ms(25.0) == 80
    assert timeline_qa.min_gap_ms(30.0) == 67
    assert timeline_qa.min_gap_ms(None) == 83


def test_evaluate_covers_all_eleven_kinds_default_dlsite_and_legacy_compat():
    """唯一默认 DLsite 规范：不传 preset 与传入旧 standard 均启用全部 11 类且结果一致。"""
    cues = [
        # 0 & 1: overlap（0.10s 重叠）+ flash（0.30s < 1.0s）
        _cue(1.00, 1.80, "こんにちは"),
        _cue(1.70, 2.00, "はい"),
        # 2: gap（仅 20ms < 83ms）+ ghost（13.0s > 12.0s）
        _cue(2.02, 15.02, "とても長い字幕のテストです"),
        # 3: cps（极短时间超多字符）+ newline（硬换行）+ cpl（中文单行 > 26 字）
        _cue(16.0, 17.0, "第一行内容超级无敌长而且已经明显超过了二十六个汉字的上限限制呢\n第二行内容"),
        # 4: charset（残留 HTML 标签）+ omit（以下略，默认 DLsite 启用）
        _cue(18.0, 20.0, "<b>以下略</b>"),
        # 5: glossary（命中别名「みさき」）+ untranslated（译文残留日文假名）
        _cue(21.0, 23.0, "みさきちゃん、おはよう"),
        # 6: untranslated（译文仅剩 ASS 标签等同漏翻）
        _cue(24.0, 26.0, "さようなら、また明日"),
    ]
    translations = [
        "你好",
        "好的",
        "非常长的字幕测试",
        "第一行内容超级无敌长而且已经明显超过了二十六个汉字的上限限制呢\n第二行内容",
        "以下略",
        "美咲ちゃん早上好",
        r"{\an8}",
    ]
    glossary_entities = [
        {"canonical": "美咲", "aliases": ["みさき"], "target": "美咲"},
    ]

    # 默认（不传 preset）即启用全部 11 类（含 charset 与 omit）
    default_issues = timeline_qa.evaluate_timeline_qa(
        cues,
        translations=translations,
        target_lang="zh-Hans",
        fps=24.0,
        glossary_entities=glossary_entities,
    )
    dl_issues = timeline_qa.evaluate_timeline_qa(
        cues,
        translations=translations,
        target_lang="zh-Hans",
        fps=24.0,
        preset="dlsite",
        glossary_entities=glossary_entities,
    )
    legacy_issues = timeline_qa.evaluate_timeline_qa(
        cues,
        translations=translations,
        target_lang="zh-Hans",
        fps=24.0,
        preset="standard",
        glossary_entities=glossary_entities,
    )
    assert default_issues == dl_issues
    assert legacy_issues == dl_issues

    kinds = {it["kind"] for it in default_issues}
    expected = {
        "overlap",
        "gap",
        "flash",
        "ghost",
        "cps",
        "newline",
        "charset",
        "omit",
        "glossary",
        "untranslated",
        "cpl",
    }
    assert expected.issubset(kinds), f"missing kinds: {expected - kinds}"

    # 统一 DLsite 规范下 0.8s 日文无论默认还是传 standard 均报 flash（下限 1.0s）
    flash_probe = [_cue(1.0, 1.8, "おはよう")]
    default_flash = [it for it in timeline_qa.evaluate_timeline_qa(flash_probe) if it["kind"] == "flash"]
    std_flash = [it for it in timeline_qa.evaluate_timeline_qa(flash_probe, preset="standard") if it["kind"] == "flash"]
    dl_flash = [it for it in timeline_qa.evaluate_timeline_qa(flash_probe, preset="dlsite") if it["kind"] == "flash"]
    assert len(default_flash) == 1
    assert len(std_flash) == 1
    assert len(dl_flash) == 1


def test_dlsite_flash_hard_error_threshold_250ms():
    """DLsite flash 硬 error 线为 250ms：0.24s error、0.25s/0.322s warn、1.00s 通过。"""
    def _flash(dur: float, text: str = "なに?"):
        return [it for it in timeline_qa.evaluate_timeline_qa([_cue(1.0, 1.0 + dur, text)]) if it["kind"] == "flash"]

    err = _flash(0.24, "は")
    assert len(err) == 1 and err[0]["severity"] == "error"

    w_250 = _flash(0.25, "は")
    assert len(w_250) == 1 and w_250[0]["severity"] == "warn"

    w_322 = _flash(0.322, "なに?")
    assert len(w_322) == 1 and w_322[0]["severity"] == "warn"

    assert _flash(1.0, "なに?") == []


def test_glossary_length_descending_masking_and_ass_stripping():
    """多实体长度降序遮罩：命中长规范名「星野美咲」时不得误报短实体「美咲」，且剥离 ASS 标签。"""
    entities = [
        {"canonical": "美咲", "aliases": ["みさき"], "target": "美咲"},
        {"canonical": "星野美咲", "aliases": ["ほしのみさき"], "target": "星野美咲"},
    ]
    # 原文仅出现长规范名「星野美咲」（夹带 ASS 标签），不应把「美咲」当成漏命中或误匹配
    hits_clean = timeline_qa.detect_glossary_issues(
        r"{\i1}星野美咲{\i0}が来た",
        "星野美咲来了",
        entities,
    )
    assert hits_clean == []

    # 原文含别名「みさき」且译文未出现 target「美咲」
    hits_alias = timeline_qa.detect_glossary_issues(
        r"{\an8}みさきに会った",
        "见到了她",
        entities,
    )
    assert len(hits_alias) >= 1
    assert any("みさき" in h["detail"] for h in hits_alias)


def test_untranslated_non_false_positive_and_cpl_ass_stripping():
    """纯标点/长音符/单假名不误报 untranslated；CPL 剥离 ASS 标签后按整数可见长度判定。"""
    # 仅标点、省略号、长音符、单假名不误报
    for benign in ("……", "ーー", "！？", "あ", "—"):
        assert timeline_qa.detect_untranslated_issues("こんにちは", benign, "zh-Hans") is None

    # 译文全为 ASS 标签 -> 漏翻
    empty_ass = timeline_qa.detect_untranslated_issues("おはようございます", r"{\an8}{\fad(100,100)}", "zh-Hans")
    assert empty_ass is not None
    assert "漏翻" in empty_ass["detail"]

    # 译文含 >= 2 个连续假名 -> 残留未译
    kana_leak = timeline_qa.detect_untranslated_issues("おはよう", "早上好おはよう", "zh-Hans")
    assert kana_leak is not None
    assert "假名" in kana_leak["detail"]

    # CPL：带长 ASS 标签但可见字数刚好 26 字（zh 阈值 26）-> 不报
    exact_26 = r"{\pos(320,240)\fs24}" + ("一二三四五六七八九十" * 2 + "一二三四五六")
    assert timeline_qa.detect_cpl_issues(exact_26, "zh-Hans") is None

    # 27 字 -> 报 cpl
    over_27 = r"{\pos(320,240)}" + ("一二三四五六七八九十" * 2 + "一二三四五六七")
    hit = timeline_qa.detect_cpl_issues(over_27, "zh-Hans")
    assert hit is not None
    assert hit["length"] == 27
    assert hit["limit"] == 26


# ────────────────────────────────────────────────────────────────────
# 2. REST API: GET /api/qa/timeline & POST /api/qa/timeline/align
# ────────────────────────────────────────────────────────────────────


@pytest.fixture()
def api_ctx(tmp_path: Path):
    """构建无媒体 SRT 会话（测试 fps=24.0 兜底）并可自由注入字幕/译文/章节/词汇表。"""
    app = create_app(ServerConfig(token=TOKEN, output_dir=tmp_path))
    client = TestClient(app)
    session = app.state.sessions.get(SID)
    return client, session, tmp_path


def test_api_qa_timeline_full_filter_chapter_and_no_media_fps(api_ctx):
    """验证 GET /api/qa/timeline 的完整字段、kind/limit 过滤但 counts 保持全量、章节作用域与无媒体 24fps 兜底。"""
    client, session, _ = api_ctx
    session.replace_review(
        [
            _cue(1.00, 2.20, "みさきちゃん、おはよう", cue_id="c1", confidence=0.91),
            _cue(2.10, 3.30, "こんにちは", cue_id="c2", confidence=0.88),
            _cue(100.00, 100.25, "短い", cue_id="c3", confidence=0.77),
        ],
        label="seed",
    )
    session.chapters = [
        ChapterMark(id="ch1", title="Opening", start=0.0, end=10.0),
        ChapterMark(id="ch2", title="Ending", start=90.0, end=120.0),
    ]

    # 无媒体绑定时 fps 兜底 24.0，默认唯一规范为 dlsite
    resp = client.get("/api/qa/timeline", headers=AUTH)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["fps"] == 24.0
    assert data["preset"] == "dlsite"
    assert data["redacted"] is False
    assert data["total"] == data["counts"]["total"]
    assert data["total"] == sum(v for k, v in data["counts"].items() if k != "total")
    assert data["counts"]["overlap"] == 1
    assert data["counts"]["flash"] == 1

    # 旧参数 ?preset=standard 平滑兼容，归一返回 dlsite 且结果一致
    legacy_resp = client.get("/api/qa/timeline?preset=standard", headers=AUTH)
    assert legacy_resp.status_code == 200, legacy_resp.text
    legacy_data = legacy_resp.json()
    assert legacy_data["preset"] == "dlsite"
    assert legacy_data["counts"] == data["counts"]

    # kind + limit 过滤仅裁剪 issues，counts 与 total 仍反映当前作用域全量
    filtered = client.get("/api/qa/timeline?kind=overlap,flash&limit=1", headers=AUTH).json()
    assert filtered["shown"] == 1
    assert len(filtered["issues"]) == 1
    assert filtered["total"] == data["total"]
    assert filtered["counts"] == data["counts"]

    # 章节作用域只统计该章节内问题
    ch1 = client.get("/api/qa/timeline?chapter=Opening", headers=AUTH).json()
    assert ch1["counts"]["overlap"] == 1
    assert ch1["counts"]["flash"] == 0

    ch2 = client.get("/api/qa/timeline?chapter=Ending", headers=AUTH).json()
    assert ch2["counts"]["overlap"] == 0
    assert ch2["counts"]["flash"] == 1


def test_api_qa_timeline_sensitive_mode_redacts_all_text(api_ctx):
    """sensitive 模式下 redacted=True，且 JSON 响应零明文字幕/专名泄露。"""
    client, session, tmp_path = api_ctx
    secret_jp = "秘密の台詞みさき"
    secret_zh = "绝密译文かな泄露"

    media = tmp_path / "secret.mkv"
    media.write_bytes(b"x")
    media_id = client.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    bind_res = client.post("/api/session/bind", headers=AUTH, json={"media_id": media_id}).json()
    prj_sess = client.app.state.projects.get(bind_res["project_id"])
    prj_sess.mode = "sensitive"
    prj_sess.replace_review([_cue(1.0, 2.0, secret_jp, cue_id="s1")], label="seed")
    prj_sess.set_translation(TranslationTrack(lang="zh-Hans", texts=[secret_zh], base=[secret_jp]))

    resp = client.get("/api/qa/timeline", headers=AUTH)
    assert resp.status_code == 200, resp.text
    raw_json = resp.text
    data = resp.json()
    assert data["redacted"] is True
    assert secret_jp not in raw_json
    assert secret_zh not in raw_json
    assert "みさき" not in raw_json
    for issue in data["issues"]:
        assert "detail" not in issue
        assert "sample" not in issue
        assert "label" not in issue


def test_api_qa_timeline_align_chained_scoped_preserves_metadata_and_undo(api_ctx):
    """一键对齐：链式 overlap+gap、章节作用域隔离、id/confidence/译文零 stale、一步 undo、sensitive 脱敏。"""
    client, session, _ = api_ctx
    original_cues = [
        # ch1 内：0->1 overlap (100ms)，1->2 gap (20ms < 83ms)
        _cue(1.00, 2.10, "第一句", cue_id="id-1", confidence=0.95),
        _cue(2.00, 3.00, "第二句", cue_id="id-2", confidence=0.84),
        _cue(3.02, 4.00, "第三句", cue_id="id-3", confidence=0.73),
        # ch2 内：3->4 overlap (100ms)，应被 ch1 作用域完全隔离不动
        _cue(50.00, 51.10, "第四句", cue_id="id-4", confidence=0.66),
        _cue(51.00, 52.00, "第五句", cue_id="id-5", confidence=0.55),
    ]
    session.chapters = [
        ChapterMark(id="ch1", title="Part1", start=0.0, end=10.0),
        ChapterMark(id="ch2", title="Part2", start=40.0, end=60.0),
    ]
    session.replace_review(original_cues, label="seed")
    session.set_translation(
        TranslationTrack(
            lang="zh-Hans",
            texts=["译1", "译2", "译3", "译4", "译5"],
            base=[c.text for c in original_cues],
        )
    )

    resp = client.post(
        "/api/qa/timeline/align",
        headers=AUTH,
        json={"preset": "standard", "chapter": "Part1"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["preset"] == "dlsite"
    assert body["fixed_overlaps"] == 1
    assert body["fixed_gaps"] == 1
    assert body["can_undo"] is True

    # ch1 内 0->1 与 1->2 全部 0ms 贴齐，且 ch2 内 3->4 原封不动
    after = session.review_cues
    assert after[0].end == pytest.approx(after[1].start, abs=1e-3)
    assert after[1].end == pytest.approx(after[2].start, abs=1e-3)
    assert after[3].end == pytest.approx(51.10, abs=1e-6)
    assert after[4].start == pytest.approx(51.00, abs=1e-6)

    # cue.id 与 confidence 全部原样保留
    assert [c.id for c in after] == ["id-1", "id-2", "id-3", "id-4", "id-5"]
    assert [c.confidence for c in after] == [0.95, 0.84, 0.73, 0.66, 0.55]

    # 译文轨完整保留且 base 与原文一致（零 stale）
    track = session.translations["zh-Hans"]
    assert list(track.texts) == ["译1", "译2", "译3", "译4", "译5"]
    assert list(track.base) == [c.text for c in after]

    # 一步 undo 完整还原
    assert session.undo() == "时间轴一键对齐（2 处）"
    restored = session.review_cues
    assert restored[0].end == pytest.approx(2.10, abs=1e-6)
    assert restored[1].end == pytest.approx(3.00, abs=1e-6)

    # sensitive 模式下对齐接口响应也不泄露字幕文本
    session.mode = "sensitive"
    sens = client.post("/api/qa/timeline/align", headers=AUTH, json={"chapter": "Part1"})
    assert sens.status_code == 200
    assert sens.json()["redacted"] is True
    assert "第一句" not in sens.text
    assert "译1" not in sens.text


# ────────────────────────────────────────────────────────────────────
# 3. CLI: `kikusub qa timeline` & `kikusub glossary add --alias`
# ────────────────────────────────────────────────────────────────────


def test_cli_qa_timeline_read_and_align(server, tmp_path, capsys):
    """CLI `qa timeline` 读取与 `--align` 正确转发参数并输出 JSON。"""
    seen: list[tuple[str, str, dict | None]] = []

    def get_timeline(headers, body):
        _assert_auth(headers)
        seen.append(("GET", "/api/qa/timeline", None))
        return 200, {
            "preset": "dlsite",
            "fps": 24.0,
            "total": 1,
            "shown": 1,
            "counts": {"overlap": 1},
            "summary": {"total": 1, "errors": 1, "warnings": 0},
            "issues": [
                {
                    "id": "overlap:0",
                    "kind": "overlap",
                    "severity": "error",
                    "cue_index": 0,
                    "start": 1.0,
                    "end": 1.8,
                    "label": "重叠",
                    "detail": "与下一条重叠 100ms",
                    "sample": "こんにちは",
                }
            ],
            "redacted": False,
        }

    def post_align(headers, body):
        _assert_auth(headers)
        seen.append(("POST", "/api/qa/timeline/align", body))
        return 200, {
            "ok": True,
            "changed": 2,
            "fixed_overlaps": 1,
            "fixed_gaps": 1,
            "skipped": 0,
            "cue_count": 5,
            "counts": {},
            "summary": {"total": 0, "errors": 0, "warnings": 0},
            "preset": "dlsite",
            "fps": 24.0,
            "can_undo": True,
            "undo_label": "时间轴一键对齐（2 处）",
            "redacted": False,
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/qa/timeline"): get_timeline,
        ("POST", "/api/qa/timeline/align"): post_align,
    }
    rt = _runtime(tmp_path, server)

    code1 = kikusub.main(["qa", "timeline", "--json", "--runtime", str(rt)])
    assert code1 == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["preset"] == "dlsite"
    assert out1["total"] == 1

    # 旧脚本传 --preset standard 也平滑归一为 dlsite 发送
    code2 = kikusub.main(
        [
            "qa",
            "timeline",
            "--preset",
            "standard",
            "--align",
            "--chapter",
            "Part1",
            "--json",
            "--runtime",
            str(rt),
        ]
    )
    assert code2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["fixed_overlaps"] == 1
    assert out2["fixed_gaps"] == 1
    assert seen[-1][0] == "POST"
    assert seen[-1][2]["preset"] == "dlsite"
    assert seen[-1][2]["chapter"] == "Part1"


def test_cli_glossary_add_alias_preserve_and_kanji_fallback(server, tmp_path, capsys):
    """`glossary add --alias`：新建、二次追加保留旧别名与 target、纯汉字兜底合并、透传 scope。"""
    store: list[dict] = []
    saved_scopes: list[str] = []

    def get_glossary(headers, body):
        _assert_auth(headers)
        return 200, {"scope": "project", "entities": list(store)}

    def post_glossary(headers, body):
        _assert_auth(headers)
        store.clear()
        store.extend(body["entities"])
        saved_scopes.append(body.get("scope", ""))
        return 200, {"ok": True, "scope": body.get("scope", "project"), "count": len(store), "entities": list(store)}

    def post_glossary_upsert(headers, body):
        from core.glossary import GlossaryEntity, upsert_entity

        _assert_auth(headers)
        ents = [GlossaryEntity.from_mapping(e) for e in store]
        updated, meta = upsert_entity(
            ents,
            canonical=body.get("canonical", ""),
            target=body.get("target", ""),
            aliases=body.get("aliases") or [],
            note=body.get("note", ""),
            alias_only=bool(body.get("alias_only", False)),
            match_dst_as_canonical=bool(body.get("match_dst_as_canonical", False)),
        )
        store.clear()
        store.extend(e.to_dict() for e in updated)
        saved_scopes.append(body.get("scope", ""))
        return 200, {
            "status": meta["status"],
            "warning": meta["warning"],
            "entity": meta["entity"],
            "scope": body.get("scope", "project"),
            "count": len(store),
            "conflict_count": sum(1 for e in updated if e.conflict_candidates),
        }

    _Handler.routes = {
        ("GET", "/api/health"): lambda h, b: (200, {"ok": True}),
        ("GET", "/api/session"): lambda h, b: (200, {"mode": "standard"}),
        ("GET", "/api/glossary"): get_glossary,
        ("POST", "/api/glossary"): post_glossary,
        ("POST", "/api/glossary/upsert"): post_glossary_upsert,
    }
    rt = _runtime(tmp_path, server)

    # 1. 新建实体并携带多个 --alias，同时透传服务端返回的 scope="project"
    rc1 = kikusub.main(
        [
            "glossary",
            "add",
            "桜庭",
            "樱庭",
            "--alias",
            "さくらば",
            "--alias",
            "桜葉",
            "--json",
            "--runtime",
            str(rt),
        ]
    )
    assert rc1 == 0
    capsys.readouterr()
    assert len(store) == 1
    assert store[0]["canonical"] == "桜庭"
    assert store[0]["target"] == "樱庭"
    assert store[0]["aliases"] == ["さくらば", "桜葉"]
    assert saved_scopes[-1] == "project"

    # 2. 二次追加新别名（src==dst 时不覆盖旧 target 与旧 aliases）
    rc2 = kikusub.main(
        [
            "glossary",
            "add",
            "桜庭",
            "桜庭",
            "--alias",
            "サクラバ",
            "--json",
            "--runtime",
            str(rt),
        ]
    )
    assert rc2 == 0
    capsys.readouterr()
    assert len(store) == 1
    assert store[0]["target"] == "樱庭"
    assert store[0]["aliases"] == ["さくらば", "桜葉", "サクラバ"]

    # 3. 兼容旧式纠错写法 `glossary add "桜端" "桜庭"`（纯汉字兜底）：因已存在 canonical=="桜庭"，应合并进该条目而非新建冲突条目
    rc3 = kikusub.main(
        [
            "glossary",
            "add",
            "桜端",
            "桜庭",
            "--json",
            "--runtime",
            str(rt),
        ]
    )
    assert rc3 == 0
    capsys.readouterr()
    assert len(store) == 1
    assert store[0]["canonical"] == "桜庭"
    assert store[0]["target"] == "樱庭"
    assert "桜端" in store[0]["aliases"]


def test_trailing_untranslated_collapse_python():
    cues = [{"start": float(i * 2), "end": float(i * 2 + 1.5), "text": f"台詞{i + 1}"} for i in range(30)]

    # 1. 前 10 条已翻、后 20 条连续为空 -> 折叠为 1 条汇总告警
    tr_20_tail = [f"译文{i + 1}" if i < 10 else "" for i in range(30)]
    issues = timeline_qa.evaluate_timeline_qa(cues, translations=tr_20_tail, target_lang="zh-Hans")
    ut = [it for it in issues if it["kind"] == "untranslated"]
    assert len(ut) == 1
    assert ut[0]["cue_index"] == 10
    assert ut[0]["trailing_untranslated_count"] == 20
    assert timeline_qa.summarize_timeline_qa(issues)["trailing_untranslated_count"] == 20

    # 2. 第 5 条（index 4）中间漏翻 + 后 20 条连续为空 -> 2 条告警
    tr_hole = [f"译文{i + 1}" if (i < 10 and i != 4) else "" for i in range(30)]
    ut_hole = [it for it in timeline_qa.evaluate_timeline_qa(cues, translations=tr_hole, target_lang="zh-Hans") if it["kind"] == "untranslated"]
    assert len(ut_hole) == 2
    assert sorted(it["cue_index"] for it in ut_hole) == [4, 10]

    # 3. 仅末尾 5 条为空（< 10） -> 照常逐条报 5 条
    tr_5_tail = [f"译文{i + 1}" if i < 25 else "" for i in range(30)]
    ut_5 = [it for it in timeline_qa.evaluate_timeline_qa(cues, translations=tr_5_tail, target_lang="zh-Hans") if it["kind"] == "untranslated"]
    assert len(ut_5) == 5

    # 4. 尾部位置残留连续假名 -> 照常逐条报警，不折叠
    tr_kana = [f"译文{i + 1}" if i < 10 else "" for i in range(30)]
    tr_kana[20] = "你好あいうえお"
    ut_kana = [it for it in timeline_qa.evaluate_timeline_qa(cues, translations=tr_kana, target_lang="zh-Hans") if it["kind"] == "untranslated"]
    assert any(it["cue_index"] == 20 for it in ut_kana)


def test_timeline_align_chapter_does_not_mutate_previous_chapter_edge_cue(tmp_path):
    """单会话 qa timeline --align --chapter Part2 不得借重叠修改 Part1 跨界字幕的 end。"""
    app = create_app(
        ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    )
    tc = TestClient(app)
    media = tmp_path / "ep_align.mp4"
    media.write_bytes(b"\x00" * 16)
    mid = tc.post("/api/media", headers=AUTH, json={"path": str(media)}).json()["id"]
    app.state.media.get(mid).duration = 200.0
    assert tc.post("/api/session/bind", headers=AUTH, json={"media_id": mid}).status_code == 200
    session = app.state.sessions.get_or_create_ephemeral(SID)
    session.media_id = mid
    session.media_path = str(media)
    session.review_cues = [
        _cue(99.5, 101.0, "Part1 跨界"),
        _cue(100.9, 102.0, "Part2 首句"),
    ]
    assert tc.post(
        "/api/chapters",
        headers=AUTH,
        json={
            "marks": [
                {"id": "c1", "start": 0.0, "end": 100.0, "title": "Part1"},
                {"id": "c2", "start": 100.0, "end": 200.0, "title": "Part2"},
            ]
        },
    ).status_code == 200

    r = tc.post("/api/qa/timeline/align", headers=AUTH, json={"chapter": "Part2"})
    assert r.status_code == 200, r.text
    assert session.review_cues[0].start == pytest.approx(99.5)
    assert session.review_cues[0].end == pytest.approx(101.0)


