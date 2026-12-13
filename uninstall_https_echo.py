#!/usr/bin/env python3
"""一键卸载：停止并删除 HTTPS 收发字符串服务。

用法：sudo python3 uninstall_https_echo.py [--dir /opt/https-echo] [--keep-files]
"""

import argparse
import os
import shutil
import socket
import subprocess
import sys

SERVICE = "https-echo.service"


def run(cmd, check=True):
    p = subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True, text=True)
    if check and p.returncode != 0:
        sys.stderr.write((p.stdout or "") + (p.stderr or ""))
    return p


def need_root():
    if os.geteuid() != 0:
        if shutil.which("sudo"):
            os.execvp("sudo", ["sudo", sys.executable] + sys.argv)
        sys.exit("请用 root 运行：sudo python3 %s" % os.path.basename(sys.argv[0]))




def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="/opt/https-echo")
    ap.add_argument("--keep-files", action="store_true", help="保留证书与服务端文件")
    args = ap.parse_args()

    need_root()
    unit_path = "/etc/systemd/system/" + SERVICE
    d = os.path.abspath(args.dir)

    print("[1/5] 停止服务")
    run(["systemctl", "stop", SERVICE], check=False)

    print("[2/5] 取消开机自启")
    run(["systemctl", "disable", SERVICE], check=False)

    print("[3/5] 删除 systemd 单元")
    if os.path.exists(unit_path):
        os.remove(unit_path)
        print("       %s" % unit_path)
    run(["systemctl", "daemon-reload"], check=False)
    run(["systemctl", "reset-failed", SERVICE], check=False)

    print("[4/5] 删除防火墙放行")
    if shutil.which("ufw"):
        run("ufw delete allow 443/tcp", check=False)
        run("ufw delete allow 8443/tcp", check=False)

    print("[5/5] 清理文件")
    if args.keep_files:
        print("       已保留 %s（--keep-files）" % d)
    elif os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)
        print("       已删除 %s" % d)
    else:
        print("       目录不存在，跳过 %s" % d)

    alive = run(["systemctl", "is-active", SERVICE], check=False).stdout.strip()
    print()
    print("卸载完成，服务状态：%s" % (alive or "unknown"))


if __name__ == "__main__":
    main()