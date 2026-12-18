#!/bin/bash
# ============================================================
# fix_wpr_sim_time_2.0.sh —— 修正 robot_state_publisher 的 use_sim_time
#
# 背景：
#   wpr_simulation2 的 spawn_*.launch.py 启动 robot_state_publisher 时
#   没有传 use_sim_time，默认 false。它用墙钟时间发 TF，
#   而激光、AMCL 都用仿真时间。AMCL 的消息过滤器拿仿真时间去找变换，
#   发现比缓存里所有数据都早，就把扫描丢掉；
#   不处理扫描 → map→odom 不更新 → 检测节点把整帧丢弃 → 永远不报异常。
#
# 做法：
#   给 spawn_*.launch.py 里 robot_state_publisher 的 parameters 字典
#   加上 'use_sim_time': True。原文件备份为 .bak。
#   可重复执行，已改过的会跳过。
#
# 用法：
#   bash fix_wpr_sim_time_2.0.sh            打补丁（改 install 里的副本）
#   bash fix_wpr_sim_time_2.0.sh --rebuild  打补丁后重新编译 wpr_simulation2
#   bash fix_wpr_sim_time_2.0.sh --revert   从 .bak 还原
# ============================================================
set -o pipefail

REVERT=0
REBUILD=0
for a in "$@"; do
    case "$a" in
        --revert) REVERT=1 ;;
        --rebuild) REBUILD=1 ;;
        *) echo "未知参数：$a"; exit 1 ;;
    esac
done

# 找 wpr_simulation2 的 install 前缀
PREFIX=""
if command -v ros2 >/dev/null 2>&1; then
    PREFIX=$(ros2 pkg prefix wpr_simulation2 2>/dev/null)
fi
if [ -z "$PREFIX" ]; then
    PREFIX="$HOME/ros2_ws/install/wpr_simulation2"
fi

INSTALL_LAUNCH="$PREFIX/share/wpr_simulation2/launch"
SRC_LAUNCH="$HOME/ros2_ws/src/wpr_simulation2/launch"

if [ ! -d "$INSTALL_LAUNCH" ] && [ ! -d "$SRC_LAUNCH" ]; then
    echo "[失败] 找不到 wpr_simulation2 的 launch 目录"
    echo "       试过：$INSTALL_LAUNCH"
    echo "             $SRC_LAUNCH"
    echo "       请先 source ~/ros2_ws/install/setup.bash 再来"
    exit 1
fi

echo "install: $INSTALL_LAUNCH"
echo "src    : $SRC_LAUNCH"
echo

if [ "$REVERT" -eq 1 ]; then
    python3 - "$INSTALL_LAUNCH" "$SRC_LAUNCH" <<'PY'
import glob, os, shutil, sys
n = 0
for d in sys.argv[1:]:
    for b in sorted(glob.glob(os.path.join(d, 'spawn_*.launch.py.bak'))):
        target = b[:-4]
        shutil.copy2(b, target)
        print('已还原：', target)
        n += 1
print('共还原', n, '个文件')
PY
else
    python3 - "$INSTALL_LAUNCH" "$SRC_LAUNCH" <<'PY'
import glob, os, shutil, sys

needle = "'robot_description': robot_description"
n_changed = 0

for d in sys.argv[1:]:
    if not os.path.isdir(d):
        print('目录不存在，跳过：', d)
        continue
    for p in sorted(glob.glob(os.path.join(d, 'spawn_*.launch.py'))):
        with open(p, encoding='utf-8') as f:
            s = f.read()
        if "'use_sim_time'" in s:
            print('已含 use_sim_time，跳过：', p)
            continue
        if needle not in s:
            print('不含 robot_description，跳过：', p)
            continue
        shutil.copy2(p, p + '.bak')
        s = s.replace(needle,
                      needle + ",\n                'use_sim_time': True",
                      1)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(s)
        print('已改：', p)
        n_changed += 1

print('共修改', n_changed, '个文件')
PY
fi

if [ "$REBUILD" -eq 1 ] && [ "$REVERT" -eq 0 ]; then
    echo
    echo "重新编译 wpr_simulation2 ..."
    cd "$HOME/ros2_ws" && colcon build --packages-select wpr_simulation2
fi

echo
echo "下一步："
echo "  cd ~/ros2_ws && source install/setup.bash"
echo "  bash ~/ros2_ws/src/home_patrol_system/home_patrol/scripts/start_2.0.sh  → 选 4"
echo "  看诊断行的「位姿年龄」是否降到 0.2 秒以内"
