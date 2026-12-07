#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地预览服务（第 4 步 b）
========================

浏览器用 file:// 打开时不允许 fetch 本地 JSON，所以起一个只读静态服务。

    python serve.py                 启动并打开浏览器
    python serve.py --port 9000
    python serve.py --no-open       只起服务

只把本目录当静态站点提供，不做任何写入。
"""

from __future__ import annotations

import argparse
import functools
import http.server
import socketserver
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class Handler(http.server.SimpleHTTPRequestHandler):
    """禁用缓存：改完 html 刷新即可看到，不用清缓存。"""

    def end_headers(self):
        # 用 no-cache（可缓存但每次校验）而不是 no-store：
        # no-store 会让 Chromium 拒绝把 favicon 存进图标库，
        # 而 --app 窗口的任务栏图标依赖那个缓存。
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, fmt, *args):              # noqa: A003
        pass


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> int:
    parser = argparse.ArgumentParser(description="碧蓝档案学生图鉴 · 本地预览")
    parser.add_argument("--port", type=int, default=8777, help="端口（默认 8777）")
    parser.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args()

    handler = functools.partial(Handler, directory=str(ROOT))
    try:
        httpd = Server(("127.0.0.1", args.port), handler)
    except OSError as exc:
        print(f"端口 {args.port} 不可用：{exc}")
        print(f"换个端口：python serve.py --port 9000")
        return 1

    url = f"http://127.0.0.1:{args.port}/"
    print(f"图鉴已启动: {url}")
    print("按 Ctrl+C 停止")
    if not args.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
