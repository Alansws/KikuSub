"""Pytest 共享夹具入口（暴露 cli_test_helpers 的 server 夹具，避免各测试文件重复 import 触发 F811）。"""

from __future__ import annotations

import pytest

from tests.cli_test_helpers import server  # noqa: F401


@pytest.fixture(autouse=True)
def _cleanup_background_threads():
    """兜底回收未走 lifespan shutdown 的后台守卫/队列线程，防止跨用例雪崩。"""
    yield
    from core.engine_idle import stop_all_idle_releasers
    from core.local_model_idle import stop_all_local_model_trackers
    from server.batch_queue import stop_all_batch_queues

    stop_all_idle_releasers()
    stop_all_local_model_trackers()
    stop_all_batch_queues()
