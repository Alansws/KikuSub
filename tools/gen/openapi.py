"""把 FastAPI 的 OpenAPI 描述导出成 `build/openapi.json`（G4，2026-12-11）。

**进程内调用，不启服务、不开窗、无网络**：`create_app().openapi()` 是纯计算，
实测 <1s。仓库根没有 `.venv`，所以用 `../.venv/bin/python` 跑：

    ../.venv/bin/python tools/gen/openapi.py            # 写到 build/openapi.json
    ../.venv/bin/python tools/gen/openapi.py --stdout   # 打到标准输出（排查用）

`build/` 是构建产物目录（不入库），这份 JSON 只是给人看的中间件；
真正被前端消费的是 `tools/gen/ts_types.py` 生成的 `api.gen.ts`。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

OUT_PATH = REPO_ROOT / "build" / "openapi.json"


def load_schema() -> dict:
    """进程内拿到 OpenAPI 描述（不落盘）。漂移测试与生成器都走这里。"""
    from server.app import create_app

    return create_app().openapi()


def dumps(schema: dict) -> str:
    """稳定序列化：排序键 + 固定缩进，保证「跑两次 diff 为空」。"""
    return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stdout", action="store_true", help="打到标准输出，不写文件")
    args = parser.parse_args()

    text = dumps(load_schema())
    if args.stdout:
        sys.stdout.write(text)
        return 0
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(text, encoding="utf-8")
    schema = json.loads(text)
    paths = len(schema.get("paths") or {})
    schemas = len(((schema.get("components") or {}).get("schemas")) or {})
    print(f"✅ {OUT_PATH.relative_to(REPO_ROOT)}：{paths} path / {schemas} schema")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
