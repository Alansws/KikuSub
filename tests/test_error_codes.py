"""后端错误码注册表与前端文案表的漂移守卫。

为什么需要：`code` 是跨语言契约。后端新增一个 code、前端没补文案，用户会看到
服务端那句中文——不致命但很脏；反过来前端多了没人用的 code 只会让表变长。
所以规则是：**后端有的，前端必须有**（前端可以多出 NETWORK / UNKNOWN）。
"""

from __future__ import annotations

import re
from pathlib import Path

from server.errors import ERRORS

ROOT = Path(__file__).resolve().parents[1]
ERROR_TEXT_TS = ROOT / "desktop" / "renderer" / "src" / "lib" / "errorText.ts"


def _frontend_codes() -> set[str]:
    source = ERROR_TEXT_TS.read_text(encoding="utf-8")
    # 只认 ERROR_TEXT 对象里的 `  CODE: '...'` 行，避免把 interface 字段名也抓进来。
    block = source.split("export const ERROR_TEXT", 1)[1].split("};", 1)[0]
    return set(re.findall(r"^\s{2}([A-Z][A-Z0-9_]+):", block, re.MULTILINE))


def test_every_backend_code_has_frontend_text():
    missing = sorted(set(ERRORS) - _frontend_codes())
    assert not missing, f"前端缺少这些错误码的文案：{missing}"


def test_frontend_text_has_no_empty_entries():
    source = ERROR_TEXT_TS.read_text(encoding="utf-8")
    block = source.split("export const ERROR_TEXT", 1)[1].split("};", 1)[0]
    for code, text in re.findall(r"^\s{2}([A-Z][A-Z0-9_]+):\s*'([^']*)'", block, re.MULTILINE):
        assert text.strip(), code


def test_registry_codes_are_screaming_snake_case():
    for code in ERRORS:
        assert re.fullmatch(r"[A-Z][A-Z0-9_]*", code), code
