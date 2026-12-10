#!/usr/bin/env bash
# 停止 NetHelper 的三个服务并清理网络
set -uo pipefail
cd "$(dirname "$0")"

echo "停止后端..."
pkill -f 'backend/main.py' 2>/dev/null || true

echo "停止控制服务..."
sudo pkill -f 'mininet/control_service.py' 2>/dev/null || true
sleep 2

echo "停止 Ryu..."
pkill -f 'ryu-manager' 2>/dev/null || true
sleep 2

echo "清理 Mininet 网络..."
sudo mn -c >/dev/null 2>&1 || true

echo "已完成。端口检查："
ss -lntp 2>/dev/null | grep -E ':(8001|8080|8090|9000|6653)' || echo "  端口已全部释放"