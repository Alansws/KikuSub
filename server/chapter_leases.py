"""纯内存章节租约层（零依赖 ``deps.py`` 与 ``routes_*``，杜绝循环引用）。

任一租约激活时，当前工程进入并行保护态：
- 仅持有效租约的 5 个章内端点（在路由层放行）可进入写入上下文；
- 底层 ``Session``/ops 在无 ``allow_chapter_lease_write`` 上下文时一律拒绝（第二道防线）；
- 租约纯内存存储，绝不序列化到 ``workspace.json``。
"""

from __future__ import annotations

import secrets
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Iterator

from fastapi import Request

from .errors import ApiError

LEASE_HEADER = "x-kikusub-lease"
DEFAULT_LEASE_TTL_S = 7200.0

_ACTIVE_LEASE_WRITE: ContextVar[tuple[int, str] | None] = ContextVar(
    "kikusub_active_lease_write",
    default=None,
)


def extract_lease_token(request: Request | None, body_lease: str = "") -> str:
    """提取请求携带的租约令牌（body 优先，其次 ``X-KikuSub-Lease`` 请求头）。"""
    token = str(body_lease or "").strip()
    if token:
        return token
    if request is None:
        return ""
    return str(request.headers.get(LEASE_HEADER) or "").strip()


@dataclass
class ChapterLease:
    lease_id: str
    chapter_id: str
    chapter_title: str
    start: float
    end: float
    owner: str = ""
    claimed_at: float = field(default_factory=time.time)
    last_seen_at: float = field(default_factory=time.time)
    ttl_s: float = DEFAULT_LEASE_TTL_S

    def is_expired(self, now: float | None = None) -> bool:
        ts = time.time() if now is None else now
        return (ts - self.last_seen_at) >= self.ttl_s

    def to_dict(self) -> dict:
        return {
            "lease_id": self.lease_id,
            "chapter_id": self.chapter_id,
            "chapter_title": self.chapter_title,
            "start": self.start,
            "end": self.end,
            "owner": self.owner,
            "claimed_at": self.claimed_at,
            "last_seen_at": self.last_seen_at,
            "ttl_s": self.ttl_s,
            "expires_at": self.last_seen_at + self.ttl_s,
        }


class ChapterLeaseRegistry:
    """线程安全的纯内存章节租约注册表。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._leases: dict[str, ChapterLease] = {}

    def _prune_locked(self, now: float | None = None) -> int:
        ts = time.time() if now is None else now
        expired = [lid for lid, lease in self._leases.items() if lease.is_expired(ts)]
        for lid in expired:
            del self._leases[lid]
        return len(expired)

    def has_active_leases(self) -> bool:
        with self._lock:
            self._prune_locked()
            return bool(self._leases)

    def list_active(self) -> list[dict]:
        with self._lock:
            self._prune_locked()
            items = sorted(self._leases.values(), key=lambda lease: (lease.start, lease.claimed_at))
            return [item.to_dict() for item in items]

    def claim(
        self,
        chapter_id: str,
        chapter_title: str,
        *,
        start: float,
        end: float,
        owner: str = "",
        ttl_s: float = DEFAULT_LEASE_TTL_S,
    ) -> dict:
        s0 = float(start)
        s1 = float(end)
        if s1 <= s0:
            raise ApiError("CHAPTER_LEASE_CONFLICT", message="章节时间范围非法，无法认领租约")
        now = time.time()
        with self._lock:
            self._prune_locked(now)
            for existing in self._leases.values():
                if existing.chapter_id == chapter_id:
                    raise ApiError(
                        "CHAPTER_LEASE_CONFLICT",
                        message=f"章节「{existing.chapter_title or chapter_id}」已被占用（lease={existing.lease_id}）",
                    )
                if existing.start < s1 and s0 < existing.end:
                    raise ApiError(
                        "CHAPTER_LEASE_CONFLICT",
                        message=(
                            f"章节「{chapter_title or chapter_id}」与已锁定章节"
                            f"「{existing.chapter_title or existing.chapter_id}」时间区间重叠"
                        ),
                    )
            lease_id = f"L-{secrets.token_hex(3)}"
            while lease_id in self._leases:
                lease_id = f"L-{secrets.token_hex(3)}"
            lease = ChapterLease(
                lease_id=lease_id,
                chapter_id=str(chapter_id),
                chapter_title=str(chapter_title or chapter_id),
                start=s0,
                end=s1,
                owner=str(owner or "").strip()[:80],
                claimed_at=now,
                last_seen_at=now,
                ttl_s=float(ttl_s or DEFAULT_LEASE_TTL_S),
            )
            self._leases[lease_id] = lease
            return lease.to_dict()

    def release_with_titles(
        self,
        *,
        lease_id: str | None = None,
        chapter_id: str | None = None,
        all_leases: bool = False,
    ) -> list[str]:
        with self._lock:
            self._prune_locked()
            removed: list[ChapterLease] = []
            if all_leases:
                removed = list(self._leases.values())
                self._leases.clear()
            elif lease_id:
                item = self._leases.pop(str(lease_id).strip(), None)
                if item is not None:
                    removed.append(item)
            elif chapter_id:
                target = str(chapter_id).strip()
                to_drop = [
                    lid for lid, lease in self._leases.items() if lease.chapter_id == target
                ]
                for lid in to_drop:
                    removed.append(self._leases.pop(lid))
            removed.sort(key=lambda x: (x.start, x.chapter_id, x.chapter_title))
            titles: list[str] = []
            seen: set[str] = set()
            for lease in removed:
                t = str(lease.chapter_title or lease.chapter_id)
                if t not in seen:
                    seen.add(t)
                    titles.append(t)
            return titles

    def release(
        self,
        *,
        lease_id: str | None = None,
        chapter_id: str | None = None,
        all_leases: bool = False,
    ) -> int:
        return len(
            self.release_with_titles(
                lease_id=lease_id,
                chapter_id=chapter_id,
                all_leases=all_leases,
            )
        )

    def touch_and_validate(
        self,
        lease_id: str,
        *,
        expected_chapter_id: str | None = None,
    ) -> dict:
        token = str(lease_id or "").strip()
        if not token:
            raise ApiError("CHAPTER_LEASE_CONFLICT", message="缺少租约令牌")
        now = time.time()
        with self._lock:
            self._prune_locked(now)
            lease = self._leases.get(token)
            if lease is None:
                raise ApiError(
                    "CHAPTER_LEASE_CONFLICT",
                    message=f"租约无效或已过期：{token}",
                )
            if expected_chapter_id and lease.chapter_id != str(expected_chapter_id):
                raise ApiError(
                    "CHAPTER_LEASE_CONFLICT",
                    message=(
                        f"租约 {token} 绑定章节「{lease.chapter_title}」，"
                        "不能用于操作其他章节"
                    ),
                )
            lease.last_seen_at = now
            return lease.to_dict()


@contextmanager
def allow_chapter_lease_write(session, lease_id: str) -> Iterator[None]:
    """在当前执行上下文放行指定 ``session`` 的租约写入（第二道防线令牌）。"""
    token = _ACTIVE_LEASE_WRITE.set((id(session), str(lease_id or "").strip()))
    try:
        yield
    finally:
        _ACTIVE_LEASE_WRITE.reset(token)


def assert_session_writable(session, action: str = "write") -> None:
    """若当前工程存在活跃并行租约，则要求处于放行上下文中，否则抛 409。"""
    registry = getattr(session, "chapter_leases", None)
    if registry is None or not registry.has_active_leases():
        return
    ctx = _ACTIVE_LEASE_WRITE.get()
    if ctx is not None and ctx[0] == id(session) and bool(ctx[1]):
        return
    raise ApiError(
        "PARALLEL_MODE_LOCKED",
        message=f"并行分章模式进行中，已拒绝未持有效租约的写操作（{action}）",
    )


__all__ = [
    "ChapterLease",
    "ChapterLeaseRegistry",
    "DEFAULT_LEASE_TTL_S",
    "LEASE_HEADER",
    "allow_chapter_lease_write",
    "assert_session_writable",
    "extract_lease_token",
]
