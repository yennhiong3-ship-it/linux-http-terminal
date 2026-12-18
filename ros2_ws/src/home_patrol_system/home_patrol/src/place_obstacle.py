#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""place_obstacle.py —— 批量加/删测试障碍物

一次把 7 个障碍物全放进场（桌子底下 1 个 + 其余每个房间各 1 个），
rm 一次全删，保证可反复执行。

点位全部按 map.pgm 实测：free 区、离最近静态障碍 >= 0.36 m，
两两间距 >= 1.5 m（大于 detector 的 dedup_radius 与 capture_dedup_radius）。

尺寸 0.32 x 0.32 x 0.55 m：
  - 0.32^2 = 0.102 m^2 > min_area_m2 0.08，够 detector 判定；
  - 0.32 < 桌腿间距 0.37 m，塞得进桌子底下；
  - 高度 0.55 m 覆盖 2D 激光平面（约 0.3 m）。

用法：
  ros2 run home_patrol place_obstacle.py --action add           # 全部 7 个
  ros2 run home_patrol place_obstacle.py --action add --spot 1  # 只放 1 号
  ros2 run home_patrol place_obstacle.py --action rm            # 全部删掉
  ros2 run home_patrol place_obstacle.py --action list

退出码：0 成功，1 失败。
"""

import argparse
import math
import sys
import time

import rclpy
from rclpy.node import Node
from gazebo_msgs.srv import SpawnEntity, DeleteEntity

# id: (标签, x, y, yaw)
SPOTS = {
    1: ('desk_under', 1.50, 1.95, 0.0),
    2: ('room_left_up', -4.00, 1.95, 0.0),
    3: ('room_right_up', 3.70, 2.70, 0.0),
    4: ('room_right_mid', 1.45, -2.55, 0.0),
    5: ('room_left_down', -4.20, -1.50, 0.0),
    6: ('room_mid_down', -1.50, -1.30, 0.0),
    7: ('room_right_down', 2.60, -2.40, 0.0),
}
PREFIX = 'test_obstacle'
LEGACY = 'test_obstacle'
SIZE = (0.32, 0.32, 0.55)      # 长 宽 高，单位米


def ent_name(prefix, sid):
    return '%s_%d' % (prefix, sid)


def make_sdf(name, size):
    sx, sy, sz = size
    return """<?xml version="1.0" ?>
<sdf version="1.6">
  <model name="%s">
    <static>true</static>
    <pose>0 0 %.3f 0 0 0</pose>
    <link name="link">
      <collision name="collision">
        <geometry><box><size>%.3f %.3f %.3f</size></box></geometry>
      </collision>
      <visual name="visual">
        <geometry><box><size>%.3f %.3f %.3f</size></box></geometry>
        <material>
          <ambient>0.85 0.12 0.10 1</ambient>
          <diffuse>0.85 0.12 0.10 1</diffuse>
        </material>
      </visual>
    </link>
  </model>
</sdf>
""" % (name, sz / 2.0, sx, sy, sz, sx, sy, sz)


def parse_argv():
    raw = sys.argv[1:]
    if '--ros-args' in raw:
        raw = raw[:raw.index('--ros-args')]
    p = argparse.ArgumentParser(description='批量加/删测试障碍物')
    p.add_argument('--action', default='add', choices=['add', 'rm', 'list'])
    p.add_argument('--spot', type=int, default=0, help='0=全部，否则只处理该点')
    p.add_argument('--name', default=PREFIX, help='实体名前缀')
    p.add_argument('--timeout', type=float, default=60.0, help='等服务就绪的秒数')
    return p.parse_args(raw)


def wait_srv(cli, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cli.service_is_ready():
            return True
        time.sleep(0.3)
    return False


def call(node, cli, req, timeout=30.0):
    fut = cli.call_async(req)
    rclpy.spin_until_future_complete(node, fut, timeout_sec=timeout)
    if not fut.done():
        return None
    return fut.result()


def target_ids(args):
    if args.spot:
        if args.spot not in SPOTS:
            return []
        return [args.spot]
    return sorted(SPOTS)


def do_rm(node, del_cli, names, verbose=True):
    ok = 0
    for nm in names:
        res = call(node, del_cli, DeleteEntity.Request(name=nm), timeout=15.0)
        # 不存在也算成功：Gazebo 会返回 success=False + "not found"
        if res is None:
            if verbose:
                print('warn: 删除 %s 超时' % nm)
            continue
        ok += 1
    return ok


def main():
    args = parse_argv()
    ids = target_ids(args)

    rclpy.init()
    node = Node('place_obstacle')
    rc = 1
    try:
        if args.action == 'list':
            for k in sorted(SPOTS):
                nm, x, y, yaw = SPOTS[k]
                print('点位 %d %-15s x=%.2f y=%.2f yaw=%.2f  实体 %s'
                      % (k, nm, x, y, yaw, ent_name(args.name, k)))
            print('障碍物尺寸：%.2f x %.2f x %.2f m，共 %d 个'
                  % (SIZE[0], SIZE[1], SIZE[2], len(SPOTS)))
            return 0

        del_cli = node.create_client(DeleteEntity, '/delete_entity')
        spawn_cli = node.create_client(SpawnEntity, '/spawn_entity')

        if args.action == 'rm':
            if not wait_srv(del_cli, args.timeout):
                print('error: /delete_entity 服务在 %.0f 秒内没起来，仿真是否在运行？'
                      % args.timeout)
                return 1
            names = [ent_name(args.name, i) for i in ids]
            if not args.spot:
                names.append(LEGACY)   # 清掉旧版单实体
            do_rm(node, del_cli, names)
            print('已删除障碍物 %d 个：%s' % (len(names), ' '.join(names)))
            return 0

        # ---- add ----
        if not wait_srv(spawn_cli, args.timeout):
            print('error: /spawn_entity 服务在 %.0f 秒内没起来，仿真是否在运行？'
                  % args.timeout)
            return 1
        if del_cli.wait_for_service(timeout_sec=5.0):
            names = [ent_name(args.name, i) for i in ids]
            if not args.spot:
                names.append(LEGACY)
            do_rm(node, del_cli, names, verbose=False)

        made = 0
        for sid in ids:
            label, x, y, yaw = SPOTS[sid]
            nm = ent_name(args.name, sid)
            req = SpawnEntity.Request()
            req.name = nm
            req.xml = make_sdf(nm, SIZE)
            req.reference_frame = 'world'
            req.initial_pose.position.x = float(x)
            req.initial_pose.position.y = float(y)
            req.initial_pose.position.z = 0.0
            req.initial_pose.orientation.z = math.sin(yaw / 2.0)
            req.initial_pose.orientation.w = math.cos(yaw / 2.0)
            res = call(node, spawn_cli, req)
            if res is None:
                print('warn: %s 生成超时' % nm)
                continue
            if res.success:
                made += 1
                print('  已放置 %-16s %s (%.2f, %.2f)' % (nm, label, x, y))
            else:
                print('warn: %s 生成失败：%s' % (nm, res.status_message))

        print('已放置障碍物 %d/%d 个，尺寸 %.2f x %.2f x %.2f m'
              % (made, len(ids), SIZE[0], SIZE[1], SIZE[2]))
        rc = 0 if made == len(ids) else 1
        return rc
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    sys.exit(main())
