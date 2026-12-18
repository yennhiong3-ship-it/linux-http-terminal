# home_patrol_system

ROS 2 Humble 室内自主巡航系统。仿真环境用 `wpr_simulation2` 的 `robocup_home` 场景。

这一版按实测值配好了：出生点、航点、地图都验过，拷到 `~/ros2_ws/src/` 编译即可运行。

## 目录

```
home_patrol_system/
├── home_patrol/                    功能包
│   ├── config/waypoints.yaml       出生点 + 3 个航点（已按实测修正）
│   ├── config/patrol_params.yaml   全部阈值
│   ├── launch/01_mapping.launch.py 建图（可选）
│   ├── launch/02_patrol.launch.py  巡航 + 检测 + 抓拍
│   ├── scripts/preflight.sh        上机自检
│   ├── scripts/save_map.sh         保存地图
│   ├── scripts/check_waypoints.py  航点离线校验 + 自动找空位
│   └── src/                        四个 Python 节点
├── map/                            自己建的地图落这里（默认不用）
├── anomaly/                        抓拍图 + index.txt
├── README.md
└── RUN.md                           跑法（照抄即可）
```

## 四个节点

| 文件 | 干什么 |
|---|---|
| `src/map_diff_detector.py` | 激光点投影到静态地图，找「地图上通行、实际有障碍」的格子；带位置去重，同一处只报一次 |
| `src/anomaly_capture.py` | 收到异常信号后取相机一帧，存 PNG 到 `anomaly/`，并写 `index.txt` |
| `src/patrol_mission.py` | 巡航状态机：钉出生位姿 → 逐点导航 → 到位停留 → 走完回巢；带定位自检和单点超时 |
| `src/teleop_and_save.py` | 遥控建图用，按 `j` 暂停建图 + 存图 + 退出 |

## 三条功能

1. **建图**：`01_mapping.launch.py` 起 slam_toolbox，`teleop_and_save.py` 遥控走一圈，按 `j` 存成 `map/home.pgm` + `map/home.yaml`。默认不用做，包自带地图已配套。
2. **巡航 + 异常抓拍**：`02_patrol.launch.py` 一条命令起 Nav2 和三个节点。发现与地图不符的障碍 → 拍一张存 `anomaly/` → 继续巡航。
3. **固定出生点**：`config/waypoints.yaml` 的 `home` 段，实测值 `(-6.00, -0.50)`。启动时钉一次初始位姿，走完再导航回这个点。

## 已知限制

- 建图要人遥控，不是全自动探索。
- 启动靠命令行，没有图形按钮。
- 差异检测只认「这里多了东西」，不认「那是什么」；拍照是相机当时视角，不保证正对物体。
- 航点校验只保证「离障碍够远」，不保证「从这里走得过去」。

详细步骤和排错见 `RUN.md`。
