#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
碧蓝档案图鉴 · 增量更新
=======================

只做三件事：拉一次词条树 -> 和本地 283 份详情比对 -> 只处理变化的那几个。

原理
----
词条树里每个学生都带 bind_updated（内容最后更新时间戳）。
本地每份 detail json 里也存了抓取当时的值。
两边一比就知道：
    remote 有、本地没有            -> 新学生
    remote 的时间戳 > 本地的时间戳  -> 内容改过
    本地有、remote 没有            -> 被下架

开销
----
无变化：1 次请求（约 780 KB），3 秒内结束。
有变化：只下载那几个学生的详情 JSON（每个约 300 KB）和缺失的图片。

用法
----
    python update.py --check     只检查，不下载
    python update.py             有变化就更新
    python update.py --force     全量重抓（等于 fetch_detail.py）
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fetch_detail as fd
import fetch_images as fi

# 脚本在 scripts/ 下，工程根目录是它的上一级
BASE = Path(__file__).resolve().parent.parent
DETAIL = BASE / "data" / "detail"
MANIFEST = BASE / "data" / "art_manifest.json"


# ---------------------------------------------------------------- 状态收集

def load_remote_students() -> list[dict]:
    """拉词条树，返回 实装学生 的 child 列表（含 bind_updated）。"""
    tree = fd.fetch_json(fd.TREE_URL, extra={"game-alias": fd.GAME_ALIAS,
                                             "X-Requested-With": "XMLHttpRequest"})
    if tree.get("code") != 0:
        raise RuntimeError(f"词条树接口失败 code={tree.get('code')} msg={tree.get('msg')}")

    def walk(nodes):
        for node in nodes:
            if node.get("id") == fd.NODE_STUDENT:
                return node
            found = walk(node.get("child") or [])
            if found:
                return found
        return None

    root = walk(tree["data"]["entry_list"])
    if not root:
        raise RuntimeError("树里没找到 实装学生 节点")
    return root.get("child") or []


def load_local_state() -> dict[int, int]:
    """本地 id -> bind_updated。"""
    state: dict[int, int] = {}
    if not DETAIL.exists():
        return state
    for path in DETAIL.glob("*.json"):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
            state[rec["id"]] = rec.get("bind_updated", 0)
        except Exception:                           # noqa: BLE001
            continue
    return state


def diff(remote: list[dict], local: dict[int, int]):
    remote_map = {n["id"]: n for n in remote}
    new_ids = [i for i in remote_map if i not in local]
    changed_ids = [i for i in remote_map
                   if i in local and int(remote_map[i].get("bind_updated", 0)) > local[i]]
    removed_ids = [i for i in local if i not in remote_map]
    return remote_map, new_ids, changed_ids, removed_ids


# ---------------------------------------------------------------- 更新

def rebuild_manifest() -> tuple[int, int]:
    """从本地所有 detail json 重新拼出图片清单。"""
    avatars: dict[str, str] = {}
    art: list[dict] = []
    for path in DETAIL.glob("*.json"):
        rec = json.loads(path.read_text(encoding="utf-8"))
        if rec.get("avatar_url"):
            avatars[str(rec["id"])] = rec["avatar_url"]
        for item in rec.get("facts", {}).get("art", []):
            art.append({
                "id": rec["id"],
                "name": rec["name"],
                "index": item["index"],
                "art_name": item.get("name", ""),
                "url": item["url"],
            })
    MANIFEST.write_text(json.dumps({"avatars": avatars, "art": art},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    return len(avatars), len(art)


def fetch_students(nodes: list[dict]) -> tuple[int, int]:
    """抓取指定学生的详情并写盘，返回 (成功, 失败)。"""
    ok = fail = 0
    for node in nodes:
        try:
            rec, _ = fd.parse_one(node)
        except Exception as exc:                    # noqa: BLE001
            print(f"  FAIL {node.get('id')}: {exc!r}")
            fail += 1
            continue
        if not rec:
            fail += 1
            continue
        (DETAIL / f"{rec['id']}.json").write_text(
            json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        ok += 1
    return ok, fail


def sync_images() -> tuple[int, int, int]:
    """跑一遍图片任务；已存在的会跳过，只下新的。"""
    if not MANIFEST.exists():
        return 0, 0, 0
    jobs = fi.build_jobs()
    stats = {"ok": 0, "skip": 0, "fail": 0}
    with ThreadPoolExecutor(max_workers=fi.WORKERS) as pool:
        for res in pool.map(lambda j: fi.convert_one(j, 1000, 82, False), jobs):
            stats[res["status"]] = stats.get(res["status"], 0) + 1
    return stats["ok"], stats["skip"], stats["fail"]


def rebuild_index() -> bool:
    script = BASE / "scripts" / "build_index.py"
    if not script.exists():
        return False
    result = subprocess.run([sys.executable, str(script)],
                            cwd=str(BASE), capture_output=True,
                            encoding="utf-8", errors="replace")
    if result.returncode != 0:
        print("build_index 失败:")
        print(result.stderr[-800:])
        return False
    return True


# ---------------------------------------------------------------- 入口

def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                           # noqa: BLE001
            pass

    parser = argparse.ArgumentParser(description="碧蓝档案图鉴增量更新")
    parser.add_argument("--check", action="store_true", help="只检查，不下载")
    parser.add_argument("--force", action="store_true", help="全部重抓")
    args = parser.parse_args()

    t0 = time.time()
    print("检查更新...", flush=True)
    remote = load_remote_students()
    local = load_local_state()
    remote_map, new_ids, changed_ids, removed_ids = diff(remote, local)

    print(f"  线上 {len(remote)} 个 / 本地 {len(local)} 个")
    print(f"  新增 {len(new_ids)}   变更 {len(changed_ids)}   下线 {len(removed_ids)}")

    if new_ids:
        print("  新增名单: " + ", ".join(str(i) for i in new_ids[:10]))
    if changed_ids:
        print("  变更名单: " + ", ".join(str(i) for i in changed_ids[:10]))

    if args.check:
        if not (new_ids or changed_ids or removed_ids):
            print("已是最新，无需更新")
        print(f"检查完成 ({time.time() - t0:.1f}s)，未下载任何数据")
        return 0

    targets = remote if args.force else [remote_map[i] for i in new_ids + changed_ids]
    if not targets and not removed_ids:
        print("已是最新，无需更新")
        print(f"完成 ({time.time() - t0:.1f}s)")
        return 0

    if targets:
        print(f"\n抓取 {len(targets)} 个学生的详情...")
        ok, fail = fetch_students(targets)
        print(f"  成功 {ok}  失败 {fail}")

    # 下线学生的详情文件删掉，避免索引里出现幽灵条目
    for sid in removed_ids:
        path = DETAIL / f"{sid}.json"
        if path.exists():
            path.unlink()
            print(f"  已移除下线学生 {sid}")

    print("\n重建图片清单...")
    n_avatar, n_art = rebuild_manifest()
    print(f"  头像 {n_avatar}  立绘 {n_art}")

    print("同步图片（已存在的跳过）...")
    got, skipped, failed = sync_images()
    print(f"  新下载 {got}  跳过 {skipped}  失败 {failed}")

    print("重建索引...")
    if rebuild_index():
        print("  完成")

    print(f"\n全部完成，用时 {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
