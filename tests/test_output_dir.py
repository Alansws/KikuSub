"""C-3：`_output_dir()` 只有一个实现，且缺配置时是 500 而不是「写到进程 CWD」。

之前 7 个路由各写一份，其中 3 份是 `getattr(config, "output_dir", ".")`。
打包后进程 CWD 是 `/`，于是边车 / 草稿会静默写失败——现场在用户机器上，
日志里只有一句「保存失败」。现在缺配置就是装配错误，直接 500 + 稳定错误码。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from server import payloads
from server.errors import ApiError


def _request_with(config) -> SimpleNamespace:
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(config=config)))


def test_output_dir_reads_config() -> None:
    assert payloads._output_dir(_request_with(SimpleNamespace(output_dir="/tmp/x"))) == Path("/tmp/x")


def test_missing_output_dir_is_500_not_cwd() -> None:
    with pytest.raises(ApiError) as exc:
        payloads._output_dir(_request_with(SimpleNamespace()))
    assert exc.value.code == "INTERNAL"
    assert (exc.value.status or exc.value.spec.status) == 500
    assert "输出目录" in str(exc.value)


def test_empty_output_dir_is_500() -> None:
    """空串同样不可接受：`Path("")` 就是当前目录，和缺配置一样危险。"""
    with pytest.raises(ApiError) as exc:
        payloads._output_dir(_request_with(SimpleNamespace(output_dir="")))
    assert exc.value.code == "INTERNAL"


def test_no_route_falls_back_to_process_cwd() -> None:
    """路由层不许再把输出目录兜底成 `"."`（那是进程 CWD，打包后是 `/`）。

    `OUTPUT_DIR`（`core.paths` 的真输出目录）是另一回事：那是「用户没配就用应用
    默认目录」，语义正确，所以放行；这里只禁 `"."`。
    """
    root = Path(__file__).resolve().parent.parent / "server"
    offenders = []
    for path in sorted(root.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if 'getattr(request.app.state.config, "output_dir", ".")' in text:
            offenders.append(path.name)
        if path.name != "payloads.py" and "def _output_dir(" in text:
            offenders.append(f"{path.name}: 又写了一份 _output_dir")
    assert offenders == [], f"这些文件还在自己处理输出目录：{offenders}"
