#!/bin/bash
# 卸载 dsh-away-widget：还原 package.json、删掉软链。
#
# 会优先用最近的 package.json.bak-* 还原；没有备份就只把登记项删掉。
# 卸完同样需要重启 DSH Desktop 才会真的从界面消失。

set -uo pipefail

PROFILE="${DSH_PROFILE_DIR:-$HOME/.dsh/profiles/desktop}"
PKG="$PROFILE/package.json"
LINK="$PROFILE/node_modules/dsh-away-widget"
NAME="dsh-away-widget"

say() { printf '%s\n' "$*"; }
die() { printf '✗ %s\n' "$*" >&2; exit 1; }

[[ -f $PKG ]] || die "找不到 $PKG"

LATEST_BACKUP="$(ls -t "$PKG".bak-* 2>/dev/null | head -1 || true)"
if [[ -n ${LATEST_BACKUP:-} ]]; then
  cp "$LATEST_BACKUP" "$PKG" && say "✓ 已从备份还原：$LATEST_BACKUP"
else
  say "没有备份，改为只删登记项"
  python3 - "$PKG" "$NAME" <<'PY'
import json, sys, collections
path, name = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as fh:
    data = json.load(fh, object_pairs_hook=collections.OrderedDict)
data.get("dependencies", {}).pop(name, None)
profile = data.get("dsh", {}).get("profile", {})
bundles = profile.get("bundles")
if isinstance(bundles, list) and name in bundles:
    bundles.remove(name)
with open(path, "w", encoding="utf-8") as fh:
    json.dump(data, fh, ensure_ascii=False, indent=2)
    fh.write("\n")
print("     登记项已移除")
PY
fi

if [[ -L $LINK ]]; then
  rm -f "$LINK" && say "✓ 已删除软链：$LINK"
elif [[ -e $LINK ]]; then
  say "! $LINK 不是软链，没有自动删除（怕误删别人装的东西）"
else
  say "软链本来就不在"
fi

say ""
say "重启 DSH Desktop 后角标才会消失。"
