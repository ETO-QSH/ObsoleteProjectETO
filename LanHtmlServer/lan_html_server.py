#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地 HTML 局域网服务器 (LanHtmlServer)

把单个 .html 文件通过本机 HTTP 服务分享给同一局域网内的手机 / 平板 / 其他电脑。

用法:
    LanHtmlServer.exe                      # 运行后把 .html 文件拖进窗口
    LanHtmlServer.exe 计时器.html           # 直接把文件拖到 exe 图标上
    LanHtmlServer.exe 计时器.html --port 8080
"""

from __future__ import annotations

import argparse
import ctypes
import http.server
import ipaddress
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser

APP_TITLE = "本地 HTML 局域网服务器"
RULE_NAME = "Local HTML LAN Server"
DEFAULT_PORT = 8000
IS_WINDOWS = os.name == "nt"
LINE = "=" * 64
THIN = "-" * 64

_ANSI = False
_PRINT_LOCK = threading.Lock()


# --------------------------------------------------------------------------- #
# 控制台输出
# --------------------------------------------------------------------------- #
def enable_console() -> None:
    """UTF-8 输出 + 彩色（仅在真正的控制台里启用）。"""
    global _ANSI
    if IS_WINDOWS:
        try:
            k32 = ctypes.windll.kernel32
            k32.SetConsoleOutputCP(65001)
            k32.SetConsoleCP(65001)
            handle = k32.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if k32.GetConsoleMode(handle, ctypes.byref(mode)):
                k32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VT
                _ANSI = True
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def _paint(code: str, text: str) -> str:
    return f"\x1b[{code}m{text}\x1b[0m" if _ANSI else text


def bold(text: str) -> str:
    return _paint("1", text)


def dim(text: str) -> str:
    return _paint("2", text)


def cyan(text: str) -> str:
    return _paint("36", text)


def green(text: str) -> str:
    return _paint("32", text)


def yellow(text: str) -> str:
    return _paint("33", text)


def red(text: str) -> str:
    return _paint("31", text)


def out(text: str = "") -> None:
    with _PRINT_LOCK:
        try:
            print(text, flush=True)
        except Exception:
            pass


def pause_exit(code: int) -> int:
    out()
    try:
        input(bold("  按回车键退出 ..."))
    except (EOFError, KeyboardInterrupt):
        out()
    return code


# --------------------------------------------------------------------------- #
# 系统小工具
# --------------------------------------------------------------------------- #
def is_admin() -> bool:
    if not IS_WINDOWS:
        try:
            return os.geteuid() == 0
        except Exception:
            return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _decode(raw: bytes) -> str:
    for enc in ("mbcs", "gbk", "utf-8"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", "replace")


def run_hidden(cmd: list[str]) -> tuple[int, str]:
    """运行命令并隐藏窗口，返回 (返回码, 输出文本)。"""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=25, creationflags=flags)
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return proc.returncode, _decode(proc.stdout) + _decode(proc.stderr)


def shell_exec_runas(exe: str, params: str) -> int:
    """以管理员身份启动进程（会弹 UAC）。返回 ShellExecute 的返回值。"""
    if not IS_WINDOWS:
        return 0
    try:
        return int(
            ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, os.getcwd(), 0)
        )
    except Exception:
        return 0


# --------------------------------------------------------------------------- #
# 防火墙
# --------------------------------------------------------------------------- #
def _rule_add_command(port: int) -> str:
    return (
        f'netsh advfirewall firewall delete rule name="{RULE_NAME}" >nul 2>&1 & '
        f'netsh advfirewall firewall add rule name="{RULE_NAME}" dir=in action=allow '
        f"protocol=TCP localport={port} profile=any"
    )


def firewall_rule_ok(port: int) -> bool:
    if not IS_WINDOWS:
        return False
    code, text = run_hidden(
        ["netsh", "advfirewall", "firewall", "show", "rule", f"name={RULE_NAME}"]
    )
    return code == 0 and "TCP" in text and re.search(rf"(?<!\d){port}(?!\d)", text) is not None


def ensure_firewall(port: int, host: str, no_firewall: bool, no_elevate: bool) -> str:
    """返回状态: opened / exists / declined / manual / failed / skipped-*"""
    if not IS_WINDOWS:
        return "skipped-os"
    if no_firewall:
        return "skipped-flag"
    if host not in ("0.0.0.0", "::", ""):
        return "skipped-loopback"
    if firewall_rule_ok(port):
        return "exists"

    command = _rule_add_command(port)

    if is_admin():
        code, _ = run_hidden(["cmd", "/c", command])
        return "opened" if (code == 0 and firewall_rule_ok(port)) else "failed"

    if no_elevate:
        return "manual"

    result = shell_exec_runas("cmd.exe", "/c " + command)
    if result <= 32:  # UAC 被拒绝或启动失败
        return "declined"

    deadline = time.time() + 25
    while time.time() < deadline:
        if firewall_rule_ok(port):
            return "opened"
        time.sleep(0.4)
    return "failed"


def rule_exists() -> bool:
    if not IS_WINDOWS:
        return False
    code, _ = run_hidden(
        ["netsh", "advfirewall", "firewall", "show", "rule", f"name={RULE_NAME}"]
    )
    return code == 0


def remove_firewall_rule() -> bool:
    if not IS_WINDOWS:
        out(yellow("  仅支持 Windows。"))
        return False
    if not rule_exists():
        out(dim(f"  未发现名为 “{RULE_NAME}” 的规则，无需清理。"))
        return True
    command = f'netsh advfirewall firewall delete rule name="{RULE_NAME}"'
    if is_admin():
        run_hidden(["cmd", "/c", command])
    else:
        if shell_exec_runas("cmd.exe", "/c " + command) <= 32:
            out(yellow("  未获得管理员授权，规则未删除。"))
            return False
        time.sleep(1.5)
    code, text = run_hidden(
        ["netsh", "advfirewall", "firewall", "show", "rule", f"name={RULE_NAME}"]
    )
    if code != 0:
        out(green(f"  已删除防火墙规则: {RULE_NAME}"))
        return True
    out(yellow(f"  规则可能仍然存在，输出如下：\n{text.strip()}"))
    return False


def firewall_hint(port: int) -> None:
    out(dim("  手动开放（管理员权限的 PowerShell / CMD）："))
    out(dim(f'    netsh advfirewall firewall add rule name="{RULE_NAME}" dir=in action=allow '
            f"protocol=TCP localport={port} profile=any"))


# --------------------------------------------------------------------------- #
# 网络
# --------------------------------------------------------------------------- #
def lan_ipv4_addresses() -> list[str]:
    found: list[str] = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("8.8.8.8", 80))
            found.append(probe.getsockname()[0])
        finally:
            probe.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(str(info[4][0]))
    except OSError:
        pass

    unique: list[str] = []
    for item in found:
        try:
            addr = ipaddress.ip_address(item)
        except ValueError:
            continue
        if addr.is_loopback or addr.is_link_local or addr.is_unspecified:
            continue
        if item not in unique:
            unique.append(item)

    def rank(item: str) -> tuple[int, int]:
        addr = ipaddress.ip_address(item)
        if addr.is_private:  # 10/8、172.16/12、192.168/16 —— 真实局域网
            return (0, unique.index(item))
        if addr in ipaddress.ip_network("100.64.0.0/10"):  # CGNAT / Tailscale
            return (1, unique.index(item))
        return (2, unique.index(item))  # 可能是 VPN 网段，排最后

    return sorted(unique, key=rank)


def port_is_free(host: str, port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((host, port))  # 不加 SO_REUSEADDR，避免 Windows 上误判空闲
        return True
    except OSError:
        return False
    finally:
        sock.close()


def choose_port(host: str, preferred: int, span: int = 60) -> int:
    for port in range(preferred, min(preferred + span, 65536)):
        if port_is_free(host, port):
            return port
    raise RuntimeError(f"在 {preferred}-{preferred + span} 范围内找不到可用端口")


# --------------------------------------------------------------------------- #
# HTTP 服务
# --------------------------------------------------------------------------- #
class LanServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = not IS_WINDOWS
    request_queue_size = 64

    def handle_error(self, request, client_address) -> None:
        # 客户端中途断开属于正常情况，不打印 traceback
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError,
                            BrokenPipeError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def make_handler(payload: bytes, filename: str):
    aliases = {"/", "/index.html", "/" + filename, "/" + urllib.parse.quote(filename)}

    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "LanHtmlServer/1.0"
        protocol_version = "HTTP/1.1"
        timeout = 60  # 空闲连接超时，避免线程长期挂起

        def handle_one_request(self) -> None:
            try:
                super().handle_one_request()
            except (ConnectionResetError, ConnectionAbortedError,
                    BrokenPipeError, TimeoutError, OSError):
                self.close_connection = True

        def do_GET(self) -> None:  # noqa: N802
            self._respond(True)

        def do_HEAD(self) -> None:  # noqa: N802
            self._respond(False)

        def do_OPTIONS(self) -> None:  # noqa: N802
            self.send_response(204)
            self.send_header("Allow", "GET, HEAD, OPTIONS")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _respond(self, with_body: bool) -> None:
            path = urllib.parse.urlsplit(self.path).path or "/"
            if path == "/favicon.ico":
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if path not in aliases:
                self._text(404, "404 Not Found · 本服务器只提供单个页面\n")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.end_headers()
            if with_body:
                self.wfile.write(payload)

        def _text(self, code: int, message: str) -> None:
            data = message.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def log_request(self, code: object = "-", size: object = "-") -> None:
            stamp = time.strftime("%H:%M:%S")
            client = self.client_address[0]
            out(f"  {dim('[' + stamp + ']')} {cyan(client):<22} {self.command:<5} "
                f"{self.path}  {green(str(code)) if str(code).startswith('2') else yellow(str(code))}")

        def log_message(self, fmt: str, *args: object) -> None:  # 静默默认日志
            pass

        def log_error(self, fmt: str, *args: object) -> None:
            pass

    return Handler


# --------------------------------------------------------------------------- #
# 输入处理
# --------------------------------------------------------------------------- #
def exe_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def resolve_target(raw: str) -> str | None:
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    text = text.replace('"', "").replace("'", "")
    if not text:
        return None
    candidates = [text]
    if not os.path.isabs(text):
        candidates.append(os.path.join(os.getcwd(), text))
        candidates.append(os.path.join(exe_dir(), text))
    for candidate in candidates:
        full = os.path.abspath(os.path.expanduser(candidate))
        if os.path.isfile(full):
            return full
    return None


def prompt_for_file() -> str | None:
    out()
    out(bold("  请把要分享的 .html 文件拖到这个窗口里，然后按回车。"))
    out(dim("  （也可以直接输入 / 粘贴文件完整路径；输入 q 退出）"))
    out()
    while True:
        try:
            raw = input(cyan("  文件 > "))
        except (EOFError, KeyboardInterrupt):
            out()
            return None
        if raw.strip().lower() in ("q", "quit", "exit"):
            return None
        if not raw.strip():
            continue
        path = resolve_target(raw)
        if path:
            return path
        out(red("  找不到该文件，请重新拖入或输入完整路径。"))
        out()


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="LanHtmlServer",
        description="把单个 HTML 文件通过局域网 HTTP 服务分享给其他设备。",
        epilog="不带参数运行时，可直接把 .html 文件拖入窗口。",
    )
    parser.add_argument("file", nargs="?", help="要分享的 .html 文件（可拖拽到 exe 上）")
    parser.add_argument("-p", "--port", type=int, help=f"监听端口（默认 {DEFAULT_PORT}，占用时自动 +1）")
    parser.add_argument("--bind", default="0.0.0.0", help="绑定地址（默认 0.0.0.0，仅本机可用 127.0.0.1）")
    parser.add_argument("--no-firewall", action="store_true", help="不修改防火墙规则")
    parser.add_argument("--no-elevate", action="store_true", help="不请求管理员权限（不弹 UAC）")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开本机浏览器")
    parser.add_argument("--remove-firewall", action="store_true", help="删除本程序添加的防火墙规则后退出")
    return parser


def main(argv: list[str] | None = None) -> int:
    enable_console()
    args = build_parser().parse_args(argv)

    if args.remove_firewall:
        out()
        out(bold(f"  {APP_TITLE} · 清理防火墙规则"))
        out()
        return 0 if remove_firewall_rule() else 1

    out()
    out(bold(LINE))
    out(bold(f"  {APP_TITLE}"))
    out(bold(LINE))

    raw_target = args.file
    if raw_target:
        path = resolve_target(raw_target)
        if path is None:
            out(red(f"  找不到文件: {raw_target}"))
            return pause_exit(1)
    else:
        path = prompt_for_file()
        if path is None:
            out(yellow("  已取消。"))
            return pause_exit(1)

    try:
        with open(path, "rb") as handle:
            payload = handle.read()
    except OSError as exc:
        out(red(f"  读取文件失败: {exc}"))
        return pause_exit(1)

    filename = os.path.basename(path)
    suffix = os.path.splitext(filename)[1].lower()
    if suffix not in (".html", ".htm"):
        out(yellow(f"  提示：{filename} 不是 .html/.htm 文件，将按网页内容提供。"))

    host = args.bind
    if args.port:
        if not port_is_free(host, args.port):
            out(red(f"  端口 {args.port} 已被占用，请换一个端口或去掉 --port 自动选择。"))
            return pause_exit(1)
        port = args.port
    else:
        try:
            port = choose_port(host, DEFAULT_PORT)
        except RuntimeError as exc:
            out(red(f"  {exc}"))
            return pause_exit(1)

    handler = make_handler(payload, filename)
    try:
        httpd = LanServer((host, port), handler)
    except OSError as exc:
        out(red(f"  无法在 {host}:{port} 启动服务: {exc}"))
        return pause_exit(1)

    out()
    out(f"  文件：{bold(filename)}  {dim('(' + human_size(len(payload)) + ')')}")
    out(f"  路径：{dim(path)}")
    out(f"  监听：{bold(f'{host}:{port}')}")
    out(THIN)

    state = ensure_firewall(port, host, args.no_firewall, args.no_elevate)
    if state == "opened":
        out(green(f"  防火墙：已放行 TCP {port}（入站，规则名 “{RULE_NAME}”）"))
    elif state == "exists":
        out(green(f"  防火墙：规则已存在，TCP {port} 已放行"))
    elif state == "declined":
        out(yellow("  防火墙：UAC 被取消，未能自动放行端口"))
        firewall_hint(port)
        out(dim("  本机访问不受影响；其他设备可能连不上。"))
    elif state == "manual":
        out(yellow("  防火墙：已跳过自动放行（--no-elevate）"))
        firewall_hint(port)
    elif state == "failed":
        out(yellow("  防火墙：自动放行失败，请手动执行下面的命令"))
        firewall_hint(port)
    elif state == "skipped-flag":
        out(dim("  防火墙：已按 --no-firewall 跳过（其他设备可能连不上）"))
    elif state == "skipped-loopback":
        out(dim("  防火墙：仅监听本机地址，无需放行"))
    elif state == "skipped-os":
        out(dim("  防火墙：非 Windows 系统，未修改规则"))

    addresses = lan_ipv4_addresses()
    out(THIN)
    out(bold("  在手机 / 平板 / 其他电脑的浏览器中打开："))
    if host in ("0.0.0.0", "::", ""):
        if addresses:
            for index, addr in enumerate(addresses):
                url = f"http://{addr}:{port}"
                out(f"    {green(url)}" + (dim("   ← 推荐" if index == 0 else "")))
            if len(addresses) > 1:
                out(dim("    （列出了多个网卡地址，手机连的是哪个网络就用哪个；"))
                out(dim("      通常选 10. / 192.168. / 172.16~31 开头的那个）"))
        else:
            out(yellow("    未检测到局域网 IPv4 地址，请确认已连接 Wi-Fi / 网线。"))
        out(dim(f"    本机自测: http://127.0.0.1:{port}"))
    else:
        out(f"    {green(f'http://{host}:{port}')}")
    out(THIN)
    out(dim("  设备需与本机处于同一局域网；若仍打不开，检查路由器是否启用了"))
    out(dim("  “AP 隔离 / 客户端隔离”，或换一个 Wi-Fi 再试。"))
    out()
    out(bold("  服务运行中 —— 按 Ctrl+C 停止"))
    out()

    if not args.no_browser:
        threading.Thread(
            target=lambda: (time.sleep(0.4), webbrowser.open(f"http://127.0.0.1:{port}")),
            daemon=True,
        ).start()

    code = 0
    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        out()
        out(yellow("  正在停止服务 ..."))
    except Exception as exc:  # 兜底，避免窗口一闪而过
        out(red(f"  服务异常退出: {exc}"))
        code = 1
    finally:
        try:
            httpd.shutdown()
        except Exception:
            pass
        httpd.server_close()

    out(green("  服务已停止。"))
    if code:
        return pause_exit(code)
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
