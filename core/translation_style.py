"""翻译风格记忆库（Style Memory）：对比三元组 + 词偏好 + 成片通过率。

为什么需要它（2026-12-11 用户需求）：

纯文字规则（「去翻译腔、用词自然」）对 LLM 是弱约束；而
``(原文 | AI 不理想示范 | 我的理想译文)`` 是强对比监督信号（Contrastive Few-Shot）。
这一层把「我在核对台改过的每一句」沉淀成可检索的样本，再按当前批次动态召回
少量示范注入翻译提示词——这就是「越翻越像我要的味道」的复利飞轮。

与个人词库的分工（两条链路**不共用存储、不互相注入**）：

- 个人词库是「日语词 → 读音 → 我的中文释义」，退出提示词链路，只给人看；
- 本模块是「原文 → AI 错译 → 我的理想译文」，只服务翻译提示词与蒸馏。

落盘口径与 `core/lexicon.py` 一致：0600、`.bak` 滚动备份、模块级锁、原子写，
``KIKUSUB_STYLE_MEMORY_PATH`` 供测试与截图脚本隔离。

检索与预算（``select_for_batch``）三条硬规则：

1. **黄金置顶**先占位（默认最多 5 条），稳定全片语感；
2. **高频词偏好**按假名折叠后的子串命中，命中即进「词汇偏好」小节（最省 token）；
3. **本批动态召回**按「词锚点 → 汉字/片假名词根重叠 → 2/3-gram 相似 → 反例丰富度」
   打分，剩余配额按分数取；
4. 全程硬截断 `max_total`（默认 12 条）与 `max_chars`（默认 1600 字符），
   长片或库到 500 条也不会撑爆 Prompt。
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from . import translation_style_history as history
from .dual_review import fold_kana
from .i18n import is_punctuation_only_change
from .textio import write_text_atomic

log = logging.getLogger(__name__)

STYLE_VERSION = 1
MAX_EXAMPLES = 2000
MAX_PROFILES = 20
MAX_TERM_PREFS = 2000
MAX_METRICS = 500
MAX_JP = 240
MAX_ZH = 240
MAX_REASON = 200
MAX_TERMS = 12
MAX_SOURCE = 120
MAX_NAME = 40

#: 检索默认预算（执行方案 §4.3）。
DEFAULT_MAX_TOTAL = 12
DEFAULT_MAX_PINNED = 5
DEFAULT_MAX_CHARS = 1600
DEFAULT_MAX_CPL = 14

#: 蒸馏提示词的**可选**上限：只在调用方显式传 `max_items=MAX_DISTILL_EXAMPLES` 时生效。
#: 默认（`max_items=None`）是全量打包——静默截断比提示词长更糟（见 `build_distill_prompt`）。
MAX_DISTILL_EXAMPLES = 120

_LOCK = threading.RLock()
_FOLDS = str.maketrans("", "")

_KANJI_RUN = re.compile(r"[\u4e00-\u9fff々]{2,}")
_KATAKANA_RUN = re.compile(r"[\u30a1-\u30faー]{2,}")
_SPACES = re.compile(r"\s+")
#: 只改标点 / 空格的「改动」不算翻译纠偏（用户没在这句上表达新偏好）。
_PUNCT_ONLY = re.compile(r"[\s、。，．！？!?.,~〜…\-—「」『』（）()\"'“”‘’]")


# --------------------------------------------------------------------------- 路径


def default_path() -> Path:
    """每次调用时解析，测试与 CLI 可用 ``KIKUSUB_STYLE_MEMORY_PATH`` 覆盖。"""
    import os

    raw = (os.environ.get("KIKUSUB_STYLE_MEMORY_PATH") or "").strip()
    if raw:
        return Path(raw).expanduser()
    from . import paths

    return paths.STYLE_MEMORY_PATH


def _target(path: str | Path | None) -> Path:
    return Path(path) if path else default_path()


def chmod_private(path: Path) -> None:
    import os

    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


# --------------------------------------------------------------------------- 归一化


def _clip(value: Any, limit: int) -> str:
    return _SPACES.sub(" ", str(value or "")).strip()[:limit]


def _norm(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).strip()


def fold(text: Any) -> str:
    """假名折叠 + 小写 + 空白折叠（检索口径唯一实现）。

    2026-12-11（Wave 2 / W2-1）：**必须与 `_clip()` 同源**。落盘时 `_clip()`
    会把连续空白（双空格 / Tab / 换行 / 全角空格）折成一个半角空格，而旧版
    `fold()` 只做 NFKC + strip —— 于是「用户刚输入的双空格原文」与「磁盘上已
    折叠成单空格的同一条」算不出相等，`upsert` 反查不到刚写入的记录，接口返回
    `example: null`，前端静默失败（用户连点留下 4 条重复）。折叠空白后两侧
    口径一致，双空格 / Tab / 换行 / 全角空格全部等价。
    """
    return fold_kana(_SPACES.sub(" ", _norm(text))).lower()


def _new_id(prefix: str, seed: str, existing: set[str]) -> str:
    digest = hashlib.sha1(_norm(seed).encode("utf-8")).hexdigest()[:8]
    candidate = f"{prefix}_{digest}"
    suffix = 1
    while candidate in existing:
        suffix += 1
        candidate = f"{prefix}_{digest}{suffix}"
    return candidate


# --------------------------------------------------------------------------- schema


@dataclass
class StyleExample:
    """一条对比三元组。`bad_zh` 可为空（两列样本：只有原文与理想译文）。"""

    id: str = ""
    profile: str = "default"
    jp: str = ""
    bad_zh: str = ""
    good_zh: str = ""
    reason: str = ""
    terms: list[str] = field(default_factory=list)
    pinned: bool = False
    source: str = ""
    used_count: int = 0
    created_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "profile": self.profile,
            "jp": self.jp,
            "bad_zh": self.bad_zh,
            "good_zh": self.good_zh,
            "reason": self.reason,
            "terms": list(self.terms),
            "pinned": bool(self.pinned),
            "source": self.source,
            "used_count": int(self.used_count),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_mapping(cls, raw: dict | "StyleExample") -> "StyleExample":
        if isinstance(raw, StyleExample):
            return raw
        data = raw if isinstance(raw, dict) else {}
        terms = [
            _clip(item, 40) for item in (data.get("terms") or []) if _clip(item, 40)
        ]
        return cls(
            id=_clip(data.get("id"), 64),
            profile=_clip(data.get("profile") or "default", 40) or "default",
            jp=_clip(data.get("jp"), MAX_JP),
            bad_zh=_clip(data.get("bad_zh"), MAX_ZH),
            good_zh=_clip(data.get("good_zh"), MAX_ZH),
            reason=_clip(data.get("reason"), MAX_REASON),
            terms=_dedupe(terms)[:MAX_TERMS],
            pinned=bool(data.get("pinned")),
            source=_clip(data.get("source"), MAX_SOURCE),
            used_count=max(0, int(data.get("used_count") or 0)),
            created_at=float(data.get("created_at") or 0.0),
            updated_at=float(data.get("updated_at") or 0.0),
        )


def _dedupe(items: Iterable[str]) -> list[str]:
    seen: dict[str, None] = {}
    for item in items:
        seen.setdefault(item, None)
    return list(seen)


def _clean_banned_zh(raw) -> list[str]:
    """规整全局禁词列表：去空白、去重、单条 <= 20 字、上限 60 个。"""
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = re.split(r"[,，、/\n]+", raw)
    else:
        parts = list(raw)
    out: list[str] = []
    seen: set[str] = set()
    for item in parts:
        word = _clip(item, 20)
        if not word or word in seen:
            continue
        seen.add(word)
        out.append(word)
        if len(out) >= 60:
            break
    return out


def _default_profile() -> dict:
    return {
        "id": "default",
        "name": "通用默认",
        "description": "",
        "max_inject": DEFAULT_MAX_TOTAL,
        "max_pinned": DEFAULT_MAX_PINNED,
        "inherit_default": True,
        "banned_zh": [],
        "forbid_mid_ellipsis": False,
    }


def profiles_in_scope(store: dict, pid: str) -> set[str]:
    """这次召回 / 去重该看哪些分组（S-B5 的强隔离口径）。

    规则：自己 + （自己是 default 时只有自己）+ （该分组显式勾了
    `inherit_default` 才并上 default）。默认**不继承**，这样「ASMR 舔耳」
    分组再也不会被 default 里的实拍台词串味。

    2026-12-14（T2）：`candidates` / `distill_local` / `mine` / `dedupe` 也要用
    同一份口径，所以把原来的私有函数提成公开名字——各处再写一遍
    `{profile, "default"}` 就会复活「新建分组被通用默认挡住」的老 bug。
    """
    if pid == "default":
        return {"default"}
    row = next((item for item in store.get("profiles") or [] if item["id"] == pid), None)
    if row and row.get("inherit_default"):
        return {pid, "default"}
    return {pid}


def resolve_scoped_term_prefs(
    store: dict,
    pid: str,
    *,
    include_default: bool | None = None,
) -> list[dict]:
    """返回分组 ``pid`` 生效的术语偏好列表（本组优先，按 ``fold(jp)`` 覆写 ``default``）。

    - ``include_default=None``：沿用 ``profiles_in_scope(store, pid)`` 规则；
    - ``include_default=True/False``：供蒸馏等显式开关场景覆盖是否合并 ``default``；
    - 排序保证：**本组（``pid``）条目在前，继承自 ``default`` 且未被本组覆写的条目在后**，
      确保 ``select_for_batch``（上限 8）与 ``build_fixed_style_prefix``（上限 12）
      不会让通用默认挤掉本组规则。
    """
    target_pid = _clip(pid, 40) or "default"
    if include_default is None:
        scopes = profiles_in_scope(store, target_pid)
    else:
        scopes = (
            {target_pid}
            if target_pid == "default"
            else ({target_pid, "default"} if include_default else {target_pid})
        )
    all_prefs = store.get("term_prefs") or []
    seen_jp: set[str] = set()
    resolved: list[dict] = []
    for row in all_prefs:
        if row.get("profile") != target_pid:
            continue
        key = fold(row.get("jp"))
        if not key or key in seen_jp:
            continue
        seen_jp.add(key)
        resolved.append(row)
    if "default" in scopes and target_pid != "default":
        for row in all_prefs:
            if row.get("profile") != "default":
                continue
            key = fold(row.get("jp"))
            if not key or key in seen_jp:
                continue
            seen_jp.add(key)
            resolved.append(row)
    return resolved


def _profiles_for(store: dict, pid: str) -> set[str]:
    """旧名字（保留：`select_for_batch` / `build_fixed_style_prefix` 在用）。"""
    return profiles_in_scope(store, pid)


def empty_store() -> dict:
    return {
        "version": STYLE_VERSION,
        "active_profile": "default",
        "profiles": [_default_profile()],
        "examples": [],
        "term_prefs": [],
        "film_metrics": [],
    }


# --------------------------------------------------------------------------- 文件


def _read_payload(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return empty_store()
    except (OSError, ValueError) as exc:
        log.warning("翻译风格库损坏，按空库处理：%s（%s）", path, exc)
        return empty_store()
    if not isinstance(data, dict):
        log.warning("翻译风格库结构不是对象，按空库处理：%s", path)
        return empty_store()
    return sanitize_store(data)


def sanitize_store(data: dict) -> dict:
    """收敛成稳定形状：补默认、去重、裁字段、保证 `default` 分组存在。"""
    store = empty_store()
    profiles: list[dict] = []
    seen_profiles: set[str] = set()
    for item in data.get("profiles") or []:
        if not isinstance(item, dict):
            continue
        pid = _clip(item.get("id"), 40) or "default"
        if pid in seen_profiles:
            continue
        seen_profiles.add(pid)
        profiles.append(
            {
                "id": pid,
                "name": _clip(item.get("name"), MAX_NAME) or pid,
                "description": _clip(item.get("description"), 200),
                "max_inject": max(1, min(30, int(item.get("max_inject") or DEFAULT_MAX_TOTAL))),
                "max_pinned": max(0, min(10, int(item.get("max_pinned") or DEFAULT_MAX_PINNED))),
                # 2026-12-13（S-B5）：自定义分组默认**不再继承 default**。旧实现
                # 写死 `row["profile"] in {pid, "default"}`，于是 default 里混进
                # 露骨实拍台词后，新建「ASMR 舔耳」分组也甩不掉它（实测串味）。
                # `default` 自己恒为 True（它的"继承"就是它本身）。
                "inherit_default": pid == "default" or bool(item.get("inherit_default")),
                "banned_zh": _clean_banned_zh(item.get("banned_zh")),
                "forbid_mid_ellipsis": bool(item.get("forbid_mid_ellipsis", False)),
            }
        )
        if len(profiles) >= MAX_PROFILES:
            break
    if not any(item["id"] == "default" for item in profiles):
        profiles.insert(0, _default_profile())
    store["profiles"] = profiles
    known = {item["id"] for item in profiles}
    active = _clip(data.get("active_profile"), 40) or "default"
    store["active_profile"] = active if active in known else "default"

    examples: list[dict] = []
    seen_ids: set[str] = set()
    #: 2026-12-14（T2）：去重键必须带 `profile`。旧实现只按 `(jp, good_zh)` 去重，
    #: 于是「在新建分组里收录与 default 相同的一句」会在写盘时被静默吞掉——
    #: 用户看到「已收录 1 条」但列表里没有，换个分组却又看见了那条 default 的。
    seen_pairs: set[tuple[str, str, str]] = set()
    for raw in data.get("examples") or []:
        item = StyleExample.from_mapping(raw if isinstance(raw, dict) else {})
        if not item.jp or not item.good_zh:
            continue
        # 先收敛分组再算去重键：未知分组会被并进 default，顺序反了会算出两个键。
        if item.profile not in known:
            item.profile = "default"
        pair = (item.profile, fold(item.jp), fold(item.good_zh))
        if pair in seen_pairs:
            continue
        if not item.id or item.id in seen_ids:
            item.id = _new_id("sty", f"{item.jp}|{item.good_zh}", seen_ids)
        seen_ids.add(item.id)
        seen_pairs.add(pair)
        now = time.time()
        item.created_at = item.created_at or now
        item.updated_at = item.updated_at or now
        examples.append(item.to_dict())
        if len(examples) >= MAX_EXAMPLES:
            break
    store["examples"] = examples

    prefs: list[dict] = []
    seen_pref: set[tuple[str, str, str]] = set()
    for raw in data.get("term_prefs") or []:
        if not isinstance(raw, dict):
            continue
        jp = _clip(raw.get("jp"), 80)
        prefer = _clip(raw.get("prefer"), MAX_ZH)
        if not jp or not prefer:
            continue
        pref_profile = _clip(raw.get("profile") or "default", 40) or "default"
        key = (pref_profile, fold(jp), fold(prefer))
        if key in seen_pref:
            continue
        seen_pref.add(key)
        avoid = [
            _clip(item, MAX_ZH) for item in (raw.get("avoid") or []) if _clip(item, MAX_ZH)
        ]
        prefs.append(
            {
                "id": _clip(raw.get("id"), 64) or _new_id("tp", f"{jp}|{prefer}", {p["id"] for p in prefs}),
                "profile": pref_profile,
                "jp": jp,
                "prefer": prefer,
                "avoid": _dedupe(avoid)[:6],
                "updated_at": float(raw.get("updated_at") or time.time()),
            }
        )
        if len(prefs) >= MAX_TERM_PREFS:
            break
    store["term_prefs"] = prefs

    metrics: list[dict] = []
    for raw in data.get("film_metrics") or []:
        if not isinstance(raw, dict):
            continue
        total = max(0, int(raw.get("total_cues") or 0))
        if not total:
            continue
        accepted = max(0, min(total, int(raw.get("ai_accepted_as_is") or 0)))
        edited = max(0, min(total, int(raw.get("human_edited") or (total - accepted))))
        metrics.append(
            {
                "media_key": _clip(raw.get("media_key"), 80),
                "media_name": _clip(raw.get("media_name"), 160),
                "profile": _clip(raw.get("profile") or "default", 40) or "default",
                "total_cues": total,
                "ai_accepted_as_is": accepted,
                "human_edited": edited,
                "pass_rate": round(accepted / total, 4) if total else 0.0,
                "recorded_at": float(raw.get("recorded_at") or time.time()),
            }
        )
        if len(metrics) >= MAX_METRICS:
            break
    store["film_metrics"] = metrics
    return store


def _backup_payload(path: Path) -> None:
    """写盘前滚动备份上一份非空库（0600）；空库不备份，避免挤掉真正有价值的那份。"""
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError):
        return
    if not (isinstance(data, dict) and (data.get("examples") or data.get("term_prefs"))):
        return
    try:
        backup = path.with_name(f"{path.name}.bak")
        write_text_atomic(backup, raw)
        chmod_private(backup)
    except OSError as exc:  # pragma: no cover
        log.warning("翻译风格库备份失败：%s（%s）", path, exc)


def _write_payload(target: Path, payload: dict) -> None:
    """落盘一份已 `sanitize_store` 过的 payload（备份 + 原子写 + 0600）。"""
    _backup_payload(target)
    write_text_atomic(target, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    chmod_private(target)


def save_store(store: dict, path: str | Path | None = None) -> dict:
    target = _target(path)
    with _LOCK:
        payload = sanitize_store(store)
        _write_payload(target, payload)
        return payload


def load_store(path: str | Path | None = None) -> dict:
    target = _target(path)
    with _LOCK:
        return _read_payload(target)


# --------------------------------------------------------------------------- 写操作


def _mutate(
    path: str | Path | None,
    fn,
    *,
    label: str | Callable[[], str] = "",
    record_history: bool = True,
) -> dict:
    """读 → 改 → 落盘；默认给这次写入留一步撤销（2026-12-14 / T5）。

    `label` 可以是**可调用对象**：批量操作的条数要等 `fn` 跑完才知道
    （「批量删除 12 条样本」里的 12）。`record_history=False` 只给自动写入用
    （`bump_used` / `record_film_metrics`）——那种写盘不是用户动作，进撤销栈会
    把「刚删掉一条」挤到很深的层里，用户按 ⌘Z 撤到的是「命中次数 +1」。

    只有**内容真的变了**才压栈：`payload != before` 挡住了「点保存但一个字没改」
    这类空操作，否则撤销栈会被无意义的步数占满。
    """
    target = _target(path)
    with _LOCK:
        store = _read_payload(target)
        before = copy.deepcopy(store) if record_history else None
        fn(store)
        payload = sanitize_store(store)
        if before is not None and payload != before:
            from . import asset_snapshots

            resolved_label = label() if callable(label) else label
            asset_snapshots.capture_before_write("style", target, label=resolved_label)
            _write_payload(target, payload)
            history.push(target, before, resolved_label)
        else:
            _write_payload(target, payload)
        return payload


def upsert_profile(
    raw: dict,
    *,
    activate: bool = False,
    path: str | Path | None = None,
) -> dict:
    pid = _clip(raw.get("id"), 40)
    raw_name = _clip(raw.get("name"), MAX_NAME)
    should_activate = bool(activate or raw.get("activate"))

    def apply(store: dict) -> None:
        profiles = store["profiles"]
        name = raw_name or "未命名分组"
        at = next((i for i, item in enumerate(profiles) if item["id"] == pid), -1) if pid else -1
        if at < 0 and not pid and raw_name:
            # 新建且不带 id：先按名字查重（折叠大小写与空白）再决定是新建还是原地更新。
            # 前端「回车 + 失焦」曾经各发一次 POST，后端不看名字就会建出两个「成人互动」。
            # 幂等复用已有 id 比在数据库里留两条同名分组好得多——后者用户只能手动删。
            folded = fold(raw_name)
            at = next(
                (i for i, item in enumerate(profiles) if fold(item.get("name")) == folded), -1
            )
        payload = {
            "id": pid
            or (
                profiles[at]["id"]
                if at >= 0
                else _new_id("pf", raw_name or str(time.time()), {p["id"] for p in profiles})
            ),
            "name": raw_name or (profiles[at].get("name") if at >= 0 else "") or name,
            "description": (
                profiles[at].get("description", "")
                if (at >= 0 and raw.get("description") is None)
                else _clip(raw.get("description"), 200)
            ),
            "max_inject": (
                int(profiles[at].get("max_inject") or DEFAULT_MAX_TOTAL)
                if (at >= 0 and raw.get("max_inject") is None)
                else max(1, min(30, int(raw.get("max_inject") or DEFAULT_MAX_TOTAL)))
            ),
            "max_pinned": (
                int(profiles[at].get("max_pinned") if profiles[at].get("max_pinned") is not None else DEFAULT_MAX_PINNED)
                if (at >= 0 and raw.get("max_pinned") is None)
                else max(0, min(10, int(raw.get("max_pinned") if raw.get("max_pinned") is not None else DEFAULT_MAX_PINNED)))
            ),
            "banned_zh": (
                list(profiles[at].get("banned_zh") or [])
                if (at >= 0 and raw.get("banned_zh") is None)
                else _clean_banned_zh(raw.get("banned_zh"))
            ),
            "forbid_mid_ellipsis": (
                bool(profiles[at].get("forbid_mid_ellipsis", False))
                if (at >= 0 and raw.get("forbid_mid_ellipsis") is None)
                else bool(raw.get("forbid_mid_ellipsis", False))
            ),
            "inherit_default": (
                bool(profiles[at].get("inherit_default", False))
                if (at >= 0 and raw.get("inherit_default") is None)
                else bool(raw.get("inherit_default", False))
            ),
        }
        if at >= 0:
            profiles[at] = {**profiles[at], **payload}
        else:
            profiles.append(payload)
        if should_activate:
            store["active_profile"] = payload["id"]
        if store["active_profile"] not in {p["id"] for p in profiles}:
            store["active_profile"] = "default"

    return _mutate(path, apply, label="保存分组")


def delete_profile(profile_id: str, *, path: str | Path | None = None) -> dict:
    pid = _clip(profile_id, 40)

    def apply(store: dict) -> None:
        if pid in {"", "default"}:
            raise ValueError("默认分组不能删除")
        store["profiles"] = [item for item in store["profiles"] if item["id"] != pid]
        for item in store["examples"]:
            if item["profile"] == pid:
                item["profile"] = "default"
        for item in store["term_prefs"]:
            if item["profile"] == pid:
                item["profile"] = "default"
        if store["active_profile"] == pid:
            store["active_profile"] = "default"

    return _mutate(path, apply, label="删除分组")


def set_active_profile(profile_id: str, *, path: str | Path | None = None) -> dict:
    """切换「当前分组」偏好并落盘；不污染 50 步 ⌘Z 撤销栈。"""
    pid = _clip(profile_id, 40) or "default"

    def apply(store: dict) -> None:
        if pid not in {p["id"] for p in store["profiles"]}:
            raise ValueError(f"没有这个分组：{pid}")
        store["active_profile"] = pid

    return _mutate(path, apply, record_history=False)


def upsert_example_with_item(
    raw: dict, *, path: str | Path | None = None
) -> tuple[dict, dict, str]:
    """收录一条，并**直接返回本次真正落盘的那一行**。

    2026-12-11（W2-1）：旧实现只回整份 store，服务端再用 `next(...)` 按
    `fold(jp) + fold(good_zh)` 反查「刚写进去的是哪条」。反查一旦与写入口径有
    一点偏差（旧版 `fold()` 不折叠连续空白就是这种情况）就返回 `None`，前端
    收到 `example: null` 后静默失败。这里把「写进去的到底是哪条」变成返回值，
    反查逻辑整条删掉。

    返回 ``(store, saved, action)``，`action` 是 ``"created" | "updated"``——
    前端据此提示「已收录 1 条」还是「已更新已有样本」，不再有静默分支。
    """
    outcome: dict[str, Any] = {"saved": {}, "action": "created"}

    def apply(store: dict) -> None:
        item = StyleExample.from_mapping(raw)
        if not item.jp or not item.good_zh:
            raise ValueError("原文与理想译文都不能为空")
        if item.profile not in {p["id"] for p in store["profiles"]}:
            item.profile = "default"
        at = next(
            (i for i, row in enumerate(store["examples"]) if item.id and row["id"] == item.id),
            -1,
        )
        if at < 0:
            at = next(
                (
                    i
                    for i, row in enumerate(store["examples"])
                    if row["profile"] == item.profile
                    and fold(row["jp"]) == fold(item.jp)
                    and fold(row["good_zh"]) == fold(item.good_zh)
                ),
                -1,
            )
        now = time.time()
        if at >= 0:
            previous = store["examples"][at]
            item.id = previous["id"]
            item.created_at = previous.get("created_at") or now
            item.used_count = max(item.used_count, int(previous.get("used_count") or 0))
            item.updated_at = now
            store["examples"][at] = item.to_dict()
            outcome["action"] = "updated"
        else:
            item.id = item.id or _new_id(
                "sty", f"{item.jp}|{item.good_zh}", {row["id"] for row in store["examples"]}
            )
            item.created_at = item.created_at or now
            item.updated_at = now
            store["examples"].append(item.to_dict())
            outcome["action"] = "created"
        outcome["saved"] = store["examples"][at if at >= 0 else -1]

    store = _mutate(
        path,
        apply,
        label=lambda: "更新风格样本" if outcome["action"] == "updated" else "收录风格样本",
    )
    saved = outcome["saved"]
    saved_id = saved.get("id")
    actual = next((row for row in store["examples"] if row["id"] == saved_id), None)
    if actual is None:
        key = (
            saved.get("profile", "default"),
            fold(saved.get("jp", "")),
            fold(saved.get("good_zh", "")),
        )
        actual = next(
            (
                row
                for row in store["examples"]
                if (
                    row.get("profile", "default"),
                    fold(row.get("jp", "")),
                    fold(row.get("good_zh", "")),
                )
                == key
            ),
            saved,
        )
    return store, actual, outcome["action"]


def upsert_example(raw: dict, *, path: str | Path | None = None) -> dict:
    """收录一条，返回整份 store（旧签名，CLI / 单测仍在用）。"""
    store, _saved, _action = upsert_example_with_item(raw, path=path)
    return store


def bump_used(example_ids: Iterable[str], *, path: str | Path | None = None) -> int:
    """给「真正被注入到翻译请求里」的样本 `used_count += 1`。

    2026-12-11（W2-2）：看板上的「命中次数」此前恒为 0——`used_count` 只在
    `upsert` 时被继承，没有任何地方推进。口径严格分开：

    - 真正发出翻译请求（`ai_translate.run_translate` 校验通过）→ 推进；
    - `preview-match`（只是预览这次会带哪几条）→ 不推进。
    """
    wanted = {_clip(item, 64) for item in (example_ids or ()) if _clip(item, 64)}
    if not wanted:
        return 0
    hits: dict[str, int] = {"n": 0}

    def apply(store: dict) -> None:
        for row in store["examples"]:
            if row["id"] in wanted:
                row["used_count"] = int(row.get("used_count") or 0) + 1
                hits["n"] += 1

    # 自动写入（翻译真正发出去时才推进）：不进撤销栈，否则 ⌘Z 撤到「命中次数 +1」。
    _mutate(path, apply, record_history=False)
    return hits["n"]


def delete_example(example_id: str, *, path: str | Path | None = None) -> dict:
    eid = _clip(example_id, 64)
    return _mutate(
        path,
        lambda store: store.__setitem__(
            "examples", [row for row in store["examples"] if row["id"] != eid]
        ),
        label="删除 1 条样本",
    )


def set_example_pinned(
    example_id: str, pinned: bool, *, path: str | Path | None = None
) -> dict:
    eid = _clip(example_id, 64)

    def apply(store: dict) -> None:
        for row in store["examples"]:
            if row["id"] == eid:
                row["pinned"] = bool(pinned)
                row["updated_at"] = time.time()

    return _mutate(path, apply, label="置顶样本" if pinned else "取消置顶")


def upsert_term_pref_with_item(
    raw: dict, *, path: str | Path | None = None
) -> tuple[dict, dict]:
    """保存一条词偏好，并直接返回本次落盘的那一行。"""
    outcome: dict[str, Any] = {"saved": {}}

    def apply(store: dict) -> None:
        jp = _clip(raw.get("jp"), 80)
        prefer = _clip(raw.get("prefer"), MAX_ZH)
        if not jp or not prefer:
            raise ValueError("词与偏好译法都不能为空")
        profile = _clip(raw.get("profile") or "default", 40) or "default"
        if profile not in {p["id"] for p in store["profiles"]}:
            profile = "default"
        avoid = [
            _clip(item, MAX_ZH) for item in (raw.get("avoid") or []) if _clip(item, MAX_ZH)
        ]
        raw_id = _clip(raw.get("id"), 64)
        at = next(
            (i for i, row in enumerate(store["term_prefs"]) if raw_id and row["id"] == raw_id),
            -1,
        )
        matched_by_id = at >= 0
        if matched_by_id:
            prev = store["term_prefs"][at]
            if prev.get("profile") != profile or fold(prev.get("jp")) != fold(jp):
                conflict = next(
                    (
                        row
                        for i, row in enumerate(store["term_prefs"])
                        if i != at and row["profile"] == profile and fold(row["jp"]) == fold(jp)
                    ),
                    None,
                )
                if conflict is not None:
                    raise ValueError(f"当前分组已存在「{jp}」的术语规则")
        if at < 0:
            at = next(
                (
                    i
                    for i, row in enumerate(store["term_prefs"])
                    if row["profile"] == profile and fold(row["jp"]) == fold(jp)
                ),
                -1,
            )
        payload = {
            "profile": profile,
            "jp": jp,
            "prefer": prefer,
            "avoid": _dedupe(avoid)[:6],
            "updated_at": time.time(),
        }
        if at >= 0:
            store["term_prefs"][at] = {**store["term_prefs"][at], **payload}
            outcome["saved"] = store["term_prefs"][at]
        else:
            payload["id"] = raw_id or _new_id(
                "tp", f"{jp}|{prefer}", {row["id"] for row in store["term_prefs"]}
            )
            store["term_prefs"].append(payload)
            outcome["saved"] = store["term_prefs"][-1]

    store = _mutate(path, apply, label="保存词偏好")
    saved = outcome["saved"]
    saved_id = saved.get("id")
    actual = next((row for row in store["term_prefs"] if row["id"] == saved_id), None)
    if actual is None:
        actual = next(
            (
                row
                for row in store["term_prefs"]
                if row.get("profile") == saved.get("profile")
                and fold(row.get("jp", "")) == fold(saved.get("jp", ""))
            ),
            saved,
        )
    return store, actual


def upsert_term_pref(raw: dict, *, path: str | Path | None = None) -> dict:
    store, _ = upsert_term_pref_with_item(raw, path=path)
    return store


def upsert_term_prefs_batch(
    rows: Iterable[dict],
    *,
    profile: str = "",
    path: str | Path | None = None,
) -> tuple[dict, list[dict], int]:
    """原子批量保存术语偏好（整批仅占 1 步撤销历史）。"""
    valid_rows: list[dict] = []
    pre_skipped = 0
    for raw in rows:
        if not isinstance(raw, dict):
            pre_skipped += 1
            continue
        if not _clip(raw.get("jp"), 80) or not _clip(raw.get("prefer"), MAX_ZH):
            pre_skipped += 1
            continue
        valid_rows.append(raw)
    if not valid_rows:
        raise ValueError("至少需要一条有效的术语偏好（jp 与 prefer 均不能为空）")

    outcome: dict[str, Any] = {"saved": [], "skipped": pre_skipped}

    def apply(store: dict) -> None:
        valid_profiles = {p["id"] for p in store["profiles"]}
        saved_by_id: dict[str, dict] = {}
        extra_skipped = 0
        now = time.time()
        for raw in valid_rows:
            jp = _clip(raw.get("jp"), 80)
            prefer = _clip(raw.get("prefer"), MAX_ZH)
            row_profile = _clip(raw.get("profile") or profile or "default", 40) or "default"
            if row_profile not in valid_profiles:
                row_profile = "default"
            raw_avoid = raw.get("avoid")
            if isinstance(raw_avoid, str):
                avoid_seq: Iterable[Any] = [raw_avoid]
            elif isinstance(raw_avoid, (list, tuple)):
                avoid_seq = raw_avoid
            else:
                avoid_seq = []
            avoid = [_clip(item, MAX_ZH) for item in avoid_seq if _clip(item, MAX_ZH)]
            raw_id = _clip(raw.get("id"), 64)
            at = next(
                (i for i, row in enumerate(store["term_prefs"]) if raw_id and row["id"] == raw_id),
                -1,
            )
            matched_by_id = at >= 0
            if matched_by_id:
                prev = store["term_prefs"][at]
                if prev.get("profile") != row_profile or fold(prev.get("jp")) != fold(jp):
                    conflict = next(
                        (
                            row
                            for i, row in enumerate(store["term_prefs"])
                            if i != at
                            and row["profile"] == row_profile
                            and fold(row["jp"]) == fold(jp)
                        ),
                        None,
                    )
                    if conflict is not None:
                        raise ValueError(f"当前分组已存在「{jp}」的术语规则")
            if at < 0:
                at = next(
                    (
                        i
                        for i, row in enumerate(store["term_prefs"])
                        if row["profile"] == row_profile and fold(row["jp"]) == fold(jp)
                    ),
                    -1,
                )
            payload = {
                "profile": row_profile,
                "jp": jp,
                "prefer": prefer,
                "avoid": _dedupe(avoid)[:6],
                "updated_at": now,
            }
            if at >= 0:
                store["term_prefs"][at] = {**store["term_prefs"][at], **payload}
                saved_row = store["term_prefs"][at]
                saved_by_id[saved_row["id"]] = saved_row
            else:
                if len(store["term_prefs"]) >= MAX_TERM_PREFS:
                    extra_skipped += 1
                    continue
                payload["id"] = raw_id or _new_id(
                    "tp", f"{jp}|{prefer}", {row["id"] for row in store["term_prefs"]}
                )
                store["term_prefs"].append(payload)
                saved_row = store["term_prefs"][-1]
                saved_by_id[saved_row["id"]] = saved_row
        outcome["saved"] = list(saved_by_id.values())
        outcome["skipped"] = pre_skipped + extra_skipped

    store = _mutate(path, apply, label=lambda: f"批量保存词偏好（{len(outcome['saved'])} 条）")
    return store, outcome["saved"], outcome["skipped"]


def patch_example(
    example_id: str,
    patch: dict,
    *,
    path: str | Path | None = None,
) -> tuple[dict, dict]:
    """原地局部更新单条风格样本；找不到抛 KeyError，校验或去重冲突抛 ValueError。"""
    eid = _clip(example_id, 64)
    allowed = {"profile", "jp", "bad_zh", "good_zh", "reason", "terms", "source", "pinned"}
    outcome: dict[str, Any] = {"updated": {}}

    def apply(store: dict) -> None:
        at = next((i for i, row in enumerate(store["examples"]) if row["id"] == eid), -1)
        if at < 0:
            raise KeyError(eid)
        current = dict(store["examples"][at])
        for key in allowed:
            if key in patch:
                current[key] = patch[key]
        if "profile" in patch:
            target_profile = _clip(patch.get("profile") or "default", 40) or "default"
            if target_profile not in {p["id"] for p in store["profiles"]}:
                raise ValueError(f"未找到风格分组：{patch.get('profile')}")
            current["profile"] = target_profile
        item = StyleExample.from_mapping(current)
        if not item.jp or not item.good_zh:
            raise ValueError("原文与理想译文都不能为空")
        key = (item.profile, fold(item.jp), fold(item.good_zh))
        conflict = next(
            (
                row
                for row in store["examples"]
                if row["id"] != eid
                and (row.get("profile", "default"), fold(row.get("jp", "")), fold(row.get("good_zh", "")))
                == key
            ),
            None,
        )
        if conflict is not None:
            raise ValueError("该分组下已存在相同原文与理想译文的风格样本")
        item.id = eid
        item.created_at = store["examples"][at].get("created_at") or time.time()
        item.used_count = int(store["examples"][at].get("used_count") or 0)
        item.updated_at = time.time()
        store["examples"][at] = item.to_dict()
        outcome["updated"] = store["examples"][at]

    store = _mutate(path, apply, label="更新风格样本")
    actual = next((row for row in store["examples"] if row["id"] == eid), outcome["updated"])
    return store, actual


def delete_term_pref(pref_id: str, *, path: str | Path | None = None) -> dict:
    pid = _clip(pref_id, 64)
    return _mutate(
        path,
        lambda store: store.__setitem__(
            "term_prefs", [row for row in store["term_prefs"] if row["id"] != pid]
        ),
        label="删除词偏好",
    )


def record_film_metrics(raw: dict, *, path: str | Path | None = None) -> dict:
    """记录/更新一部片的初译通过率（`media_key` 相同就覆盖）。"""

    def apply(store: dict) -> None:
        media_key = _clip(raw.get("media_key"), 80)
        total = max(0, int(raw.get("total_cues") or 0))
        if not media_key or not total:
            raise ValueError("media_key 与 total_cues 都不能为空")
        accepted = max(0, min(total, int(raw.get("ai_accepted_as_is") or 0)))
        payload = {
            "media_key": media_key,
            "media_name": _clip(raw.get("media_name"), 160),
            "profile": _clip(raw.get("profile") or "default", 40) or "default",
            "total_cues": total,
            "ai_accepted_as_is": accepted,
            "human_edited": max(0, min(total, total - accepted)),
            "pass_rate": round(accepted / total, 4),
            "recorded_at": float(raw.get("recorded_at") or time.time()),
        }
        at = next(
            (i for i, row in enumerate(store["film_metrics"]) if row["media_key"] == media_key),
            -1,
        )
        if at >= 0:
            store["film_metrics"][at] = payload
        else:
            store["film_metrics"].append(payload)

    # 通过率是自动采集的指标（导出 / 切片 / 打开风格库页都会写），不进撤销栈。
    return _mutate(path, apply, record_history=False)


# --------------------------------------------------------------------------- 批量操作


def _wanted_ids(ids: Iterable[str]) -> set[str]:
    return {_clip(item, 64) for item in (ids or ()) if _clip(item, 64)}


def delete_examples(ids: Iterable[str], *, path: str | Path | None = None) -> dict:
    """批量删除：**一次写盘 = 一步撤销**（逐条 `delete_example` 会留下 N 步）。"""
    wanted = _wanted_ids(ids)

    def apply(store: dict) -> None:
        store["examples"] = [row for row in store["examples"] if row["id"] not in wanted]

    return _mutate(path, apply, label=f"批量删除 {len(wanted)} 条样本")


def set_examples_pinned(
    ids: Iterable[str], pinned: bool, *, path: str | Path | None = None
) -> dict:
    """批量置顶 / 取消置顶（同样一次写盘）。"""
    wanted = _wanted_ids(ids)

    def apply(store: dict) -> None:
        now = time.time()
        for row in store["examples"]:
            if row["id"] in wanted and bool(row["pinned"]) != bool(pinned):
                row["pinned"] = bool(pinned)
                row["updated_at"] = now

    return _mutate(
        path, apply, label=("批量置顶 " if pinned else "批量取消置顶 ") + f"{len(wanted)} 条"
    )


def move_examples_with_stats(
    ids: Iterable[str], profile: str, *, path: str | Path | None = None
) -> tuple[dict, int, int]:
    """批量移到另一个分组；返回 `(store, moved, skipped)`。

    - 原分组不再保留被选中的条目（包括目标已有同内容而被去重的那部分）；
    - 目标分组已有相同 `(jp, good_zh)` 时从原分组移除但不重复写入，计入 `skipped`；
    - 整次操作一次写盘 = 一步撤销。
    """
    target = _clip(profile, 40) or "default"
    wanted = _wanted_ids(ids)
    stats = {"moved": 0, "skipped": 0}

    def apply(store: dict) -> None:
        now = time.time()
        target_pairs = {
            (fold(row["jp"]), fold(row["good_zh"]))
            for row in store["examples"]
            if row["profile"] == target
        }
        kept: list[dict] = []
        for row in store["examples"]:
            if row["id"] in wanted and row["profile"] != target:
                pair = (fold(row["jp"]), fold(row["good_zh"]))
                if pair in target_pairs:
                    stats["skipped"] += 1
                    continue
                row["profile"] = target
                row["updated_at"] = now
                target_pairs.add(pair)
                stats["moved"] += 1
            kept.append(row)
        store["examples"] = kept

    store = _mutate(path, apply, label=lambda: f"批量移入分组（{stats['moved']} 条）")
    return store, stats["moved"], stats["skipped"]


def move_examples(
    ids: Iterable[str], profile: str, *, path: str | Path | None = None
) -> tuple[dict, int]:
    """批量移到另一个分组；返回 `(store, 真正移动的条数)`。

    2026-12-14（T4）：从路由里的 `style_store._mutate(None, apply)` 搬进来——
    跨模块调私有函数既绕过了 label，也拿不到「这一步撤销叫什么」。
    """
    store, moved, _skipped = move_examples_with_stats(ids, profile, path=path)
    return store, moved


def copy_examples(
    ids: Iterable[str], profile: str, *, path: str | Path | None = None
) -> tuple[dict, int, int]:
    """批量复制到另一个分组（原分组原样保留）；返回 `(store, copied, skipped)`。"""
    target = _clip(profile, 40) or "default"
    wanted = _wanted_ids(ids)
    stats = {"copied": 0, "skipped": 0}

    def apply(store: dict) -> None:
        now = time.time()
        target_pairs = {
            (fold(row["jp"]), fold(row["good_zh"]))
            for row in store["examples"]
            if row["profile"] == target
        }
        seen_ids = {row["id"] for row in store["examples"]}
        snapshot = list(store["examples"])
        for row in snapshot:
            if row["id"] not in wanted or row["profile"] == target:
                continue
            if len(store["examples"]) >= MAX_EXAMPLES:
                break
            pair = (fold(row["jp"]), fold(row["good_zh"]))
            if pair in target_pairs:
                stats["skipped"] += 1
                continue
            cloned = copy.deepcopy(row)
            cloned["id"] = _new_id(
                "sty", f"{target}|{row['jp']}|{row['good_zh']}", seen_ids
            )
            cloned["profile"] = target
            cloned["used_count"] = 0
            cloned["created_at"] = now
            cloned["updated_at"] = now
            store["examples"].append(cloned)
            seen_ids.add(cloned["id"])
            target_pairs.add(pair)
            stats["copied"] += 1

    store = _mutate(path, apply, label=lambda: f"批量复制到分组（{stats['copied']} 条）")
    return store, stats["copied"], stats["skipped"]


def move_items_with_stats(
    ids: Iterable[str], profile: str, *, path: str | Path | None = None
) -> tuple[dict, dict]:
    """同时批量移动风格样本（`sty_*`）与术语偏好（`tp_*`）到目标分组；单次写盘 = 1 步撤销。"""
    target = _clip(profile, 40) or "default"
    wanted = _wanted_ids(ids)
    stats = {
        "moved_examples": 0,
        "moved_term_prefs": 0,
        "skipped_examples": 0,
        "skipped_term_prefs": 0,
    }

    def apply(store: dict) -> None:
        now = time.time()
        target_ex_keys = {
            (fold(row["jp"]), fold(row["good_zh"]))
            for row in store["examples"]
            if row["profile"] == target
        }
        kept_ex: list[dict] = []
        for row in store["examples"]:
            if row["id"] in wanted and row["profile"] != target:
                pair = (fold(row["jp"]), fold(row["good_zh"]))
                if pair in target_ex_keys:
                    stats["skipped_examples"] += 1
                    continue
                row["profile"] = target
                row["updated_at"] = now
                target_ex_keys.add(pair)
                stats["moved_examples"] += 1
            kept_ex.append(row)
        store["examples"] = kept_ex

        target_tp_jps = {
            fold(row["jp"])
            for row in store["term_prefs"]
            if row.get("profile") == target
        }
        kept_tp: list[dict] = []
        for row in store["term_prefs"]:
            if row["id"] in wanted and row.get("profile") != target:
                jp_key = fold(row["jp"])
                if jp_key in target_tp_jps:
                    stats["skipped_term_prefs"] += 1
                    continue
                row["profile"] = target
                row["updated_at"] = now
                target_tp_jps.add(jp_key)
                stats["moved_term_prefs"] += 1
            kept_tp.append(row)
        store["term_prefs"] = kept_tp

    def _label() -> str:
        mex, mtp = stats["moved_examples"], stats["moved_term_prefs"]
        if mex and mtp:
            return f"批量移入分组（{mex} 条样本 / {mtp} 条词偏好）"
        if mtp and not mex:
            return f"批量移入术语偏好（{mtp} 条）"
        return f"批量移入分组（{mex} 条）"

    store = _mutate(path, apply, label=_label)
    return store, {
        "moved": stats["moved_examples"] + stats["moved_term_prefs"],
        "skipped": stats["skipped_examples"] + stats["skipped_term_prefs"],
        **stats,
    }


def copy_items_with_stats(
    ids: Iterable[str], profile: str, *, path: str | Path | None = None
) -> tuple[dict, dict]:
    """同时批量复制风格样本（`sty_*`）与术语偏好（`tp_*`）到目标分组；单次写盘 = 1 步撤销。"""
    target = _clip(profile, 40) or "default"
    wanted = _wanted_ids(ids)
    stats = {
        "copied_examples": 0,
        "copied_term_prefs": 0,
        "skipped_examples": 0,
        "skipped_term_prefs": 0,
    }

    def apply(store: dict) -> None:
        now = time.time()
        target_ex_keys = {
            (fold(row["jp"]), fold(row["good_zh"]))
            for row in store["examples"]
            if row["profile"] == target
        }
        seen_ex_ids = {row["id"] for row in store["examples"]}
        for row in list(store["examples"]):
            if row["id"] not in wanted or row["profile"] == target:
                continue
            if len(store["examples"]) >= MAX_EXAMPLES:
                break
            pair = (fold(row["jp"]), fold(row["good_zh"]))
            if pair in target_ex_keys:
                stats["skipped_examples"] += 1
                continue
            cloned = copy.deepcopy(row)
            cloned["id"] = _new_id(
                "sty", f"{target}|{row['jp']}|{row['good_zh']}", seen_ex_ids
            )
            cloned["profile"] = target
            cloned["used_count"] = 0
            cloned["created_at"] = now
            cloned["updated_at"] = now
            store["examples"].append(cloned)
            seen_ex_ids.add(cloned["id"])
            target_ex_keys.add(pair)
            stats["copied_examples"] += 1

        target_tp_jps = {
            fold(row["jp"])
            for row in store["term_prefs"]
            if row.get("profile") == target
        }
        seen_tp_ids = {row["id"] for row in store["term_prefs"]}
        for row in list(store["term_prefs"]):
            if row["id"] not in wanted or row.get("profile") == target:
                continue
            if len(store["term_prefs"]) >= MAX_TERM_PREFS:
                break
            jp_key = fold(row["jp"])
            if jp_key in target_tp_jps:
                stats["skipped_term_prefs"] += 1
                continue
            cloned = copy.deepcopy(row)
            cloned["id"] = _new_id(
                "tp", f"{target}|{row['jp']}|{row['prefer']}", seen_tp_ids
            )
            cloned["profile"] = target
            cloned["updated_at"] = now
            store["term_prefs"].append(cloned)
            seen_tp_ids.add(cloned["id"])
            target_tp_jps.add(jp_key)
            stats["copied_term_prefs"] += 1

    def _label() -> str:
        cex, ctp = stats["copied_examples"], stats["copied_term_prefs"]
        if cex and ctp:
            return f"批量复制到分组（{cex} 条样本 / {ctp} 条词偏好）"
        if ctp and not cex:
            return f"批量复制术语偏好（{ctp} 条）"
        return f"批量复制到分组（{cex} 条）"

    store = _mutate(path, apply, label=_label)
    return store, {
        "copied": stats["copied_examples"] + stats["copied_term_prefs"],
        "skipped": stats["skipped_examples"] + stats["skipped_term_prefs"],
        **stats,
    }


# --------------------------------------------------------------------------- 撤销 / 重做


def history_state(path: str | Path | None = None) -> dict:
    """`{can_undo, can_redo, undo_label, redo_label}`（空栈时 label 为空串）。"""
    return history.state(_target(path))


def _restore(path: str | Path | None, snapshot: dict) -> dict:
    """把一份历史快照写回磁盘，并返回落盘后的 store（再 sanitize 一次，防老格式）。"""
    target = _target(path)
    payload = sanitize_store(copy.deepcopy(snapshot))
    _write_payload(target, payload)
    return payload


def undo_store(path: str | Path | None = None) -> dict | None:
    """撤销一步；空栈返回 None。返回 `{store, label, history}`。"""
    target = _target(path)
    with _LOCK:
        current = _read_payload(target)
        popped = history.undo(target, current)
        if popped is None:
            return None
        snapshot, label = popped
        payload = _restore(target, snapshot)
        return {"store": payload, "label": label, "history": history.state(target)}


def redo_store(path: str | Path | None = None) -> dict | None:
    """重做一步；空栈返回 None。返回 `{store, label, history}`。"""
    target = _target(path)
    with _LOCK:
        current = _read_payload(target)
        popped = history.redo(target, current)
        if popped is None:
            return None
        snapshot, label = popped
        payload = _restore(target, snapshot)
        return {"store": payload, "label": label, "history": history.state(target)}


# --------------------------------------------------------------------------- 批量文本解析


#: 代码围栏（外部 AI 交回的 Markdown 里必然有）：整行跳过，不能当成样本。
_FENCE = re.compile(r"^\s*(```|~~~)")
#: Markdown 表格分隔行（`| --- | :---: |`）与 setext 下划线：都不是样本。
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
#: 序号 / 列表前缀：`1. ` `1、` `(1)` `- ` `・` `①`。
_LIST_PREFIX = re.compile(r"^\s*(?:[-*・•]\s+|\d+\s*[.)、．]\s*|\(\d+\)\s*|[①-⑳]\s*)")
#: 表头词后面的括注：`原文（日文）` → `原文`。
_BRACKETED = re.compile(r"[（(][^）)]*[)）]")
#: 表头行首列（`原文 | AI 初译 | 我的理想译文`）——表头不是样本。
_HEADER_FIRST = {
    "原文",
    "原句",
    "日文",
    "日文原文",
    "日语原文",
    "日文原句",
    "jp",
    "source",
    "original",
    "japanese",
}


def _strip_table_cell(line: str) -> str:
    """剥掉 Markdown 表格行首尾的 `|` 与两侧空白。"""
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    return text.strip()


def _is_header_row(parts: list[str]) -> bool:
    """`原文 | AI 初译 | 我的理想译文` 这类表头（含英文表头）。

    只认**整格就是表头词**的情形（`原文（日文）` 这类括注先剥掉再比）。
    不能写成「首列含『原文』且后面某列含『译』」——`原文一；错译一；好译一`
    这种正常样本会被误判成表头整行丢掉（2026-12-14 单测逮到）。
    """
    head = _BRACKETED.sub("", fold(parts[0])).strip(" *`_[]:|")
    return head in _HEADER_FIRST


def parse_triplet_text(text: str) -> list[dict]:
    """开箱批量文本：每行 `原文；AI 译文；理想译文`。

    分隔符自动识别全角分号 `；`、半角 `;`、Tab、竖线 `|`（取该行出现次数最多的
    那一个；并列时按这个顺序优先）。只有两列时 `bad_zh` 留空。空行与 `#` 注释跳过。

    2026-12-14（T3）：外部 AI 交回来的是 **Markdown**，不是干净的三列文本。
    这里主动剥掉代码围栏行、表格分隔行、表头行、首尾 `|` 与 `1.` / `- ` 这类
    序号前缀——用户「复制外部 AI 的整理结果 → 粘贴导入」不该先手工洗一遍。
    与 `formatStyleExamplesForCopy()`（前端 `lib/styleList.ts`）严格互逆：
    那边输出 `原文；AI 初译；我的理想译文`，这边一定能原样解析回来。
    """
    rows: list[dict] = []
    seps = ("；", ";", "\t", "|")
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or _FENCE.match(line):
            continue
        if _TABLE_SEP.match(line):
            continue
        # 先剥表格竖线再剥序号（`- | a | b |` 两种顺序都要认），最后再剥一次竖线。
        line = _strip_table_cell(_LIST_PREFIX.sub("", _strip_table_cell(line)))
        if not line:
            continue
        counts = {sep: line.count(sep) for sep in seps}
        sep = max(seps, key=lambda key: (counts[key], -seps.index(key)))
        if counts[sep] <= 0:
            continue
        parts = [seg.strip() for seg in line.split(sep)]
        # 连续分隔符产生的空列只在**两列**语义下有意义（`原文；；理想译文`）；
        # 这里保留空列位置，最后再按长度取前三个非空以外的规则处理。
        if len(parts) < 2:
            continue
        if _is_header_row(parts):
            continue
        if len(parts) == 2 or (len(parts) >= 3 and not parts[1]):
            bad, good = "", parts[-1]
        else:
            bad, good = parts[1], parts[2]
        jp = parts[0]
        if not jp or not good:
            continue
        rows.append({"jp": jp[:MAX_JP], "bad_zh": bad[:MAX_ZH], "good_zh": good[:MAX_ZH]})
    return rows


def import_triplets(
    text: str = "",
    *,
    rows: Iterable[dict] | None = None,
    profile: str = "default",
    path: str | Path | None = None,
) -> dict:
    """批量入库；返回 `{imported, skipped, count}`（同内容重复导入不会变成两条）。"""
    incoming = list(rows or []) if rows is not None else parse_triplet_text(text)
    pid = _clip(profile, 40) or "default"
    added: dict[str, int] = {"n": 0}

    def apply(store: dict) -> None:
        if pid not in {row["id"] for row in store["profiles"]}:
            store["profiles"].append(
                {**_default_profile(), "id": pid, "name": pid or "未命名分组"}
            )
        seen = {
            (row["profile"], fold(row["jp"]), fold(row["good_zh"]))
            for row in store["examples"]
        }
        now = time.time()
        for raw in incoming:
            jp = _clip(raw.get("jp"), MAX_JP)
            good = _clip(raw.get("good_zh"), MAX_ZH)
            if not jp or not good:
                continue
            key = (pid, fold(jp), fold(good))
            if key in seen:
                continue
            seen.add(key)
            example = StyleExample(
                jp=jp,
                bad_zh=_clip(raw.get("bad_zh"), MAX_ZH),
                good_zh=good,
                reason=_clip(raw.get("reason"), MAX_REASON),
                terms=_dedupe(
                    [_clip(item, 40) for item in (raw.get("terms") or []) if _clip(item, 40)]
                )[:MAX_TERMS],
                profile=pid,
                # 2026-12-14（T3）：收割抽屉一次批量入库时要把「出处影片」一起带上，
                # 否则收下来的样本在列表里全是「没有来源」，按影片筛就没得筛了。
                source=_clip(raw.get("source"), MAX_SOURCE),
                created_at=now,
                updated_at=now,
            )
            example.id = _new_id(
                "sty", f"{example.jp}|{example.good_zh}", {row["id"] for row in store["examples"]}
            )
            store["examples"].append(example.to_dict())
            added["n"] += 1
            if len(store["examples"]) >= MAX_EXAMPLES:
                break

    before = len(load_store(path)["examples"])
    store = _mutate(path, apply, label=lambda: f"批量导入风格样本（{added['n']} 条）")
    after = len(store["examples"])
    return {
        "imported": max(0, after - before),
        "skipped": max(0, len(incoming) - (after - before)),
        "count": after,
    }


# --------------------------------------------------------------------------- 候选（AI vs 人工）


def _strip_punct(text: str) -> str:
    return _PUNCT_ONLY.sub("", _norm(text))


def _similarity(left: str, right: str) -> float:
    """粗粒度相似度（字符 2-gram Jaccard；够用来过滤「只改标点」与排序）。"""
    a, b = _strip_punct(left), _strip_punct(right)
    if not a or not b:
        return 0.0
    ga = {a[i : i + 2] for i in range(max(1, len(a) - 1))}
    gb = {b[i : i + 2] for i in range(max(1, len(b) - 1))}
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


def extract_diff_candidates(
    cues: Iterable[Any],
    ai_initial: Iterable[str],
    current_texts: Iterable[str],
    existing_examples: Iterable[dict] = (),
    *,
    ai_initial_bases: Sequence[str] | None = None,
    max_items: int = 0,
) -> dict:
    """找出「AI 初译 vs 人工精修」的差异句，并计算本片初译通过率。

    - 只改标点 / 空格 / 换行的不算（用户没表达新的译法偏好）；
    - 已入库的同一对（原文 + 理想译文）不重复给；
    - 若传入 ``ai_initial_bases`` 且某条的快照非空并与当前原文发生实质变化，
      跳过该句（不计入 ``with_ai`` / ``pass_rate``，并递增 ``skipped_source_changed``）；
    - 结果按「改动幅度 + 可读性」降序，交付核对台的收割抽屉直接用。

    `max_items`：`<= 0`（默认）表示**不截断**——收割抽屉要的是「本片全部差异句」。
    旧默认 60 / 上限 200 会让一部 400 句的片子只收得下前 60 条，用户以为「收割
    完了」，实际漏掉大半（2026-12-14 / T3）。

    返回 ``{candidates, total, with_ai, accepted, edited, skipped_source_changed, pass_rate}``。
    """
    cue_list = list(cues or ())
    ai_list = [str(item or "") for item in (ai_initial or ())]
    ai_bases = (
        [str(item or "") for item in ai_initial_bases]
        if ai_initial_bases is not None
        else None
    )
    current = [str(item or "") for item in (current_texts or ())]
    known = {
        (fold(item.get("jp")), fold(item.get("good_zh")))
        for item in (existing_examples or ())
        if isinstance(item, dict)
    }
    total = len(cue_list)
    with_ai = 0
    accepted = 0
    skipped_source_changed = 0
    candidates: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for index, cue in enumerate(cue_list):
        ai_text = ai_list[index] if index < len(ai_list) else ""
        human = current[index] if index < len(current) else ""
        if not ai_text.strip():
            continue
        jp = str(getattr(cue, "text", "") or "")
        if ai_bases is not None and index < len(ai_bases):
            ai_base = ai_bases[index]
            if ai_base.strip() and ai_base.strip() != jp.strip() and not is_punctuation_only_change(ai_base, jp):
                skipped_source_changed += 1
                continue
        with_ai += 1
        if _strip_punct(ai_text) == _strip_punct(human):
            accepted += 1
            continue
        if not human.strip():
            # 空串不是「我的理想译文」，是「这条没译」。
            continue
        pair = (fold(jp), fold(human))
        if pair in known or pair in seen:
            continue
        seen.add(pair)
        similarity = _similarity(ai_text, human)
        score = round((1.0 - similarity) + min(len(human) / 80.0, 1.0) * 0.15, 4)
        candidates.append(
            {
                "index": index,
                "jp": jp,
                "bad_zh": ai_text,
                "good_zh": human,
                "score": score,
            }
        )
    candidates.sort(key=lambda row: (-row["score"], row["index"]))
    edited = with_ai - accepted
    limit = max(0, int(max_items or 0))
    return {
        "candidates": candidates[:limit] if limit else candidates,
        "total": total,
        "with_ai": with_ai,
        "accepted": accepted,
        "edited": edited,
        "skipped_source_changed": skipped_source_changed,
        "pass_rate": round(accepted / with_ai, 4) if with_ai else 0.0,
    }


# --------------------------------------------------------------------------- 检索与注入


def _content_grams(text: str, size: int) -> set[str]:
    folded = _SPACES.sub("", fold(text))
    if len(folded) < size:
        return set()
    return {folded[i : i + size] for i in range(len(folded) - size + 1)}


def _term_overlap(example: StyleExample, batch_folded: list[str], batch_grams: set[str]) -> tuple[int, int]:
    """返回 `(词锚点命中数, 词根/ngram 重叠分)`。"""
    anchor_hits = 0
    for term in example.terms:
        needle = fold(term)
        if needle and any(needle in text for text in batch_folded):
            anchor_hits += 1
    vocab = set(_KANJI_RUN.findall(example.jp)) | set(_KATAKANA_RUN.findall(example.jp))
    root_hits = sum(1 for token in vocab if fold(token) in " ".join(batch_folded))
    if batch_grams:
        overlap = len(_content_grams(example.jp, 2) & batch_grams)
        overlap += len(_content_grams(example.jp, 3) & batch_grams)
        root_hits += overlap
    return anchor_hits, root_hits


def _score_example(
    example: StyleExample,
    batch_folded: list[str],
    batch_grams: set[str],
) -> float:
    """综合相关分：词锚点 5.0 > 词根/ngram 重叠 3.0/1.5 > 反例丰富度 0.5。"""
    anchors, overlap = _term_overlap(example, batch_folded, batch_grams)
    score = anchors * 5.0 + min(overlap, 40) * 0.15
    if anchors:
        score += 1.5
    if example.bad_zh:
        score += 0.5
    if example.pinned:
        score += 0.2
    return score


def select_for_batch(
    batch_jp: Iterable[str],
    *,
    profile: str = "",
    max_total: int = DEFAULT_MAX_TOTAL,
    max_pinned: int = DEFAULT_MAX_PINNED,
    max_chars: int = DEFAULT_MAX_CHARS,
    path: str | Path | None = None,
) -> dict:
    """按当前批次台词动态召回示范（预算受控）。

    返回 ``{examples, term_prefs, profile, pinned, total, chars, truncated}``。
    `examples` 已经按「黄金置顶在前、其余按相关分」排好；调用方只渲染。
    """
    store = load_store(path)
    pid = _clip(profile, 40) or store.get("active_profile") or "default"
    if pid not in {row["id"] for row in store["profiles"]}:
        pid = "default"
    profile_row = next(
        (row for row in store["profiles"] if row["id"] == pid), store["profiles"][0]
    )
    total_cap = max(1, int(max_total or profile_row.get("max_inject") or DEFAULT_MAX_TOTAL))
    pinned_cap = max(0, min(total_cap, int(max_pinned if max_pinned is not None else profile_row.get("max_pinned") or DEFAULT_MAX_PINNED)))
    char_cap = max(200, int(max_chars or DEFAULT_MAX_CHARS))

    batch = [str(item or "") for item in (batch_jp or ())]
    batch_folded = [fold(item) for item in batch]
    pair_folded = [fold(f"{batch[i]} / {batch[i + 1]}") for i in range(len(batch) - 1)]
    match_folded = batch_folded + pair_folded
    batch_grams: set[str] = set()
    for text in batch:
        batch_grams |= _content_grams(text, 2)
        batch_grams |= _content_grams(text, 3)
    joined = " ".join(batch_folded)

    # S-B5：分组强隔离——默认不继承 `default`，只有显式勾了才并上。
    scopes = _profiles_for(store, pid)
    banned_zh: list[str] = []
    seen_banned: set[str] = set()
    for prof in store["profiles"]:
        if prof["id"] not in scopes:
            continue
        for word in _clean_banned_zh(prof.get("banned_zh")):
            if word not in seen_banned:
                seen_banned.add(word)
                banned_zh.append(word)
                if len(banned_zh) >= 60:
                    break
        if len(banned_zh) >= 60:
            break
    # 词级偏好：命中即进（最省 token，且 100% 精准防踩坑；本组优先覆写通用默认）。
    term_prefs = []
    for row in resolve_scoped_term_prefs(store, pid):
        needle = fold(row["jp"])
        if needle and needle in joined:
            term_prefs.append(row)
            if len(term_prefs) >= 8:
                break

    pool = [
        StyleExample.from_mapping(row)
        for row in store["examples"]
        if row["profile"] in scopes
    ]
    pinned = [item for item in pool if item.pinned][:pinned_cap]
    rest = [item for item in pool if not item.pinned]
    scored = sorted(
        ((_score_example(item, match_folded, batch_grams), item) for item in rest),
        key=lambda pair: -pair[0],
    )

    picked: list[dict] = []
    used_chars = 0
    truncated = False
    for item in pinned:
        cost = len(item.jp) + len(item.bad_zh) + len(item.good_zh) + 24
        if used_chars + cost > char_cap:
            truncated = True
            break
        picked.append(item.to_dict())
        used_chars += cost
    limit = total_cap - len(picked)
    for score, item in scored:
        if limit <= 0:
            truncated = True
            break
        if score <= 0.6 and not picked:
            break
        cost = len(item.jp) + len(item.bad_zh) + len(item.good_zh) + 24
        if used_chars + cost > char_cap:
            truncated = True
            break
        picked.append(item.to_dict())
        used_chars += cost
        limit -= 1
    return {
        "profile": pid,
        "profile_name": str(profile_row.get("name") or pid),
        "examples": picked,
        "term_prefs": term_prefs,
        "banned_zh": banned_zh,
        "pinned": len(pinned),
        "total": len(picked),
        "chars": used_chars,
        "truncated": truncated,
    }


STYLE_BLOCK_TITLE = "【翻译风格校准示例"


def format_style_block(selection: dict, *, title: str = STYLE_BLOCK_TITLE) -> str:
    """给 LLM 的对比示范块；空选择返回空串（调用方不必先判断）。"""
    examples = [row for row in (selection or {}).get("examples") or [] if row.get("jp")]
    prefs = [row for row in (selection or {}).get("term_prefs") or [] if row.get("jp")]
    banned_zh = _clean_banned_zh((selection or {}).get("banned_zh"))
    if not examples and not prefs and not banned_zh:
        return ""
    lines = [
        f"{title}（请严格对齐「✓ 理想」的用词直白度、口语节奏与字数，"
        "避免「✕ 避免」中的翻译腔、委婉或啰嗦写法）】"
    ]
    if banned_zh:
        lines.append("全局禁词（严禁出现）：" + " / ".join(banned_zh))
    if prefs:
        parts = []
        for row in prefs[:8]:
            avoid = [str(item) for item in (row.get("avoid") or []) if str(item)]
            tail = f"（不用：{' / '.join(avoid)}）" if avoid else ""
            parts.append(f"{row.get('jp')} → {row.get('prefer')}{tail}")
        lines.append("词汇偏好：" + "；".join(parts))
    for index, row in enumerate(examples, start=1):
        lines.append(f"{index}. 原文：{row['jp']}")
        if row.get("bad_zh"):
            lines.append(f"   ✕ 避免：{row['bad_zh']}")
        lines.append(f"   ✓ 理想：{row['good_zh']}")
        if row.get("reason"):
            lines.append(f"   备注：{row['reason']}")
        if " / " in str(row.get("jp") or ""):
            lines.append("   [跨行示例：按 / 对应前后两条时间轴，严禁互换语序]")
    return "\n".join(lines)


def active_profile_forbids_mid_ellipsis(
    path: str | Path | None = None,
    *,
    profile: str | None = None,
) -> bool:
    """判定当前活跃（或显式指定）风格档（含作用域继承）是否开启了 ``forbid_mid_ellipsis``。"""
    store = load_store(path)
    if profile is not None:
        raw_profile = str(profile).strip()
        if raw_profile == "" or raw_profile.lower() == "off" or raw_profile == "关闭":
            return False
        pid = raw_profile
    else:
        pid = str(store.get("active_profile") or "default").strip() or "default"
    if pid not in {row["id"] for row in store["profiles"]}:
        pid = "default"
    scopes = profiles_in_scope(store, pid)
    return any(
        bool(prof.get("forbid_mid_ellipsis"))
        for prof in store["profiles"]
        if prof["id"] in scopes
    )


def lint_translation_items(
    items: Iterable[dict],
    *,
    profile: str = "",
    max_cpl: int = DEFAULT_MAX_CPL,
    path: str | Path | None = None,
) -> dict:
    """对翻译提案条目执行零-token 确定性风格质检。"""
    raw_profile = str(profile or "").strip()
    if raw_profile.lower() == "off" or raw_profile == "关闭":
        return {"profile": "", "warning_count": 0, "warnings": [], "counts": {}}
    store = load_store(path)
    if raw_profile in {"", "auto"} or raw_profile.lower() == "auto":
        pid = str(store.get("active_profile") or "default").strip() or "default"
    else:
        pid = _clip(raw_profile, 40) or "default"
    if pid not in {row["id"] for row in store["profiles"]}:
        pid = "default"
    scopes = profiles_in_scope(store, pid)

    banned_zh: list[str] = []
    seen_banned: set[str] = set()
    forbid_mid_ellipsis = False
    for prof in store["profiles"]:
        if prof["id"] not in scopes:
            continue
        if prof.get("forbid_mid_ellipsis"):
            forbid_mid_ellipsis = True
        for word in _clean_banned_zh(prof.get("banned_zh")):
            if word not in seen_banned:
                seen_banned.add(word)
                banned_zh.append(word)

    scoped_prefs = resolve_scoped_term_prefs(store, pid)

    warnings: list[dict] = []
    counts: dict[str, int] = {}

    def _add(idx, kind: str, detail: str, matched: str) -> None:
        warnings.append({"i": idx, "kind": kind, "detail": detail, "matched": matched})
        counts[kind] = counts.get(kind, 0) + 1

    for raw in items or ():
        if not isinstance(raw, dict):
            continue
        idx = raw.get("i")
        before = str(raw.get("before") or "")
        after = str(raw.get("after") or "").strip()
        if not after:
            continue
        for word in banned_zh:
            if word in after:
                _add(idx, "banned_word", f"命中禁词：{word}", word)
        folded_before = fold(before)
        if folded_before:
            for pref in scoped_prefs:
                needle = fold(pref.get("jp"))
                if not needle or needle not in folded_before:
                    continue
                for avoid in pref.get("avoid") or []:
                    av = str(avoid or "").strip()
                    if av and av in after:
                        _add(
                            idx,
                            "term_avoid",
                            f"{pref.get('jp')} 避免用「{av}」（推荐：{pref.get('prefer') or ''}）",
                            av,
                        )
        if forbid_mid_ellipsis:
            trimmed = re.sub(r"(?:……|\.\.\.|…)+\s*$", "", after)
            if "……" in trimmed or "..." in trimmed:
                matched = "……" if "……" in trimmed else "..."
                _add(idx, "mid_ellipsis", "句中出现省略号", matched)
        if max_cpl > 0:
            compact_len = len(re.sub(r"\s+", "", after))
            if compact_len > max_cpl:
                _add(idx, "long_line", f"字数 {compact_len} > {max_cpl}", str(compact_len))

    return {
        "profile": pid,
        "warning_count": len(warnings),
        "warnings": warnings[:50],
        "counts": counts,
    }


def format_preview(selection: dict) -> dict:
    """给「复制前预览」用的紧凑摘要（不含正文）。"""
    examples = selection.get("examples") or []
    return {
        "profile": selection.get("profile", "default"),
        "count": len(examples),
        "pinned": sum(1 for row in examples if row.get("pinned")),
        "dynamic": sum(1 for row in examples if not row.get("pinned")),
        "term_prefs": len(selection.get("term_prefs") or []),
        "chars": selection.get("chars", 0),
        "items": [
            {
                "id": row.get("id", ""),
                "jp": row.get("jp", ""),
                "pinned": bool(row.get("pinned")),
            }
            for row in examples
        ],
    }


# --------------------------------------------------------------------------- 本地短批打包（KV Prefix Cache 友好）


#: 本地模型上下文档位 → 每批动态召回的预算 `(示例条数, 字符上限)`。
#: 用户主力走本机 LM Studio 短批（2048 context），那里塞 12 条示范会挤掉正文。
LOCAL_BATCH_TIERS: tuple[tuple[int, int, int], ...] = (
    (2048, 3, 400),
    (4096, 6, 800),
    (8192, 10, 1400),
)

#: 本地短批 system 尾部固定块的标题（同一份内容字节级不变才能吃上 Prefix Cache）。
LOCAL_STYLE_FIXED_TITLE = "【翻译风格固定约束（全片不变）】"
#: 本地短批 user 消息里动态示例块的标题（每批不同，不能进 system）。
LOCAL_STYLE_DYNAMIC_TITLE = "【本批风格参考（按这几句台词召回）】"


def local_batch_budget(context: int | None) -> tuple[int, int]:
    """按本地模型的实际上下文档位给 `(示例条数, 字符上限)`。

    档位取「不超过实际 context 的最大一档」；比最小档还小时用最小档但把字符
    上限再压一半——宁可少给示范，也不让示范挤掉要翻译的正文。
    """
    ctx = int(context or 0)
    if ctx <= 0:
        return LOCAL_BATCH_TIERS[0][1], LOCAL_BATCH_TIERS[0][2]
    for limit, count, chars in LOCAL_BATCH_TIERS:
        if ctx <= limit:
            return count, chars
    return LOCAL_BATCH_TIERS[-1][1], LOCAL_BATCH_TIERS[-1][2]


def build_fixed_style_prefix(
    profile: str = "",
    *,
    path: str | Path | None = None,
) -> str:
    """全片固定、**字节级不变**的风格前缀（`term_prefs` + 黄金置顶示例）。

    为什么必须固定：LM Studio 的 KV Prefix Cache 只在前缀逐字节相同时命中。
    把动态召回的示例混进来会让每批前缀都不同，缓存全部失效，2048 context 下
    重算一遍 prompt 就是几十秒。所以这里只放「全片不会变」的那部分。

    没有任何内容时返回空串（调用方直接把 system 原样用）。
    """
    store = load_store(path)
    pid = _clip(profile, 40) or store.get("active_profile") or "default"
    if pid not in {row["id"] for row in store["profiles"]}:
        pid = "default"
    prefs = resolve_scoped_term_prefs(store, pid)
    pinned = [
        StyleExample.from_mapping(row)
        for row in store["examples"]
        if row["profile"] in _profiles_for(store, pid) and bool(row.get("pinned"))
    ]
    if not prefs and not pinned:
        return ""
    lines = [LOCAL_STYLE_FIXED_TITLE]
    if prefs:
        parts = []
        for row in prefs[:12]:
            avoid = [str(item) for item in (row.get("avoid") or []) if str(item)]
            tail = f"（不用：{' / '.join(avoid)}）" if avoid else ""
            parts.append(f"{row.get('jp')} → {row.get('prefer')}{tail}")
        lines.append("词汇偏好：" + "；".join(parts))
    for row in pinned[:5]:
        lines.append(f"原文：{row.jp}")
        if row.bad_zh:
            lines.append(f"  ✕ 避免：{row.bad_zh}")
        lines.append(f"  ✓ 理想：{row.good_zh}")
    return "\n".join(lines)


def format_local_dynamic_block(selection: dict) -> str:
    """每批动态召回的小块（只放非置顶示例，置顶已进固定前缀）。

    与 :func:`format_style_block` 的区别：这里**不复述**置顶示例（否则同一份内容
    在 prompt 里出现两次），也不带大标题——本地小上下文里省下的每 20 字都有用。
    """
    examples = [
        row
        for row in (selection or {}).get("examples") or []
        if row.get("jp") and not row.get("pinned")
    ]
    if not examples:
        return ""
    lines = [LOCAL_STYLE_DYNAMIC_TITLE]
    for row in examples:
        lines.append(f"· {row['jp']}")
        if row.get("bad_zh"):
            lines.append(f"  ✕ {row['bad_zh']}")
        lines.append(f"  ✓ {row['good_zh']}")
    return "\n".join(lines)


def local_selection(
    batch_jp: Iterable[str],
    *,
    profile: str = "",
    context: int | None = None,
    path: str | Path | None = None,
) -> dict:
    """本地短批的一次召回：按上下文档位裁剪，且**不再重复**已进固定前缀的置顶示例。"""
    count, chars = local_batch_budget(context)
    selection = select_for_batch(
        batch_jp,
        profile=profile,
        max_total=count,
        max_pinned=0,
        max_chars=chars,
        path=path,
    )
    return selection


# --------------------------------------------------------------------------- 蒸馏


def build_distill_prompt(
    examples: Iterable[dict],
    *,
    base_prompt: str = "",
    profile_name: str = "",
    term_prefs: Iterable[dict] = (),
    max_items: int | None = None,
) -> str:
    """生成「风格规则蒸馏」元提示词：打包对比样本，让外部最强模型升级翻译模板。

    `max_items`：`None` 或 `<= 0` 表示**全量打包**（2026-12-14 起默认如此）。

    以前这里硬截断 120 条样本 / 40 条词偏好 / 6000 字符基准模板，而且是静默截断：
    用户看到「已打包」，实际发出去的是一份被砍掉尾巴的提示词——长模板被砍在
    `{{SRT}}` 之前时，外部模型会照着「没有字幕占位符」的模板改写，回写后整条轨就废了。
    宁可提示词长一点，也不能少给一条样本、少给一个占位符。
    """
    limit = 0 if max_items is None else int(max_items)
    rows = [row for row in (examples or ()) if isinstance(row, dict) and row.get("jp")]
    if limit > 0:
        rows = rows[:limit]
    prefs = [row for row in (term_prefs or ()) if isinstance(row, dict) and row.get("jp")]
    has_base = bool(base_prompt.strip())
    lines = [
        "你是翻译风格分析师。下面是我在字幕核对台里积累的「AI 初译 vs 我的精修终稿」对照样本"
        + (f"（风格分组：{profile_name}）。" if profile_name else "。"),
        "",
        "请基于这些对比样本提炼我的翻译风格，并**严格按下面两段的标题原样分段输出**"
        "（我会用脚本按标题截取，标题写错或改名会导致无法自动回写）：",
        "",
        "=== 风格规则摘要 ===",
        "1. 硬性用词对照表：原文词 → 我的固定译法（只收反复出现的，一行一条，形如 `原文 → 译法`）；",
        "2. 3–8 条具体可执行的语感 / 避坑规则：每条都要能直接照着改一句译文，"
        "禁止写「更自然」「更贴切」这类空泛形容词。",
    ]
    if has_base:
        lines += [
            "",
            "=== 新版翻译提示词全文 ===",
            "在下面给的 V1 提示词基础上**有机融入**上面提炼的规则，输出可直接替换 V1 的完整正文。"
            "硬性要求：",
            "- **逐字保留所有 `{{...}}` 占位符**（如 `{{LANG}}` / `{{SRT}}` / `{{RANGE_HINT}}` / "
            "`{{STYLE_EXAMPLES}}`），不许改名、不许删掉、不许换位置到会被漏填的地方；",
            "- 保留 V1 的输出格式约束（只输出译文、条数与序号规则等），不要删掉；",
            "- 这一段只放提示词正文本身，不要加解释、不要加 Markdown 代码围栏以外的多余内容。",
        ]
    else:
        lines += [
            "",
            "=== 新版翻译提示词全文 ===",
            "本次没有提供 V1 模板，请直接输出一段**可追加到现有翻译提示词末尾**的规则正文"
            "（同样只放正文，不要解释）。若其中有需要占位符的地方，请沿用 `{{...}}` 写法并说明用途。",
        ]
    if has_base:
        lines += ["", "【当前的翻译提示词 V1】", base_prompt.strip()]
    if prefs:
        lines += ["", f"【已确认的词偏好（{len(prefs)} 条）】"]
        for row in prefs:
            avoid = " / ".join(str(item) for item in (row.get("avoid") or []) if str(item))
            lines.append(
                f"- {row.get('jp')} → {row.get('prefer')}" + (f"（不用：{avoid}）" if avoid else "")
            )
    lines += ["", f"【对比样本（{len(rows)} 条）】"]
    for index, row in enumerate(rows, start=1):
        lines.append(f"{index}. 原文：{row.get('jp', '')}")
        if row.get("bad_zh"):
            lines.append(f"   AI 初译：{row.get('bad_zh')}")
        lines.append(f"   我的精修：{row.get('good_zh', '')}")
        if row.get("reason"):
            lines.append(f"   备注：{row.get('reason')}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- 导出


def export_payload(store: dict, fmt: str = "json") -> str:
    """导出成 JSON / TSV / Markdown（正文只在磁盘上，接口只回路径与条数）。"""
    fmt = str(fmt or "json").strip().lower()
    examples = store.get("examples") or []
    if fmt == "json":
        return json.dumps(store, ensure_ascii=False, indent=2) + "\n"
    if fmt == "tsv":
        lines = ["原文\tAI 初译\t我的理想译文\t备注\t置顶"]
        for row in examples:
            lines.append(
                "\t".join(
                    [
                        str(row.get("jp") or ""),
                        str(row.get("bad_zh") or ""),
                        str(row.get("good_zh") or ""),
                        str(row.get("reason") or ""),
                        "1" if row.get("pinned") else "",
                    ]
                )
            )
        return "\n".join(lines) + "\n"
    if fmt == "md":
        lines = [
            f"# 翻译风格校准库（{len(examples)} 条）",
            "",
            "| 原文 | AI 初译 | 我的理想译文 | 备注 |",
            "| --- | --- | --- | --- |",
        ]
        for row in examples:
            cells = [
                str(row.get("jp") or ""),
                str(row.get("bad_zh") or ""),
                str(row.get("good_zh") or ""),
                str(row.get("reason") or ""),
            ]
            lines.append("| " + " | ".join(_md_cell(cell) for cell in cells) + " |")
        return "\n".join(lines) + "\n"
    raise ValueError(f"不支持的导出格式：{fmt}")


def _md_cell(value: str) -> str:
    return " ".join(str(value or "").split()).replace("|", "\\|")


__all__ = [
    "DEFAULT_MAX_CPL",
    "STYLE_VERSION",
    "STYLE_BLOCK_TITLE",
    "StyleExample",
    "default_path",
    "empty_store",
    "profiles_in_scope",
    "resolve_scoped_term_prefs",
    "sanitize_store",
    "load_store",
    "save_store",
    "upsert_profile",
    "delete_profile",
    "set_active_profile",
    "upsert_example",
    "upsert_example_with_item",
    "patch_example",
    "bump_used",
    "delete_example",
    "set_example_pinned",
    "upsert_term_pref",
    "upsert_term_pref_with_item",
    "upsert_term_prefs_batch",
    "delete_term_pref",
    "delete_examples",
    "set_examples_pinned",
    "move_examples",
    "move_examples_with_stats",
    "copy_examples",
    "move_items_with_stats",
    "copy_items_with_stats",
    "history_state",
    "undo_store",
    "redo_store",
    "record_film_metrics",
    "parse_triplet_text",
    "import_triplets",
    "extract_diff_candidates",
    "select_for_batch",
    "format_style_block",
    "local_batch_budget",
    "build_fixed_style_prefix",
    "format_local_dynamic_block",
    "local_selection",
    "format_preview",
    "build_distill_prompt",
    "export_payload",
]
