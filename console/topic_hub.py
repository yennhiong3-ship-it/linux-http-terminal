#!/usr/bin/env python3
# -*- coding: utf-8 -*-
'''ros_topic_hub —— 监听 ROS 里所有可显示话题，持续导出成网页能取的帧/文本。

输出目录 /tmp/rosview：
  index.json          话题清单（name/type/kind/seq/t/w/h）
  <key>.jpg           图像类话题（相机、栅格地图、激光雷达）的最新一帧
  <key>.json          文本类话题最近若干条
'''
import base64
import hashlib
import json
import math
import os
import threading
import time
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from collections import deque

import cv2
import numpy as np
import rclpy
import cv_bridge
from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped
from nav_msgs.msg import OccupancyGrid, Odometry
from rcl_interfaces.msg import Log
from rosgraph_msgs.msg import Clock
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage, Image, LaserScan
from std_msgs.msg import Bool, String

OUT = '/tmp/rosview'
# 网页只看这几路：地图/激光/里程/定位/日志，其余（clock、robot_description、
# goal_pose、costmap 诸图、home_patrol 内部话题）全部不订阅，省线程省带宽
KEEP_TOPICS = {'/map', '/scan', '/odom', '/amcl_pose', '/rosout'}
BEST = QoSProfile(depth=1, durability=DurabilityPolicy.VOLATILE,
                  reliability=ReliabilityPolicy.BEST_EFFORT)
IMGQ = QoSProfile(depth=10, durability=DurabilityPolicy.VOLATILE,
                  reliability=ReliabilityPolicy.BEST_EFFORT)
LATCH = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                   reliability=ReliabilityPolicy.RELIABLE)
META = {}
BUF = {}
LAST = {}
# 网页重绘 rviz2 用的场景快照（地图 + 位姿 + 激光 + 仿真时间）
SC = {'map': None, 'v': '', 'pose': (0.0, 0.0, 0.0), 'scan': None, 'sim': 0.0,
      'pose_a': None, 'ta': 0.0, 'pose_o': None, 'to': 0.0}
os.makedirs(OUT, exist_ok=True)


def key(name):
    return hashlib.md5(name.encode()).hexdigest()[:12]


def touch(name, kind, t=''):
    k = key(name)
    m = META.setdefault(k, {'name': name, 'type': t, 'kind': kind,
                            'seq': 0, 't': 0.0, 'w': 0, 'h': 0})
    if t:
        m['type'] = t
        m['kind'] = kind
    return k, m


def throttle(k, gap):
    now = time.time()
    if now - LAST.get(k, 0.0) < gap:
        return False
    LAST[k] = now
    return True


def write_atomic(path, data):
    tmp = path + '.tmp'
    mode = 'wb' if isinstance(data, bytes) else 'w'
    kw = {} if isinstance(data, bytes) else {'encoding': 'utf-8'}
    with open(tmp, mode, **kw) as f:
        f.write(data)
    os.replace(tmp, path)


def clamp_map(arr):
    '''OccupancyGrid 的 int8 数据压成 0=空闲 1=障碍 2=未知。'''
    out = np.full(arr.shape, 2, np.uint8)
    out[arr == 0] = 0
    out[arr >= 50] = 1
    return out


def write_scene():
    pose = SC['pose']
    if SC['pose_o'] and (not SC['pose_a'] or SC['to'] > SC['ta']):
        pose = SC['pose_o']
    elif SC['pose_a']:
        pose = SC['pose_a']
    s = {'ts': round(time.time(), 2), 'sim': round(SC['sim'], 2),
         'map': SC['map'], 'pose': pose, 'scan': SC['scan']}
    try:
        txt = json.dumps(s, ensure_ascii=False)
        txt = txt.replace('-Infinity', '0').replace('Infinity', '0').replace('NaN', '0')
        write_atomic(os.path.join(OUT, 'scene.json'), txt)
    except Exception:
        pass


class Hub(Node):
    def __init__(self):
        super().__init__('ros_topic_hub')
        self.bridge = cv_bridge.CvBridge()
        self.subs = {}
        self.CBG_IMG = MutuallyExclusiveCallbackGroup()
        self.create_timer(2.0, self.discover)
        self.create_timer(0.06, self.dump_index)
        self.create_timer(0.2, write_scene)
        self.get_logger().info('话题监视已启动，输出目录 %s' % OUT)

    # ---------------------------------------------------------------- 发现
    def discover(self):
        try:
            pairs = self.get_topic_names_and_types()
        except Exception:
            return
        for name, types in pairs:
            if name not in KEEP_TOPICS:
                continue
            if name in self.subs:
                continue
            self.add(name, types[0] if types else '')
        # 不再销毁重建订阅：Humble 下同名订阅销毁后重建常常再也收不到数据，
        # 之前“相机画面停住”就是这个自愈逻辑自己造成的。掉线交给进程级重启处理。

    def add(self, name, t):
        try:
            if t == 'sensor_msgs/msg/Image':
                self.subs[name] = self.create_subscription(
                    Image, name, lambda m, n=name: self.on_image(n, m), IMGQ,
                    callback_group=self.CBG_IMG)
                touch(name, 'image', t)
            elif t == 'sensor_msgs/msg/CompressedImage':
                self.subs[name] = self.create_subscription(
                    CompressedImage, name,
                    lambda m, n=name: self.on_comp(n, m), BEST,
                    callback_group=self.CBG_IMG)
                touch(name, 'image', t)
            elif t == 'nav_msgs/msg/OccupancyGrid':
                self.subs[name] = self.create_subscription(
                    OccupancyGrid, name, lambda m, n=name: self.on_map(n, m), LATCH)
                # 地图只喂 /rosview/scene，不进话题列表
            elif t == 'sensor_msgs/msg/LaserScan':
                self.subs[name] = self.create_subscription(
                    LaserScan, name, lambda m, n=name: self.on_scan(n, m), BEST)
            elif t == 'nav_msgs/msg/Odometry':
                self.subs[name] = self.create_subscription(
                    Odometry, name, lambda m, n=name: self.on_odom(n, m), 10)
                touch(name, 'text', t)
            elif t == 'geometry_msgs/msg/PoseStamped':
                self.subs[name] = self.create_subscription(
                    PoseStamped, name, lambda m, n=name: self.on_pose(n, m), 10)
                touch(name, 'text', t)
            elif t == 'geometry_msgs/msg/PoseWithCovarianceStamped':
                self.subs[name] = self.create_subscription(
                    PoseWithCovarianceStamped, name,
                    lambda m, n=name: self.on_pose2(n, m), 10)
                touch(name, 'text', t)
            elif t == 'std_msgs/msg/String':
                self.subs[name] = self.create_subscription(
                    String, name, lambda m, n=name: self.on_str(n, m), 10)
                touch(name, 'text', t)
            elif t == 'rcl_interfaces/msg/Log':
                self.subs[name] = self.create_subscription(
                    Log, name, lambda m, n=name: self.on_log(n, m), 10)
                touch(name, 'text', t)
            elif t == 'rosgraph_msgs/msg/Clock':
                self.subs[name] = self.create_subscription(
                    Clock, name, lambda m, n=name: self.on_clock(n, m), BEST)
                touch(name, 'text', t)
            else:
                touch(name, 'none', t)
        except Exception:
            pass

    # ---------------------------------------------------------------- 图像
    def save_img(self, name, img, kind='image'):
        k, m = touch(name, kind)
        h, w = img.shape[:2]
        if w > 320:
            img = cv2.resize(img, (320, int(h * 320.0 / w)))
        ok, buf = cv2.imencode('.jpg', img, [int(cv2.IMWRITE_JPEG_QUALITY), 45])
        if not ok:
            return
        try:
            write_atomic(os.path.join(OUT, k + '.jpg'), buf.tobytes())
        except Exception:
            return
        m['seq'] += 1
        m['t'] = time.time()
        m['w'], m['h'] = img.shape[1], img.shape[0]

    def on_image(self, name, msg):
        _t0 = time.time()
        self._in = getattr(self, '_in', 0) + 1
        if not throttle(key(name), 0.02):
            self._thr = getattr(self, '_thr', 0) + 1
            return
        try:
            img = self.bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8')
        except Exception as e:
            self._err = getattr(self, '_err', 0) + 1
            return
        if img is not None and img.size:
            self.save_img(name, img)
        self._cnt = getattr(self, '_cnt', 0) + 1
        self._cost = getattr(self, '_cost', 0.0) + (time.time() - _t0)
        _now = time.time()
        if _now - getattr(self, '_lg', 0.0) > 5.0:
            self._lg = _now
            pass
            self._in = 0
            self._cnt = 0
            self._thr = 0
            self._err = 0
            self._cost = 0.0

    def on_comp(self, name, msg):
        if not throttle(key(name), 0.5):
            return
        try:
            arr = np.frombuffer(msg.data, np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        except Exception:
            return
        if img is not None:
            self.save_img(name, img)

    def on_map(self, name, msg):
        if not throttle(key(name), 1.5):
            return
        try:
            w, h = msg.info.width, msg.info.height
            arr = np.array(msg.data, dtype=np.int16).reshape(h, w)
            try:
                if 'costmap' in name:
                    raise ValueError('skip costmap')
                packed = clamp_map(arr)
                raw = packed.tobytes()
                v = hashlib.md5(raw).hexdigest()[:10]
                if v != SC['v']:
                    o = msg.info.origin
                    SC['map'] = {'v': v, 'w': w, 'h': h,
                                 'res': round(msg.info.resolution, 4),
                                 'ox': round(o.position.x, 3),
                                 'oy': round(o.position.y, 3)}
                    SC['v'] = v
                    write_atomic(os.path.join(OUT, 'scene_map.json'),
                                 json.dumps(dict(SC['map'],
                                                 b64=base64.b64encode(raw).decode()),
                                            ensure_ascii=False))
            except Exception:
                pass
        except Exception:
            pass

    def on_scan(self, name, msg):
        # 激光只喂给 /rosview/scene 重绘，不再单独出一张图（省一次逐点绘制 + JPEG）
        if not throttle('scan', 0.2):
            return
        try:
            SC['scan'] = {'amin': round(msg.angle_min, 4),
                          'ainc': round(msg.angle_increment, 4),
                          'rmin': round(msg.range_min, 3),
                          'rmax': round(msg.range_max, 3),
                          'r': [round(float(r), 2) for r in msg.ranges]}
        except Exception:
            pass

    # ---------------------------------------------------------------- 文本
    def push(self, name, line):
        k, m = touch(name, 'text')
        b = BUF.setdefault(k, deque(maxlen=16))
        b.append(time.strftime('%H:%M:%S ') + line)
        if not throttle(k, 0.4):
            return
        try:
            write_atomic(os.path.join(OUT, k + '.json'),
                         json.dumps({'lines': list(b)}, ensure_ascii=False))
        except Exception:
            return
        m['seq'] += 1
        m['t'] = time.time()

    def on_odom(self, name, msg):
        p = msg.pose.pose.position
        v = msg.twist.twist.linear
        self.push(name, 'x=%.2f y=%.2f v=%.2f' % (p.x, p.y, v.x))
        try:
            q = msg.pose.pose.orientation
            yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                             1.0 - 2.0 * (q.y * q.y + q.z * q.z))
            SC['pose_o'] = (round(p.x, 3), round(p.y, 3), round(yaw, 4))
            SC['to'] = time.time()
        except Exception:
            pass

    def on_pose(self, name, msg):
        p = msg.pose.position
        self.push(name, 'x=%.2f y=%.2f z=%.2f' % (p.x, p.y, p.z))
        try:
            if 'amcl' in name:
                q = msg.pose.orientation
                yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                                 1.0 - 2.0 * (q.y * q.y + q.z * q.z))
                SC['pose'] = (round(p.x, 3), round(p.y, 3), round(yaw, 4))
        except Exception:
            pass

    def on_pose2(self, name, msg):
        p = msg.pose.pose.position
        q = msg.pose.pose.orientation
        self.push(name, 'x=%.2f y=%.2f' % (p.x, p.y))
        try:
            yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                             1.0 - 2.0 * (q.y * q.y + q.z * q.z))
            SC['pose'] = (round(p.x, 3), round(p.y, 3), round(yaw, 4))
            SC['pose_a'] = SC['pose']
            SC['ta'] = time.time()
        except Exception:
            pass

    def on_str(self, name, msg):
        self.push(name, str(msg.data)[:120])

    def on_log(self, name, msg):
        self.push(name, str(msg.msg)[:140])

    def on_clock(self, name, msg):
        t = msg.clock.sec + msg.clock.nanosec * 1e-9
        SC['sim'] = t
        self.push(name, 'sim %.1f s' % t)

    # ---------------------------------------------------------------- 索引
    def dump_index(self):
        items = []
        for k, m in list(META.items()):
            # 从没发布过数据的订阅不往列表里塞，免得一屏“无信号（从未发布）”
            if not m.get('t'):
                continue
            items.append({'key': k, 'name': m['name'], 'type': m['type'],
                          'kind': m['kind'], 'seq': m['seq'],
                          't': round(m['t'], 1), 'w': m['w'], 'h': m['h']})
        # 由外部采集进程落盘的画面（rviz 截屏、高帧率相机）作为独立条目
        for _tk, _nm in ((b'/rosview/gl', '/rosview/gl'),
                         (b'/kinect2/qhd/image_raw', '/kinect2/qhd/image_raw')):
            try:
                _k = hashlib.md5(_tk).hexdigest()[:12]
                _p = os.path.join(OUT, _k + '.jpg')
                _mt = os.path.getmtime(_p)
                _d = getattr(self, '_dim', None)
                if _d is None:
                    _d = {}
                    self._dim = _d
                if _k not in _d:
                    _d[_k] = [480, 349]
                    try:
                        import cv2 as _cv
                        _im = _cv.imread(_p)
                        if _im is not None:
                            _d[_k] = [_im.shape[1], _im.shape[0]]
                    except Exception:
                        pass
                items.append({'key': _k, 'name': _nm,
                              'type': 'sensor_msgs/msg/Image',
                              'kind': 'image', 'seq': int(_mt * 100),
                              't': round(_mt, 1),
                              'w': _d[_k][0], 'h': _d[_k][1]})
            except Exception:
                pass
        items.sort(key=lambda x: x['name'])
        try:
            write_atomic(os.path.join(OUT, 'index.json'),
                         json.dumps({'ts': round(time.time(), 1), 'topics': items},
                                    ensure_ascii=False))
        except Exception:
            pass


def main():
    rclpy.init()
    node = Hub()
    ex = MultiThreadedExecutor(num_threads=4)
    ex.add_node(node)
    try:
        ex.spin()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
