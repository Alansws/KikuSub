#!/usr/bin/env bash
# 发版后同步更新 Casks/kikusub.rb 的版本号与 DMG sha256。
# 用法：bash tools/release/update_homebrew_cask.sh [dmg_path]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VERSION="$(node -p "require('$ROOT/desktop/package.json').version")"
DMG="${1:-$ROOT/build/pack/dist/KikuSub-${VERSION}-arm64.dmg}"
CASK="$ROOT/Casks/kikusub.rb"

if [[ ! -f "$DMG" ]]; then
  echo "❌ 找不到安装包：$DMG" >&2
  echo "   请先运行 bash tools/pack/build_dmg.sh 生成 DMG。" >&2
  exit 1
fi

SHA="$(shasum -a 256 "$DMG" | awk '{print $1}')"
python3 - "$CASK" "$VERSION" "$SHA" <<'PY'
import re, sys
from pathlib import Path

cask_path = Path(sys.argv[1])
version, sha = sys.argv[2], sys.argv[3]
text = cask_path.read_text(encoding="utf-8")
text = re.sub(r'version "[^"]+"', f'version "{version}"', text, count=1)
text = re.sub(r'sha256 "[^"]+"', f'sha256 "{sha}"', text, count=1)
cask_path.write_text(text, encoding="utf-8")
PY

echo "✅ 已更新 Casks/kikusub.rb -> v${VERSION} (${SHA:0:12}…)"
