"""Python 层单向依赖边界（G1，2026-12-11）。

`tests/test_core_boundary.py` 只证明了「core 能被导入」，它覆盖的是**运行时**的一个点；
这里补的是**静态依赖图**：分层方向、跨路由私有共享、模块级取消事件、内核内部环。

全部用 `ast` 读源码，不 import 被测模块（P2 除外，它在干净子进程里真的导入），
所以 L0 增量在 0.1s 量级（P2 约 2s，与 `core.smoke` 同量级）。

存量违规一律走「冻结白名单」：白名单里的每一条都必须在**当前代码里仍然成立**，
否则 `test_whitelists_are_not_stale` 会红——这样修掉一处就必须同步删一条，
白名单只会变短，不会悄悄变成"历史遗留的垃圾桶"。

规则与纠偏依据见 `KikuSub-D1-模块边界与安全重构体检.md` §2.2.1 与 §7。
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

UI_MODULES = ("gradio", "fastapi", "uvicorn", "starlette", "electron")

# P3：服务层「状态/基础设施」模块，不许反向 import 路由层。
STATE_LAYER = ("sessions", "jobs", "media", "workspace", "config", "deps", "errors", "security")

# ---------------------------------------------------------------- 冻结白名单
# 格式：相对仓库根的路径 → 违规符号名。只许删，不许加；加一条要在这里写清理由。
# 消掉对应工作包后，`test_whitelists_are_not_stale` 会强制你删掉这一行。

# P3：`server/jobs.py` 在 replace_range 分支里读「核对表是否脱离」。
# 由 S3 包把 `is_qa_detached` 下沉到 `core/qa.py` 后清空。
P3_ALLOWED: dict[str, set[str]] = {
    "server/jobs.py": {"is_qa_detached"},
}

# P4：11 个路由从 `routes_cues` / `routes_media` 借私有实现（`_snapshot` 等）。
# 由 S2 包搬进 `server/payloads.py` 后逐条删除。
P4_ALLOWED: dict[str, set[str]] = {
    "server/routes_ai.py": {"_media_stem", "_snapshot"},
    "server/routes_alt_review.py": {"_BILINGUAL_FILE_RE", "_snapshot"},
    "server/routes_audio_clip.py": {"_info_or_400"},
    "server/routes_bookmark.py": {"_snapshot"},
    "server/routes_filler.py": {"_snapshot"},
    "server/routes_media.py": {"_draft_stem", "_load_companion_i18n"},
    "server/routes_proposals.py": {"_media_stem"},
    "server/routes_rescue.py": {"_media_response"},
    "server/routes_reshape.py": {"_media_stem", "_snapshot"},
    "server/routes_session.py": {"_media_stem"},
    "server/routes_structure.py": {"_media_stem", "_snapshot"},
}

# P6：core 里唯一的模块级 `threading.Event`——进程退出信号，不是任务取消事件。
# 模块级 `Lock/RLock` 是合法加载锁/文件锁（实测 18 处），本规则完全放行。
P6_ALLOWED: set[str] = {"core/procutil.py::_SHUTTING_DOWN"}

# P7：core 模块级 import 图实测无环（3 处疑似环都是函数内延迟 import，
# 那是打破重依赖环的既定手法，不算模块级依赖）。留空表是刻意的：
# 真出现环时应当当场改代码，而不是往这里加一行。
P7_ALLOWED: set[tuple[str, ...]] = set()


# ---------------------------------------------------------------- AST 工具
def _rel(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(REPO_ROOT).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _py_files(*dirs: str) -> list[Path]:
    out: list[Path] = []
    for d in dirs:
        out.extend(sorted((REPO_ROOT / d).rglob("*.py")))
    return out


def _resolve_from(importer: str, node: ast.ImportFrom) -> list[str]:
    """把 `from .x import y` 解析成绝对模块名（`core.a` 形式）。"""
    if node.level == 0:
        return [node.module] if node.module else []
    pkg = importer.split(".")[:-1]
    up = node.level - 1
    if up:
        pkg = pkg[:-up] if up <= len(pkg) else []
    base = ".".join(pkg + ([node.module] if node.module else []))
    return [base] if base else []


def _imports(path: Path, *, module_level_only: bool = False) -> list[tuple[int, str, str]]:
    """→ [(行号, 模块名, 符号名)]；符号名 `""` 表示 `import x` / `from x import`。"""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    importer = _module_name(path)
    nodes: list[ast.AST] = list(tree.body) if module_level_only else list(ast.walk(tree))
    out: list[tuple[int, str, str]] = []
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.append((node.lineno, alias.name, ""))
        elif isinstance(node, ast.ImportFrom):
            for base in _resolve_from(importer, node):
                for alias in node.names:
                    out.append((node.lineno, base, alias.name))
    return out


def _module_level_assignments(path: Path) -> list[tuple[int, str, ast.expr]]:
    """模块顶层的 `NAME = value` / `NAME: T = value`。"""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    out: list[tuple[int, str, ast.expr]] = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and node.value is not None:
            for target in node.targets:
                if isinstance(target, ast.Name):
                    out.append((node.lineno, target.id, node.value))
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            if isinstance(node.target, ast.Name):
                out.append((node.lineno, node.target.id, node.value))
    return out


# ---------------------------------------------------------------- P1
def test_p1_core_never_imports_upper_layers() -> None:
    """`core/` 是内核，不许 import 服务层、CLI 与桌面端。零容忍。"""
    bad = [
        f"{_rel(f)}:{ln} -> {mod}.{name}"
        for f in _py_files("core")
        for ln, mod, name in _imports(f)
        if mod.split(".")[0] in {"server", "tools", "desktop"}
    ]
    assert bad == [], "core 反向依赖了上层：\n" + "\n".join(bad)


# ---------------------------------------------------------------- P2
def test_p2_every_core_module_imports_without_ui() -> None:
    """core 的**全部**模块都要能在干净子进程里导入，且不把 UI 依赖带进来。

    老版本只列了 16/98 个模块，剩下 82 个塞进 `import fastapi` 也不会红。
    """
    code = (
        "import importlib, pkgutil, sys\n"
        "import core\n"
        "names = [m.name for m in pkgutil.walk_packages(core.__path__, 'core.')]\n"
        "assert len(names) >= 90, names\n"
        "for name in names:\n"
        "    importlib.import_module(name)\n"
        f"leak = [m for m in {UI_MODULES!r} if m in sys.modules]\n"
        "print(','.join(leak))\n"
        "sys.exit(1 if leak else 0)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, f"core 包泄漏了 UI 依赖：{proc.stdout.strip()}\n{proc.stderr}"


# ---------------------------------------------------------------- P3
def test_p3_state_layer_does_not_import_routes() -> None:
    """`server/{sessions,jobs,media,…}.py` 不许 import `server.routes_*`。"""
    found: dict[str, set[str]] = {}
    for name in STATE_LAYER:
        path = REPO_ROOT / "server" / f"{name}.py"
        if not path.exists():
            continue
        hits = {n for _ln, mod, n in _imports(path) if mod.startswith("server.routes")}
        if hits:
            found[_rel(path)] = hits
    assert found == P3_ALLOWED, (
        "服务层反向依赖路由层（多出来的就是新违规，少了的是修掉了没删白名单）：\n"
        f"  实际 {found}\n  白名单 {P3_ALLOWED}"
    )


# ---------------------------------------------------------------- P4
def test_p4_routes_share_only_through_payloads() -> None:
    """`routes_*.py` 之间只许共享公开符号；私有符号必须走 `server/payloads.py`。"""
    found: dict[str, set[str]] = {}
    for path in _py_files("server"):
        if not path.name.startswith("routes_"):
            continue
        me = _module_name(path)
        hits = {
            name
            for _ln, mod, name in _imports(path)
            if mod.startswith("server.routes") and mod != me and (name.startswith("_") or name == "*")
        }
        if hits:
            found[_rel(path)] = hits
    assert found == P4_ALLOWED, (
        "路由之间借了私有符号（应搬进 server/payloads.py）：\n"
        f"  实际 {found}\n  白名单 {P4_ALLOWED}"
    )


# ---------------------------------------------------------------- P5
def test_p5_cli_is_a_pure_http_client() -> None:
    """`tools/kikusub/` 是对外 CLI，只许走 HTTP，不许 import 内核或服务层。"""
    bad = [
        f"{_rel(f)}:{ln} -> {mod}.{name}"
        for f in _py_files("tools/kikusub")
        for ln, mod, name in _imports(f)
        if mod.split(".")[0] in {"core", "server"}
    ]
    assert bad == [], "CLI 直接 import 了内核/服务层：\n" + "\n".join(bad)


# ---------------------------------------------------------------- P6
def test_p6_no_module_level_cancel_event() -> None:
    """`core/` 里不许出现模块级**任务取消事件**（红线 3）。

    实测：模块级 `Lock/RLock` 有 18 处，都是合法的模型加载锁/文件锁，**放行**；
    唯一允许的模块级 `Event` 是 `procutil._SHUTTING_DOWN`（进程退出信号）。
    真正要禁的是「一个全局 Event 代表某个任务的取消」，那种东西一旦出现，
    取消令牌就再也收不回到发起会话手里。
    """
    bad = {
        f"{_rel(path)}::{name}"
        for path in _py_files("core")
        for _ln, name, value in _module_level_assignments(path)
        if isinstance(value, ast.Call) and ast.unparse(value.func).endswith("Event")
    }
    assert bad == P6_ALLOWED, (
        "core 里出现了新的模块级 Event（取消事件必须收进类里、归属发起会话）：\n"
        f"  实际 {sorted(bad)}\n  白名单 {sorted(P6_ALLOWED)}"
    )


# ---------------------------------------------------------------- P7
def test_p7_core_module_graph_is_acyclic() -> None:
    """`core/` 的**模块级** import 图无环（函数内延迟 import 不算，那是既定手法）。"""
    graph: dict[str, set[str]] = {}
    for path in _py_files("core"):
        me = _module_name(path)
        edges = {
            mod for _ln, mod, _n in _imports(path, module_level_only=True) if mod.startswith("core")
        }
        graph[me] = edges

    cycles: set[tuple[str, ...]] = set()
    done: set[str] = set()
    stack: list[str] = []

    def walk(node: str) -> None:
        if node in stack:
            cycles.add(tuple(sorted(stack[stack.index(node) :])))
            return
        if node in done:
            return
        done.add(node)
        stack.append(node)
        for nxt in sorted(graph.get(node, ())):
            walk(nxt)
        stack.pop()

    for node in sorted(graph):
        walk(node)

    assert cycles == P7_ALLOWED, (
        "core 模块级 import 成环（把其中一条改成函数内延迟 import）：\n"
        + "\n".join("  " + " <-> ".join(c) for c in sorted(cycles))
    )


# ---------------------------------------------------------------- 白名单防腐
def test_whitelists_are_not_stale() -> None:
    """白名单只能变短：每一条都必须在当前代码里仍然成立。

    修掉违规却忘了删白名单时，这条会红——否则白名单会慢慢变成"谁也不敢删"的化石。
    """
    p3_live: dict[str, set[str]] = {}
    for name in STATE_LAYER:
        path = REPO_ROOT / "server" / f"{name}.py"
        if not path.exists():
            continue
        hits = {n for _ln, mod, n in _imports(path) if mod.startswith("server.routes")}
        if hits:
            p3_live[_rel(path)] = hits

    p4_live: dict[str, set[str]] = {}
    for path in _py_files("server"):
        if not path.name.startswith("routes_"):
            continue
        me = _module_name(path)
        hits = {
            n
            for _ln, mod, n in _imports(path)
            if mod.startswith("server.routes") and mod != me and (n.startswith("_") or n == "*")
        }
        if hits:
            p4_live[_rel(path)] = hits

    p6_live = {
        f"{_rel(path)}::{name}"
        for path in _py_files("core")
        for _ln, name, value in _module_level_assignments(path)
        if isinstance(value, ast.Call) and ast.unparse(value.func).endswith("Event")
    }

    stale = []
    for rel, names in P3_ALLOWED.items():
        stale.extend(f"P3 {rel}:{n}" for n in names - p3_live.get(rel, set()))
    for rel, names in P4_ALLOWED.items():
        stale.extend(f"P4 {rel}:{n}" for n in names - p4_live.get(rel, set()))
    stale.extend(f"P6 {item}" for item in P6_ALLOWED - p6_live)

    assert stale == [], (
        "白名单里的这些违规已经不存在了，请从本文件删掉对应行：\n" + "\n".join(stale)
    )
