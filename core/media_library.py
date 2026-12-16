"""受管媒体资源库（仿 Final Cut Pro「保留在原位」vs「拷贝到资源库」）。

纯内核模块，零框架依赖。负责：
- 解析受管资源库目录（默认 `{output_dir}/library`，支持自定义覆盖）；
- 判断媒体文件是否已位于资源库内；
- 将外部媒体安全拷贝入库：macOS APFS 同卷优先使用 `/bin/cp -c`（clonefile
  写时复制，秒完成且零额外初始空间），失败或跨卷自动回退 4 MiB 分块流式拷贝；
- 全部先写 `.part` 临时文件再 `os.replace` 原子落盘，异常时清理 `.part`。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import uuid
from pathlib import Path
from typing import Callable

from .procutil import run_command

CHUNK_BYTES = 4 * 1024 * 1024


def library_dir(output_dir: Path | str, custom_dir: str = "") -> Path:
    """解析受管媒体库目录：优先 `custom_dir`，空值回退 `{output_dir}/library`。"""
    custom = str(custom_dir or "").strip()
    if custom:
        return Path(custom).expanduser().resolve()
    return (Path(output_dir).expanduser() / "library").resolve()


def is_managed_media(media_path: Path | str, lib_dir: Path | str) -> bool:
    """判断 `media_path` 是否已位于 `lib_dir` 目录树内。"""
    try:
        resolved_media = Path(media_path).expanduser().resolve()
        resolved_lib = Path(lib_dir).expanduser().resolve()
        return resolved_media.is_relative_to(resolved_lib)
    except OSError:
        return False


def _target_name(src: Path) -> str:
    try:
        resolved_key = src.resolve().as_posix()
    except OSError:
        resolved_key = src.absolute().as_posix()
    digest = hashlib.sha1(resolved_key.encode("utf-8")).hexdigest()[:8]
    return f"{src.stem}.{digest}{src.suffix}"


def copy_to_library(
    src_path: Path | str,
    lib_dir: Path | str,
    *,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """将外部媒体文件安全拷贝到受管资源库，返回库内目标路径。"""
    src = Path(src_path).expanduser().resolve(strict=True)
    if not src.is_file():
        raise FileNotFoundError(f"源媒体不是文件：{src}")

    lib = Path(lib_dir).expanduser().resolve()
    if is_managed_media(src, lib):
        return src

    lib.mkdir(parents=True, exist_ok=True)
    target = lib / _target_name(src)
    src_st = src.stat()
    src_size = src_st.st_size

    # 幂等去重：同路径哈希目标已存在且体积与修改时间一致（1ms 容差）时直接复用
    if target.is_file():
        try:
            target_st = target.stat()
            if (
                target_st.st_size == src_size
                and abs(target_st.st_mtime_ns - src_st.st_mtime_ns) < 1_000_000
            ):
                if progress_cb is not None:
                    progress_cb(src_size, src_size)
                return target
        except OSError:
            pass

    tmp = target.with_name(f"{target.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.part")

    try:
        cloned = False
        if sys.platform == "darwin" and Path("/bin/cp").is_file():
            try:
                proc = run_command(["/bin/cp", "-c", "-p", str(src), str(tmp)], timeout=60)
                ok = proc.returncode == 0
            except Exception:
                ok = False
            if ok and tmp.is_file() and tmp.stat().st_size == src_size:
                cloned = True
                if progress_cb is not None:
                    progress_cb(src_size, src_size)
            else:
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass

        if not cloned:
            copied = 0
            with src.open("rb") as fin, tmp.open("wb") as fout:
                while True:
                    buf = fin.read(CHUNK_BYTES)
                    if not buf:
                        break
                    fout.write(buf)
                    copied += len(buf)
                    if progress_cb is not None:
                        progress_cb(copied, src_size)
                fout.flush()
                os.fsync(fout.fileno())
            try:
                shutil.copystat(src, tmp)
            except OSError:
                pass

        os.replace(tmp, target)
        return target
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def library_stats(lib_dir: Path | str) -> dict:
    """统计受管媒体库的文件数与总字节数（跳过 `.part` 半成品）。"""
    lib = Path(lib_dir).expanduser()
    files = 0
    total_bytes = 0
    if not lib.is_dir():
        return {"files": 0, "bytes": 0, "path": str(lib)}
    try:
        for item in lib.rglob("*"):
            if item.name.endswith(".part"):
                continue
            try:
                if item.is_file():
                    total_bytes += item.stat().st_size
                    files += 1
            except OSError:
                continue
    except OSError:
        pass
    return {"files": files, "bytes": total_bytes, "path": str(lib)}
