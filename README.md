# 家庭巡检机器人仿真与 Web 控制台

Ubuntu 22.04 虚拟机内的 ROS 2 Humble + Gazebo 巡检仿真，配一个自建的 HTTPS 网页控制台，
把仿真画面、ROS 话题和 Linux 终端搬到浏览器上；浏览器只访问一个 HTTPS 端口，所有操作以文本命令提交。
宿主 Windows 侧用 `netsh portproxy` 把这个端口推到局域网，手机和同网段电脑直接访问。

## 目录

```
ros2_ws/src/home_patrol_system/   巡检业务包（节点、launch、config、地图、文档）
ros2_ws/src/wpr_simulation2/      第三方仿真包（Gazebo 世界、机器人模型、网格）
console/                          HTTPS 控制台服务端
  server.py                       主服务（页面、命令、终端、ROS 桥接、异常识别结果页）
  topic_hub.py                    ROS 话题转 HTTP
  scene_render.py                 Gazebo 场景渲染
  live_frame.py / cam_pump.py / cam2jpg.py   相机取帧
  navi_cam.rviz                   RViz 配置
  https-echo.service              systemd 单元
deploy/                           局域网推送与一键部署
  windows-portproxy.ps1           宿主侧转发 + 防火墙（管理员 PowerShell）
  deploy_vm.sh                    虚拟机侧依赖检查、编译、装控制台、证书、服务
  README.md                       拓扑、验证与排障
scripts/                          patrol.sh / patrol_headless.sh
docs/                             设计文档、已知限制、常见问题
```

## 环境要求

完整清单见 [ENVIRONMENT.md](ENVIRONMENT.md)：宿主 Windows + VMware + netsh portproxy，
虚拟机 Ubuntu 22.04 + ROS 2 Humble + Gazebo 11，控制台额外依赖 tmux、Xvfb、xdotool、
ImageMagick、openssl，Python 依赖 numpy/opencv/yaml/cv_bridge 全部走 apt。

## 部署

一条命令（虚拟机内）：

```bash
sudo bash deploy/deploy_vm.sh
```

它会检查依赖、把两个包同步到 `~/ros2_ws/src`、`colcon build`、铺控制台文件到
`/opt/https-echo`、生成自签名证书、装并重启 `https-echo.service`。

然后宿主上（管理员 PowerShell）：

```powershell
.\deploy\windows-portproxy.ps1 -VmAddress 192.168.19.134
```

浏览器打开脚本打印的 `https://<宿主 LAN IP>/`，首次信任自签名证书。

手工部署等价于：

```bash
cp -a ros2_ws/src/home_patrol_system ros2_ws/src/wpr_simulation2 ~/ros2_ws/src/
cd ~/ros2_ws && colcon build --packages-select home_patrol wpr_simulation2 && source install/setup.bash
sudo mkdir -p /opt/https-echo && sudo cp console/*.py console/*.txt console/*.rviz /opt/https-echo/
sudo cp console/https-echo.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now https-echo
```

## 控制台命令

| 命令 | 说明 |
| --- | --- |
| `/$` | 打开网页终端；`/$ 编号` 指定编号 |
| `/$ 命令` | 单次执行 Linux 命令 |
| `/$destroy 编号` / `/$destroyall` | 关闭终端 |
| `/run 包名.启动名` | 在网页终端里跑 ROS launch 或节点 |
| `/echo` `/title` `/image` `/rminfo` `/ros` | 输出文本、标题、图片、清空历史、话题列表 |
| `/help` | 返回技术栈说明全文（只读，不写入历史） |

## 终端规则

- 一个终端窗口对应一个进程，窗口关闭即结束进程；
- 只要有程序存活，控制台就自动把它对应的终端推回页面；
- 同一程序未结束前不允许再起第二个实例。

## 文档

`docs/` 下有系统总览、文件地图、节点详解、话题接口、参数手册、地图与航点、常见问题、修改指南、已知限制。
`/help` 返回的《技术栈说明》正文见 `console/help.txt`，局域网排障见 `deploy/README.md`。
