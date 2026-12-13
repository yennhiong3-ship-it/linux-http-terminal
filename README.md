# XP 风格 HTTPS 命令终端

一个跑在局域网上的单文件 HTTPS 服务 + 复古（Windows XP 外壳）网页端。页面既能发字符串回显，也能当命令面板用，还能直接在浏览器里多开 **真正的 Linux 交互终端**（pty + bash，可跑 vim/top/htop）。所有操作写进一张统一的历史表，多客户端共享。

## 功能

- **HTTPS 自签证书**（默认 10 年，SAN 带本机 IP），80 端口 301 跳 443
- **发字符串**：提交什么就回显 `Received"..."`，并记入历史
- **命令**：以 `/` 开头，特殊命令见下表；不认识的命令返回 `error: unknown command "..."`
- **混排**：用 ` and ` 连接多段，如 `abc and /image pic.png and 123`，逐段渲染（文字/图片/HTML 可混）
- **网页终端**：`/$` 开一个真 pty 终端窗口，支持多开、拖拽、八向拉伸、最大化、折叠、双击标题栏最大化
  - Ubuntu 原生观感：`#300a24` 底、Tango 配色、Adwaita 深色标题栏、文字可选、选区配色
  - 键盘原生：Enter 执行、Ctrl+C/D/L、Tab 补全、Esc 回主输入框；命令运行时输出体有进程会被识别
  - 关闭有进程在跑的终端会弹 GNOME 风格确认框；shell 退出即关窗
- **历史表**：`level / input / ret / time / type / ip` 六列，最新在最上，2px 加粗框线
  - `level`：`ret` 以 `error` 开头的标 `[error]`（红），其余 `[info]`（绿），颜色只作用于标记
  - `ret` 里的图片地址与 URL 可点击
  - 所有客户端共享同一份历史，`/rminfo` 清空也对所有端生效
- **无刷新交互**：提交走 XHR，只替换「本次返回 / 历史表 / 终端列表」三块，页面不闪、终端不重建
- **命令补全**：输入 `/` 下拉命令，逐字过滤，↑↓ 选择、Enter 填入、Tab 补齐、Esc 关闭；`/cmd and /cmd` 这种第二段也能补齐

## 命令

| 命令 | 说明 |
| :-- | :-- |
| `/echo [str]` | 原样重复内容（不带引号） |
| `/title [str]` | 加粗加大标题 |
| `/image [name]` | 返回 `images/` 下的图片 |
| `/rminfo` | 清空历史（自身不入库） |
| `/$` | 开一个交互终端窗口 |
| `/$ [编号]` | 按指定编号开终端（同编号复用） |
| `/$destroy [编号]` | 销毁指定终端 |
| `/$destroyall` | 销毁全部终端 |
| `/$ [命令]` | 一次性执行 shell 命令并返回输出 |

## 部署

目标机需 Linux + systemd + 有 sudo 权限的用户。默认以 `dd` 用户跑终端 shell，可用环境变量覆盖：

```bash
# 把 deploy_https_echo.py 传到目标机
sudo python3 deploy_https_echo.py
# 想换交互终端的用户：
sudo ECHO_USER=youruser python3 deploy_https_echo.py
```

脚本会：生成自签证书 → 写 `/opt/https-echo/server.py` → 建 `https-echo.service` 并 enable/start。重复执行幂等。

卸载：

```bash
sudo python3 uninstall_https_echo.py            # 连文件一起删
sudo python3 uninstall_https_echo.py --keep-files
```

服务文件：`/opt/https-echo/{server.py,cert.pem,key.pem,history.json,images/}`

## 路由

| 方法 | 路径 | 说明 |
| :-- | :-- | :-- |
| GET | `/` | 页面（含历史表与终端列表） |
| POST | `/` | 表单字段 `msg`，或裸报文 |
| GET | `/term?id=&since=` | 终端增量输出 `{out,total,alive,busy}` |
| POST | `/term` | `id` + `cmd` / `raw` / `act=kill` |
| GET | `/images/<file>` | 返回图片 |
| GET | `/api/info` | 历史 JSON |
| GET | `/ping` | `HTTPS echo ready` |

## ⚠️ 安全提示

`/$` 与 `/$ [命令]` 等价于把该用户的 shell 开在网页上，**没有任何鉴权**。只应部署在完全可控的内网，或自行加白名单 / Basic Auth / 口令后再暴露。证书是自签的，浏览器会提示不安全，属正常现象。

## License

MIT