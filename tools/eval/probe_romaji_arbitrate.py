"""端到端复核：核对台「空耳 → 日语字幕」链路（一次性脚本，不进产品路径）。

用法（本机 LM Studio 起在 1234，模型名与设置里一致）：

    python -m tools.eval.probe_romaji_arbitrate
    python -m tools.eval.probe_romaji_arbitrate --model qwen3.8-27b-...

它只验证**提示词 + 校验 + 重问**这条链能不能把用户截图里那句救回来，
不写任何字幕、不碰产物目录、不发云端。
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from core import ai_arbitrate, ai_client

BEFORE = ["頭ん中 やらしい音ですっごい響いてるでしょ", "舌を出して", "おいし"]
AFTER = ["ほらほら もっと出してほら", "ほら そうして", "こうやってあなたの"]

#: (说明, A 版, B 版, 听音线索)
CASES = [
    ("全空 + 罗马音线索（用户截图那一句）", "", "", "hola kong na ji su lu no"),
    ("已污染成拉丁串 + 罗马音线索", "Hola, Kong Na Ji Su Lu No", "", "hola kong na ji su lu no"),
    ("中文谐音线索", "", "", "斯国一"),
    ("Whisper/Qwen 已有稿 + 只补开头空耳", "…こんなに、するの", "", "hola"),
]


def run_case(cfg: ai_client.AiConfig, name: str, a: str, b: str, hint: str) -> dict:
    system, user = ai_arbitrate.build_prompt(
        lang="日语",  # 故意用注册表展示名，验证归一化
        text_a=a,
        text_b=b,
        before=BEFORE,
        after=AFTER,
        hint=hint,
        no_think="qwen" in cfg.model.lower(),
    )
    started = time.perf_counter()
    outcome = {"case": name, "hint": hint}
    try:
        data = ai_client.chat_json(
            cfg, system, user, retries=1, temperature=0.1, assistant_prefill='{"text": "'
        )
        try:
            parsed = ai_arbitrate.parse_result(
                data, lang="日语", text_a=a, text_b=b, hint=hint
            )
            outcome["retried"] = False
        except ai_arbitrate.ScriptMismatch:
            data = ai_client.chat_json(
                cfg,
                system + ai_arbitrate.STRICT_SCRIPT_HINT,
                user,
                retries=1,
                temperature=0.1,
                assistant_prefill='{"text": "',
            )
            parsed = ai_arbitrate.parse_result(
                data, lang="日语", text_a=a, text_b=b, hint=hint
            )
            outcome["retried"] = True
        outcome["ok"] = True
        outcome["text"] = parsed["text"]
        outcome["note"] = parsed["note"]
    except Exception as exc:  # noqa: BLE001 - 探针要把失败原样报出来
        outcome["ok"] = False
        outcome["error"] = f"{type(exc).__name__}: {exc}"
    outcome["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
    return outcome


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:1234/v1")
    parser.add_argument("--model", default="qwen3.8-27b-heretic-abliterated-uncensored")
    args = parser.parse_args()

    cfg = ai_client.AiConfig(
        base_url=args.base_url, model=args.model, timeout_s=180.0, allow_no_key=True
    )
    cfg.ensure_ready()

    results = [
        run_case(cfg, name, a, b, hint) for name, a, b, hint in CASES
    ]
    for row in results:
        flag = "OK  " if row.get("ok") else "FAIL"
        retry = "（重问后）" if row.get("retried") else ""
        print(f"[{flag}] {row['case']}{retry}  {row['elapsed_ms']}ms")
        print(f"       线索: {row['hint']}")
        if row.get("ok"):
            print(f"       输出: {row['text']}")
            print(f"       理由: {row['note']}")
        else:
            print(f"       错误: {row['error']}")
    print()
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if all(row.get("ok") for row in results) else 1


if __name__ == "__main__":
    sys.exit(main())
