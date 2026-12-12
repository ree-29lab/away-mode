#!/bin/bash
# 打包窗口程序：app/main.py → 预启动.app（放在项目根目录）
#
# 不需要编译、不需要 Xcode：界面用 PyObjC（系统里已有 AppKit 绑定）跑在 python3 上。
# 产物不进 git，改完代码重新双击这个脚本即可。

set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/app/main.py"
APP="$HERE/预启动.app"
EXEC_NAME="预启动"

say() { printf '%s\n' "$*"; }
die() { printf '✗ %s\n' "$*" >&2; exit 1; }

[[ -f $SRC ]] || die "找不到 $SRC"

say "1/4  找一个带 PyObjC 的 python3…"
PYTHON=""
for candidate in "${AWAY_PYTHON:-}" \
                 "$(command -v python3 2>/dev/null)" \
                 /Library/Frameworks/Python.framework/Versions/3.15/bin/python3 \
                 /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 \
                 /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 \
                 /opt/homebrew/bin/python3 \
                 /usr/local/bin/python3 \
                 /usr/bin/python3; do
  [[ -n $candidate ]] || continue
  [[ -x $candidate ]] || continue
  if "$candidate" -c 'import AppKit' >/dev/null 2>&1; then
    PYTHON="$candidate"
    break
  fi
done
[[ -n $PYTHON ]] || die "没找到能 import AppKit 的 python3。
  装一次：python3 -m pip install pyobjc-framework-Cocoa
  或指定：AWAY_PYTHON=/path/to/python3 ./构建.command"
say "     用的是 $PYTHON"
say "     ($("$PYTHON" -c 'import objc; print("PyObjC", objc.__version__)'))"

say "2/4  画图标…"
ICNS="$HERE/app/预启动.icns"
if [[ ! -f $ICNS || $HERE/app/图标生成.py -nt $ICNS ]]; then
  if "$PYTHON" "$HERE/app/图标生成.py" >/dev/null 2>&1; then
    say "     现画的：$ICNS"
  else
    say "     ⚠ 图标没画出来，应用照常打包（只是没图标）"
  fi
else
  say "     现成的：$ICNS"
fi

say "3/4  组装 .app…"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$SRC" "$APP/Contents/Resources/main.py"
if [[ -f $ICNS ]]; then
  cp "$ICNS" "$APP/Contents/Resources/预启动.icns"
  ICON_KEY='  <key>CFBundleIconFile</key>         <string>预启动</string>'
else
  ICON_KEY=''
fi
printf 'APPL????' >"$APP/Contents/PkgInfo"

cat >"$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>               <string>预启动</string>
  <key>CFBundleDisplayName</key>        <string>预启动</string>
  <key>CFBundleIdentifier</key>         <string>com.ree.away-window</string>
  <key>CFBundleExecutable</key>         <string>预启动</string>
  <key>CFBundlePackageType</key>        <string>APPL</string>
  <key>CFBundleShortVersionString</key> <string>1.0</string>
  <key>CFBundleVersion</key>            <string>1</string>
  <key>CFBundleInfoDictionaryVersion</key> <string>6.0</string>
$ICON_KEY
  <key>LSMinimumSystemVersion</key>     <string>13.0</string>
  <key>NSHighResolutionCapable</key>    <true/>
  <key>NSPrincipalClass</key>           <string>NSApplication</string>
  <key>NSHumanReadableCopyright</key>   <string>壳在外面，活是 bin/预启动 干的</string>
</dict>
</plist>
PLIST

# 启动器：把打包时选中的解释器路径写死进去，同时留一条自动回退的路，
# 免得哪天升级/重装 Python 之后这个 .app 双击就哑掉。
cat >"$APP/Contents/MacOS/$EXEC_NAME" <<LAUNCHER
#!/bin/bash
HERE="\$(cd "\$(dirname "\$0")" && pwd)"
RES="\$HERE/../Resources/main.py"
PY="$PYTHON"

if [[ ! -x \$PY ]] || ! "\$PY" -c 'import AppKit' >/dev/null 2>&1; then
  for candidate in /Library/Frameworks/Python.framework/Versions/*/bin/python3 \\
                   /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    if "\$candidate" -c 'import AppKit' >/dev/null 2>&1; then PY="\$candidate"; break; fi
  done
fi

if ! "\$PY" -c 'import AppKit' >/dev/null 2>&1; then
  osascript -e 'display alert "预启动" message "找不到带 PyObjC 的 python3。装一次：python3 -m pip install pyobjc-framework-Cocoa"'
  exit 1
fi

exec "\$PY" "\$RES" "\$@"
LAUNCHER
chmod +x "$APP/Contents/MacOS/$EXEC_NAME"

say "4/4  自签名（免得被 Gatekeeper 拦）…"
codesign --force --sign - --timestamp=none "$APP" >/dev/null 2>&1 || true
codesign --verify --strict "$APP" >/dev/null 2>&1 && say "     签名校验通过" || say "     自签名跳过（不影响本机运行）"

say ""
say "自检："
if "$APP/Contents/MacOS/$EXEC_NAME" --selftest; then
  if [[ -f "$APP/Contents/Resources/预启动.icns" ]]; then
    say ""
    say "✓ 图标已装进 bundle（Dock 与 Finder 都会显示）"
  fi
  say ""
  say "✓ 打好包了：$APP"
  say "  双击就能开；想放程序坞/启动台，把它拖进「应用程序」文件夹。"
  say "  它靠往上找 bin/预启动 来干活；把 .app 搬到别处时用 AWAY_SCRIPT 指过去："
  say "    AWAY_SCRIPT=/path/to/bin/预启动 open \"$APP\""
else
  die "自检失败（见上）"
fi
