"""四层校验入口的契约守卫（2026-12-11 起，阶段 a / A-2）。

`tools/check/tier.sh` 是「改完跑什么」的唯一入口。它一旦写错，后果不是慢，而是
**悄悄少跑一层**——人看到「✅ L1 通过」就合了。所以这里把三件机械可判的事冻住：

1. **入口不许绕开无窗口铁律**：脚本里不得出现 `npm start`、`KIKUSUB_ALLOW_WINDOW`、
   `rebuild.sh --open`，也不许裸跑 `npx electron .`（截图必须带 `--screenshot`）；
2. **映射表不许指向不存在的测试**：`tools/check/map.tsv` 里每个 pytest 目标都得真在
   `tests/` 下，kind 只能是四种之一，group 必须是已知域——否则 L1 会「跑了个空」还报绿；
3. **域划分必须无遗漏、无重叠**：`tests/test_*.py` 每一个都恰好落在一个域里，
   新增测试文件不会因为没人记得登记而永远不被 L1 选中。
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
TIER = REPO_ROOT / "tools" / "check" / "tier.sh"
MAP = REPO_ROOT / "tools" / "check" / "map.tsv"
GROUPS_PY = REPO_ROOT / "tools" / "check" / "test_groups.py"


def _load_groups():
    spec = importlib.util.spec_from_file_location("_kikusub_test_groups", GROUPS_PY)
    assert spec and spec.loader, f"读不到 {GROUPS_PY}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _map_rows() -> list[tuple[str, str, str]]:
    rows = []
    for line in MAP.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split("\t")
        assert len(parts) == 3, f"map.tsv 列数不对（要 3 列 TAB 分隔）：{line!r}"
        rows.append((parts[0], parts[1], parts[2]))
    return rows


def test_tier_entry_exists_and_executable():
    assert TIER.is_file(), "缺少 tools/check/tier.sh"
    assert TIER.stat().st_mode & 0o111, "tier.sh 不可执行（chmod +x）"


def test_tier_entry_never_opens_a_window():
    text = TIER.read_text(encoding="utf-8")
    # 允许出现在注释里的解释，但禁止作为命令出现：先去掉整行注释再判
    body = "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )
    forbidden = {
        "npm start": "开窗启动（§0.5 只许人自己做）",
        "KIKUSUB_ALLOW_WINDOW": "显式放开窗口",
        "rebuild.sh --open": "装配后打开 .app",
    }
    for needle, why in forbidden.items():
        assert needle not in body, f"tier.sh 出现 `{needle}`：{why}"

    # 裸 npx electron . 不许；带 --screenshot 的取证路径才行（tier.sh 目前完全不自起 Electron）
    for m in re.finditer(r"npx\s+electron\b[^\n]*", body):
        assert "--screenshot" in m.group(0), f"tier.sh 裸跑 electron：{m.group(0)!r}"


def test_map_targets_exist_and_kinds_are_known():
    kinds = {"pytest", "group", "npm", "self", "none"}
    domains = {"core", "server", "cli", "guard"}
    for pattern, kind, payload in _map_rows():
        assert kind in kinds, f"未知 kind `{kind}`（{pattern}）"
        if kind == "pytest":
            for target in payload.split():
                assert (REPO_ROOT / target).is_file(), f"map.tsv 指向不存在的测试：{target}（{pattern}）"
        elif kind == "group":
            assert payload in domains, f"未知域 `{payload}`（{pattern}）"
        elif kind == "npm":
            assert payload.strip(), f"npm 规则没有 script（{pattern}）"


def test_groups_partition_all_test_files():
    mod = _load_groups()
    g = mod.groups()
    seen: dict[str, str] = {}
    for domain, files in g.items():
        assert files, f"域 {domain} 是空的——分组规则写错了"
        for f in files:
            assert f not in seen, f"{f} 同时落在 {seen[f]} 与 {domain}"
            seen[f] = domain

    on_disk = {f"tests/{p.name}" for p in (REPO_ROOT / "tests").glob("test_*.py")}
    assert set(seen) == on_disk, (
        f"域划分没覆盖全部测试文件：缺 {sorted(on_disk - set(seen))}，多 {sorted(set(seen) - on_disk)}"
    )


def test_domain_groups_are_callable_from_cli():
    """tier.sh 靠 CLI 拿域清单，签名变了要立刻发现。"""
    mod = _load_groups()
    for domain in mod.DOMAINS:
        assert mod.main([domain]) == 0
    assert mod.main(["--summary"]) == 0
    assert mod.main(["no-such-domain"]) == 2


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
