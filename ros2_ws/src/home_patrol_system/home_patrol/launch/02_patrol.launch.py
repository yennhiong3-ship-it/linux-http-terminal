#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""02_patrol.launch.py —— 第二步：巡航 + 差异检测 + 抓拍

拉起：仿真场景 + Nav2 + RViz2 + 三个业务节点。
用法：ros2 launch home_patrol 02_patrol.launch.py

地图的选取顺序（解析 launch 时按机器上的实际文件决定）：
  1. <system_dir>/map/home.yaml     自己建过图就用自己那张
  2. wpr_simulation2/maps/map.yaml  包自带的图，和自己建的场景配套
  3. 都没有                         退回第 1 项，Nav2 会报找不到地图

也可以直接指定：
  ros2 launch home_patrol 02_patrol.launch.py map_file:=/abs/path/xxx.yaml
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, ExecuteProcess,
                            IncludeLaunchDescription, TimerAction)
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node


def _pick_map(sim_dir):
    """按可用性挑一张地图。generate_launch_description 在目标机上执行，
    所以这里可以直接用 os.path.exists 判断真实文件。"""
    own = os.path.expanduser('~/ros2_ws/src/home_patrol_system/map/home.yaml')
    builtin = os.path.join(sim_dir, 'maps', 'map.yaml')
    if os.path.exists(own):
        return own
    if os.path.exists(builtin):
        return builtin
    return own


def _rviz_args():
    """找一份能显示 Map/LaserScan 的 rviz 配置。

    wpr_simulation2 自带的 navi.rviz 是您原来 nav.launch.py 用过的，
    里面 Map、LaserScan、TF 都配好了。不带 -d 起 RViz 只会有一张空网格，
    看起来像「地图没加载」，其实只是没有显示项。
    """
    candidates = []
    for pkg, sub in (('wpr_simulation2', ('rviz', 'navi.rviz')),
                     ('wp_map_tools', ('rviz', 'navi.rviz'))):
        try:
            candidates.append(os.path.join(get_package_share_directory(pkg), *sub))
        except Exception:
            continue
    for cfg in candidates:
        if os.path.exists(cfg):
            return ['-d', cfg]
    return []


def generate_launch_description():
    use_sim_time = LaunchConfiguration('use_sim_time')
    system_dir = LaunchConfiguration('system_dir')
    map_file = LaunchConfiguration('map_file')

    pkg_dir = get_package_share_directory('home_patrol')
    sim_dir = get_package_share_directory('wpr_simulation2')
    nav2_dir = get_package_share_directory('nav2_bringup')

    # system_dir 是 LaunchConfiguration（替换对象），不能直接喂 os.path.join，
    # 否则解析 launch 就抛 TypeError。必须用 PathJoinSubstitution 运行时拼。
    anomaly_dir = PathJoinSubstitution([system_dir, 'anomaly'])
    # Nav2 参数：优先用 wpr_simulation2 调好的那份，缺了就退回 nav2_bringup 自带的默认值
    nav_params = os.path.join(sim_dir, 'config', 'nav2_params.yaml')
    if not os.path.exists(nav_params):
        nav_params = os.path.join(nav2_dir, 'params', 'nav2_params.yaml')
    patrol_params = os.path.join(pkg_dir, 'config', 'patrol_params.yaml')
    waypoints = os.path.join(pkg_dir, 'config', 'waypoints.yaml')

    world = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(sim_dir, 'launch', 'robocup_home.launch.py')))

    nav2 = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(nav2_dir, 'launch', 'bringup_launch.py')),
        launch_arguments={
            'slam': 'False',
            'map': map_file,
            'params_file': nav_params,
            'use_sim_time': use_sim_time,
            'autostart': 'true',
        }.items())

    rviz = Node(
        package='rviz2',
        executable='rviz2',
        name='rviz2',
        output='screen',
        arguments=_rviz_args(),
        parameters=[{'use_sim_time': use_sim_time}],
        condition=IfCondition(LaunchConfiguration('use_rviz')))

    detector = Node(
        package='home_patrol',
        executable='map_diff_detector.py',
        name='map_diff_detector',
        output='screen',
        parameters=[patrol_params, {'use_sim_time': use_sim_time}])

    capture = Node(
        package='home_patrol',
        executable='anomaly_capture.py',
        name='anomaly_capture',
        output='screen',
        parameters=[patrol_params, {'use_sim_time': use_sim_time,
                                    'anomaly_dir': anomaly_dir}])

    mission = Node(
        package='home_patrol',
        executable='patrol_mission.py',
        name='patrol_mission',
        output='screen',
        parameters=[patrol_params,
                    {'use_sim_time': use_sim_time,
                     'waypoints_file': waypoints}])

    # 障碍物必须在机器人出发前就摆好：手动 add_obs 常常晚于经过某个房间，
    # 那间房的障碍物落在机器人身后，整轮都不会再被扫到。这里等仿真起来
    # 18 秒后自动按点位表布一遍，与人何时点 add_obs 无关。
    obstacles = TimerAction(
        period=18.0,
        actions=[ExecuteProcess(
            cmd=['ros2', 'run', 'home_patrol', 'place_obstacle.py', '--spot', '0'],
            output='screen')])

    return LaunchDescription([
        DeclareLaunchArgument('use_sim_time', default_value='true'),
        DeclareLaunchArgument('system_dir',
                              default_value=os.path.expanduser(
                                  '~/ros2_ws/src/home_patrol_system')),
        DeclareLaunchArgument('map_file', default_value=_pick_map(sim_dir)),
        DeclareLaunchArgument('use_rviz', default_value='false',
                              description='虚拟机算力紧张时设 false，省掉 RViz 的渲染开销'),
        world,
        nav2,
        rviz,
        obstacles,
        detector,
        capture,
        mission,
    ])
