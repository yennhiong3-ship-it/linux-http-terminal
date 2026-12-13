# 内网网页操控 Linux

在局域网里用浏览器操控一台 Linux 主机的单文件 HTTPS 服务。网页可以发字符串回显、执行命令、上传/展示图片，也能多开真正的 Linux 交互终端（pty + bash），所有操作写入同一张历史表，由所有客户端共享。

A single-file HTTPS service for driving a Linux host from a browser on your LAN. The page can echo strings, run commands, show images, and open multiple real interactive terminals (pty + bash). Every action is written into one shared history table.

> English follows the Chinese section by section.

## 截图 / Screenshots

整页：终端窗口、混排返回、历史表、命令列表

Full page: terminal window, mixed output, history table, command list

![整页](docs/page.png)

命令界面为深色 Ubuntu 22.04 仿制：深紫 `#300a24` 底、Tango 十六色、Adwaita 深色标题栏与窗口按钮、可选中的等宽文本；以下是浏览器里通过 HTTP(S) 打开的终端截图，`ls --color`、ANSI 颜色与真实终端一致。

The command interface is a dark Ubuntu 22.04 replica: `#300a24` background, Tango 16-color palette, Adwaita dark title bar and window buttons, selectable monospace text. Below is the terminal served over HTTP(S) and opened in a browser; `ls --color` and ANSI colors match the real terminal.

![HTTP 终端](docs/terminal.png)

输入 `/` 的命令补全（↑↓ 选择、Enter 填入、Tab 补齐）

Command completion after typing `/` (↑↓ to move, Enter to fill, Tab to complete)

![补全](docs/completion.png)

终端里有进程在跑时关闭会先确认

Confirm before closing a terminal that still has a running process

![关闭确认](docs/close-confirm.png)

## 功能 / Features

- HTTPS 自签证书（默认 10 年，SAN 带本机 IP），80 端口 301 跳 443 / Self-signed HTTPS (10 years, SAN includes host IP), port 80 redirects to 443
- 发字符串即回显 `Received"..."`，并写入历史 / Submit any string, get `Received"..."` and a history row
- 以 `/` 开头走命令；未知命令返回 `error: unknown command "..."` / `/`-prefixed input is treated as a command; unknown ones return `error: unknown command "..."`
- ` and ` 混排多段内容，文字、图片、HTML 可混 / Join several segments with ` and `, mixing text, images and HTML
- 网页终端：多开、拖拽、八向拉伸、最大化、折叠、双击标题栏最大化 / Web terminal: multiple windows, drag, 8-direction resize, maximize, collapse, double-click title to maximize
- 键盘原生：Enter 执行、Ctrl+C/D/L、Tab 补全、Esc 回主输入框 / Native keys: Enter, Ctrl+C/D/L, Tab completion, Esc back to main input
- 关闭仍有进程在跑的终端会弹确认；shell 退出即关窗 / Closing a busy terminal asks for confirmation; the window closes as soon as the shell exits
- 历史表六列 `level / input / ret / time / type / ip`，最新在上；`ret` 里的地址可点击 / History table with six columns, newest first; URLs in `ret` are clickable
- `level`：`ret` 以 `error` 开头标 `[error]`（红），其余 `[info]`（绿），颜色只作用于标记 / `level` is `[error]` (red) when `ret` starts with `error`, otherwise `[info]` (green); only the tag is colored
- 提交走 XHR，只替换返回区、历史表、终端列表，页面不刷新 / Submits use XHR and replace only the result, history and terminal list, so the page never reloads

## 命令 / Commands

| 命令 / Command | 说明 / Description |
| :-- | :-- |
| `/echo [str]` | 原样重复内容 / Repeat the text as-is |
| `/title [str]` | 加粗加大标题 / Big bold title |
| `/image [name]` | 返回 `images/` 下的图片 / Return an image from `images/` |
| `/rminfo` | 清空历史（自身不入库）/ Clear history (not recorded itself) |
| `/$` | 开一个交互终端 / Open an interactive terminal |
| `/$ [编号]` | 按编号开终端，同编号复用 / Open by id, reuse the same id |
| `/$destroy [编号]` | 销毁指定终端 / Destroy one terminal |
| `/$destroyall` | 销毁全部终端 / Destroy all terminals |
| `/$ [命令]` | 一次性执行 shell 命令 / Run a one-shot shell command |

## 部署 / Deploy

目标机需 Linux + systemd，且执行者可用 sudo。交互终端的系统用户默认 `dd`，可用 `ECHO_USER` 覆盖。

Target: Linux with systemd, run as a user allowed to sudo. The terminal runs as `dd` by default; override with `ECHO_USER`.

```bash
sudo python3 deploy_https_echo.py
# 换交互终端的用户 / use another user for the terminal
sudo ECHO_USER=youruser python3 deploy_https_echo.py
```

部署脚本会生成证书、写 `/opt/https-echo/server.py`、创建并启动 `https-echo.service`，重复执行幂等。

The script generates the certificate, writes `/opt/https-echo/server.py`, creates and starts `https-echo.service`; re-running is idempotent.

卸载 / Uninstall:

```bash
sudo python3 uninstall_https_echo.py              # 连文件删除 / remove files too
sudo python3 uninstall_https_echo.py --keep-files # 保留 / keep files
```

服务文件 / Service files：`/opt/https-echo/{server.py,cert.pem,key.pem,history.json,images/}`

## 路由 / Routes

| 方法 / Method | 路径 / Path | 说明 / Description |
| :-- | :-- | :-- |
| GET | `/` | 页面，含历史表与终端列表 / Page with history and terminal list |
| POST | `/` | 表单字段 `msg`，或裸报文 / Form field `msg` or raw body |
| GET | `/term?id=&since=` | 终端增量输出 `{out,total,alive,busy}` / Incremental output |
| POST | `/term` | `id` + `cmd` / `raw` / `act=kill` |
| GET | `/images/<file>` | 返回图片 / Serve an image |
| GET | `/api/info` | 历史 JSON / History as JSON |
| GET | `/ping` | `HTTPS echo ready` |

## 安全 / Security

`/$` 与 `/$ [命令]` 等于把该用户的 shell 开到网页上，且没有任何鉴权。只应部署在完全可控的内网；要暴露到更大范围，请自行加白名单、Basic Auth 或口令。证书自签，浏览器提示不安全属正常。

`/$` and `/$ [command]` expose that user's shell on a web page with no authentication. Deploy only on a fully trusted LAN; add allow-listing, Basic Auth or a password before exposing it further. The certificate is self-signed, so browser warnings are expected.

## License

MIT