# 局域网推送（把虚拟机里的控制台暴露到局域网）

## 拓扑

```
浏览器（手机 / 同网段电脑）
        │  https://<宿主 LAN IP>/
        ▼
Windows 宿主  ← netsh portproxy（443 → 443）+ 防火墙放行
        │  VMware NAT 192.168.19.1
        ▼
Ubuntu 虚拟机 192.168.19.134  ← https-echo.service 监听 443（TLS）
```

虚拟机用 VMware NAT，地址固定 `192.168.19.134`；宿主 LAN 地址由 DHCP 分配，换网络会变，
所以转发地址要按当前网卡重设。

## 步骤

1. 虚拟机里部署服务：

```bash
sudo bash deploy/deploy_vm.sh
```

2. 宿主上（管理员 PowerShell）建立转发：

```powershell
.\deploy\windows-portproxy.ps1 -VmAddress 192.168.19.134
```

脚本会自动取默认出口网卡的 IPv4，删除同名旧转发、重建，放行入站 443，重启 IP Helper，
最后打印入口地址并自测一次。

3. 浏览器访问 `https://<宿主 LAN IP>/`，首次信任自签名证书。

## 验证

```powershell
netsh interface portproxy show all          # 应有一条 v4tov4 指向 192.168.19.134:443
netstat -ano | findstr ":443"               # LISTENING，进程是 svchost（IP Helper）
curl.exe -k https://<宿主 LAN IP>/ -o NUL -w "%{http_code}\n"   # 200
```

## 排障要点（都是实际踩过的）

- **只绑具体地址，不要用自建转发脚本。** 用户态 TCP 转发在本机自测 200，但来自其他设备的
  连接会在转发到虚拟机时被重置（上游 0 字节 + WinError 64）。系统 `netsh portproxy` 是唯一
  在本项目里验证稳定的方式。
- **宿主换网络后地址会变。** 旧 IP 可能被路由器分配给别的设备，ARP 里 MAC 对不上，
  旧书签必然打不开。重跑一次脚本即可。
- **防火墙日志里如果完全没有该端口记录**（既无 ALLOW 也无 DROP），说明包没到防火墙层，
  优先怀疑客户端侧（系统代理、安全软件）而不是本机规则。
- **瓶颈常在对端。** 同一时刻手机能访问、某台电脑不能访问时，在那台电脑上跑
  `Test-NetConnection <宿主 IP> -Port 443`：`False` 就是它自己拦了（代理模式、出站规则）。
- **公共 WiFi 有客户端隔离**（校园网、酒店网常见），无线客户端之间互访会被 AP 丢弃，
  这时只能在同路由器下或用手机热点验证。
- **服务重启不要连带杀仿真。** `https-echo.service` 里 `KillMode=process`，否则
  systemd 重启服务会把 tmux 会话和 gazebo 一起收掉。

## 端口

只用 443 一个端口，页面、终端、图片流、ROS 话题都走同一个 HTTPS 端口。
