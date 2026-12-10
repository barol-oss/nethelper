#!/usr/bin/env bash

# NetHelper 一键启动：Ryu -> Mininet 控制服务 -> 后端
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p logs
stty sane 2>/dev/null || true

wait_url() {
  local url="$1" tries="${2:-30}"
  for _ in $(seq 1 "$tries"); do
    if curl -sf --max-time 2 "$url" >/dev/null 2>&1; then return 0; fi
    sleep 1
  done
  return 1
}

echo "[1/5] 检查 sudo 权限"
if ! sudo -n true 2>/dev/null; then
  if [ -t 0 ]; then
    echo "      需要输入一次密码："
    sudo -v
  else
    echo "      需要 sudo 权限，请在虚拟机终端里运行 ./start.sh"
    exit 1
  fi
fi

echo "[2/5] 停止已有服务并清理网络"
pkill -f 'backend/main.py' 2>/dev/null || true
sudo -n pkill -f 'mininet/control_service.py' 2>/dev/null || true
pkill -f 'ryu-manager' 2>/dev/null || true
sleep 2
sudo -n mn -c >/dev/null 2>&1 || true
sleep 1
stty sane 2>/dev/null || true

echo "[3/5] 启动 Ryu 控制器"
setsid nohup env PYTHONPATH=. ryu-manager --verbose --observe-links \
  controller.nethelper_app ryu.app.gui_topology.gui_topology \
  </dev/null > logs/ryu_smoke.log 2>&1 &
if ! wait_url http://127.0.0.1:8090/health 30; then
  echo "      Ryu 启动失败，请查看 logs/ryu_smoke.log"
  exit 1
fi
stty sane 2>/dev/null || true

echo "[4/5] 启动 Mininet 控制服务"
sudo -n setsid nohup python3 mininet/control_service.py \
  </dev/null > logs/control.out 2>&1 &
if ! wait_url http://127.0.0.1:9000/health 60; then
  echo "      控制服务启动失败，请查看 logs/control.out"
  exit 1
fi
stty sane 2>/dev/null || true

echo "[5/5] 启动后端"
setsid nohup python3 backend/main.py </dev/null > logs/backend.out 2>&1 &
if ! wait_url http://127.0.0.1:8001/login 30; then
  echo "      后端启动失败，请查看 logs/backend.out"
  exit 1
fi
stty sane 2>/dev/null || true

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo
echo "启动完成，访问：http://${IP}:8001/"