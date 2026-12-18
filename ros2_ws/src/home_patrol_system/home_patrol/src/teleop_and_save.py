#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""teleop_and_save.py —— 遥控走位 + 一键存档

按键：
  w / s    前进 / 后退
  a / d    左转 / 右转
  x        停车
  j        暂停建图 → 保存地图 → 本窗口自动退出
  q        直接退出（不保存）

保存产物（和 save_map.sh 一致）：
  ~/ros2_ws/src/home_patrol_system/map/home.pgm
  ~/ros2_ws/src/home_patrol_system/map/home.yaml

用法（01_mapping.launch.py 跑着的时候另开终端）：
  ros2 run home_patrol teleop_and_save.py

然后 Ctrl+C 关掉建图窗口，再跑 02_patrol.launch.py。
"""

import os
import select
import sys
import termios
import time
import subprocess
import tty

import rclpy
from rclpy.node import Node

from geometry_msgs.msg import Twist
from std_srvs.srv import Empty


HELP = """
------------------------- 遥控键位 -------------------------
  w  前进        s  后退        a  左转        d  右转
  x  停车
  j  暂停建图 + 保存地图 + 退出
  q  退出（不保存）
------------------------------------------------------------
"""


class TeleopAndSave(Node):

    def __init__(self):
        super().__init__('teleop_and_save')

        self.declare_parameter('save_dir',
                               '~/ros2_ws/src/home_patrol_system/map')
        self.declare_parameter('map_name', 'home')
        self.declare_parameter('linear_speed', 0.30)
        self.declare_parameter('angular_speed', 0.60)

        self.save_dir = os.path.expanduser(
            self.get_parameter('save_dir').value)
        self.map_name = self.get_parameter('map_name').value
        self.lin = float(self.get_parameter('linear_speed').value)
        self.ang = float(self.get_parameter('angular_speed').value)

        self.pub = self.create_publisher(Twist, '/cmd_vel', 10)
        # slam_toolbox 的暂停服务；没有这个服务也不影响保存，只是地图会继续被更新
        self.pause_cli = self.create_client(
            Empty, '/slam_toolbox/pause_new_measurements')

        self.done = False
        self.saved = False

        self.get_logger().info('遥控节点就绪，输出目录：%s' % self.save_dir)

    # ------------------------------------------------------------------
    def publish_vel(self, x, z):
        msg = Twist()
        msg.linear.x = float(x)
        msg.angular.z = float(z)
        self.pub.publish(msg)

    def stop(self):
        self.publish_vel(0.0, 0.0)

    # ------------------------------------------------------------------
    def pause_mapping(self):
        """冻结地图。服务不在就跳过，不阻塞保存。"""
        if not self.pause_cli.wait_for_service(timeout_sec=1.0):
            self.get_logger().warn(
                '没找到 /slam_toolbox/pause_new_measurements，跳过暂停，直接存图')
            return False
        future = self.pause_cli.call_async(Empty.Request())
        rclpy.spin_until_future_complete(self, future, timeout_sec=2.0)
        if future.done() and future.result() is not None:
            self.get_logger().info('已暂停建图，地图冻结')
            return True
        self.get_logger().warn('暂停服务调用超时，继续存图')
        return False

    # ------------------------------------------------------------------
    def save_map(self):
        os.makedirs(self.save_dir, exist_ok=True)
        target = os.path.join(self.save_dir, self.map_name)
        self.get_logger().info('开始保存：%s.pgm / %s.yaml' % (target, target))

        cmd = ['ros2', 'run', 'nav2_map_server', 'map_saver_cli',
               '-f', target,
               '--ros-args',
               '-p', 'use_sim_time:=true',
               '-p', 'save_map_timeout:=10.0',
               '-p', 'free_thresh:=0.25',
               '-p', 'occupied_thresh:=0.65']

        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
        except subprocess.TimeoutExpired:
            self.get_logger().error('map_saver_cli 超时，/map 可能没有数据')
            return False

        for line in (res.stdout or '').splitlines():
            if line.strip():
                print('    ' + line)
        if res.returncode != 0:
            err = (res.stderr or '').strip().splitlines()
            self.get_logger().error('保存失败：%s' % (err[-1] if err else '未知原因'))
            return False

        pgm = target + '.pgm'
        yml = target + '.yaml'
        if not (os.path.exists(pgm) and os.path.exists(yml)):
            self.get_logger().error('命令成功但文件没出来，检查 save_dir')
            return False

        self.get_logger().warn('保存完成：')
        self.get_logger().warn('  %s（%d 字节）' % (pgm, os.path.getsize(pgm)))
        self.get_logger().warn('  %s' % yml)
        return True

    # ------------------------------------------------------------------
    def handle_save(self):
        self.stop()
        time.sleep(0.3)
        self.pause_mapping()
        time.sleep(1.0)          # 等地图最后一帧落定
        self.saved = self.save_map()
        self.done = True

    # ------------------------------------------------------------------
    def run(self):
        fd = sys.stdin.fileno()
        old_attr = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            print(HELP)
            while rclpy.ok() and not self.done:
                # 必须转一下执行器，否则 service_is_ready 永远为假，
                # 暂停服务那一步会一直判定「没找到服务」。
                rclpy.spin_once(self, timeout_sec=0.0)

                ready, _, _ = select.select([sys.stdin], [], [], 0.1)
                if not ready:
                    continue
                ch = sys.stdin.read(1)

                if ch == 'w':
                    self.publish_vel(self.lin, 0.0)
                elif ch == 's':
                    self.publish_vel(-self.lin, 0.0)
                elif ch == 'a':
                    self.publish_vel(0.0, self.ang)
                elif ch == 'd':
                    self.publish_vel(0.0, -self.ang)
                elif ch == 'x':
                    self.stop()
                elif ch == 'j':
                    self.handle_save()
                elif ch == 'q':
                    self.stop()
                    print('退出，未保存。')
                    self.done = True
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_attr)
            try:
                self.stop()
            except Exception:
                pass


def main(args=None):
    rclpy.init(args=args)
    node = TeleopAndSave()

    if not sys.stdin.isatty():
        node.get_logger().error(
            '标准输入不是终端，按键收不到。请在普通终端里直接跑本节点。')
        node.destroy_node()
        rclpy.shutdown()
        return

    try:
        node.run()
    except KeyboardInterrupt:
        pass
    finally:
        if node.saved:
            print('\n地图已保存。')
            if os.environ.get('HOME_PATROL_MENU') == '1':
                # 由菜单调起：菜单会关掉仿真/备份/校验并回到选项界面，
                # 这里不要再让用户敲命令，否则会重复启动。
                print('回到菜单，选 4 开始巡航。')
            else:
                print('按 Ctrl+C 关掉建图窗口，再执行：')
                print('  ros2 launch home_patrol 02_patrol.launch.py')
            print('本窗口可以关掉了。')
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
