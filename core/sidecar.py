"""媒体指纹与边车路径的唯一实现（S1，2026-12-11）。

背景：6 个域各写一份 `_identity` + `store_path`（`chapters` / `glossary` / `handoff` /
`review_bookmark` / `review_flags` / `sensitive`），`server/sessions.py` 里还有第 7 份
（第二版稿缓存）。指纹是 `sha1(绝对路径|size|mtime_ns)[:16]`——任何一处漂移，
同一部片就会在磁盘上分裂出两个边车文件，用户看到的是「我的章节 / 词表 / 断点丢了」，
而且**不会报错**。所以这里只留一份实现，其余模块调用它。

空路径的语义**按域保留**（这是产品语义，不是遗留）：

- `glossary`：专名词表，空路径落固定文件 `default.glossary.json`（无指纹）。
  v2 起非空路径**默认**走系列作用域（按媒体父目录共享），那条路径在
  `core/glossary.py::store_path` 里算，不经过这里的 `sidecar_path()`；
  单片作用域仍原样调这里，所以本文件的语义一字未改；
- `handoff`：空路径的指纹退化成字面量 `default`；
- 其余域：空路径退化成「当前工作目录」的 stat（既有行为，本次刻意不改）。

`tests/test_sidecar_parity.py` 把 7 条路径的逐字符输出钉死；`sidecar_path()` 的每个
参数都对应上面某一条语义，新增第 8 类边车时**先加一条 parity 样本**再写代码。

日落门禁（2026-12-26 议题五拍板）：至少保留至工程中心化（`projects/<id>/`）
稳定运行 **2 个正式发版周期**后，再根据旧文件迁移日志决定是否下线。
"""

from __future__ import annotations

import hashlib
from pathlib import Path


def media_identity(media_path: str | Path) -> str:
    """媒体身份：绝对路径 + 文件大小 + mtime（文件不存在时只按路径）。

    返回 16 位十六进制。**这是磁盘上的文件名的一部分**，改算法等于让所有旧边车失效。
    """
    path = Path(str(media_path or "")).expanduser()
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    try:
        stat = resolved.stat()
        fingerprint = f"{resolved}|{stat.st_size}|{int(stat.st_mtime_ns)}"
    except OSError:
        fingerprint = str(resolved)
    return hashlib.sha1(fingerprint.encode("utf-8")).hexdigest()[:16]


def sidecar_path(
    output_dir: str | Path,
    media_path: str | Path,
    *,
    subdir: str,
    suffix: str,
    stem_fallback: str = "media",
    empty_name: str | None = None,
    empty_key: str | None = None,
    strip_whitespace: bool = False,
) -> Path:
    """`{output_dir}/{subdir}/{stem}.{key}.{suffix}`。

    参数都是「某个域的历史语义」，不要为了少传一个参数去合并它们：

    - `subdir=""` → 直接放在 `output_dir` 根上（第二版稿缓存就是这么放的）；
    - `stem_fallback` → 没有文件名时的占位（章节用 `media`，第二版稿用 `subtitles`）；
    - `empty_name` → 空路径直接落到这个固定文件名，跳过指纹（`glossary` 用）；
    - `empty_key` → 空路径的指纹替换成这个字面量（`handoff` 用 `default`）；
    - `strip_whitespace` → 先 `strip()` 再判空（`glossary` / `handoff` 用）。
    """
    raw = str(media_path or "")
    if strip_whitespace:
        raw = raw.strip()
    base = Path(output_dir) / subdir if subdir else Path(output_dir)
    if not raw and empty_name:
        return base / empty_name
    stem = Path(raw).stem or stem_fallback
    key = empty_key if (not raw and empty_key) else media_identity(raw)
    return base / f"{stem}.{key}.{suffix}"
