"""交互式 HTML 复习包 + Anki TSV（P5，2026-12-15）。

验证三件事：**零外链**、**防 </script> 注入**、**Base64 原声与子集导出**；
以及进度 JSON 回导的幂等、防旧进度倒灌与单次写盘进撤销栈。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from core import lexicon, lexicon_html_export

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.config import ServerConfig  # noqa: E402

TOKEN = "html-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _cards() -> list[lexicon.Card]:
    return [
        lexicon.Card(
            id="a", term="まだ", romaji="mada", meaning="还；尚未",
            tags=["高频"], note="叠词 ainda",
            examples=[
                {"jp": "まだまだ", "zh": "还早", "source": "A 00:01:00"},
                {"jp": "まだかな", "zh": "还没好吗", "source": "B 00:02:00"},
            ],
            encounters=3, mastery=2, next_review_at=10.0,
        ),
        lexicon.Card(
            id="b", term="まだまだ", romaji="madamada", meaning="还早着呢",
            parent_id="a", examples=[{"jp": "まだまだ", "source": "A 00:01:00"}],
        ),
    ]


def test_html_has_no_external_links_and_embeds_subset() -> None:
    html, stats = lexicon_html_export.render_html(_cards(), theme="midnight", embed_audio=False)
    assert "http://" not in html and "https://" not in html
    assert stats["cards"] == 2 and stats["embed_audio"] is False
    assert "和纸" in html and "暗夜" in html and "画廊速查" in html
    assert "localStorage" in html and "kikusub_review_sync" in html
    subset, sub_stats = lexicon_html_export.render_html(_cards()[1:2], theme="washi", embed_audio=False)
    assert sub_stats["cards"] == 1 and "まだまだ" in subset
    assert "まだかな" not in subset


def test_html_escapes_script_breakout() -> None:
    evil = lexicon.Card(
        id="x", term="</script><script>alert(1)</script>", meaning="<!-- x --> & <b>",
        note="\u2028\u2029",
    )
    html, _ = lexicon_html_export.render_html([evil], embed_audio=False)
    payload = re.search(r'<script id="lex-data" type="application/json">(.*?)</script>', html, re.S)
    assert payload is not None
    body = payload.group(1)
    assert "</script>" not in body and "<!--" not in body
    data = json.loads(body)
    assert data["cards"][0]["term"].startswith("</script>")
    assert html.count("<script") == 2  # 数据块 + 唯一应用脚本


def test_theme_choices_and_anki_tsv_shape() -> None:
    html, stats = lexicon_html_export.render_html(_cards(), theme="studio", embed_audio=False)
    assert stats["theme"] == "studio" and 'data-theme="studio"' in html
    tsv = lexicon_html_export.anki_tsv(_cards())
    lines = tsv.splitlines()
    assert lines[0] == "#separator:tab" and lines[1] == "#html:true"
    assert lines[2] == "#tags column:6"
    row = lines[3].split("\t")
    assert row[0] == "まだ" and row[2] == "还；尚未" and "まだまだ" in row[3] and row[5] == "高频"


def _client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(tmp_path / "lexicon.json"))
    monkeypatch.setenv("KIKUSUB_LEXICON_AUDIO_DIR", str(tmp_path / "lexicon_audio"))
    lexicon._HIT_DELTAS.clear()
    config = ServerConfig(token=TOKEN, output_dir=tmp_path, settings_path=tmp_path / "settings.json")
    return TestClient(create_app(config))


def test_export_html_endpoint_private_and_no_body(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(tmp_path, monkeypatch)
    for card in _cards():
        assert client.post("/api/lexicon/cards", headers=AUTH, json={"card": card.to_dict()}).status_code == 200
    target = tmp_path / "review.html"
    res = client.post(
        "/api/lexicon/export", headers=AUTH,
        json={"format": "html", "out": str(target), "card_ids": ["b"], "html_theme": "midnight", "embed_audio": False},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["path"] == str(target) and data["count"] == 1 and data["format"] == "html"
    assert "まだまだ" not in res.text  # 正文不出 HTTP
    assert target.stat().st_mode & 0o777 == 0o600
    body = target.read_text(encoding="utf-8")
    assert "まだまだ" in body and "まだかな" not in body
    anki = tmp_path / "cards.txt"
    res2 = client.post("/api/lexicon/export", headers=AUTH, json={"format": "anki_tsv", "out": str(anki)})
    assert res2.status_code == 200 and anki.read_text(encoding="utf-8").startswith("#separator:tab")


def test_embedded_audio_base64_and_size_stats(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if shutil.which("ffmpeg") is None:
        pytest.skip("需要 ffmpeg")
    monkeypatch.setenv("KIKUSUB_LEXICON_AUDIO_DIR", str(tmp_path / "lexicon_audio"))
    media = tmp_path / "src.wav"
    subprocess.run(
        [shutil.which("ffmpeg"), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5", "-ac", "1", "-ar", "16000", str(media)],
        check=True,
    )
    from core import lexicon_audio

    clip = lexicon_audio.clip_audio(media, 0.3, 1.0, card_id="a")["audio_clip"]
    cards = _cards()
    cards[0].examples[0]["audio_clip"] = clip
    html, stats = lexicon_html_export.render_html(cards, embed_audio=True)
    assert stats["audio_count"] == 1
    assert "data:audio/ogg;base64," in html
    assert html.count("data:audio/ogg;base64,") == 1


def test_review_progress_import_is_idempotent_and_undoable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(tmp_path, monkeypatch)
    created = client.post("/api/lexicon/cards", headers=AUTH, json={"card": _cards()[0].to_dict()}).json()["card"]
    records = [{
        "id": created["id"], "mastery": 3, "stability_days": 7.0, "difficulty": 0.3,
        "lapses": 1, "review_count": 4, "next_review_at": 1000.0, "last_review_at": 900.0,
    }]
    first = client.post("/api/lexicon/review/import-progress", headers=AUTH, json={"records": records})
    assert first.status_code == 200, first.text
    assert first.json()["updated"] == 1
    card = client.get("/api/lexicon", headers=AUTH).json()["cards"][0]
    assert card["mastery"] == 3 and card["review_count"] == 4 and card["last_review_at"] == 900.0
    # 同一份旧进度再导一次：幂等，不再写盘
    again = client.post("/api/lexicon/review/import-progress", headers=AUTH, json={"records": records})
    assert again.json()["updated"] == 0
    # 更早的进度不能倒灌
    stale = [{**records[0], "mastery": 0, "last_review_at": 800.0}]
    assert client.post("/api/lexicon/review/import-progress", headers=AUTH, json={"records": stale}).json()["updated"] == 0
    assert client.get("/api/lexicon", headers=AUTH).json()["cards"][0]["mastery"] == 3
    # 单次写盘进撤销栈：撤销回到从未复习过的状态
    assert client.post("/api/lexicon/undo", headers=AUTH).json()["ok"]
    assert client.get("/api/lexicon", headers=AUTH).json()["cards"][0]["review_count"] == 0


def test_generated_html_script_has_zero_syntax_errors(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("需要 node 校验生成的 HTML 脚本语法")
    html, _ = lexicon_html_export.render_html(_cards(), theme="washi", embed_audio=False)
    scripts = re.findall(r"<script(?:\s+[^>]*)?>(.*?)</script>", html, re.S)
    assert len(scripts) == 2
    script_path = tmp_path / "app.js"
    script_path.write_text(scripts[1], encoding="utf-8")
    proc = subprocess.run([node, "--check", str(script_path)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
