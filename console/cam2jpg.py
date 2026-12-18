#!/usr/bin/env python3
# -*- coding: utf-8 -*-
'''把 /kinect2/qhd/image_raw 以最高可达帧率落成网页能取的 JPEG。

独立进程，单节点单订阅，避免和 topic_hub 里其它话题抢占导致只有 3~6Hz。
'''
import hashlib
import threading
import os
import sys
import time

import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Image

TOPIC = '/kinect2/qhd/image_raw'
KEY = hashlib.md5(TOPIC.encode()).hexdigest()[:12]
OUT = '/tmp/rosview'
DST = os.path.join(OUT, KEY + '.jpg')
W = 320
Q = 45

BEST = QoSProfile(depth=1, durability=DurabilityPolicy.VOLATILE,
                  reliability=ReliabilityPolicy.RELIABLE)


def write_atomic(p, b):
    t = p + '.tmp'
    with open(t, 'wb') as f:
        f.write(b)
    os.replace(t, p)


class Cam(Node):
    def __init__(self):
        super().__init__('cam2jpg_qhd')
        self.n = 0
        self.err = 0
        self.t0 = time.time()
        self.cost = []
        self.create_subscription(Image, TOPIC, self.cb, BEST)

    def cb(self, m):
        a = time.time()
        try:
            arr = np.frombuffer(bytes(m.data), np.uint8).reshape(
                m.height, m.width, -1)
            if arr.shape[2] == 3:
                arr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
            elif arr.shape[2] == 4:
                arr = cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
            img = cv2.resize(arr, (W, max(1, int(m.height * W / m.width))))
            ok, buf = cv2.imencode('.jpg', img, [int(cv2.IMWRITE_JPEG_QUALITY), Q])
            if not ok:
                self.err += 1
                return
            write_atomic(DST, buf.tobytes())
        except Exception:
            self.err += 1
            return
        self.cost.append(time.time() - a)
        self.n += 1
        if time.time() - self.t0 >= 5:
            print('hz=%.1f cost=%.1fms err=%d' % (
                self.n / (time.time() - self.t0),
                1000 * float(np.mean(self.cost)), self.err), flush=True)
            self.n = 0
            self.err = 0
            self.cost = []
            self.t0 = time.time()


def main():  # HEARTBEAT
    rclpy.init()
    n = Cam()
    def _hb():
        while True:
            time.sleep(5)
            try:
                _tp = len(n.get_topic_names_and_types())
                _nd = len(n.get_node_names())
            except Exception:
                _tp = _nd = -1
            print('hb n=%d err=%d topics=%d nodes=%d' % (n.n, n.err, _tp, _nd),
                  flush=True)
    threading.Thread(target=_hb, daemon=True).start()
    try:
        rclpy.spin(n)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            n.destroy_node()
            rclpy.shutdown()
        except Exception:
            pass


if __name__ == '__main__':
    main()
