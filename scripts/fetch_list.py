#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
碧蓝档案 · 学生名单抓取（第 1 步）
==================================

只做一件事：拿到 283 个"实装学生"的基础信息，存成 CSV。

数据链路
--------
1) 词条树  https://www.gamekee.com/v1/wiki/entry
   必须带 header: game-alias: ba —— 否则返回 403 "缺少游戏信息"
   树里 游戏图鉴(23941) > 实装学生(49443) 的 child 就是 283 个学生

2) 每人的内容 https://cdnimg.gamekee.com/wiki2.0/pro/829/content/{content_id}.json
   content 字段是 JSON 字符串，解析后是 {"baseData": [[单元格...], ...]}
   每行第一格是字段名（"稀有度"、"所属学园"...），后面是值和图标

注意：图片域名必须是 cdnimg.gamekee.com，
      cdnimg-v2 / api-cdn 两个别名被 WAF 拦截（HTTP 567）。

运行
----
    C:\\Users\\AI\\miniconda3\\envs\\crawler\\python.exe fetch_list.py
"""

from __future__ import annotations

import csv
import json
import ssl
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# ---------------------------------------------------------------- 常量

# 脚本在 scripts/ 下，工程根目录是它的上一级
BASE = Path(__file__).resolve().parent.parent
OUT_CSV = BASE / "data" / "students.csv"

GAME_ALIAS = "ba"
GAME_ID = 829
TREE_URL = "https://www.gamekee.com/v1/wiki/entry"
CONTENT_URL = "https://cdnimg.gamekee.com/wiki2.0/pro/{gid}/content/{cid}.json"
NODE_STUDENT = 49443          # 游戏图鉴 > 实装学生
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
WORKERS = 6
TIMEOUT = 40


def build_opener() -> urllib.request.OpenerDirector:
    ctx = ssl.create_default_context()
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),          # 忽略系统代理，直连更稳
        urllib.request.HTTPSHandler(context=ctx),
    )


OPENER = build_opener()


# ---------------------------------------------------------------- 网络

def fetch_bytes(url: str, referer: str = "https://www.gamekee.com/ba/",
                extra: dict | None = None, retries: int = 3) -> bytes:
    headers = {"User-Agent": USER_AGENT, "Referer": referer}
    if extra:
        headers.update(extra)
    last = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with OPENER.open(req, timeout=TIMEOUT) as resp:
                return resp.read()
        except Exception as exc:                  # noqa: BLE001
            last = exc
            if attempt < retries:
                time.sleep(attempt * 1.2)
    raise RuntimeError(f"{url} 请求失败: {last!r}")


def fetch_json(url: str, extra: dict | None = None) -> dict:
    return json.loads(fetch_bytes(url, extra=extra).decode("utf-8", "replace"))


# ---------------------------------------------------------------- 解析

# 这些标签就是"字段名在行首"的证据；不需要全部字段，只挑要展示的
def row_label(row: list[dict]) -> str:
    if not row:
        return ""
    first = row[0]
    if first.get("type") == "text" and isinstance(first.get("value"), str):
        return first["value"].strip()
    return ""


def row_texts(row: list[dict]) -> list[str]:
    out = []
    for cell in row:
        val = cell.get("value")
        if cell.get("type") == "text" and isinstance(val, str) and val.strip():
            out.append(val.strip())
    return out


def is_junk(text: str) -> bool:
    """wiki 表格里混着的编辑备注，例如"←这一行的素材似乎没有用到？"。"""
    return text.startswith("←") or "素材似乎" in text or "没有用到" in text


def pick(base_rows: list[list[dict]], labels: tuple[str, ...], max_len: int = 60) -> str:
    """按字段名取值，跳过备注和超长文本。"""
    for row in base_rows:
        if row_label(row) in labels:
            for text in row_texts(row):
                if text != row_label(row) and not is_junk(text) and len(text) <= max_len:
                    return text
    return ""


def parse_student(payload: dict) -> dict:
    raw = payload.get("content")
    data = json.loads(raw) if isinstance(raw, str) else (raw or {})
    rows = data.get("baseData") or []

    rarity_raw = pick(rows, ("稀有度",))
    digits = "".join(ch for ch in rarity_raw if ch.isdigit())
    facts = {
        "rarity": int(digits[0]) if digits else 0,
        "school": pick(rows, ("所属学园",)),
        "club": pick(rows, ("所属社团",)),
        "role": pick(rows, ("作用",)),
        "attack_type": pick(rows, ("攻击类型",)),
        "defense_type": pick(rows, ("防御类型",)),
        "weapon": pick(rows, ("武器类型",)),
        "release_date": pick(rows, ("实装日期",)),
        "full_name": pick(rows, ("全名",)),
        "art_count": sum(1 for r in rows
                         if row_label(r).startswith("立绘")
                         and any(c.get("type") == "image" for c in r)),
    }
    return facts


# ---------------------------------------------------------------- 主流程

def load_nodes() -> list[dict]:
    tree = fetch_json(TREE_URL, extra={"game-alias": GAME_ALIAS,
                                       "X-Requested-With": "XMLHttpRequest"})
    if tree.get("code") != 0:
        raise RuntimeError(f"词条树接口返回 code={tree.get('code')} msg={tree.get('msg')}")

    def walk(nodes):
        for node in nodes:
            if node.get("id") == NODE_STUDENT:
                return node
            found = walk(node.get("child") or [])
            if found:
                return found
        return None

    node = walk(tree["data"]["entry_list"])
    if not node:
        raise RuntimeError("树里没找到 实装学生 节点")
    return node.get("child") or []


def one_student(node: dict) -> dict | None:
    content_id = node.get("content_id")
    if not content_id:
        return None
    try:
        payload = fetch_json(CONTENT_URL.format(gid=GAME_ID, cid=content_id))
        facts = parse_student(payload)
    except Exception as exc:                       # noqa: BLE001
        print(f"  FAIL {node.get('id')}: {exc!r}", flush=True)
        return None
    return {
        "id": node["id"],
        "name": node.get("name", ""),
        "alias": node.get("name_alias", ""),
        "content_id": content_id,
        **facts,
    }


def main() -> int:
    # 控制台可能是 GBK，生僻字会让 print 崩掉，宁可显示问号
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                          # noqa: BLE001
            pass

    t0 = time.time()
    nodes = load_nodes()
    print(f"students in tree: {len(nodes)}")

    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for idx, rec in enumerate(pool.map(one_student, nodes), 1):
            if rec:
                results.append(rec)
            if idx % 25 == 0 or idx == len(nodes):
                print(f"  parsed {idx}/{len(nodes)}", flush=True)

    # 树里出现过的顺序就是 wiki 的原始排序，保留它比自己重排更符合预期
    results.sort(key=lambda r: next(i for i, n in enumerate(nodes) if n["id"] == r["id"]))

    columns = ["id", "name", "alias", "rarity", "school", "club", "role",
               "attack_type", "defense_type", "weapon", "release_date",
               "full_name", "art_count", "content_id"]
    # utf-8-sig 让 Excel 直接双击也不乱码
    with OUT_CSV.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        writer.writerows(results)

    star = {r: sum(1 for x in results if x["rarity"] == r) for r in (3, 2, 1, 0)}
    print(f"\n写出 {len(results)} 行 -> {OUT_CSV.name}")
    print(f"稀有度分布: 3星={star[3]}  2星={star[2]}  1星={star[1]}  未知={star[0]}")
    print(f"立绘总数: {sum(r['art_count'] for r in results)}")
    print(f"耗时 {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
