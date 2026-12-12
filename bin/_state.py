#!/usr/bin/env python3
"""预启动的状态文件读写（JSON）。

状态文件只有一个：.away/armed.json，内容是

    {
      "armedAt":    1770000000,   # 上膛时刻（epoch 秒）
      "ttlSeconds": 14400,        # 窗口长度
      "expiresAt":  1770014400,   # 到期时刻；有活动时会被顺延
      "lastSeenAt": 0,            # 最近一次「你用过」的时刻，0 = 还没用过
      "peerBytes":  0,            # 上次记下的 Tailscale peer 流量基线
      "renewOnUse": true          # 有动静是否顺延
    }

子命令（都只做一件小事，方便 shell 里直接调）：

    init   <file> <ttl> <renew>        新建状态
    get    <file> <key>                读一个字段（不存在则空输出 + 退出码 1）
    extend <file> <lastSeen> <ttl>     记一次活动并顺延到期时间
    touch  <file> <lastSeen>           只记「最近用过」，不动到期时间
    set    <file> <key> <value>        改一个字段（值按 JSON 字面量解析）
    show   <file>                      给人看的格式化输出
"""

import json
import os
import sys
import tempfile
import time


def _load(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _save(path, data):
    """原子写：先写临时文件再 rename，避免守护读到半截 JSON。"""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".armed-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
        _relax_ownership(path, directory)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _relax_ownership(path, directory):
    """mkstemp 建出来的文件是 0600、且归创建者所有。

    守护以 root 跑，所以它一写，这个文件就变成「root 所有 + 0600」——
    于是普通用户的 `预启动 status/off/json` 全都读不到，
    表现为「明明上了膛却显示没上膛」。这里统一放开读权限；
    写文件的是 root 时，再把属主改回目录的主人。
    """
    try:
        os.chmod(path, 0o644)
    except OSError:
        pass
    if os.geteuid() != 0:
        return
    try:
        info = os.stat(directory)
        os.chown(path, info.st_uid, info.st_gid)
    except OSError:
        pass

def cmd_init(argv):
    path, ttl, renew = argv[0], int(argv[1]), argv[2].lower() in ("1", "true", "yes")
    now = int(time.time())
    _save(path, {
        "armedAt": now,
        "ttlSeconds": ttl,
        "expiresAt": now + ttl,
        "lastSeenAt": 0,
        "peerBytes": 0,
        "renewOnUse": renew,
    })
    return 0


def cmd_get(argv):
    path, key = argv[0], argv[1]
    if not os.path.exists(path):
        return 1
    value = _load(path).get(key)
    if value is None:
        return 1
    if isinstance(value, bool):
        print("true" if value else "false")
    else:
        print(value)
    return 0


def cmd_extend(argv):
    path, last_seen, ttl = argv[0], int(argv[1]), int(argv[2])
    data = _load(path)
    data["lastSeenAt"] = last_seen
    data["expiresAt"] = last_seen + ttl
    _save(path, data)
    return 0


def cmd_touch(argv):
    """只记「最近用过」，不动到期时间。硬上限模式用它。"""
    path, last_seen = argv[0], int(argv[1])
    data = _load(path)
    data["lastSeenAt"] = last_seen
    _save(path, data)
    return 0


def cmd_set(argv):
    path, key, raw = argv[0], argv[1], argv[2]
    data = _load(path) if os.path.exists(path) else {}
    try:
        data[key] = json.loads(raw)
    except json.JSONDecodeError:
        data[key] = raw
    _save(path, data)
    return 0


def cmd_show(argv):
    path = argv[0]
    if not os.path.exists(path):
        print("(没有上膛)")
        return 1
    data = _load(path)
    now = int(time.time())
    left = data.get("expiresAt", 0) - now
    last = data.get("lastSeenAt") or 0
    print(f"上膛时刻   : {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(data.get('armedAt', 0)))}")
    print(f"窗口长度   : {data.get('ttlSeconds', 0) // 60} 分钟")
    print(f"到期时刻   : {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(data.get('expiresAt', 0)))}")
    print(f"剩余       : {'已过期' if left <= 0 else format_left(left)}")
    print(f"最近使用   : {'还没用过' if not last else time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(last))}")
    print(f"有动静顺延 : {'是' if data.get('renewOnUse') else '否（硬上限）'}")
    return 0


def format_left(seconds):
    seconds = int(seconds)
    if seconds < 60:            # 不足 1 分钟要显示秒，否则 59 秒会变成「0 分」
        return f"{seconds} 秒"
    hours, rest = divmod(seconds, 3600)
    minutes = rest // 60
    if hours and minutes:
        return f"{hours} 小时 {minutes} 分"
    if hours:
        return f"{hours} 小时"
    return f"{minutes} 分"


def main(argv):
    table = {
        "init": cmd_init,
        "get": cmd_get,
        "extend": cmd_extend,
        "touch": cmd_touch,
        "set": cmd_set,
        "show": cmd_show,
    }
    if not argv or argv[0] not in table:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        return table[argv[0]](argv[1:])
    except (IndexError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"_state.py: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
