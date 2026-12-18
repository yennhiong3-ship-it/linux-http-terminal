#!/bin/bash
# ============================================================
# 居家自主巡航系统 2.0 —— 启动菜单
#
# 用法（先编译，然后跑这一条）：
#   cd ~/ros2_ws && colcon build --packages-select home_patrol && source install/setup.bash
#   bash ~/ros2_ws/src/home_patrol_system/home_patrol/scripts/start_2.0.sh
#
# 本脚本不修改任何已有文件，只负责检查、安装、调用建图和巡航。
# ============================================================
# 注意：这里故意不开 set -u。
# ROS 的 setup.bash 内部会引用未定义变量，在 set -u 下会让整个脚本直接退出，
# 而且没有任何提示（stderr 被重定向了）。之前就是栽在这。
set -o pipefail

SYS_DIR="${HOME_PATROL_SYSTEM:-${HOME}/ros2_ws/src/home_patrol_system}"
PKG_DIR="${SYS_DIR}/home_patrol"
MAP_DIR="${SYS_DIR}/map"
ANOMALY_DIR="${SYS_DIR}/anomaly"
BACKUP_DIR="${HOME}/home_patrol_backup"

APT_LIST="ros-humble-slam-toolbox ros-humble-nav2-bringup ros-humble-nav2-map-server ros-humble-cv-bridge python3-opencv python3-numpy python3-yaml"
PKG_LIST="slam_toolbox nav2_bringup nav2_map_server rviz2 wpr_simulation2 home_patrol"
PY_LIST="rclpy cv_bridge cv2 numpy yaml tf2_ros"
FILE_LIST="src/map_diff_detector.py src/anomaly_capture.py src/patrol_mission.py src/teleop_and_save.py launch/01_mapping.launch.py launch/02_patrol.launch.py config/patrol_params.yaml config/waypoints.yaml"

ok()   { echo "  [OK]  $1"; }
bad()  { echo "  [缺]  $1"; }
warn() { echo "  [提醒] $1"; }
hint() { echo "        -> $1"; }
line() { echo "------------------------------------------------------------"; }

setup_env() {
    # source 期间临时关掉 nounset，source 完恢复原状
    local had_u=0
    case "$-" in
        *u*) had_u=1; set +u ;;
    esac

    if [ -z "${ROS_DISTRO:-}" ] && [ -f /opt/ros/humble/setup.bash ]; then
        # shellcheck disable=SC1091
        . /opt/ros/humble/setup.bash
    fi
    if [ -f "${HOME}/ros2_ws/install/setup.bash" ]; then
        # shellcheck disable=SC1091
        . "${HOME}/ros2_ws/install/setup.bash"
    fi

    if [ "$had_u" -eq 1 ]; then
        set -u
    fi
    return 0
}

# ---------------------------------------------------------------- 1 检查
check_env() {
    setup_env
    local fail=0
    echo
    line; echo " 1) 依赖与环境检查"; line

    if [ -n "${ROS_DISTRO:-}" ]; then
        ok "ROS 环境：${ROS_DISTRO}"
    else
        bad "ROS 环境没有 source"; hint "source /opt/ros/humble/setup.bash"; fail=$((fail+1))
    fi

    echo
    echo " 依赖包："
    local p
    for p in $PKG_LIST; do
        if ros2 pkg prefix "$p" >/dev/null 2>&1; then
            ok "包 $p"
        else
            bad "包 $p"; fail=$((fail+1))
            if [ "$p" = "wpr_simulation2" ]; then
                hint "这个要源码编译：把 wpr_simulation2 放进 ~/ros2_ws/src 后 colcon build"
            elif [ "$p" = "home_patrol" ]; then
                hint "选 5 重新编译"
            else
                hint "选 2 一键安装"
            fi
        fi
    done

    echo
    echo " Python 模块："
    local m
    for m in $PY_LIST; do
        if python3 -c "import $m" >/dev/null 2>&1; then
            ok "import $m"
        else
            bad "import $m"; fail=$((fail+1)); hint "选 2 一键安装"
        fi
    done

    echo
    echo " 项目文件："
    local f
    for f in $FILE_LIST; do
        if [ -f "${PKG_DIR}/${f}" ]; then
            ok "$f"
        else
            bad "$f"; fail=$((fail+1))
        fi
    done

    echo
    echo " 状态："
    local prefix
    prefix=$(ros2 pkg prefix home_patrol 2>/dev/null)
    if [ -n "$prefix" ]; then
        ok "已编译：$prefix"
        case "$prefix" in
            */ros2_ws/install/home_patrol) ;;
            *) warn "编译产物不在 ~/ros2_ws/install，可能是在别的目录编译的";;
        esac
    else
        bad "home_patrol 还没编译"; fail=$((fail+1)); hint "选 5 重新编译"
    fi

    if [ -f "${MAP_DIR}/home.yaml" ] && [ -f "${MAP_DIR}/home.pgm" ]; then
        ok "地图：${MAP_DIR}/home.pgm"
    else
        bad "地图：还没有"; fail=$((fail+1)); hint "选 3 建图"
    fi

    if [ -d "${ANOMALY_DIR}" ]; then
        ok "抓拍目录：${ANOMALY_DIR}"
    else
        warn "抓拍目录不存在，巡航时会自动建"
    fi

    echo
    line
    if [ "$fail" -eq 0 ]; then
        echo " 全部就绪。可以选 4 开始巡航。"
    else
        echo " 有 ${fail} 项不满足。缺包选 2，没编译选 5，没地图选 3。"
    fi
    line
}

# ---------------------------------------------------------------- 2 安装
install_deps() {
    echo
    line; echo " 2) 一键安装所有依赖"; line
    if ! command -v apt >/dev/null 2>&1; then
        bad "这台机器的包管理器不是 apt，装不了"; return
    fi
    echo " 将执行："
    echo "     sudo apt install -y ${APT_LIST}"
    echo
    local ans
    read -r -p " 确认安装？[y/N] " ans
    case "$ans" in
        y|Y) ;;
        *) echo " 已取消"; return ;;
    esac
    sudo apt update && sudo apt install -y $APT_LIST
    echo
    if command -v ros2 >/dev/null 2>&1; then
        ok "依赖安装结束"
    else
        bad "装完还是找不到 ros2，检查 ROS 环境"
    fi
    warn "wpr_simulation2 不在 apt 里，要源码编译"
}

# ---------------------------------------------------------------- 3 建图
# 结束后台启动的 launch。
# 关键：非交互 shell 里用 & 放到后台的命令，SIGINT 会被设成「忽略」（POSIX 规则），
# 所以 kill -INT 对直接后台启动的 ros2 launch 无效，wait 会永远卡住。
# 这里的做法是先在子 shell 里把 SIGINT 恢复成默认再 exec，让它能正常收信号。
stop_launch() {
    local pid="${1:-0}"
    [ "$pid" -le 1 ] && return 0

    kill -INT "$pid" 2>/dev/null      # 优雅退出：launch 会把子进程一起收掉
    local i
    for i in $(seq 1 15); do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
    done
    if kill -0 "$pid" 2>/dev/null; then
        warn "仿真 15 秒没退出，改用 SIGTERM"
        kill -TERM "$pid" 2>/dev/null
        sleep 3
    fi
    if kill -0 "$pid" 2>/dev/null; then
        warn "强制结束仿真"
        kill -KILL "$pid" 2>/dev/null
        hint "若 Gazebo 窗口还开着，手动执行：pkill -f gzserver"
    fi
    wait "$pid" 2>/dev/null
    return 0
}

do_mapping() {
    setup_env
    echo
    line; echo " 3) 建图"; line

    if ros2 node list 2>/dev/null | grep -q slam_toolbox; then
        bad "已经有建图在跑，先把它关掉再来"; return
    fi
    if [ ! -f "${HOME}/ros2_ws/install/setup.bash" ]; then
        bad "还没编译"; hint "选 5 重新编译"; return
    fi

    mkdir -p "$MAP_DIR"
    # 记下建图前地图的时间戳，用来判断这次到底存没存
    local before_mtime=""
    [ -f "${MAP_DIR}/home.pgm" ] && before_mtime=$(stat -c %Y "${MAP_DIR}/home.pgm" 2>/dev/null)
    local log="${HOME}/mapping_$(date +%H%M%S).log"
    echo " 启动仿真 + slam_toolbox（日志：$log）"
    ( trap - INT; exec ros2 launch home_patrol 01_mapping.launch.py ) > "$log" 2>&1 &
    local lpid=$!
    trap 'stop_launch "${lpid:-0}"' EXIT

    echo " 等待 /map 话题出现 ..."
    local i
    for i in $(seq 1 60); do
        if ros2 topic list 2>/dev/null | grep -qx "/map"; then
            ok "地图话题已就绪"; break
        fi
        if ! kill -0 "$lpid" 2>/dev/null; then
            bad "仿真启动失败"; echo " 日志末尾："; tail -20 "$log"; return
        fi
        sleep 2
    done

    echo
    echo " ================= 轮到你操作 ================="
    echo "  用键盘控制机器人，把每个房间走一遍。"
    echo "  w 前进  s 后退  a 左转  d 右转  x 停车"
    echo "  走完回到起点附近，按 j 保存并退出。"
    echo " ============================================="
    echo
    # 告诉遥控节点「是菜单调起的」，让它别再提示用户去敲 02 命令
    HOME_PATROL_MENU=1 ros2 run home_patrol teleop_and_save.py

    echo
    echo " 遥控窗口已退出，收尾仿真 ..."
    stop_launch "$lpid"
    trap - EXIT

    if [ -f "${MAP_DIR}/home.pgm" ] && [ -f "${MAP_DIR}/home.yaml" ] \
            && [ "$(stat -c %Y "${MAP_DIR}/home.pgm" 2>/dev/null)" != "${before_mtime}" ]; then
        mkdir -p "$BACKUP_DIR"
        local stamp
        stamp=$(date +%m%d_%H%M)
        cp "${MAP_DIR}/home.pgm" "${BACKUP_DIR}/home_${stamp}.pgm"
        cp "${MAP_DIR}/home.yaml" "${BACKUP_DIR}/home_${stamp}.yaml"
        ok "地图已生成"
        ok "已备份到 ${BACKUP_DIR}/home_${stamp}.*"
        echo
        echo " 顺手校验一下航点："
        python3 "${PKG_DIR}/scripts/check_waypoints.py" || true
    else
        if [ -f "${MAP_DIR}/home.pgm" ]; then
            warn "地图文件没有变化，这次没有保存（是不是按了 q？）"
        else
            bad "没找到地图文件，建图可能没保存成功"
        fi
        hint "看日志：$log"
    fi
}

# ---------------------------------------------------------------- 4 巡航
do_patrol() {
    setup_env
    echo
    line; echo " 4) 巡航"; line

    if [ ! -f "${MAP_DIR}/home.yaml" ]; then
        bad "还没有地图，巡航起不来"; hint "先选 3 建图"; return
    fi
    if ros2 node list 2>/dev/null | grep -q patrol_mission; then
        bad "巡航已经在跑了，先关掉再来"; return
    fi

    mkdir -p "$ANOMALY_DIR"
    echo " 地图：${MAP_DIR}/home.pgm"
    echo " 异常图片会存到：${ANOMALY_DIR}"
    echo

    # 检测能不能工作，取决于 robot_state_publisher 是否用仿真时间。
    # 它由 wpr_simulation2 启动，默认 use_sim_time=false，会把激光的 TF 时间戳
    # 变成墙钟时间，AMCL 丢扫描，map→odom 不更新，检测整帧丢弃。
    local wspawn
    wspawn="$(ros2 pkg prefix wpr_simulation2 2>/dev/null)/share/wpr_simulation2/launch"
    if [ -d "$wspawn" ] && ! grep -qs "'use_sim_time'" "$wspawn"/spawn_*.launch.py 2>/dev/null; then
        warn "robot_state_publisher 的 use_sim_time 补丁还没打"
        hint "先选 8 打补丁，否则检测会一直丢帧、永远不报异常"
    fi

    local rv="false"
    local ans
    read -r -p " 要开 RViz 看画面吗（吃性能）？[y/N] " ans
    case "$ans" in
        y|Y) rv="true" ;;
    esac

    echo
    echo " 启动中。按 Ctrl+C 结束巡航。"
    echo
    ros2 launch home_patrol 02_patrol.launch.py use_rviz:="$rv"

    echo
    line; echo " 本次结果"; line
    if ls "${ANOMALY_DIR}"/*.png >/dev/null 2>&1; then
        ls -lt "${ANOMALY_DIR}"/*.png | head -5
    else
        echo " 没有异常图片"
    fi
    if [ -f "${ANOMALY_DIR}/evidence.log" ]; then
        echo
        echo " 最近的异常取证记录："
        tail -5 "${ANOMALY_DIR}/evidence.log"
    fi
    line
}

# ---------------------------------------------------------------- 5 编译
build_pkg() {
    setup_env
    echo
    line; echo " 5) 重新编译 home_patrol"; line
    if [ ! -d "${HOME}/ros2_ws" ]; then
        bad "找不到 ~/ros2_ws"; return
    fi
    cd "${HOME}/ros2_ws" || return
    colcon build --packages-select home_patrol
    # shellcheck disable=SC1091
    . install/setup.bash
    local prefix
    prefix=$(ros2 pkg prefix home_patrol 2>/dev/null)
    if [ -n "$prefix" ]; then
        ok "编译完成：$prefix"
    else
        bad "编译完成但找不到包，看上面的报错"
    fi
}

# ---------------------------------------------------------------- 6 查看
view_anomalies() {
    echo
    line; echo " 6) 查看异常照片"; line

    shopt -s nullglob
    local files=("${ANOMALY_DIR}"/*.png)
    shopt -u nullglob

    if [ "${#files[@]}" -eq 0 ]; then
        echo " 还没有异常照片。"
        hint "先选 4 巡航，发现异常后会自动拍照"
        return
    fi

    echo " 目录：${ANOMALY_DIR}"
    echo " 共 ${#files[@]} 张"

    if [ -n "${DISPLAY:-}" ] && command -v nautilus >/dev/null 2>&1; then
        echo " 正在打开文件夹 ..."
        nautilus "${ANOMALY_DIR}" >/dev/null 2>&1 &
        echo " 看完关掉文件管理器，菜单还在。"
    elif [ -n "${DISPLAY:-}" ] && command -v xdg-open >/dev/null 2>&1; then
        echo " 正在打开文件夹 ..."
        xdg-open "${ANOMALY_DIR}" >/dev/null 2>&1 &
    else
        warn "没有图形界面，打不开文件夹"
        hint "手动打开：${ANOMALY_DIR}"
    fi
}

# ---------------------------------------------------------------- 7 清除
clear_anomalies() {
    echo
    line; echo " 7) 清除异常照片（从最早开始，可选张数）"; line

    shopt -s nullglob
    local files=("${ANOMALY_DIR}"/*.png)
    shopt -u nullglob
    local n="${#files[@]}"

    if [ "$n" -eq 0 ]; then
        echo " 没有异常照片。"
        return
    fi

    # 按修改时间从早到晚排好
    local all=()
    mapfile -t all < <(ls -1tr -- "${ANOMALY_DIR}"/*.png)

    echo " 目录：${ANOMALY_DIR}"
    echo " 共 ${n} 张，时间从早到晚（前 10 张）："
    local i=0
    local f=""
    for f in "${all[@]}"; do
        echo "   $(basename "$f")"
        i=$((i + 1))
        if [ "$i" -ge 10 ]; then break; fi
    done

    echo
    echo " 删除会从上面最早的那张开始，按张数往后数。"
    local ans=""
    read -r -p " 要删除几张（1-${n}，输入 0 取消）： " ans || true
    case "$ans" in
        ''|0) echo " 已取消"; return ;;
    esac
    case "$ans" in
        *[!0-9]*) bad "请输入数字"; return ;;
    esac
    if [ "$ans" -lt 1 ] || [ "$ans" -gt "$n" ]; then
        bad "张数要在 1 到 ${n} 之间"; return
    fi

    local del_count="$ans"
    echo
    echo " 将删除以下 ${del_count} 张："
    local k=0
    local victim=""
    for victim in "${all[@]}"; do
        echo "   $(basename "$victim")"
        k=$((k + 1))
        if [ "$k" -ge "$del_count" ]; then break; fi
    done
    echo
    echo " 同时会从 index.txt 里删掉对应的行。"
    echo " evidence.log 保留（取证记录，不是照片）。"
    echo
    local confirm=""
    read -r -p " 确认删除这 ${del_count} 张？[y/N] " confirm || true
    case "$confirm" in
        y|Y) ;;
        *) echo " 已取消"; return ;;
    esac

    if [ -f "${ANOMALY_DIR}/index.txt" ]; then
        local b=""
        for((k=0; k<del_count; k++)); do
            b=$(basename "${all[$k]}")
            grep -v -F -- "$b" "${ANOMALY_DIR}/index.txt" > "${ANOMALY_DIR}/.index.tmp" || true
            mv "${ANOMALY_DIR}/.index.tmp" "${ANOMALY_DIR}/index.txt"
        done
    fi

    for((k=0; k<del_count; k++)); do
        rm -f -- "${all[$k]}"
    done

    local left=$((n - del_count))
    ok "已删除 ${del_count} 张，剩 ${left} 张"
}

# ---------------------------------------------------------------- 8 时间基准补丁
fix_rsp_sim_time() {
    setup_env
    echo
    line; echo " 8) 修复 robot_state_publisher 的时间基准（补丁）"; line
    local script="${PKG_DIR}/scripts/fix_wpr_sim_time_2.0.sh"
    if [ ! -f "$script" ]; then
        bad "找不到补丁脚本：$script"
        return
    fi
    echo " 问题：wpr_simulation2 启动 robot_state_publisher 时没传 use_sim_time，"
    echo "       默认 false。它发的 TF 带墙钟时间戳，AMCL 会一直丢扫描，"
    echo "       导致 map→odom 不更新、检测永远不报异常。"
    echo
    echo " 补丁会改：wpr_simulation2 的 spawn_*.launch.py"
    echo "           给 robot_state_publisher 的 parameters 加 use_sim_time=True"
    echo "           每个文件先备份成 .bak，然后重新编译 wpr_simulation2。"
    echo
    local ans=""
    read -r -p " 确认打补丁？[y/N] " ans || true
    case "$ans" in
        y|Y) ;;
        *) echo " 已取消"; return ;;
    esac
    bash "$script" --rebuild
}

# ---------------------------------------------------------------- 菜单
status_line() {
    setup_env
    local map_state="无"
    [ -f "${MAP_DIR}/home.yaml" ] && map_state="有"
    local build_state="未编译"
    [ -n "$(ros2 pkg prefix home_patrol 2>/dev/null)" ] && build_state="已编译"
    local pic=0
    [ -d "${ANOMALY_DIR}" ] && pic=$(ls -1 "${ANOMALY_DIR}"/*.png 2>/dev/null | wc -l)
    echo " 状态：编译 ${build_state} ｜ 地图 ${map_state} ｜ 已有异常图 ${pic} 张"
}

main_menu() {
    # Ctrl+C 只结束正在跑的任务，不结束菜单本身。
    # 终端把 SIGINT 发给整个前台进程组，不接住的话这个脚本会跟着一起退出。
    trap 'echo; echo " 已中断当前任务，回到菜单。"' INT

    while true; do
        echo
        line
        echo "            居家自主巡航系统 2.0"
        line
        status_line
        line
        echo "  1) 检查依赖与文件（缺什么会提示）"
        echo "  2) 一键安装所有依赖"
        echo "  3) 建图（自动跑到遥控那一步）"
        echo "  4) 巡航（自动开始，异常自动记录）"
        echo "  5) 重新编译"
        echo "  6) 查看异常照片（打开文件夹）"
        echo "  7) 清除异常照片（选张数，从最早开始）"
        echo "  8) 修复时间基准补丁（robot_state_publisher use_sim_time）"
        echo "  q) 退出"
        line
        local choice=""
        read -r -p " 请输入序号： " choice || true
        case "$choice" in
            1) check_env ;;
            2) install_deps ;;
            3) do_mapping ;;
            4) do_patrol ;;
            5) build_pkg ;;
            6) view_anomalies ;;
            7) clear_anomalies ;;
            8) fix_rsp_sim_time ;;
            q|Q) echo " 再见"; exit 0 ;;
            *) echo " 无效输入，请输入 1-8 或 q" ;;
        esac
    done
}

if [ ! -t 0 ]; then
    echo "这个脚本需要在终端里直接运行（要读键盘输入）。"
    exit 1
fi

main_menu
