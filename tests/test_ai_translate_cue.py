"""单句补译：提示词材料、输出校验与「失败重问一次」。"""

from __future__ import annotations

import json

import pytest

from core import ai_client
from core import ai_translate_cue as cue
from core import ai_translate_cue as ai_translate_cue


def test_prompt_carries_context_and_existing_translation_but_no_timecode():
    prompt = cue.build_prompt(
        "私に",
        before=["これから 7日間", "分かってるかもしれないけど"],
        after=["されるってこと"],
        refs=[{"src": "これから 7日間", "dst": "接下来的7天"}],
        dst_lang="zh-Hans",
    )
    payload = json.loads(prompt)
    assert payload["target"]["text"] == "私に"
    assert payload["context_before"][-1] == "分かってるかもしれないけど"
    assert payload["context_after"] == ["されるってこと"]
    assert payload["references"] == [{"src": "これから 7日間", "dst": "接下来的7天"}]
    assert payload["dst_lang"] == "简体中文"
    assert "-->" not in prompt and "00:01" not in prompt


def test_prompt_drops_context_when_over_budget():
    long = "あ" * cue.MAX_TEXT_CHARS
    prompt = cue.build_prompt(
        "本句", before=[long] * 8, after=[long] * 8, refs=[{"src": long, "dst": "啊" * 60}] * 8
    )
    assert len(prompt) <= cue.MAX_PROMPT_CHARS
    assert json.loads(prompt)["target"]["text"] == "本句"


def test_context_keeps_nearest_four_and_drops_empty():
    prompt = cue.build_prompt(
        "本句",
        before=["1", "", "2", "3", "4", "5"],
        after=["", "a", "b", "c", "d", "e"],
    )
    payload = json.loads(prompt)
    assert payload["context_before"] == ["2", "3", "4", "5"]
    assert payload["context_after"] == ["a", "b", "c", "d"]


def test_parse_result_normalizes_and_truncates_note():
    out = cue.parse_result({"text": "  你\n明白吗  ", "note": "n" * 200})
    assert out["text"] == "你 明白吗"
    assert len(out["note"]) == cue.MAX_NOTE_CHARS


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {},
        {"text": ""},
        {"text": "   "},
        {"text": 123},
        {"text": "字" * (cue.MAX_OUT_CHARS + 1)},
        {"text": "08:00:00 了一句"},
        {"text": "A --> B"},
    ],
)
def test_parse_result_rejects_unusable_output(data):
    with pytest.raises(cue.CueTranslateError):
        cue.parse_result(data)


def _config() -> ai_client.AiConfig:
    return ai_client.AiConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="qwen-test",
        api_key="",
        allow_no_key=True,
    )


def test_translate_cue_retries_once_with_strict_hint(monkeypatch):
    calls = []

    def fake_chat_json(config, system, user, **kwargs):
        calls.append(user)
        if len(calls) == 1:
            return {"text": ""}
        return {"text": "你明白吗"}

    monkeypatch.setattr(cue.client, "chat_json", fake_chat_json)
    out = cue.translate_cue("わかってる？", _config(), dst_lang="zh-Hans")
    assert out["text"] == "你明白吗"
    assert len(calls) == 2
    assert cue.STRICT_HINT.strip() in calls[1]


def test_translate_cue_rejects_blank_source():
    with pytest.raises(cue.CueTranslateError):
        cue.translate_cue("   ", _config())


def test_translate_cue_no_think_switch_is_opt_in(monkeypatch):
    seen = []
    monkeypatch.setattr(
        cue.client,
        "chat_json",
        lambda config, system, user, **kwargs: (
            seen.append(system) or {"text": "你明白吗"}
        ),
    )
    cue.translate_cue("わかってる？", _config(), dst_lang="zh-Hans")
    assert "/no_think" not in seen[0]
    cue.translate_cue("わかってる？", _config(), dst_lang="zh-Hans", no_think=True)
    assert seen[1].rstrip().endswith("/no_think")


# --------------------------------------------------------------------------- 风格校准（2026-12-13 / S-B3）


def _style_store(tmp_path, monkeypatch):
    from core import translation_style as style_store

    path = tmp_path / "style.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "active_profile": "default",
                "profiles": [
                    {
                        "id": "default",
                        "name": "通用默认",
                        "description": "",
                        "max_inject": 12,
                        "max_pinned": 5,
                    }
                ],
                "examples": [
                    {
                        "id": "sty_plain",
                        "jp": "気持ちいい",
                        "bad_zh": "爽",
                        "good_zh": "舒服",
                    },
                    {
                        "id": "sty_far",
                        "jp": "まったく関係のない台詞",
                        "bad_zh": "x",
                        "good_zh": "y",
                    },
                ],
                "term_prefs": [],
                "film_metrics": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("KIKUSUB_STYLE_MEMORY_PATH", str(path))
    return style_store, path


def test_build_style_hint_is_off_by_default(tmp_path, monkeypatch):
    style_store, _path = _style_store(tmp_path, monkeypatch)
    block, ids = ai_translate_cue.build_style_hint("気持ちいい")
    assert block == ""
    assert ids == []


def test_build_style_hint_picks_relevant_example(tmp_path, monkeypatch):
    style_store, _path = _style_store(tmp_path, monkeypatch)
    block, ids = ai_translate_cue.build_style_hint("気持ちいい", style_profile="default")
    assert "気持ちいい" in block
    assert "舒服" in block
    assert "sty_plain" in ids


def test_build_style_hint_respects_small_budget(tmp_path, monkeypatch):
    """单句补译跑 2048 context：示范块必须压得住，不能把这一句埋掉。"""
    style_store, _path = _style_store(tmp_path, monkeypatch)
    block, _ids = ai_translate_cue.build_style_hint(
        "気持ちいい まったく関係のない台詞", style_profile="default"
    )
    assert len(block) <= ai_translate_cue.MAX_STYLE_CHARS + 200
