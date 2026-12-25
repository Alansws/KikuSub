#!/usr/bin/env bash
# 把 macOS 录屏（.mov / .mp4）压制成适合 README 展示的高清小体积 GIF（两遍调色板优化）。
# 用法：bash tools/pack/make_demo_gif.sh <输入录屏> <输出.gif> [宽度=960] [帧率=12]
set -euo pipefail

if [[ $# -lt 2 ]]; then
  echo "用法：bash tools/pack/make_demo_gif.sh <输入录屏> <输出.gif> [宽度=960] [帧率=12]" >&2
  exit 1
fi

INPUT="$1"
OUTPUT="$2"
WIDTH="${3:-960}"
FPS="${4:-12}"

if [[ ! -f "$INPUT" ]]; then
  echo "❌ 找不到输入视频：${INPUT}" >&2
  exit 1
fi

FFMPEG_BIN="${FFMPEG_BIN:-}"
if [[ -z "$FFMPEG_BIN" ]]; then
  if command -v ffmpeg >/dev/null 2>&1; then
    FFMPEG_BIN="$(command -v ffmpeg)"
  elif [[ -x "build/pack/KikuSub.app/Contents/Resources/bin/ffmpeg" ]]; then
    FFMPEG_BIN="build/pack/KikuSub.app/Contents/Resources/bin/ffmpeg"
  else
    echo "❌ 未找到 ffmpeg，请先安装或指定 FFMPEG_BIN。" >&2
    exit 1
  fi
fi

mkdir -p "$(dirname "$OUTPUT")"
PALETTE="$(mktemp /tmp/kikusub-palette-XXXXXX.png)"
trap 'rm -f "$PALETTE"' EXIT

FILTERS="fps=${FPS},scale=${WIDTH}:-1:flags=lanczos"
"$FFMPEG_BIN" -y -i "$INPUT" -vf "${FILTERS},palettegen=stats_mode=diff" "$PALETTE" -loglevel error
"$FFMPEG_BIN" -y -i "$INPUT" -i "$PALETTE" -lavfi "${FILTERS}[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle" -loop 0 "$OUTPUT" -loglevel error

SIZE="$(du -h "$OUTPUT" | awk '{print $1}')"
echo "✅ 已生成演示动图：${OUTPUT}（大小：${SIZE}）"
