# LanHtmlServer · 本地 HTML 局域网服务器

单个 exe，把**一个** `.html` 文件用本机 HTTP 服务分享给同一局域网内的手机 / 平板 / 其他电脑。
不需要 Node、Python 或任何运行库，双击即用，终端窗口会一直保留。

## 快速开始

1. 把 `LanHtmlServer.exe` 放到任意位置（桌面即可）。
2. 任选一种启动方式：
   - **拖拽**：把 `chess_clock.html` 拖到 `LanHtmlServer.exe` 图标上 → 终端弹出并直接开始服务；
   - **双击后拖入**：双击 exe，把 html 文件拖进终端窗口，按回车；
   - **命令行**：`LanHtmlServer.exe "D:\路径\chess_clock.html"`。
3. 终端会打印局域网地址，例如：

   ```
   文件：chess_clock.html  (6.5 KB)
   监听：0.0.0.0:8000
   ------------------------------------------------
   防火墙：已放行 TCP 8000（入站，规则名 "Local HTML LAN Server"）
   ------------------------------------------------
   在手机 / 平板 / 其他电脑的浏览器中打开：
       http://10.77.212.249:8000   ← 推荐
       http://26.152.228.138:8000
       本机自测: http://127.0.0.1:8000
   ```

4. 手机连**同一个 Wi-Fi**，在浏览器里打开「推荐」那个地址即可。
5. 停止服务：终端里按 `Ctrl + C`。

## 行为说明

- **终端保留**：exe 是控制台程序（Subsystem = Console），窗口不会自动关闭；出错时会停在
  「按回车键退出」，方便看清原因。
- **绑定 0.0.0.0**：监听所有网卡，所以局域网内其他设备能连；端口默认 8000，
  被占用时自动 +1（最多试到 8059）。
- **只暴露一个文件**：`/`、`/index.html`、`/<文件名>` 返回该页面，其余路径一律 404。
  不做目录列表，也不会把整个文件夹共享出去。
- **自动开防火墙**：首次运行会弹一次 UAC，同意后自动添加名为 `Local HTML LAN Server`
  的入站规则（TCP，`profile=any`）。之后再运行不会重复弹窗。
  拒绝 UAC 时会打印一条手动执行的 `netsh` 命令，服务照样能跑，只是别的设备可能连不上。
- **自动打开本机浏览器**：方便自测；`--no-browser` 可关闭。
- **局域网地址排序**：优先列出 `10./172.16-31./192.168.` 这类真实局域网地址，
  VPN / 虚拟网卡（如 Radmin VPN、Tailscale）排在后面。

## 常用参数

| 参数 | 说明 |
| --- | --- |
| `-p, --port 8080` | 指定端口（指定后不再自动递增，占用则报错退出） |
| `--bind 127.0.0.1` | 只允许本机访问，不碰防火墙 |
| `--no-firewall` | 不修改防火墙规则 |
| `--no-elevate` | 不弹 UAC，遇到需要放行时只打印手动命令 |
| `--no-browser` | 启动后不开本机浏览器 |
| `--remove-firewall` | 删除本程序添加的防火墙规则后退出（会弹一次 UAC） |
| `-h, --help` | 帮助 |

## 删除防火墙规则

```powershell
# 方式一（推荐）
.\LanHtmlServer.exe --remove-firewall

# 方式二：管理员权限的 CMD / PowerShell
netsh advfirewall firewall delete rule name="Local HTML LAN Server"
```

规则本身只放行指定 TCP 端口；程序没运行时没有任何进程在监听，端口是关着的。

## 首次运行的两个弹窗

- **Windows SmartScreen**：未签名的自打包 exe 可能被拦，点「更多信息 → 仍要运行」即可。
- **UAC**：请求管理员权限只为了加防火墙规则（也可以直接选「否」，程序会打印手动命令）。

## 其他设备打不开怎么办
1. 确认手机与电脑在**同一个** Wi-Fi / 网段（不是访客网络、不是手机热点）。
2. 看终端里选对地址：多网卡时挑 `10./192.168./172.16-31.` 开头那个。
3. 路由器若开了「AP 隔离 / 客户端隔离」，设备之间不能互访，需要关掉或换网络。
4. 检查 Windows 网络配置文件：公共网络下部分策略仍会拦；把该网络设为「专用」更稳妥。
5. 换端口重试：`LanHtmlServer.exe 页面.html -p 8081`（记得让防火墙规则同步，程序会自动处理）。

## 重新构建（源码在同目录）

```powershell
py -3.10 -m PyInstaller --noconfirm --clean --onefile --console `
  --name LanHtmlServer --distpath dist --workpath build --specpath . lan_html_server.py
```

产物：`dist\LanHtmlServer.exe`（约 5.8 MB，单文件，无外部依赖）。
注意：本机 PyInstaller 6.8 装在 Python 3.10 下，3.12/3.14 都没有装它。
