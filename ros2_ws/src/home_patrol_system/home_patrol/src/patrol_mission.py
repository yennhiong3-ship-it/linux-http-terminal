#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""patrol_mission —— 巡航任务主控（状态机）

流程：
  WAIT   等 Nav2 的 navigate_to_pose 动作服务器上线
  SETTLE 先发一次 /initialpose，把机器人定位钉在「出生点位」，再等地图收敛
  GO     按 waypoints.yaml 的顺序逐个下发导航目标
  DWELL  到点后原地停一会儿，留给差异化检测节点看现场
  HOME   所有航点走完，回出生点位
  DONE   汇总：巡检完成，已回巢

输入：
  /home_patrol/anomaly (std_msgs/Bool)  异常计数
输出：
  /initialpose（仅初始化时一次）
  navigate_to_pose 动作目标

为什么用 Nav2 标准动作而不是 /waterplus/navi_waypoint：
  标准动作自带「接受 / 执行中 / 成功 / 取消 / 中止」五种状态，
  到位判定不用自己写距离阈值，也不用依赖 wp_map_tools 的语义。
"""

import math
import os

import rclpy
from rclpy.action import ActionClient
from rclpy.node import Node

import yaml
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped, Twist
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import OccupancyGrid
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool


def normalize_angle(a):
    """把角度折到 -pi ~ pi，避免 ±180° 跳变。"""
    while a > math.pi:
        a -= 2.0 * math.pi
    while a < -math.pi:
        a += 2.0 * math.pi
    return a


class PatrolMission(Node):

    STATE_WAIT = 'WAIT'
    STATE_SETTLE = 'SETTLE'
    STATE_GO = 'GO'
    STATE_DWELL = 'DWELL'
    STATE_HOME = 'HOME'
    STATE_ALIGN = 'ALIGN'
    STATE_CAPTURE_WAIT = 'CAPTURE_WAIT'
    STATE_DONE = 'DONE'

    def __init__(self):
        super().__init__('patrol_mission')

        self.declare_parameter('waypoints_file', '')
        self.declare_parameter('settle_delay_s', 8.0)
        self.declare_parameter('dwell_default_s', 3.0)
        self.declare_parameter('waypoint_timeout_s', 60.0)
        self.declare_parameter('check_localization', True)
        self.declare_parameter('auto_stop_on_finish', True)
        self.declare_parameter('align_before_capture', True)
        self.declare_parameter('align_tolerance_rad', 0.15)
        self.declare_parameter('align_timeout_s', 8.0)
        self.declare_parameter('capture_settle_s', 0.8)
        self.declare_parameter('capture_dedup_radius', 1.5)
        # 到点后原地慢转一圈：房间里的东西站在哪个朝向都只看得见一半，
        # 桌下、墙角这种位置能不能被扫到全靠停车朝向，实测同一套点位
        # 有的轮次 7 个全中，有的轮次漏 1 到 2 个。停稳后按角速度转，
        # 让这个房间在停留时间里被扫过一整圈。
        self.declare_parameter('spin_in_dwell', True)
        self.declare_parameter('spin_speed_rad_s', 0.9)

        self.settle_delay = float(self.get_parameter('settle_delay_s').value)
        self.dwell_default = float(self.get_parameter('dwell_default_s').value)
        self.timeout_s = float(self.get_parameter('waypoint_timeout_s').value)
        self.check_loc = bool(self.get_parameter('check_localization').value)
        self.align_before_capture = bool(
            self.get_parameter('align_before_capture').value)
        self.align_tol = float(self.get_parameter('align_tolerance_rad').value)
        self.align_timeout_s = float(self.get_parameter('align_timeout_s').value)
        self.capture_settle_s = float(self.get_parameter('capture_settle_s').value)
        # 同一处异常只抓拍一次。检测端已经有去重，这里再挡一道：
        # 检测端点位漂移、阈值抖动都可能让同一堆东西被报第二次，
        # 一旦报第二次，整台车就会又停下、又转向、又拍一张。
        self.capture_dedup_radius = float(
            self.get_parameter('capture_dedup_radius').value)
        self.spin_in_dwell = bool(self.get_parameter('spin_in_dwell').value)
        self.spin_speed = float(self.get_parameter('spin_speed_rad_s').value)
        self.captured = []          # 已经拍过的位置

        wp_file = self.get_parameter('waypoints_file').value
        if not wp_file:
            wp_file = os.path.join(
                get_package_share_directory('home_patrol'), 'config', 'waypoints.yaml')
        wp_file = os.path.expanduser(wp_file)

        try:
            with open(wp_file, 'r', encoding='utf-8') as f:
                cfg = yaml.safe_load(f) or {}
        except Exception as exc:
            self.get_logger().error('航点文件读不了：%s（%s）' % (wp_file, exc))
            cfg = {}

        self.home = cfg.get('home') or {'x': 0.0, 'y': 0.0, 'yaw': 0.0}
        self.waypoints = cfg.get('waypoints') or []
        self.get_logger().info(
            '航点文件：%s，共 %d 个航点，出生点 (%.2f, %.2f)'
            % (wp_file, len(self.waypoints),
               float(self.home.get('x', 0.0)), float(self.home.get('y', 0.0))))

        self.pub_init = self.create_publisher(PoseWithCovarianceStamped, '/initialpose', 10)
        self.cli = ActionClient(self, NavigateToPose, 'navigate_to_pose')

        self.create_subscription(Bool, '/home_patrol/anomaly', self.on_anomaly, 10)

        # 转向取景用：异常中心、底盘速度、抓拍触发
        self.create_subscription(PoseStamped, '/home_patrol/anomaly_pose',
                                 self.on_anomaly_pose, 10)
        self.pub_cmd = self.create_publisher(Twist, '/cmd_vel', 10)
        self.pub_capture = self.create_publisher(PoseStamped, '/home_patrol/capture', 10)
        self.anomaly_target = None
        self.align_started = 0.0
        self.capture_deadline = 0.0
        self.pending_shot = False   # True=已停稳、等快门时刻到了再发触发
        self.interrupted_state = None   # 转向前的状态，取景完按它恢复
        self.last_goal = None       # 被打断的目标，取景完要重发

        # 定位自检要用：地图边界 + 当前位姿
        self.map_bounds = None      # (xmin, xmax, ymin, ymax)
        self.robot_pose = None      # (x, y)
        self.last_loc_warn = 0.0
        map_qos = QoSProfile(depth=1,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL,
                             reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(OccupancyGrid, '/map', self.on_map, map_qos)
        # /amcl_pose 用 best_effort：AMCL 那边可能是 best_effort 发布，
        # reliable 订阅者收不到 best_effort 发布者的数据，会一帧都拿不到。
        # best_effort 订阅者反过来能兼容 reliable 发布者，所以选它不会错。
        pose_qos = QoSProfile(depth=10,
                              durability=DurabilityPolicy.VOLATILE,
                              reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(PoseWithCovarianceStamped, '/amcl_pose',
                                 self.on_pose, pose_qos)

        # 巡航完成时通知另外两个节点收工。
        # transient_local：晚启动的节点也能拿到最后一条，不会一直干等。
        self.auto_stop = bool(self.get_parameter('auto_stop_on_finish').value)
        done_qos = QoSProfile(depth=1,
                              durability=DurabilityPolicy.TRANSIENT_LOCAL,
                              reliability=ReliabilityPolicy.RELIABLE)
        self.pub_done = self.create_publisher(Bool, '/home_patrol/done', done_qos)

        self.state = self.STATE_WAIT
        self.idx = -1
        self.anomalies = 0
        self.t0 = 0.0
        self.last_init = 0.0        # 上一次重发 /initialpose 的时刻
        self.dwell_until = 0.0
        self.current_dwell = self.dwell_default
        self.went_home = False
        self.home_reached = False
        self.goal_inflight = False
        self.goal_handle = None
        self.goal_deadline = 0.0
        self.goal_seq = 0            # 每次下发目标自增，用来丢弃迟到的旧回调
        self.reject_count = 0        # 目标被拒的连续重试次数

        self.timer_ = self.create_timer(0.5, self.tick)
        # 转向取景用独立的高频定时器：底盘要持续收到角速度指令才平滑，
        # 0.5 秒一次会一顿一顿地转、还容易转过头。
        self.align_timer_ = self.create_timer(0.1, self.align_tick)
        self.get_logger().info('巡航任务节点启动，等 Nav2 动作服务器 ...')

    # ------------------------------------------------------------------
    def now_s(self):
        return self.get_clock().now().nanoseconds / 1.0e9

    def on_anomaly(self, msg: Bool):
        if msg.data:
            self.anomalies += 1
            self.get_logger().warn('累计异常 %d 次' % self.anomalies)

    def on_map(self, msg: OccupancyGrid):
        info = msg.info
        xmin = info.origin.position.x
        ymin = info.origin.position.y
        self.map_bounds = (xmin, xmin + info.width * info.resolution,
                           ymin, ymin + info.height * info.resolution)

    def on_pose(self, msg: PoseWithCovarianceStamped):
        q = msg.pose.pose.orientation
        yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                         1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        self.robot_pose = (msg.pose.pose.position.x,
                           msg.pose.pose.position.y, yaw)

    def localization_ok(self):
        """位姿是否落在地图范围内。信息不全时放行，不拦。"""
        if not self.check_loc:
            return True
        if self.map_bounds is None or self.robot_pose is None:
            return True
        x, y = self.robot_pose[0], self.robot_pose[1]
        xmin, xmax, ymin, ymax = self.map_bounds
        return xmin <= x <= xmax and ymin <= y <= ymax

    def report_bad_localization(self):
        now = self.now_s()
        if now - self.last_loc_warn < 5.0:
            return
        self.last_loc_warn = now
        x, y = self.robot_pose[0], self.robot_pose[1]
        xmin, xmax, ymin, ymax = self.map_bounds
        self.get_logger().error(
            '定位自检不通过：当前位姿 (%.2f, %.2f) 在地图范围外 '
            '[x %.2f~%.2f, y %.2f~%.2f]' % (x, y, xmin, xmax, ymin, ymax))
        self.get_logger().error(
            '这种状态下规划器一定规划失败，机器人只会在原地做后退恢复。'
            '先修 config/waypoints.yaml 的 home，把它改成机器人真实出生点。')

    # ------------------------------------------------------------------
    def on_anomaly_pose(self, msg: PoseStamped):
        """拿到异常中心。航行中就先转过去看它，停下时直接拍。"""
        ax = msg.pose.position.x
        ay = msg.pose.position.y

        if self.state in (self.STATE_ALIGN, self.STATE_CAPTURE_WAIT):
            return                     # 正在取景/等快门，别重复处理

        # 这处位置是不是已经拍过？拍过就直接不理，连转都不转。
        for px, py in self.captured:
            if math.hypot(ax - px, ay - py) < self.capture_dedup_radius:
                self.get_logger().info(
                    '异常中心 (%.2f, %.2f) 与已拍摄的 (%.2f, %.2f) 相距 %.2f m，'
                    '判为同一处，不再重复取景拍照'
                    % (ax, ay, px, py, math.hypot(ax - px, ay - py)))
                return

        self.anomaly_target = (ax, ay)

        if not self.align_before_capture:
            self.publish_capture(ax, ay)
            return

        # 已经收工（或还没开始）就不折腾，直接拍。
        if self.state in (self.STATE_DONE, self.STATE_WAIT, self.STATE_SETTLE):
            self.publish_capture(ax, ay)
            return

        # 不管在走、在停，都要先把车头转向异常点再拍。
        # 以前只在「航行中有目标」时才转，机器人停在航点停留期发现的异常
        # 会直接开快门，照片里是当时的随机朝向（常常就是一面墙）。
        self.start_align(ax, ay)

    def start_align(self, ax, ay):
        """取消当前导航目标，原地转向把异常对准车头。"""
        self.get_logger().info(
            '异常在 (%.2f, %.2f)，暂停巡航转向取景' % (ax, ay))
        self.interrupted_state = self.state
        if self.goal_handle is not None:
            try:
                self.goal_handle.cancel_goal_async()
            except Exception as exc:
                self.get_logger().warn('取消当前目标失败：%s' % exc)
        self.goal_handle = None
        self.goal_inflight = False
        # 停留期的原地旋转必须先掐掉：差速插件会一直执行最后一条非零速度
        self.stop_robot()
        # 取景期间不计入航点超时：先把剩余时间存起来，续跑时再还给这个目标
        self.goal_time_left = None
        if self.goal_deadline > 0.0:
            self.goal_time_left = max(10.0, self.goal_deadline - self.now_s())
        self.goal_seq += 1            # 让被打断那个目标的结果回调失效
        self.align_started = self.now_s()
        self.state = self.STATE_ALIGN

    def align_tick(self):
        if self.state == self.STATE_ALIGN:
            self.step_align()

    def step_align(self):
        now = self.now_s()
        ax, ay = self.anomaly_target
        timed_out = (now - self.align_started) > self.align_timeout_s

        if self.robot_pose is None:
            if timed_out:
                self.finish_align('拿不到位姿')
            return

        rx, ry, ryaw = self.robot_pose
        dist = math.hypot(ax - rx, ay - ry)
        if dist < 0.25:
            # 物体几乎在脚下，转也没意义，直接拍
            self.finish_align('目标太近（%.2f m）' % dist)
            return

        desired = math.atan2(ay - ry, ax - rx)
        err = normalize_angle(desired - ryaw)

        if abs(err) < self.align_tol:
            self.finish_align('已对准，误差 %.2f rad' % err)
            return
        if timed_out:
            self.finish_align('转位超时，误差 %.2f rad' % err)
            return

        cmd = Twist()
        cmd.angular.z = max(-0.6, min(0.6, 1.2 * err))
        self.pub_cmd.publish(cmd)

    def finish_align(self, why):
        # 先停车，再等 capture_settle_s 让车真正停稳、相机画面换到对准后的帧，
        # 然后才发抓拍触发。以前 stop 完立刻发，拍到的还是转向半途的旧帧。
        self.stop_robot()
        self.get_logger().info('取景完成（%s），%.1f 秒后触发抓拍'
                               % (why, self.capture_settle_s))
        self.pending_shot = True
        self.capture_deadline = self.now_s() + self.capture_settle_s
        self.state = self.STATE_CAPTURE_WAIT

    def publish_capture(self, ax, ay):
        # 记进已拍列表，之后同一位置再来就不再拍
        self.captured.append((float(ax), float(ay)))
        pose = PoseStamped()
        pose.header.stamp = self.get_clock().now().to_msg()
        pose.header.frame_id = 'map'
        pose.pose.position.x = float(ax)
        pose.pose.position.y = float(ay)
        pose.pose.orientation.w = 1.0
        self.pub_capture.publish(pose)

    def stop_robot(self):
        self.pub_cmd.publish(Twist())

    def resume_goal(self):
        """取景结束后回到原来的目标。"""
        self.stop_robot()
        # 是在航点停留期被打断的，就接着把停留走完，不要重发已经到过的航点
        if self.interrupted_state == self.STATE_DWELL:
            self.interrupted_state = None
            self.dwell_until = self.now_s() + self.current_dwell
            self.state = self.STATE_DWELL
            self.get_logger().info('取景结束，回到航点停留')
            return
        self.interrupted_state = None
        if self.last_goal is not None:
            self.get_logger().info('取景结束，继续原来的目标：%s' % self.last_goal[3])
            budget = self.goal_time_left
            self.goal_time_left = None
            self.send_goal(*self.last_goal, budget=budget)
        else:
            self.dwell_until = self.now_s()
            self.state = self.STATE_DWELL

    # ------------------------------------------------------------------
    def tick(self):
        if self.state == self.STATE_WAIT:
            if not self.cli.server_is_ready():
                return
            self.get_logger().info('Nav2 动作服务器已上线，先设定出生点位')
            self.publish_initial_pose()
            self.t0 = self.now_s()
            self.last_init = self.now_s()
            self.state = self.STATE_SETTLE

        elif self.state == self.STATE_SETTLE:
            # AMCL 的 lifecycle 有时比动作服务器晚几秒才 active，只发一次的
            # /initialpose 会被直接丢掉，之后 map→base_link 永远不存在，
            # Nav2 会把每一个目标都拒收（日志里是一串「目标被拒绝」）。
            # 所以收敛期内按 2 秒重发，直到定位真的建立或超时。
            if self.now_s() - self.last_init >= 2.0:
                self.publish_initial_pose()
                self.last_init = self.now_s()
            if self.now_s() - self.t0 >= self.settle_delay:
                if not self.localization_ok():
                    self.report_bad_localization()
                    if self.now_s() - self.t0 < self.settle_delay * 3:
                        return
                self.next_target()

        elif self.state == self.STATE_DWELL:
            if not self.goal_inflight:
                # 停留期间原地慢转，把这一圈扫完再走；快要出发时先停住底盘
                if (self.spin_in_dwell and self.spin_speed > 0.0
                        and self.now_s() < self.dwell_until - 0.3):
                    cmd = Twist()
                    cmd.angular.z = self.spin_speed
                    self.pub_cmd.publish(cmd)
                elif self.now_s() >= self.dwell_until:
                    self.stop_robot()
                    self.next_target()

        elif self.state == self.STATE_CAPTURE_WAIT:
            self.stop_robot()          # 停稳期间持续压住底盘
            if self.now_s() >= self.capture_deadline:
                if self.pending_shot and self.anomaly_target is not None:
                    self.pending_shot = False
                    self.publish_capture(*self.anomaly_target)
                    self.capture_deadline = self.now_s() + 0.2
                    return
                self.resume_goal()

        elif self.state in (self.STATE_GO, self.STATE_HOME):
            # 单点超时：Nav2 卡在恢复行为里（原地转、后退）不肯返回结果时，
            # 到点取消这个目标，跳下一个。不然整条巡航会一直停在这里。
            if self.goal_inflight and self.now_s() > self.goal_deadline:
                self.abort_current('超过 %.0f 秒没到达' % self.timeout_s)

    # ------------------------------------------------------------------
    def publish_initial_pose(self):
        msg = PoseWithCovarianceStamped()
        msg.header.frame_id = 'map'
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.pose.pose.position.x = float(self.home.get('x', 0.0))
        msg.pose.pose.position.y = float(self.home.get('y', 0.0))
        yaw = float(self.home.get('yaw', 0.0))
        msg.pose.pose.orientation.z = math.sin(yaw / 2.0)
        msg.pose.pose.orientation.w = math.cos(yaw / 2.0)
        msg.pose.covariance[0] = 0.25
        msg.pose.covariance[7] = 0.25
        msg.pose.covariance[35] = 0.06
        self.pub_init.publish(msg)
        self.get_logger().info('出生点位已发布：(%.2f, %.2f, %.2f rad)'
                               % (msg.pose.pose.position.x,
                                  msg.pose.pose.position.y, yaw))

    # ------------------------------------------------------------------
    def next_target(self):
        self.idx += 1

        if self.idx < len(self.waypoints):
            wp = self.waypoints[self.idx]
            self.current_dwell = float(wp.get('dwell', self.dwell_default))
            self.send_goal(float(wp['x']), float(wp['y']),
                           float(wp.get('yaw', 0.0)),
                           str(wp.get('name', 'wp%d' % (self.idx + 1))),
                           self.STATE_GO)
            return

        if not self.went_home:
            self.went_home = True
            self.current_dwell = 0.0
            self.send_goal(float(self.home.get('x', 0.0)),
                           float(self.home.get('y', 0.0)),
                           float(self.home.get('yaw', 0.0)),
                           'home', self.STATE_HOME)
            return

        self.finish()

    # ------------------------------------------------------------------
    def send_goal(self, x, y, yaw, label, state, budget=None):
        goal = NavigateToPose.Goal()
        goal.pose.header.frame_id = 'map'
        goal.pose.header.stamp = self.get_clock().now().to_msg()
        goal.pose.pose.position.x = x
        goal.pose.pose.position.y = y
        goal.pose.pose.orientation.z = math.sin(yaw / 2.0)
        goal.pose.pose.orientation.w = math.cos(yaw / 2.0)

        self.get_logger().info('下发目标：%s  (%.2f, %.2f, %.2f rad)' % (label, x, y, yaw))
        self.state = state
        self.last_goal = (x, y, yaw, label, state)
        self.goal_inflight = True
        self.goal_handle = None
        self.goal_deadline = self.now_s() + (budget if budget else self.timeout_s)
        self.goal_seq += 1
        seq = self.goal_seq
        self.cli.send_goal_async(goal).add_done_callback(
            lambda fut, s=seq: self.on_goal_accepted(fut, s))

    def on_goal_accepted(self, future, seq):
        if seq != self.goal_seq:        # 已被取消/超时，忽略
            return
        handle = future.result()
        if handle is None or not handle.accepted:
            # Nav2 的 bt_navigator / controller 生命周期比动作服务器晚激活，
            # 早发出去的 goal 会被直接拒绝。以前这里一拒就跳过，结果四个点
            # 全被拒、十几秒就草草结束、一个异常都抓不到。改成退回去重试。
            self.reject_count += 1
            if self.reject_count <= 8 and self.state == self.STATE_GO:
                self.get_logger().warn(
                    '目标被拒绝（Nav2 尚未就绪），5 秒后重试第 %d 次'
                    % self.reject_count)
                self.goal_inflight = False
                self.goal_handle = None
                self.goal_seq += 1
                self.idx -= 1              # 退一格，下次 next_target 重发同一点
                self.current_dwell = 0.0
                self.dwell_until = self.now_s() + 5.0
                self.state = self.STATE_DWELL
                return
            self.get_logger().error('目标被拒绝，跳过这个点')
            self.abort_current('目标被拒绝')
            return
        self.reject_count = 0
        self.goal_handle = handle
        handle.get_result_async().add_done_callback(
            lambda fut, s=seq: self.on_goal_result(fut, s))

    def on_goal_result(self, future, seq):
        if seq != self.goal_seq:        # 超时已取消，这次结果作废
            return
        self.goal_inflight = False
        self.goal_handle = None
        status = future.result().status
        was_home = (self.state == self.STATE_HOME)
        # action_msgs/GoalStatus: 4=SUCCEEDED, 5=CANCELED, 6=ABORTED
        if status == 4:
            self.get_logger().info('到达目标（状态 4）')
            if was_home:
                self.home_reached = True
        else:
            self.get_logger().warn('目标未成功结束（状态 %d），继续下一个' % status)

        self.dwell_until = self.now_s() + self.current_dwell
        self.state = self.STATE_DWELL

    def abort_current(self, why):
        """取消当前导航目标并跳到下一个点。"""
        self.get_logger().warn('放弃当前航点：%s' % why)
        if self.goal_handle is not None:
            try:
                self.goal_handle.cancel_goal_async()
            except Exception as exc:
                self.get_logger().warn('取消目标失败：%s' % exc)
        self.goal_handle = None
        self.goal_inflight = False
        self.goal_seq += 1              # 让在路上的结果回调失效
        self.dwell_until = self.now_s()
        self.current_dwell = 0.0
        self.state = self.STATE_DWELL

    # ------------------------------------------------------------------
    def finish(self):
        self.state = self.STATE_DONE
        self.stop_robot()
        if self.home_reached:
            self.get_logger().warn(
                '巡检结束：走完 %d 个航点，发现异常 %d 次，已回到出生点位'
                % (len(self.waypoints), self.anomalies))
        else:
            self.get_logger().warn(
                '巡检结束：走完 %d 个航点，发现异常 %d 次，但没能回到出生点位'
                % (len(self.waypoints), self.anomalies))
            self.get_logger().warn('回巢失败多半是出生点被挡住或不可达，检查 waypoints.yaml 的 home')
        self.get_logger().warn('异常图片见 anomaly 文件夹')

        if self.auto_stop:
            # 通知检测和抓拍节点停止工作，然后自己停掉定时器，
            # 否则它们会一直订阅话题、一直刷日志，看起来像还在干活。
            self.pub_done.publish(Bool(data=True))
            self.timer_.cancel()
            self.get_logger().warn(
                '已发出结束信号，检测与抓拍节点停止工作。本窗口可以 Ctrl+C 关闭。')


def main(args=None):
    rclpy.init(args=args)
    node = PatrolMission()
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
