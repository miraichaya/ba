#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
碧蓝档案 · 生成首页索引（第 4 步 a）
====================================

把 283 份详情 JSON 里卡片需要的字段抽出来，合成一个轻量索引。
首页只加载这个文件（约 100 KB），点开某个学生时才去 fetch 对应的详情。

排序
----
采用 wiki 原始顺序：重新拉一次词条树拿 child 的排列。
详情文件里没有存顺序，而 wiki 的排列（大致按学园/社团分组）比按 id 或
按稀有度排更符合看图鉴的直觉。

若树接口失败，退回按 id 排序，不影响出包。

产出
----
data/index.json   283 条，前端直接消费

运行
----
    C:\\Users\\AI\\miniconda3\\envs\\crawler\\python.exe build_index.py
"""

from __future__ import annotations

import json
import ssl
import sys
import time
import urllib.request
from pathlib import Path

# 脚本在 scripts/ 下，工程根目录是它的上一级
BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data"
DETAIL = DATA / "detail"
OUT = DATA / "index.json"

TREE_URL = "https://www.gamekee.com/v1/wiki/entry"
NODE_STUDENT = 49443
GAME_ALIAS = "ba"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPSHandler(context=ssl.create_default_context()),
)


def fetch_tree_order() -> tuple[list[int], dict[int, int]]:
    """返回 (wiki 顺序的 id 列表, id -> bind_updated)。失败则返回空。"""
    try:
        req = urllib.request.Request(
            TREE_URL,
            headers={
                "User-Agent": USER_AGENT,
                "Referer": "https://www.gamekee.com/ba/",
                "X-Requested-With": "XMLHttpRequest",
                "game-alias": GAME_ALIAS,
            },
        )
        with OPENER.open(req, timeout=40) as resp:
            tree = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as exc:                        # noqa: BLE001
        print(f"tree fetch failed: {exc!r} (fallback to id order)")
        return [], {}

    def walk(nodes):
        for node in nodes:
            if node.get("id") == NODE_STUDENT:
                return node
            found = walk(node.get("child") or [])
            if found:
                return found
        return None

    root = walk(tree.get("data", {}).get("entry_list") or [])
    if not root:
        return [], {}
    kids = root.get("child") or []
    return [k["id"] for k in kids], {k["id"]: k.get("bind_updated", 0) for k in kids}


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                           # noqa: BLE001
            pass

    if not DETAIL.exists():
        print("找不到 data/detail，先跑 fetch_detail.py")
        return 1

    order, updated = fetch_tree_order()
    rank = {mid: i for i, mid in enumerate(order)}
    print(f"wiki order: {len(order)} ids")
    t_start = time.time()

    cards = []
    for path in DETAIL.glob("*.json"):
        rec = json.loads(path.read_text(encoding="utf-8"))
        facts = rec["facts"]
        cards.append({
            "id": rec["id"],
            "name": rec["name"],
            "alias": rec["alias"],
            "rarity": facts.get("rarity", 0),
            "school": facts.get("school", ""),
            "club": facts.get("club", ""),
            "role": facts.get("role", ""),
            "attack_type": facts.get("attack_type", ""),
            "defense_type": facts.get("defense_type", ""),
            "weapon": facts.get("weapon", ""),
            "release_date": facts.get("release_date", ""),
            "full_name": facts.get("full_name", ""),
            "art_count": len(facts.get("art", [])),
            "avatar": f"img/avatar/{rec['id']}.webp",
            "bind_updated": updated.get(rec["id"], rec.get("bind_updated", 0)),
            "_rank": rank.get(rec["id"], 10_000 + rec["id"]),
        })

    cards.sort(key=lambda c: c["_rank"])
    for c in cards:
        c.pop("_rank", None)

    OUT.write_text(json.dumps(cards, ensure_ascii=False, indent=1), encoding="utf-8")

    size = OUT.stat().st_size
    print(f"wrote {len(cards)} cards -> {OUT.name} ({size/1024:.0f} KB)")
    print(f"avg {size/len(cards):.0f} bytes per card")

    schools = {}
    for c in cards:
        schools[c["school"]] = schools.get(c["school"], 0) + 1
    print("schools:", len(schools))
    for name, count in sorted(schools.items(), key=lambda x: -x[1])[:6]:
        print(f"  {name or '(空)'} : {count}")
    print(f"elapsed {time.time() - t_start:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
