#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""anomaly_capture —— 异常情况抓拍

做一件事：收到检测节点的触发后，从相机取最新一帧，存成 PNG，
放到 anomaly 文件夹，并在索引文件里记一条：时间 + 位置 + 文件名。

输入：
  /home_patrol/capture      (geometry_msgs/PoseStamped) 抓拍触发（带异常中心点）
  /home_patrol/done         (std_msgs/Bool)             巡航结束信号
  /kinect2/qhd/image_raw    (sensor_msgs/Image)         相机
输出：
  文件：<anomaly_dir>/2026-12-13_13-48-00_x-3.12_y-1.48.png
  文件：<anomaly_dir>/index.txt

说明：
  cv2.imwrite 直接写非 ASCII 路径在部分 OpenCV 构建上会静默失败，
  所以走 imencode + 二进制写盘，彻底绕开编码问题。
"""

import math
import os
from datetime import datetime

import cv2
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy

import cv_bridge
from geometry_msgs.msg import PoseStamped
from sensor_msgs.msg import Image
from std_msgs.msg import Bool


class AnomalyCapture(Node):

    def __init__(self):
        super().__init__('anomaly_capture')

        self.declare_parameter('image_topic', '/kinect2/qhd/image_raw')
        self.declare_parameter('anomaly_dir',
                               '~/ros2_ws/src/home_patrol_system/anomaly')
        self.declare_parameter('cooldown_s', 5.0)
        self.declare_parameter('dedup_radius', 1.5)

        self.anomaly_dir = os.path.expanduser(
            self.get_parameter('anomaly_dir').value)
        self.cooldown_s = float(self.get_parameter('cooldown_s').value)
        # 同一处只存一张图。任务端已经挡了一道，这里再挡一道：
        # 万一任务端判重失效，也不能让磁盘上出现同一点位的第二张。
        self.dedup_radius = float(self.get_parameter('dedup_radius').value)
        self.saved_points = []
        os.makedirs(self.anomaly_dir, exist_ok=True)

        self.bridge = cv_bridge.CvBridge()
        self.pending = None          # 待抓拍的异常位姿
        self.pending_stamp = 0.0     # 触发时刻（仿真时间），早于它的帧一律不要
        self.last_save = -1.0e9
        self.saved_count = 0
        self.index_path = os.path.join(self.anomaly_dir, 'index.txt')

        image_qos = QoSProfile(depth=1,
                               durability=DurabilityPolicy.VOLATILE,
                               reliability=ReliabilityPolicy.BEST_EFFORT)

        self.create_subscription(PoseStamped, '/home_patrol/capture',
                                 self.on_anomaly, 10)
        self.create_subscription(Image, self.get_parameter('image_topic').value,
                                 self.on_image, image_qos)

        # 巡航完成后任务节点会发这个信号，收到就不再看图像
        self.finished = False
        done_qos = QoSProfile(depth=1,
                              durability=DurabilityPolicy.TRANSIENT_LOCAL,
                              reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(Bool, '/home_patrol/done', self.on_done, done_qos)

        self.get_logger().info('抓拍节点就绪，输出目录：%s' % self.anomaly_dir)

    # ------------------------------------------------------------------
    def on_done(self, msg: Bool):
        if msg.data and not self.finished:
            self.finished = True
            self.pending = None
            self.get_logger().warn('收到巡航结束信号，停止抓拍')

    # ------------------------------------------------------------------
    def on_anomaly(self, msg: PoseStamped):
        if self.finished:
            return
        x = msg.pose.position.x
        y = msg.pose.position.y
        for px, py in self.saved_points:
            if math.hypot(x - px, y - py) < self.dedup_radius:
                self.get_logger().info(
                    '触发点 (%.2f, %.2f) 与已保存的 (%.2f, %.2f) 相距 %.2f m，'
                    '判为同一处，不再存图' % (x, y, px, py, math.hypot(x - px, y - py)))
                return
        self.pending = msg
        # 只认「触发之后」新到的帧：服役中的队列里可能还压着转向半途的旧图，
        # 取到那张就是「机器人明明对着障碍物，照片里却是一面墙」。
        self.pending_stamp = (msg.header.stamp.sec
                              + msg.header.stamp.nanosec * 1e-9)
        self.get_logger().info('收到异常信号 (%.2f, %.2f)，等下一帧图像抓拍' % (x, y))

    # ------------------------------------------------------------------
    def on_image(self, msg: Image):
        if self.finished:
            return
        if self.pending is None:
            return

        now = self.get_clock().now().nanoseconds / 1.0e9
        if now - self.last_save < self.cooldown_s:
            return

        img_stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        if self.pending_stamp and img_stamp < self.pending_stamp - 1e-3:
            # 帧比触发时刻还早，丢掉，等下一帧
            return

        try:
            img = self.bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8')
        except Exception as exc:                       # cv_bridge 转换失败
            self.get_logger().error('图像转换失败：%s' % exc)
            return

        if img is None or img.size == 0:
            self.get_logger().error('拿到空图像，跳过')
            return

        x = self.pending.pose.position.x
        y = self.pending.pose.position.y
        stamp = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
        name = '%s_x%.2f_y%.2f.png' % (stamp, x, y)
        path = os.path.join(self.anomaly_dir, name)

        ok, buf = cv2.imencode('.png', img)
        if not ok:
            self.get_logger().error('PNG 编码失败，这张不存')
            return
        with open(path, 'wb') as f:
            f.write(buf.tobytes())

        line = '%s  x=%.2f  y=%.2f  %dx%d  %s\n' % (
            stamp, x, y, img.shape[1], img.shape[0], name)
        with open(self.index_path, 'a', encoding='utf-8') as f:
            f.write(line)

        self.saved_count += 1
        self.saved_points.append((float(x), float(y)))
        self.get_logger().warn('已保存异常图：%s（累计 %d 张）' % (path, self.saved_count))

        self.pending = None
        self.pending_stamp = 0.0
        self.last_save = now


def main(args=None):
    rclpy.init(args=args)
    node = AnomalyCapture()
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
