"""Pytest 共享夹具入口（暴露 cli_test_helpers 的 server 夹具，避免各测试文件重复 import 触发 F811）。"""

from __future__ import annotations

from tests.cli_test_helpers import server  # noqa: F401
