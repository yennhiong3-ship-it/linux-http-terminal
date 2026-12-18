#!/usr/bin/env python3
# 把仿真相机的最新一帧写到 /tmp/patrol_live.jpg，供网页实时显示
import os
import time

import cv2
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Image
import cv_bridge

OUT = '/tmp/patrol_live.jpg'
TOPIC = '/kinect2/qhd/image_raw'


class Live(Node):
    def __init__(self):
        super().__init__('patrol_live')
        self.bridge = cv_bridge.CvBridge()
        self.last = 0.0
        q = QoSProfile(depth=1, durability=DurabilityPolicy.VOLATILE,
                       reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(Image, TOPIC, self.cb, q)

    def cb(self, msg):
        now = time.time()
        if now - self.last < 0.5:
            return
        self.last = now
        try:
            img = self.bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8')
        except Exception:
            return
        if img is None or img.size == 0:
            return
        h, w = img.shape[:2]
        if w > 640:
            img = cv2.resize(img, (640, int(h * 640.0 / w)))
        ok, buf = cv2.imencode('.jpg', img, [int(cv2.IMWRITE_JPEG_QUALITY), 72])
        if not ok:
            return
        tmp = OUT + '.tmp'
        try:
            with open(tmp, 'wb') as f:
                f.write(buf.tobytes())
            os.replace(tmp, OUT)
        except Exception:
            pass


rclpy.init()
node = Live()
try:
    rclpy.spin(node)
except KeyboardInterrupt:
    pass
