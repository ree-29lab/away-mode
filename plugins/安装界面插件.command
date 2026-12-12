#!/bin/bash
# 把 dsh-away-widget 挂进 DSH 的 desktop profile。
#
# 做的事：
#   1. node_modules/dsh-away-widget 做成指向本目录的软链（源码只有一份，改完不用重装）
#   2. 在 profile 的 package.json 里登记 dependencies + dsh.profile.bundles
#   3. 改之前先备份 package.json（备份落在同目录，名字带时间戳）
#
# 生效需要重启 DSH Desktop（插件宿主代码在内存里）。卸载见「卸载界面插件.command」。

set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
PLUGIN_SRC="$HERE/dsh-away-widget"
PROFILE="${DSH_PROFILE_DIR:-$HOME/.dsh/profiles/desktop}"
PKG="$PROFILE/package.json"
LINK="$PROFILE/node_modules/dsh-away-widget"
NAME="dsh-away-widget"

say() { printf '%s\n' "$*"; }
die() { printf '✗ %s\n' "$*" >&2; exit 1; }

[[ -f "$PLUGIN_SRC/lib/index.js" ]] || die "找不到插件源码：$PLUGIN_SRC/lib/index.js"
[[ -f "$PKG" ]] || die "找不到 profile 的 package.json：$PKG"

say "插件源码：$PLUGIN_SRC"
say "目标 profile：$PROFILE"
say ""

BACKUP="$PKG.bak-$(date +%Y%m%d-%H%M%S)"
cp "$PKG" "$BACKUP" || die "备份失败"
say "1/3  已备份：$BACKUP"

ln -sfn "$PLUGIN_SRC" "$LINK" || die "建软链失败"
say "2/3  软链：$LINK → $PLUGIN_SRC"

python3 - "$PKG" "$NAME" <<'PY' || die "改 package.json 失败"
import json, sys, collections
path, name = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as fh:
    data = json.load(fh, object_pairs_hook=collections.OrderedDict)
deps = data.setdefault("dependencies", collections.OrderedDict())
deps[name] = "0.1.0"
profile = data.setdefault("dsh", {}).setdefault("profile", collections.OrderedDict())
bundles = profile.setdefault("bundles", [])
if name not in bundles:
    bundles.append(name)
with open(path, "w", encoding="utf-8") as fh:
    json.dump(data, fh, ensure_ascii=False, indent=2)
    fh.write("\n")
print("     dependencies / bundles 已登记")
PY
say "3/3  完成"

say ""
say "现在的 bundles："
python3 -c "
import json
d = json.load(open('$PKG'))
for b in d.get('dsh', {}).get('profile', {}).get('bundles', []):
    print('   -', b)
"

say ""
say "✓ 装好了。让它生效："
say "   先刷新这个页面；如果左下角没出现「预启动 · 还剩 …」角标，"
say "   就重启 DSH Desktop（右上角菜单退出后重开）。"
say ""
say "   想撤：双击「卸载界面插件.command」"
