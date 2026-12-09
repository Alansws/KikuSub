"""音频急救候选的**只读**试听路由：`GET /media/rescue/{token}`。

## 为什么单独一条路由

候选音频要能被 `<audio>` 直接播放，而浏览器内核发不了 `Authorization` 头——
和 `/media/{media_id}` 一样只能走 `?token=` 鉴权（`server/security.py` 的双通道）。

但它**不是**媒体库里的文件：它是几秒钟的一次性产物，不该进 `MediaStore`，
也不该让渲染层拿到绝对路径。所以路径在这里被换成一个内容派生的令牌，
路由侧只认 `^[0-9a-f]{16}$`——`../../etc/passwd` 连正则都过不去（方案 §2.6）。

## 复用现成的 Range 实现

`server/routes_media._media_response()` 已经处理了单段 Range（Chromium 拖进度条
必需）与 MIME 推断，这里直接调它，不另写一份。

## 生命周期

文件随会话走：换媒体时 `core.rescue.store.clear_all()` 清空整个目录，另有
24h / 1GB 兜底清理（`store.prune()`）兜住「进程被强杀」留下的孤儿文件。
本路由**只读**，不负责清理。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from core import rescue as rescue_mod
from core.rescue import store

from .routes_media import _media_response
from .security import token_ok

router = APIRouter(tags=["rescue"])


@router.get("/media/rescue/{token}")
def stream_rescue(token: str, request: Request):
    """播放一条急救候选音频（支持 Range）。

    `token` 可以是 `abcdef0123456789` 或带扩展名的 `abcdef0123456789.wav`：
    `<audio>` 的 `src` 带扩展名更容易被浏览器正确推断容器，但令牌本身
    （`store.TOKEN_RE`）不含扩展名。
    """
    # 与 /media/* 同一道门：浏览器发不了自定义头，只能 `?token=`。
    if not token_ok(request):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or missing token",
        )
    path = store.path_for_token(token)
    if path is None:
        # 不区分「令牌非法」与「文件已过期」：两者对用户是同一件事——
        # 重新点一次「急救」就会重新生成。给探测者也不多一个比特。
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="候选音频不存在或已过期，重新点一次「急救」即可",
        )
    return _media_response(path, request)


@router.get("/api/rescue/status", dependencies=[])
def rescue_status(request: Request):
    """诊断用：候选目录的当前体积与文件数（不列文件名，不泄露任何内容）。"""
    if not token_ok(request):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or missing token",
        )
    directory = store.rescue_dir()
    count = 0
    total = 0
    try:
        for item in directory.iterdir():
            if not item.is_file():
                continue
            try:
                total += item.stat().st_size
                count += 1
            except OSError:
                continue
    except OSError:
        pass
    return {
        "dir": str(directory),
        "files": count,
        "bytes": total,
        "max_age_s": rescue_mod.store.MAX_AGE_S,
        "max_bytes": rescue_mod.store.MAX_BYTES,
    }
