"""跨项目永久资产共享 JSON 读取底座（零框架依赖）。

只提供 ``read_json_with_bak``：主文件损坏/结构不符时只读回退 ``.bak``，不做写盘修复。
主文件不存在时绝不尝试 ``.bak``，以保留“删除主文件即重置/回出厂”的产品契约。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)


def _parse_and_validate(path: Path, validator: Callable[[Any], bool] | None) -> tuple[Any | None, bool]:
    """读取、解析并校验单个 JSON 文件；返回 ``(data, ok)``。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("资产 JSON 读取或解析失败 | %s | %s", path, exc)
        return None, False
    if validator is not None:
        try:
            valid = bool(validator(data))
        except Exception as exc:  # noqa: BLE001 - 校验器异常按无效数据兜底
            log.warning("资产 JSON 结构校验异常 | %s | %s", path, exc)
            return None, False
        if not valid:
            log.warning("资产 JSON 结构校验未通过 | %s", path)
            return None, False
    return data, True


def read_json_with_bak(
    path: str | Path,
    *,
    validator: Callable[[Any], bool] | None = None,
    label: str = "资产文件",
) -> tuple[Any | None, bool]:
    """读取资产 JSON；仅当主文件存在但损坏/校验失败时回退同级 ``.bak``。

    返回 ``(parsed_data, recovered_from_bak)``：
    - 主文件不存在 → 直接返回 ``(None, False)``（即使 ``.bak`` 存在也不复活）；
    - 主文件有效 → ``(data, False)``；
    - 主文件无效且 ``.bak`` 存在并有效 → ``(bak_data, True)``；
    - 两者皆无效 → ``(None, False)``。
    """
    primary = Path(path)
    if not primary.is_file():
        return None, False

    data, ok = _parse_and_validate(primary, validator)
    if ok:
        return data, False

    log.warning("主%s损坏或结构无效，尝试回退 .bak | %s", label, primary)
    bak = primary.with_name(f"{primary.name}.bak")
    if not bak.is_file():
        return None, False

    bak_data, bak_ok = _parse_and_validate(bak, validator)
    if bak_ok:
        log.warning("主%s损坏，已从 .bak 自动恢复 | %s", label, primary)
        return bak_data, True
    return None, False


__all__ = ["read_json_with_bak"]
