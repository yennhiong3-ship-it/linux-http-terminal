# 从零开始跑通（新机器照做）

假设：一台干净的 Ubuntu 22.04（虚拟机也行），已装 ROS 2 Humble 桌面版，
已有能跑的 `wpr_simulation2`（`ros2 pkg prefix wpr_simulation2` 有输出）。

全部功能 = 建图 + 巡航 + 差异检测 + 转向取景抓拍 + 回出生点。

---

## 这套系统由什么组成

```
home_patrol_system/
├── home_patrol/                     ROS 2 包
│   ├── config/waypoints.yaml        出生点 + 3 个航点
│   ├── config/patrol_params.yaml    全部阈值
│   ├── launch/01_mapping.launch.py  建图
│   ├── launch/02_patrol.launch.py   巡航（含检测、抓拍）
│   ├── scripts/preflight.sh         上机自检
│   ├── scripts/save_map.sh          保存地图（带备份）
│   ├── scripts/check_waypoints.py   航点离线校验
│   └── src/
│       ├── teleop_and_save.py       遥控建图，按 j 存图
│       ├── patrol_mission.py        巡航状态机 + 转向取景
│       ├── map_diff_detector.py     雷达对比地图，找差异
│       └── anomaly_capture.py       收到触发就拍一张
├── map/                             建好的地图落这里
└── anomaly/                         抓拍图 + index.txt + evidence.log
```

数据流：

```
Gazebo 场景 ──/scan──► map_diff_detector ◄──/map── Nav2 map_server
                            │
                            │ /home_patrol/anomaly_pose（异常中心）
                            ▼
                     patrol_mission ──► 取消目标 → 转向对准
                            │
                            │ /home_patrol/capture
                            ▼
                     anomaly_capture ◄──相机──► anomaly/*.png
                            │
                            └──► patrol_mission 重发原目标，继续巡航
```

---

## 第 1 步：装依赖

```bash
sudo apt update
# 业务包本身要的
sudo apt install -y ros-humble-slam-toolbox ros-humble-nav2-bringup \
                    ros-humble-nav2-map-server ros-humble-cv-bridge \
                    python3-opencv python3-numpy python3-yaml
# 网页控制台额外要的
sudo apt install -y ros-humble-desktop ros-humble-gazebo-ros-pkgs ros-humble-rviz2 \
                    tmux xvfb xdotool imagemagick openssl
```

版本对应关系、宿主侧 netsh 转发、证书生成、自检命令见仓库根目录 `ENVIRONMENT.md`。

## 第 2 步：放文件 + 补权限

```bash
cp -r "/media/$USER/<U盘名>/home_patrol_system" ~/ros2_ws/src/

chmod +x ~/ros2_ws/src/home_patrol_system/home_patrol/src/*.py
chmod +x ~/ros2_ws/src/home_patrol_system/home_patrol/scripts/*.sh
```

## 第 3 步：编译

```bash
cd ~/ros2_ws
colcon build --packages-select home_patrol
source install/setup.bash
```

期望：`Summary: 1 package finished`。
注意提示符必须是 `~/ros2_ws$`，在家目录编译会把产物落到 `~/install`。

## 第 4 步：自检

```bash
bash ~/ros2_ws/src/home_patrol_system/home_patrol/scripts/preflight.sh
```

期望：`失败 1 项`。那一条是「地图不存在」，正常，做完第 5 步就没红项。

---

## 第 5 步：建图（只做一次）

**终端 A**：

```bash
cd ~/ros2_ws && source install/setup.bash
ros2 launch home_patrol 01_mapping.launch.py
```

**终端 B**：

```bash
cd ~/ros2_ws && source install/setup.bash
ros2 run home_patrol teleop_and_save.py
```

| 键 | 作用 |
|---|---|
| `w` / `s` | 前进 / 后退 |
| `a` / `d` | 左转 / 右转 |
| `x` | 停车 |
| `j` | 暂停建图 + 保存 + 退出 |
| `q` | 退出不保存 |

走遍每个房间，**回到起点附近**让地图闭环，按 `j`。

期望：

```
已暂停建图，地图冻结
开始保存：.../map/home.pgm / .../map/home.yaml
保存完成：
  .../map/home.pgm（N 字节）
  .../map/home.yaml
地图已保存，本窗口可以关掉了。
```

**立刻备份**（上次就是因为没备份丢过）：

```bash
mkdir -p ~/home_patrol_backup
cp ~/ros2_ws/src/home_patrol_system/map/home.pgm  ~/home_patrol_backup/
cp ~/ros2_ws/src/home_patrol_system/map/home.yaml ~/home_patrol_backup/
```

看图确认家具在不在：

```bash
eog ~/ros2_ws/src/home_patrol_system/map/home.pgm &
```

存完图，**把终端 A 按 Ctrl+C 关掉**。不关的话 `slam_toolbox` 会和 AMCL 抢着发 `map→odom`。

## 第 6 步：校验航点

```bash
python3 ~/ros2_ws/src/home_patrol_system/home_patrol/scripts/check_waypoints.py
```

期望四个点全部 `可通行` 且离障碍 > 0.35 m。

不合格时加 `--fix` 自动挪到附近空位（`home` 不会被自动改），然后重新编译。

---

## 第 7 步：巡航（验证建图、导航、回巢）

```bash
cd ~/ros2_ws && source install/setup.bash
ros2 launch home_patrol 02_patrol.launch.py use_rviz:=false
```

启动参数：

| 参数 | 默认 | 作用 |
|---|---|---|
| `use_rviz` | `true` | 虚拟机吃力就设 `false` |
| `system_dir` | `~/ros2_ws/src/home_patrol_system` | 数据目录 |
| `map_file` | 自动挑 | 显式指定地图 yaml |

**开场三十秒该看到**

```
收到地图：W x H，分辨率 0.050 m，原点 (...) frame=map
地图障碍外留 5 格（0.25 m）不判异常，最小异常面积 0.030 m² = 12 格
抓拍节点就绪，输出目录：.../anomaly
巡航任务节点启动，等 Nav2 动作服务器 ...
Nav2 动作服务器已上线，先设定出生点位
出生点位已发布：(-6.00, -0.50, 0.00 rad)
下发目标：wp1  (...)
```

`下发目标：wp1` 之后机器人在 Gazebo 里走。之后每几十秒一条 `到达目标（状态 4）`。

**收尾**

```
巡检结束：走完 3 个航点，发现异常 0 次，已回到出生点位
已发出结束信号，检测与抓拍节点停止工作。本窗口可以 Ctrl+C 关闭。
```

看到最后一行，终端应当彻底安静。

---

## 第 8 步：造一次异常（验证检测 + 取景 + 抓拍）

巡航跑着的时候，在 Gazebo 左侧 `Insert` 拖一个**25 厘米以上**的箱子，放在航点之间的**空地中央**，离任何家具至少半米。

期望日志顺序（五行）：

```
发现第 1 处异常：N 格与地图不符，中心 (x.xx, y.xx)，已通知抓拍
异常在 (x.xx, y.xx)，暂停巡航转向取景
取景完成（已对准，误差 0.05 rad），触发抓拍
已保存异常图：.../anomaly/2026-...png（累计 1 张）
取景结束，继续原来的目标：wp2
```

然后机器人继续走。同一个箱子不会拍第二张，日志里可能出现：

```
异常中心 (...) 与已拍摄的 (...) 相距 0.6x m，判为同一处，不再重复取景拍照
```

那是去重在生效，正常。

---

## 第 9 步：验收

```bash
ls -lh ~/ros2_ws/src/home_patrol_system/map/
ls -lh ~/ros2_ws/src/home_patrol_system/anomaly/
cat ~/ros2_ws/src/home_patrol_system/anomaly/index.txt
cat ~/ros2_ws/src/home_patrol_system/anomaly/evidence.log
eog "$(ls -t ~/ros2_ws/src/home_patrol_system/anomaly/*.png | head -1)" &
```

| # | 检查 | 通过标准 |
|---|---|---|
| 1 | 编译 | `Summary: 1 package finished` |
| 2 | 自检 | 只有地图那一条红（首次） |
| 3 | 建图 | `map/home.pgm` + `home.yaml` 存在，图上见得到家具 |
| 4 | 航点 | 四个点全 `可通行` |
| 5 | 巡航 | 三次 `到达目标（状态 4）` |
| 6 | 回巢 | `已回到出生点位` |
| 7 | 收尾 | `已发出结束信号` 之后终端不再刷日志 |
| 8 | 检测 | 加箱子后出现 `发现第 N 处异常` |
| 9 | 取景 | `取景完成（已对准...）`，照片里箱子在画面中间 |
| 10 | 去重 | 同一箱子只有一张 png |
| 11 | 索引 | `index.txt` 行数 = png 张数 |

11 项全过，功能完整。

---

## 参数在哪调

全在 `home_patrol/config/patrol_params.yaml`，改完必须 `colcon build` 才生效。

| 参数 | 默认 | 调大/调小的后果 |
|---|---|---|
| `min_area_m2` | 0.03 | 调大：小东西检测不到；调小：噪声误报 |
| `map_clearance_m` | 0.25 | 调大：贴墙的物体检测不到；调小：墙边误报 |
| `max_tf_age_s` | 0.20 | 位姿太旧就丢帧。调大能多判几帧，但可能拿错位姿 |
| `hit_window_s` | 2.0 | 命中只在此时段内累计 |
| `dedup_radius` | 1.5 | 同一处只报一次的范围 |
| `capture_dedup_radius` | 1.5 | 同一处只拍一次的范围 |
| `align_tolerance_rad` | 0.15 | 取景对准精度（约 8.6 度） |
| `waypoint_timeout_s` | 60 | 单点走不通多久放弃 |
| `auto_stop_on_finish` | true | 结束后是否让检测/抓拍停手 |

---

## 出问题了查这里

| 现象 | 处理 |
|---|---|
| `Package 'home_patrol' not found` | 在家目录编译了。`cd ~/ros2_ws` 重新编译 |
| `定位自检不通过：当前位姿...在地图范围外` | `home` 不对，用 `gz model -m wpb_home -p` 重测 |
| 一直刷 `位姿比激光落后` | 位姿链路失效，检测停摆。先 Ctrl+C，看 `ros2 topic delay /scan` |
| `放弃当前航点：超过 60 秒没到达` | 那个点走不通，把 `waypoint_timeout_s` 降到 30 更快跳点 |
| 满地图误报 | 先查 `map/home.yaml` 的 `free_thresh` 是否 0.10；再考虑重建图 |
| 贴墙的箱子检测不到 | 正常，`map_clearance_m` 挡住了。放到空地中央测 |
| 箱子被拍两次 | 三个 `dedup_radius` 同时调大到 2.0 |
| 照片里看不到箱子 | 看 `align_before_capture` 是否为 true；再看 `取景完成` 那行的误差 |
| 改了 yaml 不生效 | 节点读 `install` 里那份，重新 `colcon build` |

---

## 已知限制

- 建图要人遥控，不是自动探索。
- 启动靠命令行，没有图形按钮。
- 只认「这里多了东西」，不认「那是什么」。
- 雷达只扫 0.15 米高的水平面，贴地薄片、悬空物检测不到。
- 贴墙 25 厘米内的东西不判。
- 取景靠转向，不调整俯仰，物体太低时可能偏出画面。
