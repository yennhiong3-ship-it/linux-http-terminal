#!/usr/bin/env python3
"""按 ROS 数据在服务端离屏重绘全局地图（替代截 rviz）。

订阅 /map、/global_costmap/costmap、/local_costmap/costmap、/plan、/scan、/odom、
TF(map->base_footprint)，用 cv2 复刻 rviz 配色，30Hz 写 /tmp/rosview/<key>.jpg。
代价层只在收到新消息时预渲染，每帧只做合成，避免每帧重算拖满 CPU。
"""
import hashlib
import os
import threading
import time

import cv2
import numpy as np
import rclpy
import rclpy.time
import tf2_ros
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import (DurabilityPolicy, HistoryPolicy, QoSProfile,
                       ReliabilityPolicy)
from geometry_msgs.msg import PoseWithCovarianceStamped
from nav_msgs.msg import OccupancyGrid, Odometry, Path
from sensor_msgs.msg import LaserScan

OUT = '/tmp/rosview'
TOPIC = '/rosview/gl'
KEY = hashlib.md5(TOPIC.encode()).hexdigest()[:12]
DST = os.path.join(OUT, KEY + '.jpg')
S = 1

Q_MAP = QoSProfile(depth=1, history=HistoryPolicy.KEEP_LAST,
                   reliability=ReliabilityPolicy.RELIABLE,
                   durability=DurabilityPolicy.TRANSIENT_LOCAL)
Q_LIVE = QoSProfile(depth=1, history=HistoryPolicy.KEEP_LAST,
                    reliability=ReliabilityPolicy.BEST_EFFORT,
                    durability=DurabilityPolicy.VOLATILE)
Q_AMCL = QoSProfile(depth=1, history=HistoryPolicy.KEEP_LAST,
                    reliability=ReliabilityPolicy.RELIABLE,
                    durability=DurabilityPolicy.TRANSIENT_LOCAL)

C_WALL = (26, 26, 26)
C_FREE = (255, 255, 255)
C_UNKNOWN = (208, 204, 200)
C_LOW = (242, 218, 240)
C_MID = (226, 190, 236)
C_HIGH = (215, 228, 178)
C_LETHAL = (150, 46, 160)
C_PLAN = (160, 80, 216)
C_SCAN = (70, 200, 60)


class Renderer(Node):
    def __init__(self):
        super().__init__('scene_render')
        self.map = None
        self.base = None
        self.geo = None
        self.gc = self.lc = None
        self.g_layer = self.l_layer = None
        self.g_dirty = self.l_dirty = False
        self.plan = self.scan = self.odom = None
        self.amcl = None
        self.amcl_t = 0.0
        self.odom_t = 0.0
        self.src = 'none'
        self.n_render = 0
        self.n_write = 0
        self.t_dbg = 0.0
        self.lock = threading.Lock()
        self.tf = tf2_ros.Buffer()
        self.tl = tf2_ros.TransformListener(self.tf, self)

        self.create_subscription(OccupancyGrid, '/map', self.on_map, Q_MAP)
        self.create_subscription(OccupancyGrid, '/global_costmap/costmap',
                                 self.on_gc, Q_MAP)
        self.create_subscription(OccupancyGrid, '/local_costmap/costmap',
                                 self.on_lc, Q_MAP)
        self.create_subscription(Path, '/plan', self.on_plan, Q_LIVE)
        self.create_subscription(LaserScan, '/scan', self.on_scan, Q_LIVE)
        self.create_subscription(Odometry, '/odom', self.on_odom, Q_LIVE)
        self.create_subscription(PoseWithCovarianceStamped, '/amcl_pose',
                                 self.on_amcl, Q_AMCL)
        self.sig = None
        self.last_write = 0.0
        self.create_timer(1.0 / 30.0, self.render)
        self.get_logger().info('scene_render up -> %s' % DST)

    def on_map(self, msg):
        if self.map is None or (msg.info.width, msg.info.height) != (
                self.map.info.width, self.map.info.height):
            self.base = None
            self.g_layer = self.l_layer = None
            self.g_dirty = self.l_dirty = True
        self.map = msg

    def on_gc(self, msg):
        self.gc = msg
        self.g_dirty = True

    def on_lc(self, msg):
        self.lc = msg
        self.l_dirty = True

    def on_plan(self, msg):
        self.plan = msg

    def on_scan(self, msg):
        self.scan = msg

    def on_odom(self, msg):
        self.odom = msg
        self.odom_t = time.time()

    def on_amcl(self, msg):
        self.amcl = msg
        self.amcl_t = time.time()

    # ---------- 底图 ----------
    def _make_base(self):
        m = self.map
        W = int(m.info.width * S)
        H = int(m.info.height * S)
        g = np.array(m.data, np.int16).reshape(m.info.height, m.info.width)
        gb = cv2.resize(np.flipud(g), (W, H), interpolation=cv2.INTER_NEAREST)
        img = np.full((H, W, 3), C_FREE, np.uint8)
        img[gb == 100] = C_WALL
        img[gb < 0] = C_UNKNOWN
        self.base = img
        self.geo = (m.info.resolution, m.info.origin.position.x,
                    m.info.origin.position.y, m.info.height, W, H)

    # ---------- 代价层预渲染 ----------
    def _cost_layer(self, grid):
        if self.geo is None:
            return None
        r, ox, oy, mh, W, H = self.geo
        cr = grid.info.resolution
        cw, ch = grid.info.width, grid.info.height
        arr = np.flipud(np.array(grid.data, np.int16).reshape(ch, cw))
        x0 = int(round((grid.info.origin.position.x - ox) / r * S))
        y0 = int(round((oy + mh * r -
                        (grid.info.origin.position.y + ch * cr)) / r * S))
        w_px = max(1, int(round(cw * cr / r * S)))
        h_px = max(1, int(round(ch * cr / r * S)))
        a = cv2.resize(arr, (w_px, h_px), interpolation=cv2.INTER_NEAREST)
        mask = a > 0
        if not mask.any():
            return None
        t = np.clip(a.astype(np.float32) / 100.0, 0, 1)
        tt = np.clip((t - 0.25) / 0.6, 0, 1)
        c1 = np.array(C_LOW, np.float32)
        c2 = np.array(C_MID, np.float32)
        c3 = np.array(C_HIGH, np.float32)
        lo = tt < 0.5
        col = np.where(lo[..., None], c1 + (c2 - c1) * (tt / 0.5)[..., None],
                       c2 + (c3 - c2) * ((tt - 0.5) / 0.5)[..., None])
        col = np.clip(col, 0, 255).astype(np.uint8)
        col[a >= 100] = C_LETHAL
        ys0, xs0 = max(0, y0), max(0, x0)
        ys1, xs1 = min(H, y0 + h_px), min(W, x0 + w_px)
        if ys1 <= ys0 or xs1 <= xs0:
            return None
        full = np.zeros((H, W, 3), np.uint8)
        fm = np.zeros((H, W), bool)
        full[ys0:ys1, xs0:xs1] = col[(ys0 - y0):(ys1 - y0),
                                     (xs0 - x0):(xs1 - x0)]
        fm[ys0:ys1, xs0:xs1] = mask[(ys0 - y0):(ys1 - y0), (xs0 - x0):(xs1 - x0)]
        return (full, fm)

    def _w2p(self, x, y):
        r, ox, oy, mh, W, H = self.geo
        return (int(round((x - ox) / r * S)),
                int(round(H - (y - oy) / r * S)))

    def _robot(self):
        now = time.time()
        if self.amcl is not None and now - self.amcl_t < 1.5:
            p = self.amcl.pose.pose
            self.src = 'amcl'
            return p.position.x, p.position.y, p.orientation
        try:
            tr = self.tf.lookup_transform('map', 'base_footprint',
                                          rclpy.time.Time())
            t = tr.transform.translation
            q = tr.transform.rotation
            self.src = 'tf'
            return t.x, t.y, q
        except Exception:
            if self.odom is not None and now - self.odom_t < 1.5:
                p = self.odom.pose.pose
                self.src = 'odom'
                return p.position.x, p.position.y, p.orientation
        self.src = 'none'
        return None

    def render(self):
        if not self.lock.acquire(blocking=False):
            return
        try:
            self._render_impl()
        except Exception as e:
            self.get_logger().warn('render error: %r' % (e,))
        finally:
            self.lock.release()

    def _render_impl(self):
        if self.map is None:
            return
        rb0 = None
        try:
            rb0 = self._robot()
        except Exception:
            pass
        def _st(m):
            if m is None:
                return None
            try:
                return (m.header.stamp.sec, m.header.stamp.nanosec)
            except Exception:
                return id(m)
        self.n_render += 1
        sig = (self.g_dirty, self.l_dirty, _st(self.plan), _st(self.scan),
               _st(self.amcl),
               None if rb0 is None else (round(rb0[0], 2), round(rb0[1], 2),
                                         round(getattr(rb0[2], 'z', 0.0), 3)))
        import time as _t
        if _t.time() - self.t_dbg > 5.0:
            self.t_dbg = _t.time()
            self.get_logger().info(
                'stat render=%d write=%d src=%s rb0=%s write_age=%.1fs' % (
                    self.n_render, self.n_write, self.src,
                    None if rb0 is None else (round(rb0[0], 2), round(rb0[1], 2)),
                    _t.time() - self.last_write))
        if sig == self.sig and _t.time() - self.last_write < 1.0:
            return
        if self.base is None:
            self._make_base()
        if self.g_dirty and self.gc is not None:
            self.g_layer = self._cost_layer(self.gc)
            self.g_dirty = False
        if self.l_dirty and self.lc is not None:
            self.l_layer = self._cost_layer(self.lc)
            self.l_dirty = False

        img = self.base.copy()
        for layer in (self.g_layer, self.l_layer):
            if layer is not None:
                col, msk = layer
                img[msk] = col[msk]

        if self.plan is not None and self.plan.poses:
            pts = np.array([self._w2p(ps.pose.position.x, ps.pose.position.y)
                            for ps in self.plan.poses], np.int32)
            if len(pts) > 1:
                cv2.polylines(img, [pts.reshape(-1, 1, 2)], False, C_PLAN,
                              2, cv2.LINE_AA)

        rb = self._robot()
        sc = self.scan
        if sc is not None and rb is not None:
            px, py, _ = rb
            ang = sc.angle_min
            inc = sc.angle_increment
            rmax = min(sc.range_max, 8.0)
            for d in sc.ranges:
                if sc.range_min < d < rmax:
                    x, y = self._w2p(px + d * np.cos(ang), py + d * np.sin(ang))
                    cv2.circle(img, (x, y), 2, C_SCAN, -1)
                ang += inc

        if rb is not None:
            px, py, q = rb
            x, y = self._w2p(px, py)
            yaw = np.arctan2(2 * (q.w * q.z + q.x * q.y),
                             1 - 2 * (q.y * q.y + q.z * q.z))
            cv2.circle(img, (x, y), 7, (30, 30, 30), -1, cv2.LINE_AA)
            cv2.line(img, (x, y),
                     (int(x + 15 * np.cos(yaw)), int(y - 15 * np.sin(yaw))),
                     (0, 0, 255), 2, cv2.LINE_AA)

        H, W = img.shape[:2]
        small = cv2.resize(img, (480, max(1, int(round(480.0 * H / W)))),
                           interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode('.jpg', small,
                               [int(cv2.IMWRITE_JPEG_QUALITY), 66])
        if ok:
            tmp = DST + '.tmp'
            buf.tofile(tmp)
            os.replace(tmp, DST)
            import time as _t2
            self.n_write += 1
            self.sig = sig
            self.last_write = _t2.time()


def main():
    os.makedirs(OUT, exist_ok=True)
    rclpy.init()
    n = Renderer()
    ex = MultiThreadedExecutor(num_threads=3)
    ex.add_node(n)
    try:
        ex.spin()
    except BaseException:
        pass
    finally:
        try:
            n.destroy_node()
        except Exception:
            pass
        try:
            rclpy.try_shutdown()
        except Exception:
            pass


if __name__ == '__main__':
    main()
