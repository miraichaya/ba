#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
碧蓝档案 · 图片下载与压缩（第 3 步）
====================================

按 art_manifest.json 的清单，把头像和立绘下载下来，压成 WebP 存盘。

方案 A：原图不落地
------------------
   下载 PNG（内存） -> Pillow 打开 -> 限宽缩放 -> 编码 WebP -> 写盘
磁盘峰值只有 WebP 的大小，不会出现几百 MB 的 PNG 中间文件。
代价：压缩不可逆，将来换参数需要重新下载。

命名约定（前端按此拼路径，不需要额外的映射表）
---------------------------------------------
   data/img/avatar/{学生id}.webp
   data/img/art/{学生id}_{立绘序号}.webp

可断点续传
----------
已存在的文件默认跳过；加 --force 强制重做。

运行
----
    C:\\Users\\AI\\miniconda3\\envs\\crawler\\python.exe fetch_images.py
    ... fetch_images.py --limit 6          先做 6 张看看效果
    ... fetch_images.py --max-width 1400 --quality 90
"""

from __future__ import annotations

import argparse
import io
import json
import ssl
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

# 脚本在 scripts/ 下，工程根目录是它的上一级
BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data"
MANIFEST = DATA / "art_manifest.json"
IMG_AVATAR = DATA / "img" / "avatar"
IMG_ART = DATA / "img" / "art"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
# 防盗链：CDN 只认 gamekee 自己的 Referer，缺了或换了就是 567
REFERER = "https://www.gamekee.com/ba/"

WORKERS = 10
TIMEOUT = 60
RETRIES = 3

OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPSHandler(context=ssl.create_default_context()),
)


def fetch_bytes(url: str) -> bytes:
    headers = {"User-Agent": USER_AGENT, "Referer": REFERER}
    last = None
    for attempt in range(1, RETRIES + 1):
        try:
            with OPENER.open(urllib.request.Request(url, headers=headers), timeout=TIMEOUT) as r:
                return r.read()
        except Exception as exc:                    # noqa: BLE001
            last = exc
            if attempt < RETRIES:
                time.sleep(attempt * 1.2)
    raise RuntimeError(f"{url} 请求失败: {last!r}")


def encode_webp(blob: bytes, max_width: int, quality: int) -> tuple[bytes, tuple[int, int]]:
    """PNG 字节流 -> WebP 字节流。只在必要时缩放（不放大小图）。"""
    image = Image.open(io.BytesIO(blob))
    image.load()

    # WebP 支持透明，但调色板模式要先展开
    if image.mode in ("P", "LA", "PA"):
        image = image.convert("RGBA")
    elif image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGB")

    width, height = image.size
    if max_width and width > max_width:
        new_h = max(1, round(height * max_width / width))
        image = image.resize((max_width, new_h), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    image.save(buf, "WEBP", quality=quality, method=6)
    return buf.getvalue(), image.size


def convert_one(job: dict, max_width: int, quality: int, force: bool) -> dict:
    dest: Path = job["dest"]
    if dest.exists() and dest.stat().st_size > 0 and not force:
        return {"status": "skip", "saved": dest.stat().st_size, "src": 0, "dest": str(dest)}

    try:
        blob = fetch_bytes(job["url"])
        webp, size = encode_webp(blob, max_width, quality)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(webp)
        return {"status": "ok", "saved": len(webp), "src": len(blob),
                "size": size, "name": job["name"], "dest": str(dest)}
    except Exception as exc:                        # noqa: BLE001
        return {"status": "fail", "error": repr(exc), "name": job.get("name"), "dest": str(dest)}


def build_jobs() -> list[dict]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    jobs = []

    for sid, url in manifest.get("avatars", {}).items():
        jobs.append({
            "kind": "avatar",
            "name": sid,
            "url": url,
            "dest": IMG_AVATAR / f"{sid}.webp",
        })

    for item in manifest.get("art", []):
        jobs.append({
            "kind": "art",
            "name": f"{item['id']}_{item['index']}",
            "url": item["url"],
            "dest": IMG_ART / f"{item['id']}_{item['index']}.webp",
        })
    return jobs


def main() -> int:
    parser = argparse.ArgumentParser(description="下载并压缩学生头像与立绘")
    parser.add_argument("--limit", type=int, default=None, help="只处理前 N 张（调试用）")
    parser.add_argument("--max-width", type=int, default=1000, help="立绘最大宽度（默认 1000）")
    parser.add_argument("--quality", type=int, default=82, help="WebP 质量（默认 82）")
    parser.add_argument("--force", action="store_true", help="忽略已存在的文件")
    args = parser.parse_args()

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                           # noqa: BLE001
            pass

    if not MANIFEST.exists():
        print("找不到 data/art_manifest.json，先跑 fetch_detail.py")
        return 1

    IMG_AVATAR.mkdir(parents=True, exist_ok=True)
    IMG_ART.mkdir(parents=True, exist_ok=True)

    jobs = build_jobs()
    if args.limit:
        jobs = jobs[: args.limit]
    total_art = sum(1 for j in jobs if j["kind"] == "art")
    print(f"jobs: {len(jobs)}  (avatars {len(jobs) - total_art}, art {total_art})")
    print(f"target: max-width={args.max_width} quality={args.quality}")
    print("originals stay in memory, only .webp is written to disk", flush=True)

    t0 = time.time()
    stats = {"ok": 0, "skip": 0, "fail": 0}
    src_bytes = out_bytes = 0
    fails = []
    done = 0

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for res in pool.map(lambda j: convert_one(j, args.max_width, args.quality, args.force), jobs):
            done += 1
            stats[res["status"]] = stats.get(res["status"], 0) + 1
            src_bytes += res.get("src", 0)
            out_bytes += res.get("saved", 0)
            if res["status"] == "fail":
                fails.append(res)
            if done % 50 == 0 or done == len(jobs):
                print(f"  {done}/{len(jobs)}  ok={stats['ok']} skip={stats['skip']} fail={stats['fail']}",
                      flush=True)

    elapsed = time.time() - t0
    print("")
    print(f"done: ok={stats['ok']} skip={stats['skip']} fail={stats['fail']}")
    if src_bytes:
        print(f"downloaded {src_bytes / 1024 / 1024:.1f} MB -> written {out_bytes / 1024 / 1024:.1f} MB"
              f"  (ratio {out_bytes / src_bytes:.1%})")
    print(f"elapsed {elapsed:.1f}s  ({elapsed / max(len(jobs), 1):.2f}s per image)")
    disk = sum(f.stat().st_size for f in DATA.joinpath("img").rglob("*.webp"))
    print(f"data/img on disk: {disk / 1024 / 1024:.1f} MB")

    if fails:
        print("\nfailed items:")
        for f in fails[:10]:
            print(f"  {f.get('name')}: {f.get('error')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
