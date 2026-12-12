#!/bin/bash
# 别名：构建.command
exec "$(cd "$(dirname "$0")" && pwd)/构建.command" "$@"
