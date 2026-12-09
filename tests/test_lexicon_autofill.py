"""「AI 补全」个人词库读音的回归（`core/lexicon_autofill.py`）。

三条硬要求（契约 §3.4.32 的补充条）：

1. **sensitive 模式只许本机回环**：云端地址必须在**发请求之前**被拒（`remote_blocked`），
   且拒绝后模型客户端一次都不许被调用——「发完再过滤」在敏感片源下等于已经泄露；
2. **只回建议、不落盘**：`suggest()` 不 import 词库写入路径，单测也断言文件未被创建；
3. **失败要有码**：没配模型 / AI 关闭 / 模型乱答分别是 `not_configured` /
   `ai_disabled` / `bad_response`，界面按码给一句人话，不解析 message。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import lexicon_autofill as la


class FakeChat:
    """替掉 `ai_client.chat_json`：记下调用参数，返回预设回包。"""

    def __init__(self, reply: object = None, *, boom: Exception | None = None) -> None:
        self.reply = reply if reply is not None else {
            "reading": "きもちよくしてあげる",
            "romaji": "kimochiyokushiteageru",
            "meaning": "让你舒服",
        }
        self.boom = boom
        self.calls: list[dict] = []

    def __call__(self, cfg, system, user, **kwargs):  # noqa: ANN001 - 与 chat_json 同签名
        self.calls.append({"cfg": cfg, "system": system, "user": user, **kwargs})
        if self.boom is not None:
            raise self.boom
        return self.reply


def _settings(**overrides) -> dict:
    base = {
        "ai_enabled": True,
        "ai_base_url": "http://127.0.0.1:1234/v1",
        "ai_model": "local-model",
        "ai_arbitrate_base_url": "",
        "ai_arbitrate_model": "",
    }
    base.update(overrides)
    return base


# --------------------------------------------------------------------------- 解析与提示词


def test_parse_suggestion_prefers_local_romaji():
    """模型给了假名但罗马音写歪了：用本地规则算（确定性 > 模型）。"""
    result = la.parse_suggestion({"reading": "ぐちゅぐちゅ", "romaji": "guchu-guchu", "meaning": "咕啾"})
    assert result["reading"] == "ぐちゅぐちゅ"
    assert result["romaji"] == "guchuguchu"


def test_parse_suggestion_fills_kana_from_romaji():
    result = la.parse_suggestion({"reading": "", "romaji": "gingin", "meaning": "硬邦邦"})
    assert result["reading"] == "ぎんぎん"


def test_parse_suggestion_strips_non_kana_from_reading():
    """模型有时会把「读音」写成汉字 + 注音，只留假名部分。"""
    result = la.parse_suggestion({"reading": "ギンギン(gín gín)", "romaji": "", "meaning": "硬"})
    assert result["reading"] == "ギンギン"
    assert result["romaji"] == "gingin"


def test_parse_suggestion_survives_junk():
    """回包不是对象、字段是数字、超长——一律收敛成字符串并截断。"""
    assert la.parse_suggestion(None) == {"reading": "", "romaji": "", "meaning": "", "term": ""}
    long = la.parse_suggestion({"reading": "あ" * 500, "romaji": "a" * 500, "meaning": "x" * 500})
    assert len(long["reading"]) == la.MAX_READING
    assert len(long["romaji"]) == la.MAX_ROMAJI
    assert len(long["meaning"]) == la.MAX_MEANING


def test_build_prompt_includes_example_only_when_given():
    _system, user = la.build_prompt("ギンギン", kind="mishearing")
    assert "ギンギン" in user
    assert "不要照抄整句" not in user
    _system, user_with = la.build_prompt("ギンギン", example_jp="あの kingking やばい")
    assert "あの kingking やばい" in user_with


# --------------------------------------------------------------------------- sensitive 闸门


def test_sensitive_blocks_remote_before_any_request():
    """sensitive + 云端地址：必须 `remote_blocked`，且 chat 一次都没被调用。"""
    chat = FakeChat()
    with pytest.raises(la.AutofillError) as excinfo:
        la.suggest(
            "ギンギン",
            settings=_settings(ai_base_url="https://api.example.com/v1"),
            sensitive=True,
            api_key="sk-x",
            chat=chat,
        )
    assert excinfo.value.code == la.ERR_REMOTE_BLOCKED
    assert chat.calls == [], "敏感模式下不许发出任何请求"


def test_sensitive_blocks_lan_address_too():
    """局域网地址（192.168.x）同样不是回环：敏感模式一律拒绝。"""
    for url in ("http://192.168.1.20:1234/v1", "http://10.0.0.5:8080/v1"):
        with pytest.raises(la.AutofillError) as excinfo:
            la.suggest("ギンギン", settings=_settings(ai_base_url=url), sensitive=True, chat=FakeChat())
        assert excinfo.value.code == la.ERR_REMOTE_BLOCKED


def test_sensitive_allows_loopback():
    """本机 LM Studio 在敏感模式下照常可用；请求只发到 127.0.0.1。"""
    chat = FakeChat()
    result = la.suggest(
        "気持ちよくしてあげる", settings=_settings(), sensitive=True, chat=chat
    )
    assert result["meaning"] == "让你舒服"
    assert len(chat.calls) == 1
    assert chat.calls[0]["cfg"].base_url == "http://127.0.0.1:1234/v1"
    assert chat.calls[0]["cfg"].allow_no_key is True, "本机模型不该要求 Key"


def test_standard_mode_allows_remote_with_key():
    """常规模式下云端地址可以用，但必须带 Key（没 Key 报 not_configured）。"""
    chat = FakeChat()
    remote = _settings(ai_base_url="https://api.example.com/v1")
    with pytest.raises(la.AutofillError) as excinfo:
        la.suggest("ギンギン", settings=remote, sensitive=False, api_key="", chat=chat)
    assert excinfo.value.code == la.ERR_NOT_CONFIGURED
    assert chat.calls == []
    la.suggest("ギンギン", settings=remote, sensitive=False, api_key="sk-x", chat=chat)
    assert len(chat.calls) == 1


def test_is_remote_blocked_matrix():
    assert la.is_remote_blocked("https://x.dev", sensitive=True)
    assert not la.is_remote_blocked("https://x.dev", sensitive=False)
    for local in ("http://127.0.0.1:1234/v1", "http://localhost:1234/v1", "http://[::1]:1234/v1"):
        assert not la.is_remote_blocked(local, sensitive=True), local


# --------------------------------------------------------------------------- 失败码


@pytest.mark.parametrize(
    "settings,code",
    [
        (_settings(ai_enabled=False), la.ERR_AI_DISABLED),
        (_settings(ai_base_url="", ai_arbitrate_base_url=""), la.ERR_NOT_CONFIGURED),
        (_settings(ai_model="", ai_arbitrate_model=""), la.ERR_NOT_CONFIGURED),
    ],
)
def test_config_failures_have_codes(settings, code):
    with pytest.raises(la.AutofillError) as excinfo:
        la.suggest("ギンギン", settings=settings, sensitive=True, chat=FakeChat())
    assert excinfo.value.code == code
    assert excinfo.value.to_dict()["detail"]


def test_model_error_is_wrapped():
    from core import ai_client

    with pytest.raises(la.AutofillError) as excinfo:
        la.suggest(
            "ギンギン",
            settings=_settings(),
            sensitive=True,
            chat=FakeChat(boom=ai_client.AiError("连接被拒绝", status=0)),
        )
    assert excinfo.value.code == la.ERR_MODEL_ERROR


def test_unexpected_exception_is_wrapped_too():
    with pytest.raises(la.AutofillError) as excinfo:
        la.suggest("ギンギン", settings=_settings(), sensitive=True, chat=FakeChat(boom=RuntimeError("?")))
    assert excinfo.value.code == la.ERR_MODEL_ERROR


def test_empty_reply_is_bad_response():
    empty = FakeChat(reply={"reading": "", "romaji": "", "meaning": ""})
    with pytest.raises(la.AutofillError) as excinfo:
        la.suggest("ギンギン", settings=_settings(), sensitive=True, chat=empty)
    assert excinfo.value.code == la.ERR_BAD_RESPONSE


def test_string_json_reply_is_parsed():
    chat = FakeChat(reply=json.dumps({"reading": "ぎんぎん", "romaji": "gingin", "meaning": "硬"}))
    assert la.suggest("ギンギン", settings=_settings(), sensitive=True, chat=chat)["reading"] == "ぎんぎん"


def test_blank_term_is_rejected():
    with pytest.raises(la.AutofillError) as excinfo:
        la.suggest("   ", settings=_settings(), sensitive=True, chat=FakeChat())
    assert excinfo.value.code == la.ERR_BAD_RESPONSE


# --------------------------------------------------------------------------- 不落盘


def test_suggest_never_writes_the_store(monkeypatch, tmp_path: Path):
    """补全只是建议：跑完之后 `lexicon.json` 不该存在。"""
    target = tmp_path / "lexicon.json"
    monkeypatch.setenv("KIKUSUB_LEXICON_PATH", str(target))
    la.suggest("氣持ちよく", settings=_settings(), sensitive=True, chat=FakeChat())
    assert not target.exists()
