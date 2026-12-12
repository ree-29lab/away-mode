#!/bin/bash
# 双击入口：打开预启动的交互界面。
#
# 想直接用命令行也行：
#   ./bin/预启动 on 3h     上膛 3 小时
#   ./bin/预启动 off       立刻销毁
#   ./bin/预启动 status    看状态
#   ./bin/预启动 check     只体检

cd "$(dirname "$0")" || exit 1
exec ./bin/预启动 tui
