#!/bin/bash
# ============================================================
# save_map.sh —— 把建好的地图存到系统文件夹
# 用法（建图还在跑的时候，另开终端）：
#   bash ~/ros2_ws/src/home_patrol_system/home_patrol/scripts/save_map.sh
# 产物：~/ros2_ws/src/home_patrol_system/map/home.pgm
#       ~/ros2_ws/src/home_patrol_system/map/home.yaml
# 说明：map_saver_cli 订阅 /map（transient_local），
#       slam_toolbox 在跑就能拿到最后一帧，不用额外开节点。
# ============================================================
set -e

SYS_DIR="${HOME_PATROL_SYSTEM:-${HOME}/ros2_ws/src/home_patrol_system}"
MAP_DIR="${SYS_DIR}/map"
mkdir -p "${MAP_DIR}"

echo "[1/3] 保存栅格地图到 ${MAP_DIR}/home"
# free_thresh 用 0.10 而不是常用的 0.25：
# slam_toolbox 存出来的未知像素是 205，换算占用概率是 0.196。
# 阈值设 0.25 时 0.196 < 0.25，未知区会被读成「空地」，
# 于是雷达扫到那些没扫到过的家具时会被判成新障碍，满地图误报。
# 设 0.10 才能让 0.196 落在区间中间，被正确识别为「未知」而跳过。
ros2 run nav2_map_server map_saver_cli \
  -f "${MAP_DIR}/home" \
  --ros-args -p use_sim_time:=true \
             -p save_map_timeout:=10.0 \
             -p free_thresh:=0.10 \
             -p occupied_thresh:=0.65

echo "[2/3] 校验产物"
ls -lh "${MAP_DIR}/home.pgm" "${MAP_DIR}/home.yaml"

echo "[3/3] 备份到项目外（整份覆盖源码目录时不会丢）"
BACKUP_DIR="${HOME}/home_patrol_backup"
mkdir -p "${BACKUP_DIR}"
STAMP=$(date +%Y%m%d_%H%M)
cp "${MAP_DIR}/home.pgm"  "${BACKUP_DIR}/home_${STAMP}.pgm"
cp "${MAP_DIR}/home.yaml" "${BACKUP_DIR}/home_${STAMP}.yaml"
ls -lh "${BACKUP_DIR}/home_${STAMP}."*

echo "完成。下一步：ros2 launch home_patrol 02_patrol.launch.py"
