"""把 `tests/` 按改动域分组——`tools/check/tier.sh l1` 的域回退就用它。

为什么现算而不是手抄清单：手抄的清单在新增测试文件那天就开始骗人，而「新文件没进域」
的后果是**改动跑不到对应回归**，比跑慢更糟。这里的判据只有两条，都来自代码事实：

- 测试模块 `from server.…` / `import server.…` → `server` 域（跨层，起 FastAPI）；
- 文件名命中 CLI 前缀 → `cli` 域（起子进程跑 `tools/kikusub`）；
- 静态守卫（边界/预算/文档/无窗口…）单独成 `guard` 域，它们对任何改动都该跑，不该混进域里；
- 其余 → `core` 域（纯函数与算法，最快的一档）。

用法：
    python tools/check/test_groups.py core        # 空格分隔的测试文件路径
    python tools/check/test_groups.py --summary   # 各域文件数
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
TESTS = REPO_ROOT / "tests"

# 静态守卫：与改动域无关，任何改动都该跑（tier.sh l0 里单独跑其中 4 个）
GUARD = {
    "test_api_types_fresh.py",
    "test_big_file_budget.py",
    "test_core_boundary.py",
    "test_docs_health.py",
    "test_import_graph.py",
    "test_no_bare_binaries.py",
    "test_no_window_policy.py",
    "test_no_zoom200_policy.py",
    "test_release_contract.py",
    "test_source_not_ignored.py",
    "test_tier_contract.py",
    "test_ui_label_hygiene.py",
}

# CLI 域：文件名前缀（它们会起子进程跑 tools/kikusub，setup 成本最高）
CLI_PREFIX = (
    "test_kikusub_cli",
    "test_cli_v2_iteration",
    "test_handoff",
    "test_phase5_e2e_acceptance",
    "test_phase2_qa_retry_diag",
)

DOMAINS = ("core", "server", "cli", "guard")


def classify(path: Path) -> str:
    if path.name in GUARD:
        return "guard"
    if path.name.startswith(CLI_PREFIX):
        return "cli"
    src = path.read_text(encoding="utf-8", errors="ignore")
    if re.search(r"^\s*(?:from|import)\s+server\b", src, re.M):
        return "server"
    return "core"


def groups() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {d: [] for d in DOMAINS}
    for path in sorted(TESTS.glob("test_*.py")):
        out[classify(path)].append(f"tests/{path.name}")
    return out


def main(argv: list[str]) -> int:
    g = groups()
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    if argv[0] == "--summary":
        total = sum(len(v) for v in g.values())
        for d in DOMAINS:
            print(f"{d:7s} {len(g[d]):3d} 个文件")
        print(f"{'合计':7s} {total:3d} 个文件")
        return 0
    domain = argv[0]
    if domain not in g:
        print(f"未知域：{domain}（{' / '.join(DOMAINS)}）", file=sys.stderr)
        return 2
    print(" ".join(g[domain]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
