"""K-2b（P1）：外部 API 请求必须**真能秒断**。

清单 §2.1 的根因 1 是「底层 HTTP 阻塞不可中断」：`urllib.request.urlopen` 整读
期间没有任何外部手段能把它停下来，所以点「取消」要死等整块 30–120 秒。

这里的验收判据是清单 §5 写死的那个数字：**点击停止 < 1 秒断连**。
做法：起一个本地 TCP 服务，它 accept 之后永不回包（模拟一个卡住的慢模型），
然后从另一线程触发取消，测量从 `cancel()` 到 `chat_json` 抛 `AiCancelled` 的时间。
"""

from __future__ import annotations

import socket
import threading
import time

import pytest

from core.ai_client import AiCancelled, AiConfig, chat_json


class _HangingServer:
    """接受连接后一直不响应，直到测试主动关掉。"""

    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(8)
        self.port = self._sock.getsockname()[1]
        self._stop = threading.Event()
        self._accepted: list[socket.socket] = []
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self.accepted = threading.Event()

    def _serve(self) -> None:
        self._sock.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except (TimeoutError, OSError):
                continue
            # 收下请求但不回包：这正是「模型在思考」的样子
            conn.settimeout(0.2)
            try:
                conn.recv(65536)
            except (TimeoutError, OSError):
                pass
            self._accepted.append(conn)
            self.accepted.set()

    def start(self) -> "_HangingServer":
        self._thread.start()
        return self

    def close(self) -> None:
        self._stop.set()
        for conn in self._accepted:
            try:
                conn.close()
            except OSError:
                pass
        try:
            self._sock.close()
        except OSError:
            pass

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"


class _Token:
    """最小可取消令牌：与 `core.jobs.CancelToken` 的接口一致（is_set / wait）。"""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def is_set(self) -> bool:
        return self._event.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        return self._event.wait(timeout)


def _cfg(server: _HangingServer, timeout_s: float = 120.0) -> AiConfig:
    return AiConfig(
        base_url=server.base_url,
        model="test-model",
        api_key="sk-test",
        timeout_s=timeout_s,
    )


def test_cancel_interrupts_hanging_request_in_under_one_second() -> None:
    """**K-2b 验收**：请求卡在服务端时，取消必须在 1 秒内真正断连。"""
    server = _HangingServer().start()
    token = _Token()
    error: list[BaseException] = []
    started = threading.Event()

    def _run() -> None:
        started.set()
        try:
            chat_json(
                _cfg(server),
                "system",
                "user",
                cancel=token,
                retries=0,
            )
        except BaseException as exc:  # noqa: BLE001 - 测试要看到所有结局
            error.append(exc)

    try:
        worker = threading.Thread(target=_run, daemon=True)
        worker.start()
        started.wait(1.0)
        # 确认请求真的到了服务端（而不是连接就失败了，那测试就没意义）
        assert server.accepted.wait(5.0), "请求没有到达本地服务端"

        cancel_at = time.perf_counter()
        token.cancel()
        worker.join(timeout=10.0)
        elapsed = time.perf_counter() - cancel_at
    finally:
        server.close()

    assert not worker.is_alive(), "取消后工作线程仍然阻塞"
    assert error, "取消后没有抛出异常"
    assert isinstance(error[0], AiCancelled), f"应当抛 AiCancelled，实际是 {error[0]!r}"
    assert elapsed < 1.0, f"取消耗时 {elapsed:.2f}s，超过 1 秒的验收线"


def test_cancel_before_request_does_not_even_connect() -> None:
    """已经取消的令牌：连请求都不该发出去。"""
    server = _HangingServer().start()
    token = _Token()
    token.cancel()
    try:
        with pytest.raises(AiCancelled):
            chat_json(_cfg(server), "system", "user", cancel=token, retries=0)
    finally:
        server.close()
    assert not server.accepted.is_set(), "已取消的请求仍然连上了服务端"


def test_unreachable_host_is_a_retryable_error() -> None:
    """连不上要给可重试的错误，不能装作没事。"""
    from core.ai_client import AiError

    cfg = AiConfig(
        base_url="http://127.0.0.1:1/v1",
        model="m",
        api_key="sk-test",
        timeout_s=2.0,
    )
    with pytest.raises(AiError) as info:
        chat_json(cfg, "s", "u", retries=0)
    assert info.value.retryable is True


# ---------------------------------------------------------------------------
# 取消不销毁已完成的工作（清单 §2.1：「保留已完成的先前分块草稿而不是整份作废」）
# ---------------------------------------------------------------------------


def test_cancelled_polish_keeps_completed_chunks() -> None:
    """跑到第 2 块时取消：第 1 块的成果必须留成一份边缘可用的部分提案。"""
    from core import ai_polish
    from core.textio import write_text_atomic

    cfg = AiConfig(base_url="http://127.0.0.1:1234/v1", model="m", api_key="", allow_no_key=True)
    texts = [f"第{i}句原文" for i in range(1, 7)]

    # 模拟「第 1 块已完成」的快照
    merged = {1: {"text": "第1句改", "note": ""}, 2: {"text": "第2句改", "note": ""}}
    exc = ai_polish.AiPolishCancelled(merged)
    assert exc.partial == merged

    proposal = ai_polish.build_partial_proposal(texts, exc.partial, cfg, total_chunks=2)
    assert proposal is not None
    assert proposal["partial"] is True
    assert proposal["completed_items"] == 2
    by_i = {item["i"]: item for item in proposal["items"]}
    # 完成的两条带上改动
    assert by_i[1]["after"] == "第1句改"
    assert by_i[2]["after"] == "第2句改"
    # 没跑到的四条保持原文，并标明未完成
    assert by_i[3]["after"] == texts[2]
    assert "未完成" in by_i[3]["note"]
    # 提案仍然能落盘、能被读回来（应用链路不必区分部分 / 完整）
    out = write_text_atomic("/tmp/kikusub-partial-test.json", ai_polish.proposals.dump_proposal(proposal))
    loaded = ai_polish.proposals.load_proposal(out)
    assert loaded is not None
    assert loaded.get("partial") is True


def test_cancelled_before_any_chunk_yields_nothing() -> None:
    """一条都没跑完时不该凭空造出一份「全未完成」的提案。"""
    from core import ai_polish

    cfg = AiConfig(base_url="http://127.0.0.1:1234/v1", model="m", api_key="", allow_no_key=True)
    texts = ["a", "b"]
    assert ai_polish.build_partial_proposal(texts, {}, cfg) is None
