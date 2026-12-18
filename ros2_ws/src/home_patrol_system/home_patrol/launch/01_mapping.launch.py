#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""01_mapping.launch.py —— 第一步：建图

拉起：wpr_simulation2 的 robocup_home 场景 + slam_toolbox + RViz2
用法：ros2 launch home_patrol 01_mapping.launch.py
然后另开一个终端遥控走一圈，走完执行 scripts/save_map.sh 存图。

注意：slam_toolbox 只在「没被保存过」时用。本系统只在第一次启动时跑它。
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def _rviz_args():
    """按优先级找一个能显示 Map/LaserScan 的 rviz 配置。

    第一优先级是 wpr_simulation2 自带的 navi.rviz —— 您原来的
    nav.launch.py 用的就是它，里面已经配好 Map、LaserScan、TF。
    找不到就退到 wp_map_tools 的，再找不到就空手起（只会有网格）。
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

    sim_dir = get_package_share_directory('wpr_simulation2')
    slam_dir = get_package_share_directory('slam_toolbox')

    world = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(sim_dir, 'launch', 'robocup_home.launch.py')))

    slam = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(slam_dir, 'launch', 'online_async_launch.py')),
        launch_arguments={'use_sim_time': use_sim_time}.items())

    rviz = Node(
        package='rviz2',
        executable='rviz2',
        name='rviz2',
        output='screen',
        arguments=_rviz_args(),
        parameters=[{'use_sim_time': use_sim_time}])

    return LaunchDescription([
        DeclareLaunchArgument('use_sim_time', default_value='true'),
        world,
        slam,
        rviz,
    ])
