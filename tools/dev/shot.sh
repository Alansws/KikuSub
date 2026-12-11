#!/usr/bin/env bash
# 开发态无窗口截图 —— 「改完看一眼界面」的正确入口（阶段 b / B-2）。
#
# 为什么需要它：`rebuild.sh` 是**出包**入口，它会重打 sidecar（实测 125s）再装配
# `.app`（70s）。日常「就想看看界面有没有坏」根本不需要一个可分发的包——开发态
# 主进程本来就走 `.venv/bin/python -m server`（见 desktop/main/main.cjs 的
# pythonPath()），改了 core/ server/ 的 Python 重启即生效，一行都不用编译。
#
# 实测（2026-12-11，本机）：
#   bash tools/pack/rebuild.sh              199s   ← 出包
#   bash tools/dev/shot.sh /tmp/x.png         2.3s  ← 看一眼
#
# 无窗口铁律（AGENTS.md §0.5）：走 --screenshot（透明窗口 + capturePage + app.exit），
# 不设 KIKUSUB_ALLOW_WINDOW、不 open、不 npm start，桌面上不会出现任何一帧。
#
#   bash tools/dev/shot.sh                          # → /tmp/kikusub-dev.png
#   bash tools/dev/shot.sh /tmp/review.png          # 指定输出
#   bash tools/dev/shot.sh /tmp/x.png --size 1440x960
#   bash tools/dev/shot.sh /tmp/x.png --delay 3000  # 页面要拉数据时给足时间
#   bash tools/dev/shot.sh /tmp/x.png --eval "document.querySelector('.sb-item').click()"
#   bash tools/dev/shot.sh /tmp/x.png --seed tools/shots/seed.json
#
# 需要先有 desktop/renderer/dist（开发态是 file:// 加载，不走 dev server）。
# 改了 renderer/ 之后先 `cd desktop && npm run build`；本脚本发现 dist 过期会提醒。
#
# 退出码：0 成功；1 环境缺件；2 参数错误；3 截图没产出。
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

OUT="/tmp/kikusub-dev.png"
SIZE=""
DELAY="1500"
SEED=""
EVAL=""

while [ $# -gt 0 ]; do
  case "$1" in
    --size)  SIZE="${2:?}"; shift 2 ;;
    --delay) DELAY="${2:?}"; shift 2 ;;
    --seed)  SEED="${2:?}"; shift 2 ;;
    --eval)  EVAL="${2:?}"; shift 2 ;;
    -h|--help) sed -n '2,27p' "$0"; exit 0 ;;
    -*) echo "未知参数：$1" >&2; exit 2 ;;
    *)  OUT="$1"; shift ;;
  esac
done

[ -d desktop/node_modules ] || { echo "缺少 desktop/node_modules：cd desktop && npm install" >&2; exit 1; }
[ -f desktop/renderer/dist/index.html ] || {
  echo "缺少 desktop/renderer/dist：先 cd desktop && npm run build（开发态用 file:// 加载）" >&2
  exit 1
}

# dist 比源码旧就说一句：不拦（有时只想看旧版本），但别让人误以为改动生效了。
STALE="$(find desktop/renderer/src -type f -newer desktop/renderer/dist/index.html -print -quit 2>/dev/null || true)"
if [ -n "$STALE" ]; then
  echo "⚠️  渲染层产物比源码旧（${STALE}）：截的是上一次的界面。" >&2
  echo "   要看到改动：cd desktop && npm run build（约 4s）" >&2
fi

# 延迟默认 1500ms：实测开发态 sidecar 起来约 0.8s，1000ms 会截到入场动画中间态
# （PSNR 仅 14dB），1500ms 已稳定（PSNR 40dB 量级）。页面要拉真实数据时用 --delay 加大。
ENVS=(
  "KIKUSUB_SHOT_DELAY=$DELAY"
  "KIKUSUB_ALLOW_MULTIPLE=1"
)
[ -n "$SIZE" ] && ENVS+=("KIKUSUB_WIN_SIZE=$SIZE")
[ -n "$SEED" ] && ENVS+=("KIKUSUB_DEV_SEED=$SEED")
[ -n "$EVAL" ] && ENVS+=("KIKUSUB_DEV_EVAL=$EVAL")

ARGS=(. "--screenshot=$OUT")
# 沙箱 / CI 里 Chromium 初始化不了（SIGTRAP 秒退），按需补启动参数。
# shellcheck disable=SC2206
[ -n "${KIKUSUB_SHOT_ELECTRON_ARGS:-}" ] && ARGS+=(${KIKUSUB_SHOT_ELECTRON_ARGS})

# 两个坑一次封掉：
#  1) ELECTRON_RUN_AS_NODE / NODE_OPTIONS 被继承时，electron 会退化成 node 跑 main.cjs，
#     第一行 `app.isPackaged` 就 TypeError（排查时踩过）。
#  2) 直接调 node_modules/.bin/electron，省掉 npx 的解析开销（约 0.3s/次）。
ELECTRON_BIN="$REPO_ROOT/desktop/node_modules/.bin/electron"
[ -x "$ELECTRON_BIN" ] || ELECTRON_BIN="npx electron"

LOG="/tmp/kikusub-dev-shot.log"
rm -f "$OUT"
if ! ( cd "$REPO_ROOT/desktop" && env "${ENVS[@]}" env -u ELECTRON_RUN_AS_NODE -u NODE_OPTIONS \
        "$ELECTRON_BIN" "${ARGS[@]}" ) > "$LOG" 2>&1; then
  echo "❌ 启动失败（日志 ${LOG}）：" >&2
  tail -12 "$LOG" | sed 's/^/   | /' >&2
  exit 3
fi
grep -E "^\[(eval|seed)\]" "$LOG" | tail -3 || true

if [ ! -f "$OUT" ]; then
  echo "❌ 没有产出截图：${OUT}（日志 ${LOG}）" >&2
  tail -12 "$LOG" | sed 's/^/   | /' >&2
  exit 3
fi
echo "截图：${OUT}（$(du -h "$OUT" | cut -f1)）"
