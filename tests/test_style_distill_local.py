"""风格蒸馏的本机直跑通道（`core/style_distill_local.py`）。

锁的是三件要紧的事：

1. **sensitive 模式在发请求之前**拒绝远端地址（不是发完再过滤）；
2. 模型回包不合规时**降级安全**（丢弃而不是猜）——猜出来的东西会进每一次翻译；
3. 结果只是草稿，**一律** `requires_review=True`，落库由用户勾选触发。
"""

from __future__ import annotations

import json

import pytest

from core import ai_client
from core import style_distill_local as distill
from core.lexicon_autofill import AutofillError

SAMPLES = [
    {"jp": "気持ちいい", "bad_zh": "好爽", "good_zh": "好舒服"},
    {"jp": "焦らさないで", "bad_zh": "别吊足胃口", "good_zh": "别挑逗我"},
]


def _settings(**overrides) -> dict:
    base = {
        "ai_enabled": True,
        "ai_base_url": "http://127.0.0.1:1234/v1",
        "ai_model": "qwen3-14b",
    }
    base.update(overrides)
    return base


# --------------------------------------------------------------------------- 提示词


def test_build_prompt_is_a_compact_table():
    prompt = distill.build_prompt(SAMPLES)
    assert "1|気持ちいい|好爽|好舒服" in prompt
    assert "2|焦らさないで|别吊足胃口|别挑逗我" in prompt
    # 比 JSON 省一半：不该出现引号包裹的大段结构
    assert '"jp"' not in prompt


def test_build_prompt_caps_items():
    prompt = distill.build_prompt(SAMPLES * 40, max_items=5)
    assert prompt.count("\n") <= 6


# --------------------------------------------------------------------------- 解析


def test_parse_result_normalizes():
    raw = {
        "term_prefs": [{"jp": "気持ちいい", "prefer": "舒服", "avoid": ["爽", "", "很棒"]}],
        "rules": ["句尾不要用省略号收尾"],
    }
    out = distill.parse_result(raw)
    assert out["term_prefs"][0]["jp"] == "気持ちいい"
    assert out["term_prefs"][0]["avoid"] == ["爽", "很棒"]
    assert out["term_prefs"][0]["requires_review"] is True
    assert out["rules"] == ["句尾不要用省略号收尾"]
    assert out["requires_review"] is True


def test_parse_result_drops_invalid_entries():
    raw = {
        "term_prefs": [
            {"jp": "", "prefer": "x"},
            {"jp": "y"},
            "不是对象",
            {"jp": "z", "prefer": "好"},
        ],
        "rules": ["", None, "有效规则"],
    }
    out = distill.parse_result(raw)
    assert [row["jp"] for row in out["term_prefs"]] == ["z"]
    assert out["rules"] == ["有效规则"]


def test_parse_result_rejects_garbage():
    with pytest.raises(AutofillError):
        distill.parse_result("这不是 JSON")
    with pytest.raises(AutofillError):
        distill.parse_result({"term_prefs": [], "rules": []})


def test_parse_result_accepts_json_string():
    raw = json.dumps(
        {"term_prefs": [{"jp": "a", "prefer": "b"}], "rules": []}, ensure_ascii=False
    )
    assert distill.parse_result(raw)["term_prefs"][0]["jp"] == "a"


# --------------------------------------------------------------------------- 闸门


def test_sensitive_blocks_remote_before_sending():
    """敏感模式 + 远端地址：必须在发请求**之前**拒绝。"""
    sent = []

    def boom(*_args, **_kwargs):
        sent.append(1)
        raise AssertionError("不该发出请求")

    with pytest.raises(AutofillError) as exc:
        distill.distill_local(
            SAMPLES,
            settings=_settings(ai_base_url="https://api.example.com/v1"),
            sensitive=True,
            chat=boom,
        )
    assert exc.value.code == "remote_blocked"
    assert sent == []


def test_sensitive_allows_loopback():
    captured = {}

    def fake_chat(cfg, system, prompt, **_kwargs):
        captured["cfg"] = cfg
        return {"term_prefs": [{"jp": "気持ちいい", "prefer": "舒服"}], "rules": ["少用省略号"]}

    out = distill.distill_local(
        SAMPLES,
        settings=_settings(),
        sensitive=True,
        chat=fake_chat,
    )
    assert out["term_prefs"][0]["jp"] == "気持ちいい"
    assert captured["cfg"].base_url.startswith("http://127.0.0.1")


def test_ai_disabled_is_refused():
    with pytest.raises(AutofillError) as exc:
        distill.distill_local(
            SAMPLES, settings=_settings(ai_enabled=False), chat=lambda *a, **k: {}
        )
    assert exc.value.code == "ai_disabled"


def test_not_configured_is_refused():
    with pytest.raises(AutofillError) as exc:
        distill.distill_local(
            SAMPLES,
            settings={"ai_enabled": True, "ai_base_url": "", "ai_model": ""},
            chat=lambda *a, **k: {},
        )
    assert exc.value.code == "not_configured"


def test_model_error_is_wrapped():
    def boom(*_args, **_kwargs):
        raise ai_client.AiError("模型炸了", status=500)

    with pytest.raises(AutofillError) as exc:
        distill.distill_local(SAMPLES, settings=_settings(), chat=boom)
    assert exc.value.code == "model_error"


def test_empty_library_is_refused():
    with pytest.raises(AutofillError):
        distill.distill_local([], settings=_settings(), chat=lambda *a, **k: {})
