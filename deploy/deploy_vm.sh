#!/usr/bin/env bash
# 在 Ubuntu 虚拟机里一键部署（需要 sudo）
#   sudo bash deploy/deploy_vm.sh
# 可选环境变量：WS=~/ros2_ws（工作空间）、SKIP_BUILD=1（只更新控制台）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WS="${WS:-/home/${SUDO_USER:-$USER}/ros2_ws}"
DEST=/opt/https-echo

echo "== 1/6 依赖检查 =="
missing=()
for p in ros-humble-desktop ros-humble-gazebo-ros-pkgs ros-humble-gazebo-msgs \
         ros-humble-slam-toolbox ros-humble-nav2-bringup ros-humble-nav2-map-server \
         ros-humble-cv-bridge ros-humble-rviz2 ros-humble-tf2-ros \
         python3-opencv python3-numpy python3-yaml; do
    dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p")
done
for c in tmux Xvfb xdotool import convert openssl rsync; do
    command -v "$c" >/dev/null 2>&1 || missing+=("$c")
done
if [ ${#missing[@]} -gt 0 ]; then
    echo "缺少：${missing[*]}"
    echo "按 ENVIRONMENT.md 第 7 节安装后重试"
    exit 1
fi

echo "== 2/6 复制 ROS 包 =="
mkdir -p "$WS/src"
rsync -a --delete "$ROOT/ros2_ws/src/home_patrol_system" "$WS/src/"
if [ -d "$ROOT/ros2_ws/src/wpr_simulation2" ]; then
    rsync -a "$ROOT/ros2_ws/src/wpr_simulation2" "$WS/src/"
fi

if [ "${SKIP_BUILD:-0}" != "1" ]; then
    echo "== 3/6 编译 =="
    cd "$WS"
    set +u
    source /opt/ros/humble/setup.bash
    set -u
    colcon build --packages-select home_patrol wpr_simulation2
else
    echo "== 3/6 跳过编译 =="
fi

echo "== 4/6 控制台 =="
mkdir -p "$DEST"
cp "$ROOT"/console/*.py "$DEST"/
cp "$ROOT"/console/*.txt "$DEST"/ 2>/dev/null || true
cp "$ROOT"/console/*.rviz "$DEST"/ 2>/dev/null || true

echo "== 5/6 证书 =="
if [ ! -f "$DEST/cert.pem" ] || [ ! -f "$DEST/key.pem" ]; then
    openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
        -keyout "$DEST/key.pem" -out "$DEST/cert.pem" \
        -subj "/CN=$(hostname)" >/dev/null 2>&1
    chmod 600 "$DEST/key.pem"
    echo "已生成自签名证书"
else
    echo "证书已存在，跳过"
fi

echo "== 6/6 systemd =="
cp "$ROOT/console/https-echo.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable https-echo >/dev/null 2>&1 || true
systemctl restart https-echo
sleep 2
echo -n "服务状态："
systemctl is-active https-echo || true
echo -n "本机自测："
curl -k -s -o /dev/null -w 'HTTP %{http_code}\n' https://127.0.0.1/ || echo '失败'

echo
echo "完成。宿主机侧执行 deploy/windows-portproxy.ps1 即可推到局域网。"
