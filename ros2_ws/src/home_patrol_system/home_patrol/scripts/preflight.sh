#!/bin/bash
# ============================================================
# preflight.sh —— 上机自检
# 不启仿真，先把「这台机器能不能跑」查一遍。
# 用法：bash ~/ros2_ws/src/home_patrol_system/home_patrol/scripts/preflight.sh
# ============================================================

SYS_DIR="${HOME_PATROL_SYSTEM:-${HOME}/ros2_ws/src/home_patrol_system}"
PASS=0
FAIL=0

ok()   { echo "[OK]   $1"; PASS=$((PASS+1)); }
bad()  { echo "[FAIL] $1"; FAIL=$((FAIL+1)); }
note() { echo "       -> $1"; }

echo "================ 1. ROS 环境 ================"
if [ -n "${ROS_DISTRO}" ]; then
  ok "ROS_DISTRO=${ROS_DISTRO}"
  [ "${ROS_DISTRO}" = "humble" ] || bad "不是 Humble，本系统按 Humble 写，API 可能有出入"
else
  bad "ROS_DISTRO 为空，没 source"
  note "source /opt/ros/humble/setup.bash"
fi
echo "       LANG=${LANG}"
echo "       PYTHONUTF8=$(python3 -c 'import sys;print(sys.getfilesystemencoding())' 2>/dev/null)"

echo
echo "================ 2. 依赖包 ================"
for p in wpr_simulation2 nav2_bringup nav2_map_server slam_toolbox rviz2 home_patrol; do
  if ros2 pkg prefix "$p" >/dev/null 2>&1; then
    ok "包 $p"
  else
    bad "包 $p 找不到"
    case "$p" in
      slam_toolbox)    note "sudo apt install ros-humble-slam-toolbox" ;;
      nav2_bringup)    note "sudo apt install ros-humble-nav2-bringup" ;;
      nav2_map_server) note "sudo apt install ros-humble-nav2-map-server" ;;
      home_patrol)     note "cd ~/ros2_ws && colcon build --packages-select home_patrol && source install/setup.bash" ;;
      wpr_simulation2) note "把 wpr_simulation2 源码放进 ~/ros2_ws/src 后 colcon build" ;;
    esac
  fi
done

echo
echo "================ 3. Python 模块 ================"
for m in rclpy cv_bridge cv2 numpy yaml tf2_ros; do
  if python3 -c "import $m" >/dev/null 2>&1; then
    ok "import $m"
  else
    bad "缺 python 模块 $m"
    note "sudo apt install python3-opencv python3-numpy python3-yaml ros-humble-cv-bridge"
  fi
done

echo
echo "================ 4. 地图文件 ================"
SIM_MAP="$(ros2 pkg prefix wpr_simulation2 2>/dev/null)/share/wpr_simulation2/maps/map.yaml"
if [ -f "${SYS_DIR}/map/home.yaml" ] && [ -f "${SYS_DIR}/map/home.pgm" ]; then
  ok "用自己建的地图：${SYS_DIR}/map/home.pgm"
  grep -E '^(image|resolution)' "${SYS_DIR}/map/home.yaml" | sed 's/^/       /'
elif [ -f "${SIM_MAP}" ]; then
  ok "自己还没建图，02 launch 会自动用包里自带的图："
  echo "       ${SIM_MAP}"
  grep -E '^(image|resolution)' "${SIM_MAP}" | sed 's/^/       /'
else
  bad "两张图都没有，巡航模式起不来"
  note "先建图：ros2 launch home_patrol 01_mapping.launch.py，再跑 save_map.sh"
fi

echo
echo "================ 5. anomaly 目录 ================"
if [ -d "${SYS_DIR}/anomaly" ]; then
  ok "抓拍目录存在：${SYS_DIR}/anomaly"
  echo "       已有图片 $(ls -1 "${SYS_DIR}/anomaly"/*.png 2>/dev/null | wc -l) 张"
else
  bad "抓拍目录不存在（节点启动时会自动建）"
  note "mkdir -p ${SYS_DIR}/anomaly"
fi

echo
echo "================ 6. 航点文件 ================"
WP="$(ros2 pkg prefix home_patrol 2>/dev/null)/share/home_patrol/config/waypoints.yaml"
if [ -f "${WP}" ]; then
  ok "航点文件：${WP}"
  python3 - "${WP}" <<'PY'
import sys, yaml
d = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
h = d.get('home', {})
w = d.get('waypoints', [])
print("       出生点 (%.2f, %.2f)，航点 %d 个" % (h.get('x', 0), h.get('y', 0), len(w)))
PY
else
  bad "航点文件找不到，先编译 home_patrol"
fi

echo
echo "================ 7. launch 要用的仿真文件 ================"
SIM_SHARE="$(ros2 pkg prefix wpr_simulation2 2>/dev/null)/share/wpr_simulation2"
for f in "launch/robocup_home.launch.py" "config/nav2_params.yaml"; do
  if [ -f "${SIM_SHARE}/${f}" ]; then
    ok "存在 ${f}"
  else
    bad "缺 ${SIM_SHARE}/${f}"
    case "$f" in
      *robocup_home*) note "01/02 launch 都要它，缺了就拉不起场景" ;;
      *nav2_params*)  note "02 launch 要用它当 Nav2 参数，缺了 Nav2 起不来" ;;
    esac
  fi
done

echo
echo "================ 结论 ================"
echo "通过 ${PASS} 项，失败 ${FAIL} 项"
if [ "${FAIL}" -eq 0 ]; then
  echo "可以开始：ros2 launch home_patrol 02_patrol.launch.py"
else
  echo "先修上面的 [FAIL]。"
fi
