#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""map_diff_detector —— 地图差异化检测

做一件事：把实时激光点投影到 Nav2 的静态地图坐标系里，
把「静态地图判为通行、激光却实际扫到障碍」的格子累加起来，
数量过阈值就判为一次异常，通知抓拍节点。

输入：
  /map    (nav_msgs/OccupancyGrid)   Nav2 的静态地图，transient_local
  /scan   (sensor_msgs/LaserScan)    雷达
输出：
  /home_patrol/anomaly       (std_msgs/Bool)          异常触发信号
  /home_patrol/anomaly_pose  (geometry_msgs/PoseStamped) 异常中心点，map 坐标系

说明：
  这里只比对静态地图，不看代价地图。所以机器人自己走过的路径、
  临时走过的行人，只要不落在「地图上标为通行」的格子上，就不会误报。
"""

import json
import math
import os
import shutil
import time

import cv2
import numpy as np
import rclpy
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.time import Time
from tf2_ros import ConnectivityException, ExtrapolationException, LookupException

from cv_bridge import CvBridge

import tf2_ros
from geometry_msgs.msg import PoseStamped
from nav_msgs.msg import OccupancyGrid
from sensor_msgs.msg import Image, LaserScan
from std_msgs.msg import Bool
from visualization_msgs.msg import Marker, MarkerArray


class MapDiffDetector(Node):

    def __init__(self):
        super().__init__('map_diff_detector')

        self.declare_parameter('map_topic', '/map')
        self.declare_parameter('scan_topic', '/scan')
        self.declare_parameter('camera_topic', '/kinect2/qhd/image_raw')
        self.declare_parameter('free_thresh', 50)
        self.declare_parameter('min_range', 0.30)
        self.declare_parameter('max_range', 6.00)
        self.declare_parameter('min_hits', 5)
        self.declare_parameter('min_cells', 8)
        self.declare_parameter('min_area_m2', 0.03)
        self.declare_parameter('map_clearance_m', 0.25)
        self.declare_parameter('map_edge_margin_m', 0.35)
        self.declare_parameter('min_thickness_m', 0.09)
        self.declare_parameter('max_tf_age_s', 0.20)
        self.declare_parameter('hit_window_s', 2.0)
        self.declare_parameter('evidence_file',
                               '~/ros2_ws/src/home_patrol_system/anomaly/evidence.log')
        self.declare_parameter('cooldown_s', 10.0)
        self.declare_parameter('dedup_radius', 1.5)
        self.declare_parameter('anomaly_dir',
                               '~/ros2_ws/src/home_patrol_system/anomaly')
        self.declare_parameter('allow_latest_tf', True)
        # 已知静态差异点：地图与场景本身就差一块的地方（墙/家具边沿内缩），
        # 每轮都会在同一个坐标冒出来。格式 "x,y;x,y"，落在半径内的簇不上报。
        self.declare_parameter('ignore_points', '')
        self.declare_parameter('ignore_radius', 0.30)

        self.free_thresh = int(self.get_parameter('free_thresh').value)
        self.min_range = float(self.get_parameter('min_range').value)
        self.max_range = float(self.get_parameter('max_range').value)
        self.min_hits = int(self.get_parameter('min_hits').value)
        self.min_cells = int(self.get_parameter('min_cells').value)
        self.min_area_m2 = float(self.get_parameter('min_area_m2').value)
        self.map_clearance_m = float(self.get_parameter('map_clearance_m').value)
        self.map_edge_margin_m = float(
            self.get_parameter('map_edge_margin_m').value)
        self.min_thickness_m = float(
            self.get_parameter('min_thickness_m').value)
        self.max_tf_age_s = float(self.get_parameter('max_tf_age_s').value)
        self.hit_window_s = float(self.get_parameter('hit_window_s').value)
        self.evidence_file = os.path.expanduser(
            self.get_parameter('evidence_file').value)
        self.anomaly_dir = os.path.expanduser(
            self.get_parameter('anomaly_dir').value)
        self.last_tf_age = 0.0
        self.last_scan_age = 0.0
        self.tf_too_old = 0
        self.tf_age_sum = 0.0
        self.tf_age_frames = 0
        self.cooldown_s = float(self.get_parameter('cooldown_s').value)
        # 同一处异常只记一次：和已记录点距离小于这个半径就跳过，换角度看到也不重复
        self.dedup_radius = float(self.get_parameter('dedup_radius').value)
        self.ignore_radius = float(self.get_parameter('ignore_radius').value)
        self.ignore_points = []
        for _it in str(self.get_parameter('ignore_points').value).split(';'):
            _it = _it.strip()
            if not _it:
                continue
            try:
                _ix, _iy = [float(v) for v in _it.split(',')]
            except ValueError:
                continue
            self.ignore_points.append((_ix, _iy))
        self.records = []          # [(x, y), ...] 已记录过的异常位置
        self.repeat_count = 0      # 被去重挡下的次数，用于日志
        # ---- 结构化异常记录（网页端实时联合窗口与最终汇总都读它） ----
        self.robot_pose = None     # (x, y, yaw) 最近一帧机器人位姿，画朝向箭头用
        self.anomalies = []        # 本轮每一处异常一条 dict
        self.cam_pending = None    # 等车头对准后再抓的第一视角任务
        self.shapes = []           # [(id, contour_px, (u, v))] 供整张图上画所有轮廓
        self.json_path = os.path.join(self.anomaly_dir, 'anomalies.json')
        self.cam_meta = '/tmp/rosview/cam.json'
        # 机器人自身 kinect 的第一视角画面（gazebo 相机 sensor 出的真实图像）
        self.cv_bridge = CvBridge()
        self.latest_img = None
        self.last_img_t = 0.0
        try:
            os.makedirs(self.anomaly_dir, exist_ok=True)
            self.dump_json()       # 每轮启动清空，网页只可能看到本次的
        except Exception:
            pass
        self.allow_latest_tf = bool(self.get_parameter('allow_latest_tf').value)
        self.tf_latest_count = 0   # 走退化路径的帧数
        self.occ_cell_thresh = max(self.free_thresh + 1, 65)
        self.ignore_mask = None    # 地图障碍 + 膨胀区
        self.min_area_cells = 1

        # 地图缓存
        self.grid = None          # np.int8, shape = (height, width)
        self.res = 0.05
        self.origin_x = 0.0
        self.origin_y = 0.0
        self.width = 0
        self.height = 0
        self.map_frame = 'map'

        # 差异格计数器 {(cx, cy): hits}
        self.hits = {}
        self.last_emit = -1.0e9
        self.scan_count = 0
        self._map_warn_at = 0.0

        # /map 是 transient_local，晚加入也能拿到最后一帧
        map_qos = QoSProfile(depth=1,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL,
                             reliability=ReliabilityPolicy.RELIABLE)
        # 仿真激光一般按 sensor_data 发布，用 best_effort
        scan_qos = QoSProfile(depth=5,
                              durability=DurabilityPolicy.VOLATILE,
                              reliability=ReliabilityPolicy.BEST_EFFORT)

        self.create_subscription(OccupancyGrid,
                                 self.get_parameter('map_topic').value,
                                 self.on_map, map_qos)
        self.create_subscription(LaserScan,
                                 self.get_parameter('scan_topic').value,
                                 self.on_scan, scan_qos)

        # 机器人头上 kinect 的实时画面：异常发生的那一刻直接存这一帧，
        # 才是真正的「第一视角实拍」，而不是旁观视角的 rviz 截图。
        img_qos = QoSProfile(depth=3,
                             durability=DurabilityPolicy.VOLATILE,
                             reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(Image,
                                 self.get_parameter('camera_topic').value,
                                 self.on_image, img_qos)

        self.pub_anomaly = self.create_publisher(Bool, '/home_patrol/anomaly', 10)
        self.pub_pose = self.create_publisher(PoseStamped, '/home_patrol/anomaly_pose', 10)
        # 给 rviz 用：发现一处就在地图上立一个红球加编号，
        # 这样「相机画面」那张图里也能直接看到物体在哪
        self.pub_marker = self.create_publisher(
            MarkerArray, '/home_patrol/anomaly_marker', 10)

        # 巡航完成后任务节点会发这个信号，收到就彻底停止判断与刷日志
        self.finished = False
        done_qos = QoSProfile(depth=1,
                              durability=DurabilityPolicy.TRANSIENT_LOCAL,
                              reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(Bool, '/home_patrol/done', self.on_done, done_qos)
        # 任务节点转向对准、停稳后发这个，收到才补拍第一视角
        self.create_subscription(PoseStamped, '/home_patrol/capture',
                                 self.on_capture, 10)

        self.tf_buffer = tf2_ros.Buffer()
        self.tf_listener = tf2_ros.TransformListener(self.tf_buffer, self)

        self.get_logger().info('map_diff_detector 已启动，等待 /map 与 /scan ...')

    # ------------------------------------------------------------------
    def on_image(self, msg: Image):
        """只留最新一帧；到点就把对准后的这一帧写盘。"""
        self.latest_img = msg
        self.last_img_t = time.time()
        p = self.cam_pending
        if p is not None and p['due'] and time.time() >= p['due']:
            self.cam_pending = None
            cam = self.grab_camera(p['x'], p['y'], p['stamp'], note=p['note'])
            if cam:
                for it in self.anomalies:
                    if (abs(it.get('x', 9e9) - p['x']) < 0.8
                            and abs(it.get('y', 9e9) - p['y']) < 0.8):
                        it['cam'] = cam
                self.dump_json()
                self.get_logger().info('第一视角已补拍：%s' % cam)

    def on_capture(self, msg):
        """任务节点已把车头转向异常并停稳，可以拍第一视角了。"""
        p = self.cam_pending
        if p is None:
            return
        ax = msg.pose.position.x
        ay = msg.pose.position.y
        if math.hypot(ax - p['x'], ay - p['y']) > 1.0:
            return
        p['due'] = time.time() + 0.4

    # ------------------------------------------------------------------
    def on_done(self, msg: Bool):
        if msg.data and not self.finished:
            self.finished = True
            self.hits.clear()
            self.get_logger().warn('收到巡航结束信号，停止地图差异检测')

    # ------------------------------------------------------------------
    def largest_blob(self, cells):
        """按 8 连通把格子聚成块，返回最大的一块。散点噪声会被这个筛掉。"""
        pool = set(cells)
        if not pool:
            return None
        best = []
        seen = set()
        for start in pool:
            if start in seen:
                continue
            stack = [start]
            seen.add(start)
            blob = []
            while stack:
                cx0, cy0 = stack.pop()
                blob.append((cx0, cy0))
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nb = (cx0 + dx, cy0 + dy)
                        if nb in pool and nb not in seen:
                            seen.add(nb)
                            stack.append(nb)
            if len(blob) > len(best):
                best = blob
        return best

    # ------------------------------------------------------------------
    def on_map(self, msg: OccupancyGrid):
        self.res = msg.info.resolution
        self.origin_x = msg.info.origin.position.x
        self.origin_y = msg.info.origin.position.y
        self.width = msg.info.width
        self.height = msg.info.height
        self.map_frame = msg.header.frame_id or 'map'

        data = np.asarray(msg.data, dtype=np.int8)
        if data.size != self.width * self.height:
            self.get_logger().error('地图数据长度与宽高不符，丢弃这一帧')
            return
        self.grid = data.reshape((self.height, self.width))

        # 地图上的障碍格 + 它周围一圈「安全距离」。
        # 这一圈里一律不算异常：建图和巡航是两次运行，位姿差几厘米到几十厘米，
        # 激光会打在「地图上标为空地」的墙边、家具边上，不挡掉就满地图误报。
        occupied = self.grid >= self.occ_cell_thresh
        clear_cells = max(1, int(round(self.map_clearance_m / self.res)))
        dilated = occupied.copy()
        for _ in range(clear_cells):
            prev = dilated.copy()
            dilated[1:, :] |= prev[:-1, :]
            dilated[:-1, :] |= prev[1:, :]
            dilated[:, 1:] |= prev[:, :-1]
            dilated[:, :-1] |= prev[:, 1:]
        # 地图最外一圈是建图时被裁掉的地方：那里「地图标空、实际有墙」，
        # 激光打上去就是一片差异，是最典型的假阳性来源（实测在
        # x=5.00 y=-3.24 报过一次，那里离地图右边界只有 3 格）。
        edge_cells = max(1, int(round(self.map_edge_margin_m / self.res)))
        dilated[:edge_cells, :] = True
        dilated[-edge_cells:, :] = True
        dilated[:, :edge_cells] = True
        dilated[:, -edge_cells:] = True
        self.ignore_mask = dilated
        # 判定的最小面积换算成格数（和分辨率有关，0.03 和 0.05 差一倍多）
        self.min_area_cells = max(1, int(round(self.min_area_m2 / (self.res ** 2))))

        self.get_logger().info(
            '收到地图：%d x %d，分辨率 %.3f m，原点 (%.2f, %.2f)，frame=%s'
            % (self.width, self.height, self.res,
               self.origin_x, self.origin_y, self.map_frame))
        self.get_logger().info(
            '地图障碍外留 %d 格（%.2f m）不判异常，最小异常面积 %.3f m² = %d 格'
            % (clear_cells, self.map_clearance_m, self.min_area_m2, self.min_area_cells))

    # ------------------------------------------------------------------
    def on_scan(self, msg: LaserScan):
        if self.finished:
            return
        if self.grid is None:
            # 有激光却没有地图，说明 map_server 没起来或 QoS 不匹配。
            # 这种情况必须喊出来，否则巡检会「正常跑完、零异常」，是假阴性。
            now = time.time()
            if now - self._map_warn_at > 30.0:
                self._map_warn_at = now
                self.get_logger().warn(
                    '/scan 已经在来，但一直没收到 /map：检测无法开始，'
                    '请检查 map_server 是否正常启动')
            return

        self.scan_count += 1
        try:
            tf = self.tf_buffer.lookup_transform(
                self.map_frame, msg.header.frame_id, msg.header.stamp,
                Duration(seconds=0.0))
        except (LookupException, ConnectivityException, ExtrapolationException) as exc:
            if not self.allow_latest_tf:
                if self.scan_count % 50 == 1:
                    self.get_logger().warn(
                        'TF 未就绪 %s -> %s：%s' % (self.map_frame, msg.header.frame_id, exc))
                return
            # 退化路径：TF 时间戳落后时退回「最新一帧变换」。
            # 虚拟机跑仿真时 TF 经常滞后几百毫秒到几秒，严格按时间戳查会整帧作废，
            # 结果是永远检测不到东西。宁可损失一点精度，也不要一帧都不算。
            try:
                tf = self.tf_buffer.lookup_transform(
                    self.map_frame, msg.header.frame_id, Time())
            except (LookupException, ConnectivityException, ExtrapolationException) as exc2:
                if self.scan_count % 50 == 1:
                    self.get_logger().warn(
                        'TF 完全不可用 %s -> %s：%s'
                        % (self.map_frame, msg.header.frame_id, exc2))
                return
            self.tf_latest_count += 1
            if self.tf_latest_count % 200 == 1:
                self.get_logger().warn(
                    'TF 时间戳滞后，已改用最新变换（累计 %d 帧）' % self.tf_latest_count)

        # 位姿太旧就整帧丢掉。
        # 一秒的滞后在 0.3 m/s 下就是三十厘米错位，整帧激光点会被一起挪走，
        # 结果每面墙每件家具都变成「新障碍」。宁可这一帧不算，也不要算错的。
        try:
            tf_age = (Time.from_msg(msg.header.stamp)
                      - Time.from_msg(tf.header.stamp)).nanoseconds / 1.0e9
        except Exception:
            tf_age = 0.0
        try:
            # 扫描年龄 = 本节点当前仿真时间 − 激光自带时间戳。
            # 它和 tf_age 是两个不同的量：
            #   扫描年龄大  → 激光本身来晚了（发布/传输积压）
            #   扫描年龄小、tf_age 大 → 位姿没更新（AMCL 没处理扫描）
            scan_age = (self.get_clock().now().nanoseconds
                        - Time.from_msg(msg.header.stamp).nanoseconds) / 1.0e9
        except Exception:
            scan_age = 0.0
        self.last_scan_age = scan_age

        if self.scan_count % 100 == 1:
            self.get_logger().info(
                '诊断：扫描年龄 %.2f 秒，位姿年龄 %.2f 秒，丢弃 %d 帧'
                % (scan_age, tf_age, self.tf_too_old))
        self.tf_age_sum += abs(tf_age)
        self.tf_age_frames += 1
        self.last_tf_age = tf_age
        if tf_age > self.max_tf_age_s:
            self.tf_too_old += 1
            if self.tf_too_old % 100 == 1:
                self.get_logger().warn(
                    '位姿比激光落后 %.2f 秒（上限 %.2f），这一帧不参与判断（累计 %d 帧）'
                    % (tf_age, self.max_tf_age_s, self.tf_too_old))
            return

        n = len(msg.ranges)
        if n == 0:
            return

        ranges = np.asarray(msg.ranges, dtype=np.float32)
        angles = msg.angle_min + np.arange(n, dtype=np.float32) * msg.angle_increment
        valid = np.isfinite(ranges) & (ranges > self.min_range) & (ranges < self.max_range)
        if not valid.any():
            return

        r = ranges[valid]
        a = angles[valid]
        xs = r * np.cos(a)      # 雷达坐标系下的点
        ys = r * np.sin(a)

        q = tf.transform.rotation
        yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                         1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        tx = tf.transform.translation.x
        ty = tf.transform.translation.y

        mx = tx + xs * math.cos(yaw) - ys * math.sin(yaw)
        my = ty + xs * math.sin(yaw) + ys * math.cos(yaw)
        # 记下这一刻机器人自己的位置和朝向：出图时要在同一张图上画箭头
        self.robot_pose = (float(tx), float(ty), float(yaw))

        cx = np.floor((mx - self.origin_x) / self.res).astype(np.int32)
        cy = np.floor((my - self.origin_y) / self.res).astype(np.int32)
        inside = (cx >= 0) & (cx < self.width) & (cy >= 0) & (cy < self.height)
        if not inside.any():
            return
        cx = cx[inside]
        cy = cy[inside]

        vals = self.grid[cy, cx]
        # 只要「地图明确标为通行」的格子；-1 未知区不算，避免地图边界一片误报
        is_new = (vals >= 0) & (vals < self.free_thresh)
        # 地图障碍周围那一圈也不算：定位误差会让墙面「长出来」一两格
        if self.ignore_mask is not None:
            is_new &= ~self.ignore_mask[cy, cx]
        if not is_new.any():
            return

        idx = np.nonzero(is_new)[0]
        now = self.get_clock().now().nanoseconds / 1.0e9

        # 每 100 帧报一次规模，用来判断是「零星噪声」还是「整张图对不齐」
        if self.scan_count % 100 == 1:
            avg_age = self.tf_age_sum / max(1, self.tf_age_frames)
            self.get_logger().info(
                '本帧差异格 %d，累计候选格 %d，已记录异常 %d 处，平均位姿滞后 %.2f 秒，丢弃 %d 帧'
                % (len(idx), len(self.hits), len(self.records),
                   avg_age, self.tf_too_old))

        # 一帧里同一格可能被重复投到，先做去重再累加，防止虚高
        for key in {(int(cx[i]), int(cy[i])) for i in idx}:
            ent = self.hits.get(key)
            if ent is None:
                self.hits[key] = [1, now]
            else:
                ent[0] += 1
                ent[1] = now

        # 只保留最近 hit_window_s 秒内的命中。
        # 没有这个时间窗，一次一秒的位姿偏移就够凑满「命中 5 次」而被确认。
        if self.scan_count % 20 == 1:
            cutoff = now - self.hit_window_s
            self.hits = {k: v for k, v in self.hits.items() if v[1] >= cutoff}

        if len(self.hits) > 20000:      # 兜底，防止字典无限涨
            self.hits.clear()
            return

        if now - self.last_emit < self.cooldown_s:
            return

        confirmed = [k for k, v in self.hits.items() if v[0] >= self.min_hits]
        if len(confirmed) < self.min_cells:
            return

        # ---- 只认「连成一片」的东西 ----
        # 散落在各处的零星格子是噪声，不是物体。用 BFS 把相邻格子聚成块，
        # 取最大的一块，面积不够就不再上报。
        if len(confirmed) < self.min_area_cells:
            return
        blob = self.largest_blob(confirmed)
        if blob is None or len(blob) < self.min_area_cells:
            self.get_logger().debug(
                '有 %d 格差异但没连成片（最大块 %d 格，门槛 %d 格），不上报'
                % (len(confirmed), len(blob) if blob else 0, self.min_area_cells))
            return

        px = [self.origin_x + (k[0] + 0.5) * self.res for k in blob]
        py = [self.origin_y + (k[1] + 0.5) * self.res for k in blob]
        cx_mean = float(np.mean(px))
        cy_mean = float(np.mean(py))

        # ---- 取证：把这处异常的关键量写进文件 ----
        # 事后判断「真的是新东西」还是「算错了」，全靠这几个数：
        #   tf_age   这一帧用的位姿比激光落后多少秒（大 = 位姿问题）
        #   obst_dist 异常中心离地图上最近障碍多远（大且位姿没问题 = 基线不全）
        xs_cell = [k[0] for k in blob]
        ys_cell = [k[1] for k in blob]
        w_m = (max(xs_cell) - min(xs_cell) + 1) * self.res
        h_m = (max(ys_cell) - min(ys_cell) + 1) * self.res

        # ---- 先把「一堆格子」还原成物体的形状 ----
        # 网页上要的是物体轮廓和它的大小朝向，不是一堆红点。
        # 做法：格子铺成掩膜 → 闭运算补缝 → 外轮廓 → 最小外接旋转矩形。
        shape = self.describe_shape(blob)
        if shape is None:
            self.get_logger().debug('差异块连轮廓都提不出来，不上报')
            return
        short_m = shape['short_m']

        # 细长的一条线不是物体：激光的多路径反射、从墙缝里透出去打到的墙背面、
        # 机器人在原地转向时扫到的自身轮廓，都表现为「很长但只有一两格厚」。
        # 这里用旋转矩形的短边而不是外接框短边：45° 斜线的外接框宽高都够 0.15 m，
        # 会被漏过去；旋转矩形短边只有 1~2 格，一抓一个准。
        if short_m < self.min_thickness_m:
            self.get_logger().debug(
                '差异块 %.2f x %.2f m（旋转矩形），短边小于 %.2f m，判为线状噪声'
                % (shape['long_m'], short_m, self.min_thickness_m))
            return
        if shape['area_m2'] < self.min_area_m2 * 0.5:
            self.get_logger().debug(
                '差异块轮廓面积 %.3f m² 太小（门槛 %.3f m²），不上报'
                % (shape['area_m2'], self.min_area_m2))
            return

        # ---- 已知静态差异点 ----
        # 这类点的特征是每轮都在同一坐标复现、形状贴着地图边沿（一两格厚），
        # 来源是建图时墙/家具边界内缩，不是新出现的物体。逐个调阈值会让
        # 贴墙的真实目标一起丢，所以按坐标直接屏蔽，半径固定。
        for ix, iy in self.ignore_points:
            if math.hypot(cx_mean - ix, cy_mean - iy) < self.ignore_radius:
                self.get_logger().info(
                    '中心 (%.2f, %.2f) 距已知静态差异点 (%.2f, %.2f) %.2f m，不上报'
                    % (cx_mean, cy_mean, ix, iy, self.ignore_radius))
                self.hits.clear()
                self.last_emit = now
                return

        # ---- 去重核心 ----
        # 同一个障碍物从不同角度看，激光只扫到它朝向机器人的那一面，
        # 算出来的质心会漂移。所以判重不看「是不是同一批格子」，
        # 而看「这个中心附近是不是已经记过一次」。
        for rx, ry in self.records:
            dist = math.hypot(cx_mean - rx, cy_mean - ry)
            if dist < self.dedup_radius:
                self.repeat_count += 1
                self.get_logger().info(
                    '中心 (%.2f, %.2f) 与已记录的 (%.2f, %.2f) 相距 %.2f m，'
                    '判为同一处异常，不重复记录'
                    % (cx_mean, cy_mean, rx, ry, dist))
                self.hits.clear()
                self.last_emit = now
                return

        self.records.append((cx_mean, cy_mean))

        # 取证与快照只对「真正要上报」的异常做：先去重，再落盘。
        # 否则同一堆东西从不同角度各存一张图，网页端会当成几十处异常。
        seq = max(0, len(self.records) - 1)   # records 里已经追加过这一处
        self.write_evidence(cx_mean, cy_mean, len(blob), w_m, h_m)
        files = self.save_patrol_map(blob, cx_mean, cy_mean, shape, seq)
        self.append_record(seq, cx_mean, cy_mean, len(blob), shape, files)

        pose = PoseStamped()
        pose.header.stamp = msg.header.stamp
        pose.header.frame_id = self.map_frame
        pose.pose.position.x = cx_mean
        pose.pose.position.y = cy_mean
        pose.pose.orientation.w = 1.0

        self.pub_pose.publish(pose)
        self.pub_anomaly.publish(Bool(data=True))
        self.get_logger().warn(
            '发现第 %d 处异常：%d 格与地图不符，中心 (%.2f, %.2f)，已通知抓拍'
            % (len(self.records), len(confirmed), cx_mean, cy_mean))

        self.hits.clear()
        self.last_emit = now

    # ------------------------------------------------------------------
    def obstacle_distance(self, x, y):
        """异常中心到地图上最近障碍格的距离（米）。找不到就返回 -1。"""
        step = 0.05
        r = int(2.0 / step)
        cx0 = int((x - self.origin_x) / self.res)
        cy0 = int((y - self.origin_y) / self.res)
        occupied = self.grid >= self.occ_cell_thresh
        for k in range(1, r + 1):
            rk = int(round(k * step / self.res))
            y0, y1 = max(0, cy0 - rk), min(self.height, cy0 + rk + 1)
            x0, x1 = max(0, cx0 - rk), min(self.width, cx0 + rk + 1)
            if occupied[y0:y1, x0:x1].any():
                return k * step
        return -1.0

    # ------------------------------------------------------------------
    def uv_of(self, u, v):
        """图像像素 -> 世界坐标（图像已经 flip 过，v 向下）。"""
        return (self.origin_x + (u + 0.5) * self.res,
                self.origin_y + (self.height - 1 - v + 0.5) * self.res)

    def rc_of(self, x, y):
        """世界坐标 -> 图像像素（行 = 从顶部数）。"""
        return (int(round((x - self.origin_x) / self.res)),
                self.height - 1 - int(round((y - self.origin_y) / self.res)))

    def describe_shape(self, blob):
        """把差异格还原成一个物体：轮廓多边形 + 旋转矩形尺寸 + 朝向。"""
        try:
            import cv2
        except Exception:
            return None
        mask = np.zeros((self.height, self.width), np.uint8)
        for bx, by in blob:
            if 0 <= bx < self.width and 0 <= by < self.height:
                mask[by, bx] = 255
        mask = cv2.flip(mask, 0)                 # 换成图像视角
        # 8 连通聚出来的块本身是斜缝的，闭运算把缝补上，轮廓才不会碎成锯齿
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
        if not cnts:
            return None
        cnt = max(cnts, key=cv2.contourArea)
        if cv2.contourArea(cnt) <= 1.0:
            return None
        (rcx, rcy), (rw, rh), ang = cv2.minAreaRect(cnt)
        long_px, short_px = max(rw, rh), min(rw, rh)
        # 角度统一成「长边相对图像水平线」的度数，范围 (-90, 90]
        if rw < rh:
            ang += 90.0
        while ang > 90.0:
            ang -= 180.0
        while ang <= -90.0:
            ang += 180.0
        approx = cv2.approxPolyDP(cnt, 1.2, True)
        if len(approx) < 3:
            approx = cv2.convexHull(cnt)
        wx, wy = self.uv_of(rcx, rcy)
        return {
            'contour': approx.reshape(-1, 2).tolist(),   # 图像像素点
            'rect': [float(rcx), float(rcy), float(rw), float(rh),
                     float(cv2.minAreaRect(cnt)[2])],
            'cx': float(wx), 'cy': float(wy),
            'long_m': round(long_px * self.res, 3),
            'short_m': round(short_px * self.res, 3),
            'area_m2': round(cv2.contourArea(cnt) * self.res * self.res, 3),
            'yaw_deg': round(float(ang), 1),
            'pts': int(len(approx)),
        }

    def grab_camera(self, path_x, path_y, stamp, note=None):
        """存下机器人 kinect 此刻拍到的第一视角画面，和异常图同一时刻落盘。

        gazebo 的相机 sensor 在 headless gzserver 里要设 OGRE_RTT_MODE=Copy
        才出帧；帧从 /kinect2/qhd/image_raw 直接来，是机器人头上真实的视角。
        """
        try:
            if self.latest_img is None or (time.time() - self.last_img_t) > 6.0:
                self.get_logger().warn('相机没有可用帧，跳过第一视角截图')
                return None
            img = self.cv_bridge.imgmsg_to_cv2(self.latest_img, desired_encoding='bgr8')
            # 仿真相机的原始帧只有 320x180，放到报告页上会被拉糊。
            # 先按宽度补到 640（qhd 的宽），再压字条，保证报告页里的图是清楚的。
            if img.shape[1] < 640:
                k = 640.0 / float(img.shape[1])
                img = cv2.resize(img, None, fx=k, fy=k,
                                 interpolation=cv2.INTER_CUBIC)
            if note:
                # 底部压一条半透明黑带写这处异常的坐标尺寸，看图不用回头对表
                h, w = img.shape[:2]
                bar = img.copy()
                cv2.rectangle(bar, (0, h - 44), (w, h), (0, 0, 0), -1)
                cv2.addWeighted(bar, 0.55, img, 0.45, 0, img)
                cv2.putText(img, note, (10, h - 14), cv2.FONT_HERSHEY_SIMPLEX,
                            0.75, (0, 255, 255), 2, cv2.LINE_AA)
            dst = os.path.join(self.anomaly_dir, '%s_x%.2f_y%.2f_cam.jpg'
                               % (stamp, path_x, path_y))
            if not cv2.imwrite(dst, img):
                return None
            return os.path.basename(dst)
        except Exception as exc:
            self.get_logger().warn('抓拍第一视角画面失败：%s' % exc)
            return None

    def save_patrol_map(self, blob, x, y, shape, seq):
        """出一张能看懂的证据图：轮廓 + 物体标号坐标 + 机器人箭头。

        底图是 Nav2 静态地图（黑=障碍，白=通行，灰=未知）。
        差异块的轮廓用红色闭合线描出来，中心画十字并标注坐标和尺寸；
        机器人画成蓝色箭头（位置 + 朝向）。同一时刻再抓一张相机画面。
        """
        try:
            import cv2
        except Exception:
            return {}
        out = {}
        try:
            if self.grid is None:
                return out
            g = np.clip(self.grid, 0, 100).astype(np.int32)
            vis = np.where(self.grid < 0, 128,
                           255 - g * 255 // 100).astype(np.uint8)
            vis = cv2.cvtColor(vis, cv2.COLOR_GRAY2BGR)
            vis = cv2.flip(vis, 0)
            stamp = time.strftime('%Y-%m-%d_%H-%M-%S')
            os.makedirs(self.anomaly_dir, exist_ok=True)

            # ---- 全图：所有已发现物体的轮廓 + 机器人箭头 ----
            scale = 2 if max(self.width, self.height) <= 500 else 1
            big = cv2.resize(vis, None, fx=scale, fy=scale,
                             interpolation=cv2.INTER_NEAREST)
            cu, cv_ = self.rc_of(x, y)
            c = (cu * scale, cv_ * scale)
            # 先登记本处，再统一画，图上永远是「本次已发现的所有差异」
            self.shapes.append((seq + 1,
                                np.array(shape['contour'], dtype=np.int32),
                                (cu, cv_)))
            for (sid, scnt, (su, sv)) in self.shapes:
                cur = (sid == seq + 1)
                col = (0, 0, 255) if cur else (0, 140, 255)
                cv2.drawContours(big, [scnt * scale], -1, col,
                                 2 if cur else 1)
                # 编号画在轮廓上方，不写长文字，避免和地面图形重叠
                cv2.putText(big, '#%d' % sid, (su * scale - 8,
                                              sv * scale - 6 * scale),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1, cv2.LINE_AA)

            # ---- 机器人箭头：位置 + 朝向（长度固定 1 m，跟地图比例走）----
            info = []
            if self.robot_pose is not None:
                rx, ry, ryaw = self.robot_pose
                ru, rv = self.rc_of(rx, ry)
                L = max(10, int(1.0 / self.res * scale * 0.6))
                # 图像 y 向下，世界 yaw 逆时针为正 → 屏幕上的 dy 取负
                ex = int(ru * scale + math.cos(ryaw) * L)
                ey = int(rv * scale - math.sin(ryaw) * L)
                cv2.arrowedLine(big, (ru * scale, rv * scale), (ex, ey),
                                (255, 128, 0), max(2, scale),
                                cv2.LINE_AA, tipLength=0.3)
                cv2.circle(big, (ru * scale, rv * scale), max(3, 2 * scale),
                           (255, 128, 0), -1)
                info.append('robot (%.2f, %.2f) %.0f deg'
                            % (rx, ry, math.degrees(ryaw)))
            # ---- 左上角信息块：这处异常的坐标与尺寸 ----
            info.insert(0, '#%d  x=%.2f y=%.2f  %.2fx%.2f m  yaw %.0f deg'
                        % (seq + 1, x, y, shape['long_m'], shape['short_m'],
                           shape['yaw_deg']))
            bh = 20 * len(info) + 12
            tw = max(cv2.getTextSize(s, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)[0][0]
                     for s in info)
            bw = tw + 22
            cv2.rectangle(big, (6, 6), (6 + bw, 6 + bh), (255, 255, 255), -1)
            cv2.rectangle(big, (6, 6), (6 + bw, 6 + bh), (0, 0, 0), 1)
            for i, s in enumerate(info):
                cv2.putText(big, s, (12, 24 + i * 20),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                            (0, 0, 200) if i == 0 else (255, 128, 0),
                            1, cv2.LINE_AA)
            fn1 = '%s_x%.2f_y%.2f_patrol.png' % (stamp, x, y)
            cv2.imwrite(os.path.join(self.anomaly_dir, fn1), big)
            out['patrol'] = fn1

            # ---- 局部放大：物体本身看得清 ----
            pad = 80
            x0, x1 = max(0, cu - pad), min(self.width, cu + pad)
            y0, y1 = max(0, cv_ - pad), min(self.height, cv_ + pad)
            crop = vis[y0:y1, x0:x1]
            if crop.size:
                z = 5
                crop = cv2.resize(crop, None, fx=z, fy=z,
                                  interpolation=cv2.INTER_NEAREST)
                zc = np.array(shape['contour'], dtype=np.int32) - [x0, y0]
                cv2.drawContours(crop, [zc * z], -1, (0, 0, 255), 2)
                cc = ((cu - x0) * z, (cv_ - y0) * z)
                cv2.drawMarker(crop, cc, (0, 255, 255), cv2.MARKER_CROSS, 18, 1)
                cv2.putText(crop, '#%d %.2fx%.2fm yaw %.0f deg'
                            % (seq + 1, shape['long_m'], shape['short_m'],
                               shape['yaw_deg']),
                            (8, crop.shape[0] - 10), cv2.FONT_HERSHEY_SIMPLEX,
                            0.55, (0, 0, 255), 1, cv2.LINE_AA)
                fn2 = '%s_x%.2f_y%.2f_zoom.png' % (stamp, x, y)
                cv2.imwrite(os.path.join(self.anomaly_dir, fn2), crop)
                out['zoom'] = fn2

            # ---- 第一视角改到「车头对准后」再抓 ----
            # 检测到异常的这一瞬间，机器人还没转向，直接存这一帧必然是墙。
            # 先把信息挂起，等任务节点发 /home_patrol/capture（车已对准、已停稳）
            # 之后的下一个相机帧再落盘。
            self.cam_pending = {
                'x': float(x), 'y': float(y), 'stamp': stamp,
                'note': '#%d  x=%.2f y=%.2f  %.2fx%.2fm  yaw %.0f deg'
                        % (seq + 1, x, y, shape['long_m'], shape['short_m'],
                           shape['yaw_deg']),
                'due': 0.0,
            }
            self.get_logger().info('证据图已保存：%s' % ', '.join(
                v for v in (out.get('patrol'), out.get('zoom'),
                            out.get('cam')) if v))
            return out
        except Exception as exc:
            self.get_logger().warn('保存巡逻地图失败：%s' % exc)
            return out

    def publish_markers(self, extra=None):
        """把本轮所有异常重新发一遍给 rviz：红球 + 编号。

        rviz 里那个「相机视图」窗口靠这个把物体的位置标出来，
        否则截出来的画面里只有地图和激光，看不出哪一块是异常。
        """
        try:
            arr = MarkerArray()
            items = list(self.anomalies) + ([extra] if extra else [])
            for it in items:
                mid = int(it.get('id') or 0)
                ball = Marker()
                ball.header.frame_id = self.map_frame
                ball.header.stamp = self.get_clock().now().to_msg()
                ball.ns = 'anomaly'
                ball.id = mid
                ball.type = Marker.SPHERE
                ball.action = Marker.ADD
                ball.pose.position.x = float(it['x'])
                ball.pose.position.y = float(it['y'])
                ball.pose.position.z = 0.45
                ball.pose.orientation.w = 1.0
                ball.scale.x = ball.scale.y = ball.scale.z = 0.28
                ball.color.r = 1.0
                ball.color.g = 0.1
                ball.color.b = 0.1
                ball.color.a = 0.9
                arr.markers.append(ball)

                tag = Marker()
                tag.header.frame_id = self.map_frame
                tag.header.stamp = ball.header.stamp
                tag.ns = 'anomaly_label'
                tag.id = 100 + mid
                tag.type = Marker.TEXT_VIEW_FACING
                tag.action = Marker.ADD
                tag.pose.position.x = float(it['x'])
                tag.pose.position.y = float(it['y'])
                tag.pose.position.z = 0.95
                tag.pose.orientation.w = 1.0
                tag.scale.z = 0.42
                tag.color.r = 1.0
                tag.color.g = 0.85
                tag.color.b = 0.1
                tag.color.a = 1.0
                tag.text = '#%d' % mid
                arr.markers.append(tag)
            self.pub_marker.publish(arr)
        except Exception as exc:
            self.get_logger().warn('发布异常标记失败：%s' % exc)

    def dump_json(self):
        """把本轮异常列表整份写盘，网页端每秒读一次做实时反馈。"""
        try:
            data = {'run': time.strftime('%Y-%m-%d %H:%M:%S'),
                    'ts': time.time(), 'count': len(self.anomalies),
                    'items': self.anomalies}
            tmp = self.json_path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, self.json_path)
        except Exception as exc:
            self.get_logger().warn('写异常索引失败：%s' % exc)

    def append_record(self, seq, x, y, cells, shape, files):
        """一处异常一条：坐标、尺寸、朝向、机器人位姿、三张图。"""
        try:
            item = {
                'id': seq + 1,
                't': time.strftime('%H:%M:%S'),
                'ts': time.time(),
                'x': round(float(x), 3),
                'y': round(float(y), 3),
                'cells': int(cells),
                'long_m': shape['long_m'],
                'short_m': shape['short_m'],
                'area_m2': shape['area_m2'],
                'yaw_deg': shape['yaw_deg'],
                'pts': shape['pts'],
                'contour': [[round(self.uv_of(u, v)[0], 3),
                             round(self.uv_of(u, v)[1], 3)]
                            for u, v in shape['contour']],
                'robot': ([round(self.robot_pose[0], 3),
                           round(self.robot_pose[1], 3),
                           round(math.degrees(self.robot_pose[2]), 1)]
                          if self.robot_pose else None),
                'patrol': files.get('patrol'),
                'zoom': files.get('zoom'),
                'cam': files.get('cam'),
            }
            self.anomalies.append(item)
            self.dump_json()
            self.publish_markers()
            self.get_logger().info(
                '已入册第 %d 处：#%d (%.2f, %.2f) %.2f x %.2f m yaw %.0f°'
                % (len(self.anomalies), item['id'], x, y,
                   shape['long_m'], shape['short_m'], shape['yaw_deg']))
        except Exception as exc:
            self.get_logger().warn('写异常条目失败：%s' % exc)

    def write_evidence(self, x, y, cells, w_m, h_m):
        """一行一条，方便事后按 tf_age / obst_dist 判断成因。"""
        try:
            os.makedirs(os.path.dirname(self.evidence_file), exist_ok=True)
            dist = self.obstacle_distance(x, y)
            line = ('%s center=(%.2f,%.2f) cells=%d size=(%.2f,%.2f)m '
                    'tf_age=%.2fs obst_dist=%s map=%.0fx%.0f hit_window=%.1fs\n'
                    % (self.get_clock().now().to_msg().sec, x, y, cells,
                       w_m, h_m, self.last_tf_age,
                       ('%.2fm' % dist) if dist >= 0 else '>2m',
                       self.width * self.res, self.height * self.res,
                       self.hit_window_s))
            with open(self.evidence_file, 'a', encoding='utf-8') as f:
                f.write(line)
        except Exception as exc:
            self.get_logger().warn('写取证文件失败：%s' % exc)


def main(args=None):
    rclpy.init(args=args)
    node = MapDiffDetector()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
