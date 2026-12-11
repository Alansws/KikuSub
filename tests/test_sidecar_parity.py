"""S1 行为锁定：6 份媒体指纹 + 7 条边车路径，重构前后必须**逐字符**相同。

这 6 个域（chapters / glossary / handoff / bookmarks / modes / 第二版稿）都把数据
写在 `{output_dir}/{子目录}/{stem}.{指纹}.{kind}.json`。只要有一处指纹漂移，
同一部片就会在磁盘上分裂成两个边车文件，用户看到的是「我的章节/词表丢了」。

所以先把这个测试跑绿，再搬进 `core/sidecar.py`。空路径 `""` 的语义**三档不同**，
这里逐条钉死（D-1 §7 纠偏 5）：

- `glossary` → `glossary/default.glossary.json`（固定文件名，无指纹）
- `handoff`  → `handoff/media.default.handoff.json`（指纹退化为字面量 `default`）
- 其余 5 条 → `{stem_fallback}.{sha1(路径信息)}.{suffix}`，其中 `""` 会退化成
  「当前工作目录」的 stat（这是既有行为，不是这里引入的）

下面的 `_legacy_*` 是**重构前实现的逐字副本**：它们不 import 被测模块，
只用来当标准答案。改动它们等于改验收标准，必须单独说明理由。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from core import chapters, glossary, handoff, review_bookmark, review_flags, sensitive, sidecar
from server import sessions


# ---------------------------------------------------------------- 旧实现（标准答案）
def _legacy_identity(media_path) -> str:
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


def _legacy_plain(out: Path, media_path, subdir: str, suffix: str) -> Path:
    stem = Path(str(media_path or "")).stem or "media"
    return Path(out) / subdir / f"{stem}.{_legacy_identity(media_path)}.{suffix}"


def _legacy_glossary(out: Path, media_path) -> Path:
    raw = str(media_path or "").strip()
    base = Path(out) / "glossary"
    if not raw:
        return base / "default.glossary.json"
    stem = Path(raw).stem or "media"
    return base / f"{stem}.{_legacy_identity(raw)}.glossary.json"


def _legacy_handoff(out: Path, media_path) -> Path:
    raw = str(media_path or "").strip()
    stem = Path(raw).stem if raw else "media"
    stem = stem or "media"
    key = "default" if not raw else _legacy_identity(raw)
    return Path(out) / "handoff" / f"{stem}.{key}.handoff.json"


def _legacy_alt_cache(out: Path, media_path) -> Path:
    stem = Path(str(media_path or "")).stem or "subtitles"
    return Path(out) / f"{stem}.{_legacy_identity(media_path)}.autosave_draft.alt.json"


# ---------------------------------------------------------------- 样本
@pytest.fixture
def samples(tmp_path: Path) -> dict[str, str]:
    real = tmp_path / "影片 第一话 日本語.mp4"
    real.write_bytes(b"x" * 1024)
    return {
        "existing": str(real),
        "missing": str(tmp_path / "not-there.mp4"),
        "empty": "",
        "spaces_and_cjk": str(tmp_path / "带 空格 与 中文.mkv"),
    }


CASES = [
    ("chapters", lambda out, m: _legacy_plain(out, m, "chapters", "chapters.json"),
     lambda out, m: chapters.store_path(out, m)),
    ("glossary", _legacy_glossary, lambda out, m: glossary.store_path(out, m)),
    ("handoff", _legacy_handoff, lambda out, m: handoff.store_path(out, m)),
    ("review_bookmark", lambda out, m: _legacy_plain(out, m, "bookmarks", "bookmark.json"),
     lambda out, m: review_bookmark.store_path(out, m)),
    ("review_flags", lambda out, m: _legacy_plain(out, m, "bookmarks", "uncertain.json"),
     lambda out, m: review_flags.store_path(out, m)),
    ("sensitive", lambda out, m: _legacy_plain(out, m, "modes", "mode.json"),
     lambda out, m: sensitive.store_path(out, m)),
    ("alt_cache", _legacy_alt_cache, lambda out, m: sessions.alt_cache_path(out, m)),
]


@pytest.mark.parametrize("name,legacy,current", CASES, ids=[c[0] for c in CASES])
def test_sidecar_paths_are_unchanged(name, legacy, current, samples, tmp_path: Path) -> None:
    out = tmp_path / "out"
    for label, media in samples.items():
        expected = str(legacy(out, media))
        actual = str(current(out, media))
        assert actual == expected, f"{name}/{label} 的边车路径变了：{actual} != {expected}"


def test_identity_matches_legacy_for_every_sample(samples) -> None:
    for label, media in samples.items():
        assert sidecar.media_identity(media) == _legacy_identity(media), f"指纹漂移：{label}"


def test_glossary_empty_path_has_no_fingerprint(samples, tmp_path: Path) -> None:
    """词表是「跨片」的：空路径必须落固定文件名，否则每次打开都换个文件。"""
    path = glossary.store_path(tmp_path, "")
    assert path.name == "default.glossary.json"
    assert path.parent.name == "glossary"


def test_handoff_empty_path_uses_default_key(samples, tmp_path: Path) -> None:
    path = handoff.store_path(tmp_path, "")
    assert path.name == "media.default.handoff.json"


def test_plain_domains_empty_path_still_hashes_cwd(samples, tmp_path: Path) -> None:
    """其余域的空路径沿用「按 cwd 取指纹」的既有行为——这里只锁定，不评价。"""
    path = chapters.store_path(tmp_path, "")
    assert path.name == f"media.{_legacy_identity('')}.chapters.json"


def test_alt_cache_sits_at_output_root(samples, tmp_path: Path) -> None:
    """第二版稿没有子目录（它在草稿缓存根上），这一条很容易在收口时被顺手改坏。"""
    path = sessions.alt_cache_path(tmp_path, "/tmp/a.mp4")
    assert path.parent == tmp_path
    assert path.name.endswith(".autosave_draft.alt.json")
