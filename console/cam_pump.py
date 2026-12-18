#!/usr/bin/env python3
"""把 rviz2 的 3D 视图当作"实时画面"泵给网页。

gazebo 相机 sensor 在这台机器上出不了帧（gazebo11 的 sensor 系统插件缺失），
所以改用 rviz2 渲染：rviz2 走普通 OGRE/OpenGL，llvmpipe 下已验证可出图，
能显示地图、激光、机器人模型、规划路径。截 Xvfb :98 上 rviz2 窗口的 3D 区，
缩到宽 480 写到 /tmp/rosview/<key>.jpg，话题名为 /rosview/gl，
作为独立的“rviz 全局视图”一路，不与真相机话题共用文件。
"""
import hashlib
import json
import os
import subprocess
import time

TOPIC = '/rosview/gl'
OUT = '/tmp/rosview'
KEY = hashlib.md5(TOPIC.encode()).hexdigest()[:12]
DST = os.path.join(OUT, KEY + '.jpg')
META = os.path.join(OUT, 'cam.json')
RVIZ_CFG = '/opt/https-echo/navi_cam.rviz'
DISP = ':98'
GEOM = '1600x900+0+0'
# rviz 窗口内 3D 区：左侧属性树约 360 宽，顶部工具栏约 95 高
CROP = '590x800+506+68'
GAP = 0.15
FULL = '/tmp/_rvf.png'


def place_win():
    env = dict(os.environ, DISPLAY=DISP)
    r = subprocess.run(['xdotool', 'search', '--class', 'rviz'],
                       capture_output=True, text=True, env=env)
    for wid in (r.stdout or '').split():
        subprocess.run(['xdotool', 'windowmove', wid, '0', '0'],
                       capture_output=True, env=env)
        subprocess.run(['xdotool', 'windowsize', wid, '1600', '900'],
                       capture_output=True, env=env)


def rviz_alive():
    return subprocess.run(['pgrep', '-f', '[r]viz2'],
                          capture_output=True).returncode == 0


def start_rviz():
    cmd = ('export DISPLAY=%s LIBGL_ALWAYS_SOFTWARE=1; '
           'source /opt/ros/humble/setup.bash; '
           'source $HOME/ros2_ws/install/setup.bash; '
           'exec rviz2 -d %s -geometry %s' % (DISP, RVIZ_CFG, GEOM))
    subprocess.Popen(['bash', '-lc', cmd],
                     stdout=open('/tmp/rvizw.log', 'ab'),
                     stderr=subprocess.STDOUT,
                     start_new_session=True)


def shoot():
    r = subprocess.run(['import', '-display', DISP, '-window', 'root', FULL],
                       capture_output=True)
    if r.returncode != 0:
        return False
    r = subprocess.run(['convert', FULL, '-crop', CROP, '+repage',
                        '-resize', '480x', '-quality', '68', DST],
                       capture_output=True)
    return r.returncode == 0


def kill_gzclient():
    """把 gzclient 掐掉：它在 Xvfb 上是个永远黑屏的大窗口，
    会正好盖住 rviz，截出来的「相机画面」就成了 Preparing your world。
    gzclient 由 wpr_simulation2 的 launch 无条件拉起，只能在这边反复清。
    """
    subprocess.run(['pkill', '-9', '-f', '[g]zclient'],
                   capture_output=True)


def main():
    os.makedirs(OUT, exist_ok=True)
    boot = 0.0
    placed = False
    last_kill = 0.0
    while True:
        if time.time() - last_kill > 10.0:
            kill_gzclient()
            last_kill = time.time()
        if not rviz_alive():
            if time.time() - boot > 20:
                start_rviz()
                boot = time.time()
            time.sleep(GAP)
            continue
        if not placed:
            place_win()
            placed = True
        if shoot():
            try:
                with open(META, 'w') as f:
                    json.dump({'t': time.time(), 'topic': TOPIC,
                               'key': KEY, 'src': 'rviz'}, f)
            except Exception:
                pass
        time.sleep(GAP)


if __name__ == '__main__':
    main()
