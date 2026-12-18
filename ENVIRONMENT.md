# 环境说明

这套系统跨两台机器：Windows 宿主负责把虚拟机暴露到局域网，Ubuntu 虚拟机负责仿真与控制台。
下面按层列出实际使用的版本和安装方式，装完按最后一节自检。

## 1. 宿主（Windows）

| 项 | 实际值 | 用途 |
| --- | --- | --- |
| 系统 | Windows 11 | 运行虚拟机、端口转发 |
| 虚拟化 | VMware Workstation（`D:\Program Files\vmware\`） | 承载 Ubuntu 虚拟机 |
| 虚拟网卡 | VMnet8 NAT，宿主侧 `192.168.19.1` | 虚拟机固定 `192.168.19.134` |
| 物理网卡 | 以太网 `192.168.101.6/24`，网关 `192.168.101.1` | 局域网入口 |
| 端口转发 | `netsh interface portproxy v4tov4` | `宿主:443 → 192.168.19.134:443` |
| 防火墙 | 入站放行 TCP 443（Domain/Private/Public 全开） | 允许局域网访问 |
| 脚本 | PowerShell 7.6 | 部署与排障 |
| 可选 | Python 3.12 + paramiko 5.x | 免 SSH 客户端远程执行、上传文件 |

宿主侧配置（管理员 PowerShell）：

```powershell
netsh interface portproxy add v4tov4 listenaddress=192.168.101.6 listenport=443 `
  connectaddress=192.168.19.134 connectport=443
New-NetFirewallRule -DisplayName "VM-HTTPS-443" -Direction Inbound -Action Allow `
  -Protocol TCP -LocalPort 443 -Profile Any
```

不要自建用户态转发脚本：用户态代理在本机自测 200，但外部连接容易被重置；系统 portproxy 是唯一验证可用的方式。

## 2. 虚拟机系统

| 项 | 实际值 |
| --- | --- |
| 系统 | Ubuntu 22.04（jammy） |
| 内核/架构 | x86_64 |
| Python | 3.10.12（系统自带，不加 venv） |
| 用户 | `dd`（有 sudo），控制台所有终端都以该用户运行 |
| 主机名 | `ubuntu-virtual-machine` |

## 3. ROS 2 与仿真

| 包 | 版本 |
| --- | --- |
| ros-humble-desktop | 0.10.0 |
| Gazebo Classic | 11.10.2 |
| ros-humble-gazebo-ros-pkgs | 3.9.0 |
| ros-humble-gazebo-msgs | 3.9.0 |
| ros-humble-slam-toolbox | 2.6.10 |
| ros-humble-nav2-bringup | 1.1.20 |
| ros-humble-nav2-map-server | 1.1.20 |
| ros-humble-nav2-msgs | 1.1.20 |
| ros-humble-cv-bridge | 3.2.1 |
| ros-humble-rviz2 | 11.2.30 |
| ros-humble-tf2-ros | 0.25.24 |

业务代码依赖的 ROS 接口：`rclpy`、`sensor_msgs`、`nav_msgs`、`geometry_msgs`、`std_msgs`、
`std_srvs`、`nav2_msgs`、`gazebo_msgs`、`visualization_msgs`、`rosgraph_msgs`、`rcl_interfaces`、
`tf2_ros`、`cv_bridge`、`ament_index_python`。

## 4. Python 依赖

全部用 apt 的系统包，不混用 pip（pip 装的 cv2/numpy 与 cv_bridge 的 ABI 容易冲突）：

| 模块 | 版本 | apt 包 |
| --- | --- | --- |
| `cv2` | 4.5.4 | `python3-opencv` |
| `numpy` | 1.21.5 | `python3-numpy` |
| `yaml` | 5.4.1 | `python3-yaml` |
| `cv_bridge` | 3.2.1 | `ros-humble-cv-bridge` |

控制台其余部分只用 Python 标准库（`http.server`、`ssl`、`pty`、`termios`、`fcntl`、`select`、`json`）。

## 5. 系统工具（控制台强依赖）

| 工具 | 版本 | 用途 |
| --- | --- | --- |
| `tmux` | 3.2a | 每个网页终端是一个 `web<n>` 会话，窗口关闭即 kill |
| `Xvfb` | 21.1.4 | 虚拟显示 `:98`，无头跑 gazebo/rviz |
| `xdotool` | 20160805.1 | 定位并裁剪 rviz 窗口，取 3D 区画面 |
| `ImageMagick`（`import`/`convert`） | 6.9.11 | 截屏与裁剪相机视图 |
| `openssl` | 3.0.2 | 生成自签名证书 |
| `sudo` | 系统自带 | 控制台以 root 身份 `sudo -u dd` 起终端与仿真 |

`ffmpeg` 未安装，也不需要。

## 6. 第三方仿真包

`wpr_simulation2` 1.0.0（Gazebo 世界、机器人模型、网格），不在本仓库内。需要放进
`~/ros2_ws/src/` 并编译，控制台还硬编码引用了它的安装路径：

```
$HOME/ros2_ws/install/wpr_simulation2/share/wpr_simulation2
```

## 7. 一体化安装命令

```bash
sudo apt update
sudo apt install -y \
  ros-humble-desktop ros-humble-gazebo-ros-pkgs ros-humble-gazebo-msgs \
  ros-humble-slam-toolbox ros-humble-nav2-bringup ros-humble-nav2-map-server ros-humble-nav2-msgs \
  ros-humble-cv-bridge ros-humble-rviz2 ros-humble-tf2-ros \
  python3-opencv python3-numpy python3-yaml \
  tmux xvfb xdotool imagemagick openssl
```

## 8. 证书

仓库不含证书（私钥不入库）。首次部署自行生成，控制台按 `/opt/https-echo/cert.pem`、
`/opt/https-echo/key.pem` 读取：

```bash
sudo openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
  -keyout /opt/https-echo/key.pem -out /opt/https-echo/cert.pem \
  -subj "/CN=ubuntu-virtual-machine"
sudo chmod 600 /opt/https-echo/key.pem
```

浏览器首次访问需手动信任自签名证书。

## 9. 运行时约定

- 显示：控制台统一 `export DISPLAY=:98`；`Xvfb :98 -screen 0 1600x900x24` 由控制台在首次执行
  ROS 命令时自动拉起（`pgrep -f "[X]vfb :98"` 判重），不需要手工启动；
- Gazebo：`OGRE_RTT_MODE=Copy`、`LIBGL_ALWAYS_SOFTWARE=1`（无 GPU 的虚拟机必须软渲染）；
- 资源路径：`GAZEBO_RESOURCE_PATH` / `GAZEBO_MODEL_PATH` 指向 `~/ros2_ws/install/wpr_simulation2`；
- 端口：控制台只监听 443（TLS），前端不另开端口；
- 服务：`https-echo.service` 用 `KillMode=process`，重启服务不会连带杀掉 tmux 会话和仿真进程。

## 10. 自检

```bash
# ROS 与仿真
ros2 pkg prefix wpr_simulation2
gzserver --version

# Python 依赖
python3 -c "import cv2, numpy, yaml, cv_bridge; print('ok')"

# 系统工具
which tmux Xvfb xdotool import convert openssl

# 控制台
systemctl is-active https-echo
curl -k https://127.0.0.1/ -o /dev/null -w '%{http_code}\n'   # 期望 200

# 宿主转发（在 Windows 管理员 PowerShell 里）
netsh interface portproxy show all
curl.exe -k https://192.168.101.6/ -o NUL -w "%{http_code}\n"
```
