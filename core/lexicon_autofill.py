"""个人词库的「AI 补全」：给带汉字的短语猜读音 / 罗马音 / 释义。

为什么需要它（2026-12-09 用户报障）：收录面板现在能**纯本地**地从假名补罗马音
（`core.romaji_kana.to_romaji`），但用户真正会记的是 `気持ちよくしてあげる`
这种带汉字的语块——汉字读什么只能靠词典或模型，规则表永远算不出来。所以这一层
是「可选的一枚按钮」，不是自动行为：

- **它只产出「建议」**：返回值回到表单里当**草稿**，用户核对后才保存。任何情况下
  都不自动落盘（契约 §3.4.32：词库是用户的语言知识，不许被模型悄悄改）；
- **sensitive 模式只许本机回环地址**：`127.0.0.1` / `localhost` / `::1` 之外的
  一律拒绝，且**在发请求之前**拒绝（不是发完再过滤）。理由与
  `core.ai_client.chat_vision_json` 的 `allow_remote=False` 同一条：敏感片源下把
  台词片段发到云端就是把内容漏出去；
- **没有可用模型要说清原因**：错误码分 `not_configured` / `remote_blocked` /
  `ai_disabled` / `model_error` / `bad_response`，界面按码给一句人话，而不是
  把 urllib 的 traceback 糊到用户脸上。

这里是纯内核：不 import fastapi / gradio，也不碰渲染层。
"""

from __future__ import annotations

import json
import logging
from typing import Any

from . import ai_client
from . import settings as settings_store
from .romaji_kana import to_kana, to_romaji

log = logging.getLogger(__name__)

#: 建议字段的长度上限（与 `core.lexicon` 的卡片 schema 对齐，回填时不会再被截一次）。
MAX_READING = 80
MAX_ROMAJI = 80
MAX_MEANING = 200

#: 错误码（前端按码给文案，不解析 message）。
ERR_NOT_CONFIGURED = "not_configured"
ERR_REMOTE_BLOCKED = "remote_blocked"
ERR_AI_DISABLED = "ai_disabled"
ERR_MODEL_ERROR = "model_error"
ERR_BAD_RESPONSE = "bad_response"

#: 建议失败时给用户的一句话（与错误码一一对应）。
ERROR_TEXT = {
    ERR_NOT_CONFIGURED: "还没有配置 AI 模型：到「设置 → Agent 与 AI」填一个本机模型地址",
    ERR_REMOTE_BLOCKED: "敏感模式只允许本机回环地址的模型（127.0.0.1 / localhost）",
    ERR_AI_DISABLED: "AI 优化没有打开：设置 → Agent 与 AI",
    ERR_MODEL_ERROR: "模型没有给出可用的结果，可以稍后再试或自己填",
    ERR_BAD_RESPONSE: "模型的回复不是预期的 JSON，可以再试一次",
}

_KIND_LABEL = {
    "mishearing": "错听（模型把这句听成了别的词）",
    "chunk": "语块（固定的句式或惯用说法）",
    "term": "专名（人名、作品名这类）",
}

SYSTEM_JA = """你是日语听写助手。用户给你一个日语词条（可能带汉字），
请只输出它的读音与简短释义，用于个人词库的补全。

要求：
1. reading 只写平假名（片假名词条也折成平假名）；
2. romaji 用赫本式罗马音，全小写、不带空格与声调符号；
3. meaning 用简体中文，一句话说清这个词在这类影片里是什么意思（不超过 30 字）；
4. 拿不准时宁可留空字符串，不要编造读音。

只输出一个 JSON 对象，键固定为 reading / romaji / meaning，不要任何解释。"""

USER_TEMPLATE = """词条：{term}
类型：{kind}
{example}"""


class AutofillError(RuntimeError):
    """补全失败。``code`` 供界面分支，``message`` 已经是面向用户的中文。"""

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        self.message = message or ERROR_TEXT.get(code, "AI 补全失败")
        super().__init__(self.message)

    def to_dict(self) -> dict:
        return {"ok": False, "code": self.code, "detail": self.message}


def is_remote_blocked(base_url: str, *, sensitive: bool) -> bool:
    """sensitive 模式下，这个地址是否**必须**拒绝（非本机回环）。"""
    if not sensitive:
        return False
    return not ai_client.is_loopback_url(base_url)


def resolve_target(settings: dict, *, sensitive: bool) -> tuple[str, str]:
    """按设置解析补全用的 `(base_url, model)`；sensitive 模式下强制本机。

    与 `_arbitrate_target()` 同一优先级（专用覆盖 > 全局），但**多一道闸门**：
    sensitive 时若解析出来的地址不是回环，直接抛 ``remote_blocked``——不做
    「悄悄换成全局本地地址」这种兜底，那会让用户以为云端被调用了、实际没有，
    下次改配置时更难判断。
    """
    base_url = str(
        settings.get("ai_arbitrate_base_url") or settings.get("ai_base_url") or ""
    ).strip()
    model = str(settings.get("ai_arbitrate_model") or settings.get("ai_model") or "").strip()
    if not base_url or not model:
        raise AutofillError(ERR_NOT_CONFIGURED)
    if is_remote_blocked(base_url, sensitive=sensitive):
        log.info("lexicon_autofill blocked reason=remote_address sensitive=true")
        raise AutofillError(ERR_REMOTE_BLOCKED)
    return base_url, model


def build_prompt(term: str, *, example_jp: str = "", kind: str = "mishearing") -> tuple[str, str]:
    """补全用的 `(system, user)`。system 恒定，方便本机模型命中 KV Prefix Cache。"""
    label = _KIND_LABEL.get(str(kind or "").strip().lower(), _KIND_LABEL["mishearing"])
    example = ""
    if str(example_jp or "").strip():
        example = f"它出现在这句话里（可参考上下文，但不要照抄整句）：\n{str(example_jp).strip()[:240]}"
    user = USER_TEMPLATE.format(term=str(term or "").strip()[:80], kind=label, example=example)
    return SYSTEM_JA, user.strip()


def _ascii_letters(text: str) -> str:
    return "".join(ch for ch in str(text or "") if ch.isascii() and ch.isalpha())


def parse_suggestion(raw: Any, *, term: str = "") -> dict:
    """校验模型回包：三个键都是字符串、长度截断、**读音不能是乱码**。

    返回 ``{reading, romaji, meaning, source}``；``source`` 说明每个字段是模型给的
    还是本地规则从 term 推的（界面据此决定要不要提示「请核对」）。
    """
    data = raw if isinstance(raw, dict) else {}
    reading = str(data.get("reading") or "").strip()[:MAX_READING]
    # 罗马音字段只留字母：模型爱写 `guchu-guchu` / `gin gin`，连字符与空格在这里
    # 没有语义（匹配走的是折叠后的子串），留着反而让「搜 guchuguchu」搜不到。
    romaji = _ascii_letters(str(data.get("romaji") or "")).lower()[:MAX_ROMAJI]
    meaning = str(data.get("meaning") or "").strip()[:MAX_MEANING]

    # reading 只保留假名（模型有时会带汉字或拉丁注音）。
    clean_reading = "".join(
        ch for ch in reading if 0x3040 <= ord(ch) <= 0x30FF or ch in "ー・ "
    ).strip()

    # 模型给了假名但没给罗马音 / 给错了：本地规则能算就用本地的（确定性强于模型）。
    if clean_reading:
        local = to_romaji(clean_reading).text
        if local and (not romaji or to_kana(romaji).text != clean_reading):
            romaji = local
    elif romaji:
        # 只给了罗马音：反过来补假名（与 `Card` 归一化同一条规则）。
        kana = to_kana(romaji).text
        if kana:
            clean_reading = kana

    return {
        "reading": clean_reading,
        "romaji": romaji,
        "meaning": meaning,
        "term": str(term or "").strip()[:80],
    }


def suggest(
    term: str,
    *,
    example_jp: str = "",
    kind: str = "mishearing",
    settings: dict | None = None,
    sensitive: bool = False,
    api_key: str = "",
    chat=None,
) -> dict:
    """跑一次 AI 补全，返回 :func:`parse_suggestion` 的结果（**不落盘**）。

    ``chat`` 可注入（单测用它替掉真实 HTTP）。**默认值在调用时解析**，不能写成
    ``chat=ai_client.chat_json``：那会在 import 时绑定函数对象，`monkeypatch` 换不掉，
    单测就会真的去打 127.0.0.1:1234（实测踩过——本机 LM Studio 正好开着）。
    所有异常都收敛成 :class:`AutofillError`——路由层只需要 `except AutofillError`。
    """
    term = str(term or "").strip()
    if not term:
        raise AutofillError(ERR_BAD_RESPONSE, "先填一个词条再让 AI 补全")
    config = settings if isinstance(settings, dict) else settings_store.load_settings()
    if not config.get("ai_enabled"):
        raise AutofillError(ERR_AI_DISABLED)
    base_url, model = resolve_target(config, sensitive=sensitive)

    chat_fn = chat if chat is not None else ai_client.chat_json
    system, user = build_prompt(term, example_jp=example_jp, kind=kind)
    cfg = ai_client.AiConfig(
        base_url=base_url,
        model=model,
        api_key=api_key,
        timeout_s=60.0,
        # 本机 LM Studio 不校验 Key；云端走用户的 Key（缺失时由 ensure_ready 报错）
        # 本机回环（LM Studio）恒放行空 Key；局域网 / 云端仍要求用户自己的 Key。
        allow_no_key=ai_client.is_loopback_url(base_url),
    )
    if not api_key and not cfg.allow_no_key:
        raise AutofillError(ERR_NOT_CONFIGURED, "还没有配置 API Key")
    try:
        raw = chat_fn(cfg, system, user, temperature=0.1, max_tokens=320, retries=1)
    except ai_client.AiError as exc:
        log.info("lexicon_autofill failed status=%s code=model_error", exc.status)
        raise AutofillError(ERR_MODEL_ERROR, str(exc.message or ERROR_TEXT[ERR_MODEL_ERROR])) from exc
    except Exception as exc:  # noqa: BLE001 - 任何底层异常都收敛成一句人话
        log.info("lexicon_autofill failed code=model_error")
        raise AutofillError(ERR_MODEL_ERROR, ERROR_TEXT[ERR_MODEL_ERROR]) from exc

    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise AutofillError(ERR_BAD_RESPONSE) from exc
    if not isinstance(raw, dict):
        raise AutofillError(ERR_BAD_RESPONSE)
    result = parse_suggestion(raw, term=term)
    if not (result["reading"] or result["romaji"] or result["meaning"]):
        raise AutofillError(ERR_BAD_RESPONSE)
    log.info(
        "lexicon_autofill ok term_len=%d has_reading=%s has_meaning=%s remote=%s",
        len(term),
        bool(result["reading"]),
        bool(result["meaning"]),
        not ai_client.is_loopback_url(base_url),
    )
    return result


__all__ = [
    "AutofillError",
    "ERROR_TEXT",
    "ERR_NOT_CONFIGURED",
    "ERR_REMOTE_BLOCKED",
    "ERR_AI_DISABLED",
    "ERR_MODEL_ERROR",
    "ERR_BAD_RESPONSE",
    "is_remote_blocked",
    "resolve_target",
    "build_prompt",
    "parse_suggestion",
    "suggest",
]
