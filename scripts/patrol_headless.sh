#!/bin/bash
# 无桌面时用：Xvfb 虚拟显示 + 巡航
export DISPLAY=${DISPLAY:-:98}
pgrep -f "Xvfb $DISPLAY" >/dev/null || { Xvfb $DISPLAY -screen 0 1280x800x24 >/tmp/xvfb.log 2>&1 & sleep 2; }
export LIBGL_ALWAYS_SOFTWARE=1
cd ~/ros2_ws && source install/setup.bash
exec ros2 launch home_patrol 02_patrol.launch.py use_rviz:=false
