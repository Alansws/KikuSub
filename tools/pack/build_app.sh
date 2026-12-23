#!/usr/bin/env bash
# 手工装配 KikuSub.app。
#
# 为什么不用 electron-builder：它在本机被宿主文件策略打断在 packaging 阶段
# （复制 Electron 框架时对 default_app.asar 报 Operation not permitted）。
# 手工装配的每一步都可控，出问题也看得见。
#
# 前置：bash tools/pack/build_sidecar.sh 已产出 build/pack/dist/sidecar

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

source tools/pack/_rmtree.sh

# 目录拷贝优先走 APFS 写时复制（clonefile），失败再回退普通拷贝。
# 为什么：sidecar 是 1.0 GB / 7025 个文件，`cp -R` 实测 5.7–14.5s（装配时被 Spotlight
# 索引新包干扰会更慢，见过 55s），`cp -Rc` 稳定在 1.0s。跨卷（外接盘 / 网络盘）会
# EXDEV，回退后与今天的行为完全一致；两条路拷出来的内容逐字节相同（`diff -r` 校验过）。
cp_clone() {
  local src="$1" dst="$2"
  # KIKUSUB_CP_CLONE=0：强制走普通拷贝。只在排查「克隆是否影响了产物」时用，
  # 正常构建不需要（克隆与拷贝的内容逐字节相同，差别只在物理块是否共享）。
  if [ "${KIKUSUB_CP_CLONE:-1}" = "0" ]; then
    cp -R "$src" "$dst"
    return
  fi
  if cp -Rc "$src" "$dst" 2>/dev/null; then
    return 0
  fi
  # 回退前**必须**先删掉半截产物。`cp -Rc` 失败时往往已经把 $dst 建出来了
  # （本机拒拷 Electron 的 default_app.asar 就会在中途返回非零，其余文件已落地）；
  # 此时直接 `cp -R "$src" "$dst"` 会因为 $dst 已存在而把整个 $src 嵌进去，
  # 得到 KikuSub.app/Electron.app（多出约 250 MB 的嵌套副本，且会让
  # `codesign --verify --strict` 行为异常）。这不是理论风险：2026-12-11 复核时
  # 就是这么写的，只是当时本机克隆路径恰好成功才没触发。
  rm_tree "$dst"
  cp -R "$src" "$dst"
}

# 默认产物与现役包完全一致（正常发版不受影响）。试用版 / 双开包通过环境变量
# 换独立产物名、bundle id 与数据根，见 tools/pack/build_trial.sh 与
# docs/frontend-refactor-2026-11.md §0.1。
APP_NAME="${KIKUSUB_APP_NAME:-KikuSub}"
BUNDLE_ID="${KIKUSUB_BUNDLE_ID:-com.kikusub.desktop}"
PACK_DIR="${KIKUSUB_PACK_DIR:-build/pack}"
ISOLATE="${KIKUSUB_ISOLATION:-0}"
DATA_DIR_NAME="${KIKUSUB_DATA_DIR_NAME:-$APP_NAME}"
APP="$PACK_DIR/$APP_NAME.app"
ELECTRON_APP="desktop/node_modules/electron/dist/Electron.app"
SIDECAR="build/pack/dist/sidecar"
CLI="build/pack/dist/kikusub"
# onedir CLI 的免解压运行时；必须和可执行文件成对装配，否则启动会找不到 Python。
CLI_LIB="build/pack/dist/kikusub-internal"

[ -d "$ELECTRON_APP" ] || { echo "缺少 Electron：cd desktop && npm install" >&2; exit 1; }
[ -d "$SIDECAR" ] || { echo "缺少 sidecar：先跑 build_sidecar.sh" >&2; exit 1; }
[ -x "$CLI" ] || { echo "缺少 kikusub CLI：先跑 build_cli.sh" >&2; exit 1; }
[ -d "$CLI_LIB" ] || { echo "缺少 kikusub 运行时目录 ${CLI_LIB}：先跑 build_cli.sh" >&2; exit 1; }
[ -d "desktop/renderer/dist" ] || { echo "缺少渲染层构建：cd desktop && npx vite build" >&2; exit 1; }

# 防止“只重打了 app、没有重打 sidecar”：渲染层会出现新按钮，而 Python 侧还是旧接口
# （典型症状：点暂存报 Method Not Allowed / 404）。sidecar 是独立二进制，必须比
# core/ 与 server/ 的源码新。
SIDECAR_BIN="$SIDECAR/sidecar"
if [ -x "$SIDECAR_BIN" ]; then
  STALE_PY="$(find core server -name '*.py' -newer "$SIDECAR_BIN" -print -quit 2>/dev/null || true)"
  if [ -z "$STALE_PY" ] && [ tools/pack/sidecar_entry.py -nt "$SIDECAR_BIN" ]; then
    STALE_PY="tools/pack/sidecar_entry.py"
  fi
  if [ -n "$STALE_PY" ]; then
    echo "❌ sidecar 比 Python 源码旧：$STALE_PY" >&2
    echo "   先运行：bash tools/pack/build_sidecar.sh" >&2
    echo "   然后再执行本脚本；否则新界面会调用旧接口。" >&2
    exit 1
  fi
fi

# CLI 也必须比源码新：`kikusub` 是独立二进制，旧版会跟新 sidecar 的接口对不上。
if [ -x "$CLI" ]; then
  STALE_CLI="$(find tools/kikusub -name '*.py' -newer "$CLI" -print -quit 2>/dev/null || true)"
  if [ -n "$STALE_CLI" ]; then
    echo "❌ kikusub CLI 比源码旧：$STALE_CLI" >&2
    echo "   先运行：bash tools/pack/build_cli.sh" >&2
    exit 1
  fi
fi

echo "== 0/8 生成应用图标 =="
# 唯一图标源是 assets/app-icon.png（1024×1024、带 alpha、圆角与投影已烘进图里）。
# 用它重渲染整套 iconset，而不是把某张扁平 PNG 直接转 icns：
# 直接转的话 Finder 在深色背景下会露出白角，或者沿用上一版缓存图。
# 旧波形 logo（docs/archive/logo-waveform.*）只是历史资产，不再参与打包——
# 缺图标必须立刻失败，否则会静默装出一个图标过时的 .app。
if [ ! -f "assets/app-icon.png" ]; then
  echo "❌ 缺少 assets/app-icon.png（应用图标唯一源）；没有它不允许继续装配" >&2
  exit 1
fi
mkdir -p "$PACK_DIR" desktop/build
# 装配中间产物（1.4 GB / 七千个文件）每轮都整体重写，Spotlight 会跟着反复索引，
# 把拷贝步骤从 5s 拖到 55s（实测）。这个空文件让 mds 跳过整棵 build/pack。
touch "$PACK_DIR/.metadata_never_index"
# icns 按源图内容哈希缓存：图标没变就不重跑 swift + iconutil（实测省 1.3s/次）。
# 缓存键是 PNG 的 sha256，所以换图标一定会失效，不会装出一个图标过时的 .app。
ICON_HASH="$(shasum -a 256 assets/app-icon.png | cut -d' ' -f1)"
ICON_CACHE="$PACK_DIR/.icon-cache/$ICON_HASH.icns"
if [ -f "$ICON_CACHE" ]; then
  cp "$ICON_CACHE" "$PACK_DIR/icon.icns"
else
  rm_tree "$PACK_DIR/icon.iconset"
  swift tools/pack/make_icon.swift assets/app-icon.png "$PACK_DIR/icon.iconset"
  iconutil -c icns "$PACK_DIR/icon.iconset" -o "$PACK_DIR/icon.icns"
  mkdir -p "$(dirname "$ICON_CACHE")"
  cp "$PACK_DIR/icon.icns" "$ICON_CACHE"
fi
# DMG 卷图标仍读 desktop/build/icon.icns（build_dmg.sh），这里同步刷一份。
cp "$PACK_DIR/icon.icns" desktop/build/icon.icns
# 开发模式（npx electron .）没有 Info.plist，Dock 图标走 desktop/build/icon.png。
# 这里一起刷新，否则改完图标跑开发模式仍是上一次拷进去的旧图。
cp assets/app-icon.png desktop/build/icon.png

echo "== 1/8 复制 Electron 框架 =="
# 旧实例还在跑时 rm -rf 会把它的 cwd 和正在读的文件一起抽走：sidecar 是 detached 的，
# 父进程退出它不会跟着死，之后它每一次 os.getcwd() 都是 ENOENT——torch 在 import 期
# 就会踩（torch/_dynamo/config.py: default_debug_dir_root），于是界面上只剩一句
# "[Errno 2] No such file or directory"，跟视频/模型毫无关系，极难排查。
# rebuild.sh 里也有收尾，但排在这步**之后**；所以这里必须自己挡在前面。
APP_EXE="$APP/Contents/MacOS/$APP_NAME"
if pgrep -f "$APP_EXE" >/dev/null 2>&1; then
  echo "== 关闭正在运行的旧实例（避免装配时抽掉它的 cwd）=="
  pkill -TERM -f "$APP_EXE" >/dev/null 2>&1 || true
  for _ in $(seq 1 32); do
    pgrep -f "$APP_EXE" >/dev/null 2>&1 || break
    sleep 0.25
  done
  if pgrep -f "$APP_EXE" >/dev/null 2>&1; then
    echo "⚠️ 旧实例没有及时退出（可能停在退出清理面板），强制结束" >&2
    pkill -9 -f "$APP_EXE" >/dev/null 2>&1 || true
    sleep 2
  fi
  if pgrep -f "$APP_EXE" >/dev/null 2>&1; then
    echo "❌ 旧实例仍在运行，拒绝删除 $APP" >&2
    exit 1
  fi
  # 主进程没了也可能留下孤儿 sidecar（detached 进程组）；它会占着模型与日志句柄。
  pkill -TERM -f "$APP/Contents/Resources/python/sidecar" >/dev/null 2>&1 || true
  sleep 1
fi

rm_tree "$APP"
mkdir -p "$(dirname "$APP")"
# default_app.asar 是 Electron 的占位应用，会被我们自己的 app 取代；
# 本机策略可能拒绝复制它，允许失败。
cp_clone "$ELECTRON_APP" "$APP" || true
rm -rf "$APP/Contents/Resources/default_app.asar"
# Electron 自带的 electron.icns 留着会让 IconServices/Finder 偶尔沿用旧图标；
# 我们的 Info.plist 已经指向 icon.icns，这份完全是噪声。
rm -f "$APP/Contents/Resources/electron.icns"

# 硬断言：框架必须落在 $APP 这一层，不许出现 $APP/Electron.app 这种嵌套副本
# （cp_clone 回退路径写错时就是这样，多 250 MB 且会干扰 codesign 校验）。
# 第 2 步的 mv 会在它缺席时自己炸，但那时报的是 "No such file"，救不回现场。
if [ ! -d "$APP/Contents/Frameworks" ]; then
  echo "❌ 框架没有落进 $APP/Contents/Frameworks —— 检查 cp_clone 的拷贝路径" >&2
  ls -la "$APP" >&2 || true
  exit 1
fi
if [ -e "$APP/Electron.app" ]; then
  echo "❌ 出现嵌套副本 $APP/Electron.app（cp_clone 回退前没清理半截产物）" >&2
  exit 1
fi

echo "== 2/8 改名主可执行文件 =="
mv "$APP/Contents/MacOS/Electron" "$APP/Contents/MacOS/$APP_NAME"

echo "== 3/8 写入 Info.plist =="
# 版本号只有一个来源：desktop/package.json。Info.plist 的 CFBundleShortVersionString
# 与包内 package.json 必须同值，否则访达「显示简介」、About 面板与 tag 会各说各话
# （0.4.0 发版前这里写死过 "0.2.0"，tests/test_pack_version.py 已加守卫）。
APP_VERSION="$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' desktop/package.json | head -1)"
[ -n "$APP_VERSION" ] || { echo "❌ 无法从 desktop/package.json 读到 version" >&2; exit 1; }
# 每次构建给 CFBundleVersion 一个唯一值：Finder/IconServices 会按 bundle 版本
# 缓存图标，版本永远不变时替换了 icon.icns 也可能继续显示旧图。
BUILD_NUMBER="$(date +%Y%m%d%H%M)"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>${APP_NAME}</string>
  <key>CFBundleDisplayName</key><string>${APP_NAME}</string>
  <key>CFBundleExecutable</key><string>${APP_NAME}</string>
  <key>CFBundleIdentifier</key><string>${BUNDLE_ID}</string>
  <key>CFBundleVersion</key><string>${BUILD_NUMBER}</string>
  <key>CFBundleShortVersionString</key><string>${APP_VERSION}</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleSignature</key><string>????</string>
  <key>CFBundleIconFile</key><string>icon.icns</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSRequiresAquaSystemAppearance</key><false/>
  <key>LSApplicationCategoryType</key><string>public.app-category.video</string>
  <key>CFBundleDocumentTypes</key>
  <array>
    <dict>
      <key>CFBundleTypeName</key><string>视频</string>
      <key>CFBundleTypeRole</key><string>Viewer</string>
      <key>LSHandlerRank</key><string>Alternate</string>
      <key>LSItemContentTypes</key>
      <array><string>public.movie</string><string>org.matroska.mkv</string></array>
    </dict>
    <dict>
      <key>CFBundleTypeName</key><string>音频</string>
      <key>CFBundleTypeRole</key><string>Viewer</string>
      <key>LSHandlerRank</key><string>Alternate</string>
      <key>LSItemContentTypes</key>
      <array><string>public.audio</string></array>
    </dict>
    <dict>
      <key>CFBundleTypeName</key><string>字幕</string>
      <key>CFBundleTypeRole</key><string>Viewer</string>
      <key>LSHandlerRank</key><string>Alternate</string>
      <key>LSItemContentTypes</key>
      <array><string>public.subtitle</string><string>public.text</string></array>
    </dict>
  </array>
</dict>
</plist>
PLIST
# 硬断言：plist 短版本必须等于 package.json。装配阶段就拦住，不等到用户看「显示简介」。
PLIST_VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$APP/Contents/Info.plist" 2>/dev/null || true)"
[ "$PLIST_VERSION" = "$APP_VERSION" ] || {
  echo "❌ Info.plist 版本 ${PLIST_VERSION:-<空>} 与 package.json ${APP_VERSION} 不一致" >&2
  exit 1
}

echo "== 4/8 放入应用代码（main + renderer + package.json）=="
mkdir -p "$APP/Contents/Resources/app"
cp -R desktop/main "$APP/Contents/Resources/app/main"
cp -R desktop/renderer/dist "$APP/Contents/Resources/app/renderer-dist"
mkdir -p "$APP/Contents/Resources/app/renderer"
mv "$APP/Contents/Resources/app/renderer-dist" "$APP/Contents/Resources/app/renderer/dist"
# 包内 package.json 用同一个 APP_VERSION（第 3 步已读取并校验过）。
# 隔离包多写 productName：Electron 的默认应用名/菜单标题跟着它走；正式包不写，
# 保持现有 userData 目录（kikusub-desktop）不变。
if [ "$ISOLATE" = "1" ]; then
cat > "$APP/Contents/Resources/app/package.json" <<JSON
{
  "name": "kikusub-desktop",
  "productName": "$APP_NAME",
  "version": "$APP_VERSION",
  "private": true,
  "main": "main/main.cjs"
}
JSON
else
cat > "$APP/Contents/Resources/app/package.json" <<JSON
{
  "name": "kikusub-desktop",
  "version": "$APP_VERSION",
  "private": true,
  "main": "main/main.cjs"
}
JSON
fi

# 隔离包的身份文件：主进程据此换产品名、userData 与数据根。正式包不写这个文件，
# 于是所有默认值（KikuSub / com.kikusub.desktop / Application Support/KikuSub）原样保留。
if [ "$ISOLATE" = "1" ]; then
cat > "$APP/Contents/Resources/app-isolation.json" <<JSON
{
  "appName": "$APP_NAME",
  "dataDirName": "$DATA_DIR_NAME"
}
JSON
fi
# 随包的 Agent 技能（设置页「一键配置」从这里复制到 ~/.agents/skills/）
if [ -d "desktop/resources/skill" ]; then
  cp -R desktop/resources "$APP/Contents/Resources/app/resources"
  find "$APP/Contents/Resources/app/resources" \( -name '.DS_Store' -o -name '._*' \) -delete 2>/dev/null || true
else
  echo "⚠️ 缺少 desktop/resources/skill，一键配置按钮会不可用" >&2
fi
cp "$PACK_DIR/icon.icns" "$APP/Contents/Resources/icon.icns"
cp presets.json "$APP/Contents/Resources/python-presets.json" 2>/dev/null || true

echo "== 5/8 放入 Python sidecar（$(du -sh "$SIDECAR" | cut -f1)，走 APFS 克隆）=="
cp_clone "$SIDECAR" "$APP/Contents/Resources/python"
cp presets.json "$APP/Contents/Resources/python/presets.json" 2>/dev/null || true

# 外部 CLI：**不能放在 Contents/MacOS**。macOS 默认 APFS 大小写不敏感，
# `Contents/MacOS/kikusub` 会解析到主可执行文件 `KikuSub`，`cp` 直接把 Electron
# 主二进制覆盖成 CLI（2026-11-21 实际踩到：装配“成功”、签名通过，
# 但双击启动的是 CLI）。放在 Resources/bin，和 ffmpeg 同一层；设置页负责软链。
#
# onedir 产物是「可执行文件 + kikusub-internal/ 免解压运行时」一对。onefile 会把
# 运行时塞进单文件、每次启动再解压到临时目录，实测 --help 要 4.5–9.6s；这里必须
# 两个一起复制，否则 `~/.local/bin/kikusub` 启动会找不到 libpython。
mkdir -p "$APP/Contents/Resources/bin"
cp "$CLI" "$APP/Contents/Resources/bin/kikusub"
rm_tree "$APP/Contents/Resources/bin/kikusub-internal"
cp_clone "$CLI_LIB" "$APP/Contents/Resources/bin/kikusub-internal"
chmod 755 "$APP/Contents/Resources/bin/kikusub"
# 运行时里的 dylib/.so 已由 PyInstaller 自签；主可执行文件单独补签。
codesign --force --sign - "$APP/Contents/Resources/bin/kikusub" >/dev/null 2>&1 || true
echo "已内置 CLI：$(du -h "$APP/Contents/Resources/bin/kikusub" | cut -f1) + 运行时 $(du -sh "$APP/Contents/Resources/bin/kikusub-internal" | cut -f1)"

# Apple Vision 时序文字扫描器（画面文字「动态实拍连续多段」的核心）。
# 它只链 Vision / ImageIO / CoreGraphics，不链 AppKit —— 纯后台、零 Dock 图标。
# 缺了不算装配失败：核心会按 `core/paths.py::vision_ocr_bin()` 返回 None 自动降级到
# 纯 CPU 网格兜底，功能可用、多段切分精度下降（所以这里只警告，不 exit 1）。
VISION_OCR_SRC="build/pack/dist/kikusub-vision-ocr"
VISION_OCR_DST="$APP/Contents/Resources/bin/kikusub-vision-ocr"
if [ -x "$VISION_OCR_SRC" ]; then
  cp "$VISION_OCR_SRC" "$VISION_OCR_DST"
  chmod 755 "$VISION_OCR_DST"
  # 嵌套 Mach-O 必须自带有效签名，否则整个 .app 的 --verify --strict 会失败。
  codesign --verify "$VISION_OCR_DST" 2>/dev/null || codesign --force --sign - "$VISION_OCR_DST" >/dev/null 2>&1 || true
  echo "已内置 Apple Vision 扫描器：$(du -h "$VISION_OCR_DST" | cut -f1)"
else
  echo "⚠️ 没有 $VISION_OCR_SRC —— 画面文字会退回纯 CPU 网格兜底（先跑 bash tools/pack/build_vision_ocr.sh）" >&2
fi

echo "== 6/8 放入内置 ffmpeg / ffprobe（没有 Homebrew 也能导入视频）=="
# 为什么要随包：macOS 不自带 ffmpeg，而从访达启动的 .app 只拿到
# /usr/bin:/bin:/usr/sbin:/sbin，Homebrew 的 /opt/homebrew/bin 不在里面——今天
# 用户的第一道门槛就是「brew install ffmpeg」。内置这一份以后，下载 .app 双击即可用。
# 核心的查找顺序在 core/paths.py（包内 bin → 系统 PATH），主进程在 main.cjs 里
# 把同一个目录前置进 sidecar 的 PATH。
BUNDLED_SRC="build/pack/vendor/ffmpeg"
BUNDLED_DST="$APP/Contents/Resources/bin"
if [ -x "$BUNDLED_SRC/bin/ffmpeg" ] && [ -x "$BUNDLED_SRC/bin/ffprobe" ]; then
  mkdir -p "$BUNDLED_DST"
  cp "$BUNDLED_SRC/bin/ffmpeg" "$BUNDLED_SRC/bin/ffprobe" "$BUNDLED_DST/"
  chmod 755 "$BUNDLED_DST/ffmpeg" "$BUNDLED_DST/ffprobe"
  # GPLv3：分发二进制就必须带上许可全文与来源/校验信息。
  cp tools/pack/ffmpeg-COPYING.GPLv3.txt "$BUNDLED_DST/LICENSE-ffmpeg-GPLv3.txt"
  cp "$BUNDLED_SRC/NOTICE.txt" "$BUNDLED_DST/NOTICE-ffmpeg.txt"
  # 先单独签这两个二进制：它们在 Resources/ 下，`codesign --deep` 不保证会扫到，
  # 而 .app 的整体签名会把它们当普通资源封存——不签的嵌套 Mach-O 会让
  # `codesign --verify --strict` 报「code object is not signed at all」。
  #
  # 但只在签名无效时才签：vendor 里那份（fetch_ffmpeg.sh 取回的）本身带 ad-hoc 签名，
  # 拷贝会把签名一起带过来，`codesign --verify` 直接过。实测两个 66 MB 重签要 1.1s，
  # 而它们通常几个月不变——先验后签等于白省。验不过才补签，语义与原来一致。
  codesign --verify "$BUNDLED_DST/ffmpeg" 2>/dev/null || codesign --force --sign - "$BUNDLED_DST/ffmpeg" >/dev/null 2>&1 || true
  codesign --verify "$BUNDLED_DST/ffprobe" 2>/dev/null || codesign --force --sign - "$BUNDLED_DST/ffprobe" >/dev/null 2>&1 || true
  echo "已内置：$(du -sh "$BUNDLED_DST" | cut -f1)（$("$BUNDLED_DST/ffmpeg" -version 2>/dev/null | head -1 | cut -d' ' -f1-3)）"
else
  if [ "${KIKUSUB_REQUIRE_BUNDLED_FFMPEG:-0}" = "1" ]; then
    echo "❌ 缺少内置 ffmpeg/ffprobe（KIKUSUB_REQUIRE_BUNDLED_FFMPEG=1）：先跑 bash tools/pack/fetch_ffmpeg.sh" >&2
    exit 1
  fi
  echo "⚠️ 没有 $BUNDLED_SRC/bin —— 这个 .app 只能在装了 ffmpeg 的机器上用。" >&2
  echo "   要做出「双击即用」的包：bash tools/pack/fetch_ffmpeg.sh" >&2
fi

if [ "$ISOLATE" = "1" ]; then
  echo "== 7/8 隔离包：不碰现役 Application Support，也不预建模型软链 =="
  echo "   首次启动时在向导里把模型目录指向现有 models/ 即可（不与旧版共享数据目录）"
else
echo "== 7/8 模型目录（本机自用：指向仓库里已下载的 6.6 GB）=="
APPSUP="${KIKUSUB_APP_SUPPORT_DIR:-$HOME/Library/Application Support/KikuSub}"
mkdir -p "$APPSUP"
MODELS_REAL="$(cd "$REPO_ROOT/models" 2>/dev/null && pwd -P || true)"
if [ -n "$MODELS_REAL" ] && [ ! -e "$APPSUP/models" ]; then
  ln -s "$MODELS_REAL" "$APPSUP/models"
  echo "已建立软链：$APPSUP/models -> $MODELS_REAL"
elif [ -e "$APPSUP/models" ]; then
  echo "已存在：$APPSUP/models（保持不动）"
else
  echo "⚠️ 仓库里没有 models/，首次转写会触发下载"
fi
fi

# 硬断言：主可执行文件必须还是 Electron 那一份。Electron 的主二进制只有 33KB
# （真正的框架在 Frameworks/），所以不能按体积判断；用逐字节比较最可靠。
# 放在 MacOS 下的 CLI 会被大小写不敏感文件系统当成同一个文件，把 App 静默换成
# CLI——这里必须在签名前拦住。
if ! cmp -s "$APP/Contents/MacOS/$APP_NAME" "$ELECTRON_APP/Contents/MacOS/Electron"; then
  echo "❌ 主可执行文件与 Electron 不一致，疑似被覆盖（大小写冲突）" >&2
  exit 1
fi
[ -x "$APP/Contents/Resources/bin/kikusub" ] || { echo "❌ 缺少包内 CLI" >&2; exit 1; }
[ -d "$APP/Contents/Resources/bin/kikusub-internal" ] || { echo "❌ 缺少包内 CLI 运行时" >&2; exit 1; }

echo "== 8/8 自签 =="
# 用 ad-hoc 签名即可：AI 密钥走本机加密（见 desktop/main/aikey.cjs），**不依赖钥匙串**，
# 所以"每次重打包 cdhash 变化"没有副作用。换成固定证书只在需要钥匙串/公证时才值得。
#
# 这里刻意**不**加「开发态只浅签」的开关：实测 --deep 与只签主可执行文件都是 ~1s
# （子件本身已由 Electron / PyInstaller 自签，--deep 主要是重封资源树），省不到时间，
# 却会让 `codesign --verify --strict` 变红（报 "code has no resources but signature
# indicates they must be present"）——一个只有风险没有收益的开关。
codesign --force --deep --sign - "$APP" 2>&1 | tail -3 || echo "（自签失败，本机运行通常也能启动）"

# 重新打包后 Finder/LaunchServices 仍可能缓存旧图标；touch + 重新注册能强制刷新。
# 但「反复重装的开发包」不需要每次重新注册（实测 1.0s/次），只在装给用户 / 改图标时开。
# 如果用户眼前的 Finder 窗口还是旧图，执行 tools/pack/refresh_finder_icon.sh。
touch "$APP"
if [ "${KIKUSUB_LSREGISTER:-1}" = "1" ]; then
  LSREGISTER="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
  [ -x "$LSREGISTER" ] && "$LSREGISTER" -f -R -trusted "$APP" >/dev/null 2>&1 || true
fi

echo
echo "完成：$APP"
du -sh "$APP"
