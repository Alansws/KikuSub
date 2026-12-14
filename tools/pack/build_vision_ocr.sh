#!/usr/bin/env bash
# 编译 macOS 原生 Apple Vision 文字扫描器（`kikusub-vision-ocr`）。
#
#   bash tools/pack/build_vision_ocr.sh          # 源码比产物新才重编（< 2s）
#   FORCE=1 bash tools/pack/build_vision_ocr.sh  # 强制重编
#
# 为什么用 Swift 原生而不是 Python + pyobjc：
#   1. 零新增 Python 依赖（`requirements.txt` 一行都不用加）；
#   2. 解释执行 pyobjc 跑 60 帧要 8.9s，编译成原生二进制后多核并发 1.5–2.5s；
#   3. 只链 Vision / ImageIO / CoreGraphics（**不链 AppKit**），进程纯后台，
#      不抢焦点、不进 Dock——符合 AGENTS.md「无窗口铁律」。
#
# 产物：build/pack/dist/kikusub-vision-ocr（约 150 KB，ad-hoc 自签）
# 找不到 swiftc 时**不算失败**：脚本退出 0 并打印提示，让 CI / 无 Xcode 的机器
# 继续走纯 CPU 网格兜底（core/visual_ocr.py 的三级路由会自动降级）。

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

SRC="tools/vision_ocr_mac/main.swift"
OUT_DIR="build/pack/dist"
OUT="$OUT_DIR/kikusub-vision-ocr"

if [ ! -f "$SRC" ]; then
  echo "❌ 缺少源码：$SRC" >&2
  exit 1
fi

if ! command -v swiftc >/dev/null 2>&1; then
  echo "⚠️ 没有 swiftc（需要 Xcode Command Line Tools）：跳过 kikusub-vision-ocr 编译。"
  echo "   这台机器上的画面文字会退回纯 CPU 网格兜底（功能可用，多段切分精度下降）。"
  exit 0
fi

if [ "${FORCE:-0}" != "1" ] && [ -x "$OUT" ] && [ "$OUT" -nt "$SRC" ]; then
  echo "== kikusub-vision-ocr 仍是最新，跳过（FORCE=1 可强制重编）=="
  exit 0
fi

mkdir -p "$OUT_DIR"
echo "== 编译 kikusub-vision-ocr =="
# -O：逐帧识别是纯计算热路径，-Onone 慢 4 倍。
# 不链 AppKit 是硬要求（见文件头），swiftc 只会按 import 自动链系统框架。
swiftc -O -o "$OUT" "$SRC"

chmod 755 "$OUT"
# 自签：包内二进制必须是有效签名，否则 `codesign --verify --strict` 报
# 「code object is not signed at all」，整个 .app 的签名校验一起失败。
codesign --force --sign - "$OUT" >/dev/null 2>&1 || true
codesign --verify "$OUT" >/dev/null 2>&1 || {
  echo "❌ 自签失败：$OUT" >&2
  exit 1
}

"$OUT" --help >/dev/null
echo "已编译：$(du -h "$OUT" | cut -f1)  $OUT"
