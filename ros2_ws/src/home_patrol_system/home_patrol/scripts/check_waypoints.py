#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_waypoints.py —— 离线校验航点，并给出可用的替代坐标

不需要启动 ROS 和仿真，直接读 map.yaml + map.pgm 判断每个点的落点性质。

用法：
  python3 check_waypoints.py                    # 只检查
  python3 check_waypoints.py --fix              # 检查 + 把不合格的航点改到附近空位
  python3 check_waypoints.py <map.yaml> <waypoints.yaml> [--fix]

判定：
  可通行   地图上白色，规划器能从这里出发 / 到这里去
  障碍     黑色（墙、家具）—— 目标点放这里必然失败
  未知     灰色（没扫到过）—— 同样会失败
  边缘危险 离最近障碍不到 0.35 m
"""

import math
import os
import re
import sys

import numpy as np
import yaml

CLEARANCE_MIN = 0.35   # 判定「边缘危险」的阈值（米）
CLEARANCE_GOOD = 0.60  # 找替代位置时要求的最小离障碍距离（米）
SEARCH_RADIUS = 2.0    # 找替代位置时最多挪多远（米）


def read_pgm(path):
    """读 P5 二进制 PGM，返回 (数组, 宽, 高, 最大值)。"""
    with open(path, 'rb') as f:
        data = f.read()

    tokens = []
    i, n = 0, len(data)
    while len(tokens) < 4 and i < n:
        while i < n and data[i:i + 1].isspace():
            i += 1
        if i < n and data[i:i + 1] == b'#':
            while i < n and data[i:i + 1] != b'\n':
                i += 1
            continue
        start = i
        while i < n and not data[i:i + 1].isspace():
            i += 1
        if start != i:
            tokens.append(data[start:i])
    i += 1

    if tokens[0] != b'P5':
        raise ValueError('只支持 P5 二进制 PGM，这个文件是 %s'
                         % tokens[0].decode(errors='replace'))
    w, h, maxv = int(tokens[1]), int(tokens[2]), int(tokens[3])
    buf = np.frombuffer(data[i:i + w * h], dtype=np.uint8)
    if buf.size != w * h:
        raise ValueError('像素数据不完整：期望 %d，实际 %d' % (w * h, buf.size))
    return buf.reshape((h, w)), w, h, maxv


def build_masks(grid, maxv, occ_thresh, free_thresh):
    p = (float(maxv) - grid.astype(np.float32)) / float(maxv)
    occupied = p > occ_thresh
    free = p < free_thresh
    return occupied, free


def distance_map(occupied, res, limit_cells=80):
    """到最近障碍的近似距离（米）。用逐步膨胀算，够精度且很快。"""
    big = np.float32(limit_cells * res * 2.0)
    dist = np.where(occupied, np.float32(0.0), big).astype(np.float32)
    step = np.float32(res)
    for _ in range(limit_cells):
        prev = dist.copy()
        # 四邻域传播
        dist[1:, :] = np.minimum(dist[1:, :], prev[:-1, :] + step)
        dist[:-1, :] = np.minimum(dist[:-1, :], prev[1:, :] + step)
        dist[:, 1:] = np.minimum(dist[:, 1:], prev[:, :-1] + step)
        dist[:, :-1] = np.minimum(dist[:, :-1], prev[:, 1:] + step)
        # 斜向，近似 1.414
        diag = np.float32(step * 1.41421356)
        dist[1:, 1:] = np.minimum(dist[1:, 1:], prev[:-1, :-1] + diag)
        dist[:-1, :-1] = np.minimum(dist[:-1, :-1], prev[1:, 1:] + diag)
        dist[1:, :-1] = np.minimum(dist[1:, :-1], prev[:-1, 1:] + diag)
        dist[:-1, 1:] = np.minimum(dist[:-1, 1:], prev[1:, :-1] + diag)
        if np.array_equal(dist, prev):
            break
    return dist


def cell_of(x, y, ox, oy, res):
    return int((x - ox) / res), int((y - oy) / res)


def center_of(cx, cy, ox, oy, res):
    return ox + (cx + 0.5) * res, oy + (cy + 0.5) * res


def find_better(free, dmap, ox, oy, res, x, y):
    """在附近找一个可通行、离障碍够远的点，返回 (x, y, 离障碍距离) 或 None。"""
    h, w = free.shape
    cx0, cy0 = cell_of(x, y, ox, oy, res)
    r = int(SEARCH_RADIUS / res)
    best = None
    for dy in range(-r, r + 1, 2):
        for dx in range(-r, r + 1, 2):
            cx, cy = cx0 + dx, cy0 + dy
            if not (0 <= cx < w and 0 <= cy < h):
                continue
            if not free[cy, cx]:
                continue
            clearance = float(dmap[cy, cx])
            if clearance < CLEARANCE_GOOD:
                continue
            move = math.hypot(dx * res, dy * res)
            if best is None or move < best[0]:
                nx, ny = center_of(cx, cy, ox, oy, res)
                best = (move, round(nx, 2), round(ny, 2), clearance)
    if best is None:
        return None
    return best[1], best[2], best[3]


def rewrite_points(path, changes):
    """把 changes {name: (x, y)} 写回 yaml，只改数字行，保留注释与其它内容。"""
    with open(path, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    current = None
    out = []
    for line in lines:
        m = re.match(r'\s*-\s*name:\s*(\S+)', line) or re.match(r'^(\w[\w\-]*):\s*$', line)
        if m:
            current = m.group(1)
        if current in changes:
            mx = re.match(r'^(\s*)x:(\s*).*$', line)
            my = re.match(r'^(\s*)y:(\s*).*$', line)
            if mx:
                line = '%sx: %.2f\n' % (mx.group(1), changes[current][0])
            elif my:
                line = '%sy: %.2f\n' % (my.group(1), changes[current][1])
        out.append(line)

    if changes:
        with open(path + '.bak', 'w', encoding='utf-8') as f:
            f.writelines(lines)
        with open(path, 'w', encoding='utf-8') as f:
            f.writelines(out)


def main():
    argv = sys.argv[1:]
    do_fix = '--fix' in argv

    # --shift dx dy：把所有点平移 (dx, dy) 再校验。
    # 一般不需要，默认 0。
    # 实测结论：slam_toolbox 的 map 帧沿用 odom 原点（Gazebo 世界原点），
    # 新建成的地图范围和世界坐标一致（x -6.00 ~ 5.10），所以按世界坐标量的点
    # 直接能用，不用平移。只有当你确认地图帧原点不是世界原点时才用这个参数。
    shift = (0.0, 0.0)
    if '--shift' in argv:
        i = argv.index('--shift')
        try:
            shift = (float(argv[i + 1]), float(argv[i + 2]))
        except (IndexError, ValueError):
            print('--shift 后面要跟两个数，例如 --shift 6.0 0.5')
            return
        del argv[i:i + 3]

    args = [a for a in argv if not a.startswith('--')]

    home = os.path.expanduser('~')
    pkg = os.path.join(home, 'ros2_ws/src/home_patrol_system/home_patrol')

    map_yaml = args[0] if len(args) > 0 else os.path.join(
        home, 'ros2_ws/src/home_patrol_system/map/home.yaml')
    wp_yaml = args[1] if len(args) > 1 else os.path.join(pkg, 'config/waypoints.yaml')

    if not os.path.exists(map_yaml):
        import subprocess
        try:
            out = subprocess.run(['ros2', 'pkg', 'prefix', 'wpr_simulation2'],
                                 capture_output=True, text=True, timeout=5)
            if out.returncode == 0:
                alt = out.stdout.strip() + '/share/wpr_simulation2/maps/map.yaml'
                if os.path.exists(alt):
                    print('自己那份地图不存在，改用包里自带的：%s\n' % alt)
                    map_yaml = alt
        except Exception:
            pass

    print('地图：%s' % map_yaml)
    print('航点：%s\n' % wp_yaml)

    with open(map_yaml, 'r', encoding='utf-8') as f:
        mc = yaml.safe_load(f)
    img = mc.get('image')
    img_path = img if os.path.isabs(img) else os.path.join(os.path.dirname(map_yaml), img)
    grid, w, h, maxv = read_pgm(img_path)

    res = float(mc.get('resolution', 0.05))
    ox, oy = float(mc['origin'][0]), float(mc['origin'][1])
    occ_thresh = float(mc.get('occupied_thresh', 0.65))
    free_thresh = float(mc.get('free_thresh', 0.25))

    print('地图尺寸：%d x %d 格，分辨率 %.3f m' % (w, h, res))
    print('地图范围：x %.2f ~ %.2f，y %.2f ~ %.2f' % (ox, ox + w * res, oy, oy + h * res))
    print('算离障碍距离图 ...')
    occupied, free = build_masks(grid, maxv, occ_thresh, free_thresh)
    dmap = distance_map(occupied, res)
    print('')

    with open(wp_yaml, 'r', encoding='utf-8') as f:
        wc = yaml.safe_load(f) or {}

    items = []
    hp = wc.get('home') or {}
    items.append(('home', float(hp.get('x', 0.0)) + shift[0],
                  float(hp.get('y', 0.0)) + shift[1]))
    for wp in (wc.get('waypoints') or []):
        items.append((str(wp.get('name', '?')),
                      float(wp['x']) + shift[0],
                      float(wp['y']) + shift[1]))

    if shift != (0.0, 0.0):
        print('已对所有点应用平移 (%.2f, %.2f)\n' % shift)

    print('%-8s %8s %8s  %-8s %8s  %s' % ('名称', 'x', 'y', '判定', '离障碍', '说明'))
    print('-' * 84)

    bad = []
    changes = {}
    for name, x, y in items:
        if not (ox <= x <= ox + w * res and oy <= y <= oy + h * res):
            print('%-8s %8.2f %8.2f  %-8s %8s  %s'
                  % (name, x, y, '图外', '-', '必须改'))
            bad.append((name, x, y, '图外'))
            continue

        cx, cy = cell_of(x, y, ox, oy, res)
        cx = max(0, min(w - 1, cx))
        cy = max(0, min(h - 1, cy))
        clearance = float(dmap[cy, cx])

        if not free[cy, cx]:
            kind = '障碍' if occupied[cy, cx] else '未知'
            print('%-8s %8.2f %8.2f  %-8s %8s  %s'
                  % (name, x, y, kind, '%.2f m' % clearance, '这点不可通行'))
            bad.append((name, x, y, kind))
            continue

        if clearance < CLEARANCE_MIN:
            print('%-8s %8.2f %8.2f  %-8s %8s  %s'
                  % (name, x, y, '可通行', '%.2f m' % clearance, '离障碍太近'))
            bad.append((name, x, y, '太近'))
            continue

        print('%-8s %8.2f %8.2f  %-8s %8s  %s'
              % (name, x, y, '可通行', '%.2f m' % clearance, 'OK'))

    if bad:
        print('')
        print('--- 替代位置 ---')
        for name, x, y, kind in bad:
            got = find_better(free, dmap, ox, oy, res, x, y)
            if got is None:
                print('%-8s 附近 %.1f m 内找不到够空的点，需要换个位置或重新建图'
                      % (name, SEARCH_RADIUS))
            else:
                nx, ny, c = got
                print('%-8s (%.2f, %.2f) -> (%.2f, %.2f)  离障碍 %.2f m  挪动 %.2f m'
                      % (name, x, y, nx, ny, c, math.hypot(nx - x, ny - y)))
                if name != 'home':       # home 不自动改，出生点必须人工确认
                    changes[name] = (nx, ny)
                else:
                    print('         注意：home 是出生点，必须和机器人真实位置一致，这里不自动改。')

    # 平移要把所有点都写回，不只是不合格的那几个
    if do_fix and shift != (0.0, 0.0):
        for name, x, y in items:
            if name not in changes:
                changes[name] = (x, y)

    if do_fix and changes:
        rewrite_points(wp_yaml, changes)
        print('')
        print('已写回 %s（原文件备份为 waypoints.yaml.bak）' % wp_yaml)
        print('接着要重新编译：cd ~/ros2_ws && colcon build --packages-select home_patrol')
    elif changes:
        print('')
        print('加 --fix 参数可以自动写回：')
        print('  python3 %s --fix' % os.path.basename(__file__))

    print('-' * 84)
    if not bad:
        print('全部通过。可以跑 02_patrol.launch.py。')
    elif changes:
        print('有 %d 个点不合格，上面给了替代坐标。' % len(bad))
    else:
        print('有 %d 个点不合格。' % len(bad))


if __name__ == '__main__':
    main()
