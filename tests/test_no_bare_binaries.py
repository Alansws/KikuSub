"""外部命令与引擎分派的静态收口（G3 / G4，2026-12-11 阶段 e）。

## 为什么需要

`AGENTS.md` 红线 3 要求「所有外部命令走 `procutil.run_command`；ffmpeg/ffprobe 用
`core.paths.ffmpeg_bin()` / `ffprobe_bin()`，**不许写裸命令名**」，红线 12 要求
「禁止在别处再维护引擎 key 白名单」。这两条以前只靠自觉：

- `test_ffmpeg_paths.py` 测的是 `core.paths` 自己的解析逻辑，**不禁止别处写裸 `"ffmpeg"`**；
- `test_engines_zh.py` 查的是注册表字段，**不拦 `if engine == "qwen": … else: whisper`**
  这种把未知引擎静默当成 Whisper 的分派（2026-11 真踩过）。

这里用 `ast` 把它们变成机械判据，跑在 L0（0.2s 量级，不 import 被测模块）。

## 规则

| 编号 | 判据 | 白名单 |
| --- | --- | --- |
| B1 | `core/` `server/` 里不许出现字符串字面量 `"ffmpeg"` / `"ffprobe"` 作为**命令首项** | `core/paths.py`（解析器本体）、`core/procutil.py`（通用执行器） |
| B2 | `subprocess.run/Popen/call/check_output` 只允许出现在 `core/procutil.py` | `core/proxy.py`、`core/video_export.py`（SPAWN_LOCK 下的流式进度器，procutil 不覆盖流式场景）、`core/smoke.py`（子进程冒烟）、`server/routes_settings.py`（工具版本探测） |
| B3 | 引擎分派不许按引擎字面量分支（`engine_key == "qwen"` 这种 key 白名单） | 4 条冻结存量（见 `ENGINE_LITERAL_ALLOWED`） |

白名单条目必须在当前代码里仍然成立，否则 `test_whitelists_are_not_stale` 会红——
修掉一处就必须同步删一条，白名单只会变短。
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

SCAN_DIRS = ("core", "server")

# B1：允许写裸命令名的地方（解析器本体 + 通用执行器）
BARE_BINARY_ALLOWED = {
    "core/paths.py",
    "core/procutil.py",
}

# B2：允许直接调 subprocess 的地方。每条都在下面注明为什么 procutil 不覆盖它。
SUBPROCESS_ALLOWED = {
    # SPAWN_LOCK 下边跑边发进度的流式压制器：procutil.run_command 是「跑完再返回」，
    # 拿不到逐帧进度；两者共用同一个进程注册表（register_process），守卫仍然有效。
    "core/proxy.py",
    "core/video_export.py",
    # 子进程冒烟：在一个干净的 Python 里 import core 并检查 UI 模块有没有被带进来。
    "core/smoke.py",
    # 工具版本探测：`ffmpeg -version` 的超时 3s 一次性调用。
    "server/routes_settings.py",
    # 通用执行器本体。
    "core/procutil.py",
}

BARE_BINARIES = ("ffmpeg", "ffprobe")

# B3：引擎字面量比较的冻结存量。
#
# 判据是「源码行里同时出现引擎字面量与 `engine*` 标识符」——足够窄，只咬真正的分派点。
# 下面 4 条都在 `family` 已经确定之后做**组内**判断，不是「未知引擎落到 Whisper」那种
# 兜底链（那才是 2026-11 踩过的坑）。每条按「文件 → 该行原文」冻结：代码行一改就会
# 被 `test_whitelists_are_not_stale` 抓出来，逼你确认它还不需要改成本规则之外的写法。
#
# 想加第 5 条之前先问：读 `core/engines.py` 的 `family` / `reviewable` 能不能拿到同样的信息？
ENGINE_LITERAL_ALLOWED: dict[str, set[str]] = {
    "core/pipeline.py": {
        # `TranscribeOptions.is_qwen` —— 一个开关属性的定义处，不是分派表的兜底 else。
        'return self.engine_key == "qwen"',
    },
    "core/report.py": {
        # 已经在 `family == "sherpa"` 分支内，用来选「显示哪个引擎的中文名/标点口径」。
        'if engine_key == "parakeet"',
        'char_unit = "字符" if engine_key == "parakeet" else "字"',
        'if engine_key == "firered"',
    },
}


def _python_files() -> list[Path]:
    out: list[Path] = []
    for name in SCAN_DIRS:
        for path in sorted((REPO_ROOT / name).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            out.append(path)
    return out


def _rel(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def _first_list_element_is_bare_binary(node: ast.AST) -> str | None:
    """命令首项是不是裸 `"ffmpeg"` / `"ffprobe"`。

    `["ffmpeg", "-i", …]` 与 `[exe, …]` 都算「列表首项」；只认**字面量**，
    `ffmpeg_bin()` 的返回值是 Call、不命中。
    """
    if not isinstance(node, ast.List) or not node.elts:
        return None
    first = node.elts[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        if first.value in BARE_BINARIES:
            return first.value
    return None


def test_no_bare_binary_in_command_lists():
    """B1：不许把 `"ffmpeg"` / `"ffprobe"` 字面量当命令首项。"""
    offenders: list[str] = []
    for path in _python_files():
        rel = _rel(path)
        if rel in BARE_BINARY_ALLOWED:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            name = _first_list_element_is_bare_binary(node)
            if name:
                offenders.append(f"{rel}:{node.lineno}  [{name!r}, …]")
    assert offenders == [], (
        "检测到裸命令名（红线 3：必须走 core.paths.ffmpeg_bin() / ffprobe_bin()）：\n"
        + "\n".join(offenders)
    )


def test_subprocess_only_in_allowed_modules():
    """B2：`subprocess.*` 只允许出现在明确白名单的模块里。"""
    offenders: list[str] = []
    for path in _python_files():
        rel = _rel(path)
        if rel in SUBPROCESS_ALLOWED:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute):
                continue
            if not isinstance(node.value, ast.Name) or node.value.id != "subprocess":
                continue
            if node.attr in {"run", "Popen", "call", "check_call", "check_output"}:
                offenders.append(f"{rel}:{node.lineno}  subprocess.{node.attr}")
    assert offenders == [], (
        "新增了直接调 subprocess 的地方。默认应走 core/procutil.run_command()"
        "（超时 / 取消 / terminate / 退出清理都在那里）；确有 procutil 覆盖不到的场景"
        "（流式进度、版本探测），加进本文件 SUBPROCESS_ALLOWED 并写清理由：\n"
        + "\n".join(offenders)
    )


def test_engine_dispatch_has_no_literal_whitelist():
    """B3：引擎分派不许按字面量 key 分支（红线 12）。"""
    engine_names = ("whisper", "qwen", "firered", "parakeet", "anime", "sherpa")
    offenders: list[str] = []
    for path in _python_files():
        rel = _rel(path)
        allowed = ENGINE_LITERAL_ALLOWED.get(rel, set())
        lines = path.read_text(encoding="utf-8").splitlines()
        for lineno, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped in allowed:
                continue
            if not any(f'"{name}"' in line or f"'{name}'" in line for name in engine_names):
                continue
            if not any(token in line for token in ("engine ==", "engine_key ==", "engine_name ==", "== engine")):
                continue
            offenders.append(f"{rel}:{lineno}  {stripped[:90]}")
    assert offenders == [], (
        "引擎分派出现字面量 key 白名单（`if engine == \"qwen\": … else: whisper` 会把未知引擎"
        "静默当成 Whisper，2026-11 真踩过）。改读 core/engines.py 的 family / 注册表；"
        "确有组内判断需求就加进 ENGINE_LITERAL_ALLOWED 并写明为什么 family 不够：\n"
        + "\n".join(offenders)
    )


def test_whitelists_are_not_stale():
    """白名单条目必须仍然成立，否则修完要删掉它。"""
    files = {_rel(p) for p in _python_files()}
    missing = sorted((BARE_BINARY_ALLOWED | SUBPROCESS_ALLOWED | set(ENGINE_LITERAL_ALLOWED)) - files)
    assert missing == [], "白名单里的文件已经不存在了，删掉对应条目：\n" + "\n".join(missing)

    # 按「源码行原文」冻结的 B3 白名单：行被改掉/删掉就必须同步收口。
    stale: list[str] = []
    for rel, snippets in ENGINE_LITERAL_ALLOWED.items():
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        lines = {line.strip() for line in text.splitlines()}
        for snippet in snippets:
            if snippet not in lines:
                stale.append(f"{rel}: {snippet}")
    assert stale == [], (
        "这些引擎字面量分派已经被改写/删除，白名单要跟着删（只许变短）：\n" + "\n".join(stale)
    )
