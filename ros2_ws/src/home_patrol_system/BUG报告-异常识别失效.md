# BUG 报告：巡航能走完，但永远发现不了异常

日期：2026-12-15
项目：`home_patrol_system`（居家自主巡航系统 2.0）
状态：**未解决**。本报告只做记录与定位，供他人接手。

---

## 一句话

检测节点把每一帧激光都当成「位姿太旧」丢掉了，所以一帧都没算过。
位姿旧，是因为 AMCL 一直在丢激光扫描；AMCL 丢扫描，是因为 TF 里的
时间戳对不上。根因在时间基准，不在检测算法。

---

## 现象

- 巡航正常：三个航点依次到达，最后回到出生点，打印 `巡检结束`。
- 但全程 `发现异常 0 次`，`发现第 N 处异常` 一条都没有。
- 场景里放了一个大方块也检测不到，`anomaly/` 里没有照片，`evidence.log` 不生成。
- 检测节点反复打印两类日志：

```
诊断：扫描年龄 0.37 秒，位姿年龄 4.92 秒，丢弃 176 帧
位姿比激光落后 5.42 秒（上限 0.20），这一帧不参与判断（累计 401 帧）
```

- nav2 侧同时反复出现：

```
[amcl]: Message Filter dropping message: frame 'laser_link' at time 411.426
        for reason 'the timestamp on the message is earlier than all the data in the transform cache'
[tf_help]: Transform data too old when converting from map to odom
```

---

## 判定链：为什么还没判断就结束了

检测节点收到 `/scan` 后不直接算「有没有新东西」，而是先做位姿检查：

```
读 /scan
  → 查 TF：map ← laser_link
  → 算 tf_age = 扫描时间戳 − 所用 TF 时间戳
  → 若 tf_age > max_tf_age_s(0.20) → 直接 return，不算这一帧
  → 后面的「映射到地图格子、累计命中、连通块、面积、去重」全部不执行
```

位姿年龄长期 3 到 5 秒，超过 0.20 秒的阈值，所以每一帧都在第一道门槛被丢弃。
统计上：`丢弃` 计数从 176 涨到 501，正常应该一直为 0。

**这就是「方块没被检测」的直接原因**：方块在不在、多大，都没机会参与判断。

---

## 根因：`map→odom` 几秒才更新一次

已确认的事实（来自日志与参数读取）：

| 观察 | 值 |
|---|---|
| `/scan` 频率 | 9.3 Hz，正常 |
| 扫描年龄 | 0.33–0.45 秒（稳定） |
| TF 位姿年龄 | 2.8–5.4 秒（异常） |
| `/amcl transform_tolerance` | 1.0 |
| `/amcl update_min_d` / `update_min_a` | 0.25 / 0.2 |
| `/tf` 总频率 | 约 29 Hz |
| 广播者频率 | 约 26–27 Hz |

扫描是新鲜的，旧的是 `map→odom` 这个变换。AMCL 只在处理激光时发布它；
AMCL 把扫描丢掉了，所以它很久才发一次，检测读到的位置就停在几秒前。

**AMCL 为什么丢扫描**

AMCL 的消息过滤器拿「扫描时间戳」去 TF 缓存里找变换，找不到就丢，
理由是 `the timestamp on the message is earlier than all the data in the transform cache`。
也就是扫描时间比缓存里最老的变换还早。这只有在 TF 链路的时间基准不一致时才会发生。

**当前最可疑的一点**

- `robot_state_publisher` 的 `use_sim_time` 启动时是 `False`，其他节点都是 `True`。
- `tf2_monitor` 里 `odom`、`base_footprint` 的延迟约 1.797e9 秒（时间戳是仿真时间），
  而 `base_link`、`laser_link` 一带的延迟约 45.8 秒（时间戳是启动时的墙钟）。
- 也就是 `base_link→laser_link` 这串变换带了墙钟时间戳，和仿真时间的扫描对不上。

**尚未验证的部分**

- 在 `spawn_*.launch.py` 里给 `robot_state_publisher` 加 `use_sim_time: True`
  的补丁是否真的在启动时生效，还没有在启动瞬间确认过。
- 运行时 `ros2 param set` 改过（get 返回 True），但位姿年龄没变。
  可能因为已发布的变换不会重发；也可能这个节点本来就不是根因。
- `laser_link` 的变换到底在 `/tf` 还是 `/tf_static`，没有查。
- AMCL 的消息过滤器目标帧是哪个、它的 TF 缓存时长，没有确认。

---

## 为什么会有这个 BUG

两层原因。

**第一层：时间基准不统一**

`wpr_simulation2` 启动 `robot_state_publisher` 时没有传 `use_sim_time`，
默认用墙钟。激光、AMCL、检测节点都用仿真时间。
这个不一致不会让系统崩溃，导航甚至还能跑——因为导航用的是
`map→odom→base_footprint`，没有经过 `base_link→laser_link` 那条链。
只有 AMCL 的扫描过滤会用到那条链，于是它在后台一直丢帧，没有明显报错。

**第二层：检测节点把「算不了」当成了「没异常」**

我们后来加的 `max_tf_age_s`（位姿太旧就丢帧）本意是防误报——
之前用错位位姿硬算，导致满地图误报。这是对的。
但丢帧之后没有区分「这一帧被丢了」和「现场确实没有异常」：
最终只打印 `发现异常 0 次`，看起来和「空场景正常」一模一样。
**系统没有「检测当前不可用」的状态提示**，这是设计缺陷。

---

## 为什么这么多次没修好

按时间复盘，我的判断换了好几个方向，每次都没做完整验证就进入下一步：

1. 最初判断是「自带地图不含家具」→ 建了自己的地图。误报减少了，但检测仍失败。
2. 判断是「`free_thresh` 把未知区当空地」→ 改 0.10。这是真实的 bug，但不是本次原因。
3. 判断是「阈值太敏感」→ 加面积、连通块、去重、时间窗。
   这些让误报少了，但后来发现误报和漏检是同一根因的两种表现。
4. 判断是「位姿滞后」→ 加 `max_tf_age_s` 丢弃旧帧。误报停了，检测也停了——
   这一步是"用不检测换不误报"，我事先没把这个代价说清。
5. 判断是 `update_min_d` 门槛 → 被否定。
6. 判断是 `robot_state_publisher` 的 `use_sim_time` → 运行时改无效，
   写了启动补丁，但最后一轮运行仍失败，补丁是否生效未确认。

**过程中我的问题**（写在这里供接手的人避免）：

- 多次把推论当结论。例如"位姿滞后导致误报"当时只有时间戳证据，
  没有验证因果，就写成结论。
- 中途有几轮在没有结论的情况下反复让用户"再跑一次"，把验证成本转给用户。
- 有一次未经同意就改了启动文件，导致需要回退。
- 测量方法本身有错误：用墙钟去减仿真时间（`ros2 topic delay` 显示 57 年），
  误把取样间隔当成延迟。
- 每次修改只押一个原因，没有做对照实验（比如一次只开/关一个节点）。

---

## 给接手者的排查清单

按顺序做，每步只回答一个问题。

1. **确认补丁是否生效**
   启动巡航后立刻（不要手动 set）执行：
   ```bash
   ros2 param get /robot_state_publisher use_sim_time
   ```
   `False` → 补丁没生效，先解决启动参数。
   `True` → 进第 2 步。

2. **看时间戳到底在哪个话题**
   ```bash
   ros2 topic echo /tf_static --once | grep -E 'frame_id|child_frame_id' | head -40
   ros2 topic echo /tf --once | grep -E 'frame_id|child_frame_id' | head -40
   ```
   确认 `laser_link`、`base_link` 在 `/tf` 还是 `/tf_static`。

3. **看 AMCL 缺什么**
   ```bash
   ros2 topic info /scan --verbose
   ros2 param get /amcl use_sim_time
   ```
   并抓一次完整启动日志，看 AMCL 从第几秒开始丢消息。

4. **绕开 TF 做一次对照**
   暂停 AMCL，只用 slam_toolbox + 检测节点跑一段（或临时把 `max_tf_age_s`
   调到很大，看是否恢复报异常）。如果恢复，证明位姿来源是唯一问题。

5. **设计层要补的**
   - 检测节点加健康状态：`map→odom` 年龄大时对外报“检测不可用”，
     而不是静默输出 0 异常。
   - 统一所有节点的 `use_sim_time`，并在 `preflight.sh` 里检查。
   - AMCL 的 `transform_tolerance` / 过滤器缓存时长按实际延迟核对。

---

## 相关文件

| 文件 | 作用 |
|---|---|
| `home_patrol/src/map_diff_detector.py` | 判定逻辑、`max_tf_age_s` 门槛、诊断行 |
| `home_patrol/src/patrol_mission.py` | 巡航状态机、转向取景 |
| `home_patrol/src/anomaly_capture.py` | 抓拍存图 |
| `home_patrol/scripts/fix_wpr_sim_time_2.0.sh` | 给 wpr 的 spawn launch 打补丁 |
| `home_patrol/scripts/start_2.0.sh` | 菜单；第 8 项打补丁，第 4 项巡航前会检查补丁 |
| `home_patrol/config/patrol_params.yaml` | `max_tf_age_s`、阈值等 |

## 关键参数（当前值）

```yaml
map_diff_detector:
  max_tf_age_s: 0.20
  hit_window_s: 2.0
  min_hits: 5
  min_area_m2: 0.03
  map_clearance_m: 0.25
  dedup_radius: 1.5
```

## 复现方式

1. 菜单选 4 跑巡航（空场景即可）。
2. 观察诊断行：`位姿比激光落后 X 秒（上限 0.20）` 持续出现、`丢弃` 计数增长。
3. 即使往空地放一个 25 厘米的方块，也不会出现 `发现第 N 处异常`。
