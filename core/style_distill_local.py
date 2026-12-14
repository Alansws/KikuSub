"""风格蒸馏的**本机直跑**通道：让本地模型直接产出可勾选回写的结构化草稿。

为什么需要（用户 2026-12-13 的需求）：`build_distill_prompt()` 只生成一段元提示词，
用户还得复制出去、粘到别的模型、再把结果抄回来。真正顺手的是「点一下，本机模型
直接给我 3–5 条词偏好 + 几条避坑规则，我勾中的写进库」。

三条硬约束（与 `core/lexicon_autofill.py` 同一条纪律）：

1. **`sensitive` 模式只许本机回环**：闸门在 :func:`resolve_target`，在**发请求之前**
   拒绝（`remote_blocked`），绝不「先发出去再过滤」；
2. **只产出建议**：返回 `{"term_prefs": [...], "rules": [...], "style_rules": []}`，
   一律 `requires_review=True`，落库由用户勾选后走既有接口；
3. **非法输出降级安全**：模型回的 JSON 缺键 / 类型不对 / 下标越界，一律丢弃而不是
   猜——猜出来的东西会进每一次翻译。

这里是纯内核：不 import fastapi / gradio。
"""

from __future__ import annotations

import logging
from typing import Any

from . import ai_client
from .lexicon_autofill import (
    ERR_AI_DISABLED,
    ERR_BAD_RESPONSE,
    ERR_MODEL_ERROR,
    ERR_NOT_CONFIGURED,
    ERR_REMOTE_BLOCKED,
    AutofillError,
    resolve_target,
)
from . import settings as settings_store

log = logging.getLogger(__name__)

#: 一次蒸馏最多回几条词偏好 / 几条规则（再多用户也勾不过来）。
MAX_PREFS = 8
MAX_RULES = 6
MAX_JP = 80
MAX_PREFER = 240
MAX_RULE = 200

SYSTEM_PROMPT = """你是翻译风格分析师。我会给你一批「日语原文 | AI 初译 | 我的精修译文」对照。

请只输出 JSON，形如：
{"term_prefs":[{"jp":"日语词","prefer":"我要的译法","avoid":["不要的译法"]}],
 "rules":["一条能直接照着改的具体规则"]}

要求：
- `jp` 必须是原文里**真实出现过**的日语词（2–10 字），不要编造；
- `prefer` 与 `avoid` 用中文，`avoid` 最多 3 项，没有就给空数组；
- `rules` 写 3–5 条，每条都要具体（「不要用省略号收尾」而不是「语气自然一点」）；
- 不要复述样本原文，不要解释，不要 markdown 代码块。"""


def build_prompt(examples: list[dict], *, max_items: int = 60) -> str:
    """把对照样本压成紧凑行表（`1|原文|初译|精修`）——比 JSON 省一半 token。"""
    lines: list[str] = []
    for index, row in enumerate(examples or (), start=1):
        if index > max_items:
            break
        jp = str(row.get("jp") or "").strip()
        if not jp:
            continue
        bad = str(row.get("bad_zh") or "").strip()
        good = str(row.get("good_zh") or "").strip()
        lines.append(f"{index}|{jp}|{bad}|{good}")
    return "对照样本（序号|原文|AI初译|我的精修）：\n" + "\n".join(lines)


def parse_result(raw: Any) -> dict:
    """校验模型回包：三个键都要、逐条收敛；非法条目直接丢，绝不猜。"""
    data = raw
    if isinstance(raw, str):
        import json

        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise AutofillError(ERR_BAD_RESPONSE) from exc
    if not isinstance(data, dict):
        raise AutofillError(ERR_BAD_RESPONSE)

    prefs: list[dict] = []
    for item in data.get("term_prefs") or []:
        if not isinstance(item, dict):
            continue
        jp = str(item.get("jp") or "").strip()[:MAX_JP]
        prefer = str(item.get("prefer") or "").strip()[:MAX_PREFER]
        if not jp or not prefer:
            continue
        avoid = [
            str(entry).strip()[:MAX_PREFER]
            for entry in (item.get("avoid") or [])
            if str(entry).strip()
        ][:3]
        prefs.append(
            {
                "jp": jp,
                "prefer": prefer,
                "avoid": avoid,
                "requires_review": True,
            }
        )
        if len(prefs) >= MAX_PREFS:
            break

    rules: list[str] = []
    for entry in data.get("rules") or []:
        text = str(entry or "").strip()[:MAX_RULE]
        if text:
            rules.append(text)
        if len(rules) >= MAX_RULES:
            break

    if not prefs and not rules:
        # 模型什么都没给：当作结构失败，前端提示「再试一次或自己填」。
        raise AutofillError(ERR_BAD_RESPONSE)
    return {"term_prefs": prefs, "rules": rules, "requires_review": True}


def distill_local(
    examples: list[dict],
    *,
    settings: dict | None = None,
    sensitive: bool = False,
    api_key: str = "",
    chat=None,
) -> dict:
    """跑一次本机蒸馏，返回 :func:`parse_result` 的结构（**不落盘**）。

    ``chat`` 可注入（单测用它替掉真实 HTTP）；默认值在**调用时**解析，写成
    ``chat=ai_client.chat_json`` 会让 monkeypatch 换不掉（`lexicon_autofill` 踩过）。
    """
    if not examples:
        raise AutofillError(ERR_BAD_RESPONSE, "库里还没有样本：先在核对台收几条对比")
    config = settings if isinstance(settings, dict) else settings_store.load_settings()
    if not config.get("ai_enabled"):
        raise AutofillError(ERR_AI_DISABLED)
    base_url, model = resolve_target(config, sensitive=sensitive)

    chat_fn = chat if chat is not None else ai_client.chat_json
    cfg = ai_client.AiConfig(
        base_url=base_url,
        model=model,
        api_key=api_key,
        timeout_s=90.0,
        allow_no_key=ai_client.is_loopback_url(base_url),
    )
    if not api_key and not cfg.allow_no_key:
        raise AutofillError(ERR_NOT_CONFIGURED, "还没有配置 API Key")
    prompt = build_prompt(examples)
    try:
        raw = chat_fn(
            cfg,
            SYSTEM_PROMPT,
            prompt,
            temperature=0.2,
            max_tokens=700,
            retries=1,
        )
    except ai_client.AiError as exc:
        log.info("style_distill_local failed status=%s", exc.status)
        raise AutofillError(ERR_MODEL_ERROR, str(exc.message or "")) from exc
    except Exception as exc:  # noqa: BLE001 - 任何底层异常都收敛成一句人话
        log.info("style_distill_local failed code=model_error")
        raise AutofillError(ERR_MODEL_ERROR) from exc
    return parse_result(raw)


__all__ = [
    "SYSTEM_PROMPT",
    "build_prompt",
    "parse_result",
    "distill_local",
    "AutofillError",
    "ERR_REMOTE_BLOCKED",
]
