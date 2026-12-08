#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
碧蓝档案 · 学生详情抓取（第 2 步）
==================================

在 fetch_list.py 的基础上，把每个人的完整资料落盘，并生成立绘清单。

产出
----
data/detail/{id}.json     每个学生的完整资料（事实 + 技能 + 字段表 + 立绘清单）
data/art_manifest.json    516 张立绘 + 283 张头像的下载清单，给第 3 步用

数据裁剪
--------
原始 JSON 每人约 300 KB，其中语音占很大比例（日/中/韩三语台词 + 音频链接）。
既然不要语音，这里把这几类行整段丢掉：
    配音 / 配音语言 / 配音大类 / 通常 / 大厅及咖啡馆 / 好感度 / 战斗
以及所有 audio 单元格。裁剪后单份约 20–40 KB。

相对第 1 步的改进
----------------
- 稀有度、实装日期等字段做规范化（日期统一 YYYY-MM-DD）
- 技能按"技能类型"切块，区升级材料段里的 LV 标签不算技能等级
- 立绘从宽表里抽成独立清单，第 3 步直接照单下载

运行
----
    C:\\Users\\AI\\miniconda3\\envs\\crawler\\python.exe fetch_detail.py
"""

from __future__ import annotations

import json
import re
import ssl
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# 脚本在 scripts/ 下，工程根目录是它的上一级
BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data"
DETAIL = DATA / "detail"
MANIFEST = DATA / "art_manifest.json"

GAME_ALIAS = "ba"
GAME_ID = 829
TREE_URL = "https://www.gamekee.com/v1/wiki/entry"
CONTENT_URL = "https://cdnimg.gamekee.com/wiki2.0/pro/{gid}/content/{cid}.json"
NODE_STUDENT = 49443

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
WORKERS = 6
TIMEOUT = 40

# 语音相关，整段丢弃
VOICE_LABELS = {"配音", "配音语言", "配音大类", "通常", "大厅及咖啡馆", "好感度", "战斗"}

OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPSHandler(context=ssl.create_default_context()),
)


# ---------------------------------------------------------------- 网络

def fetch_json(url: str, extra: dict | None = None, retries: int = 3) -> dict:
    headers = {"User-Agent": USER_AGENT, "Referer": "https://www.gamekee.com/ba/"}
    if extra:
        headers.update(extra)
    last = None
    for attempt in range(1, retries + 1):
        try:
            with OPENER.open(urllib.request.Request(url, headers=headers), timeout=TIMEOUT) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as exc:                    # noqa: BLE001
            last = exc
            if attempt < retries:
                time.sleep(attempt * 1.2)
    raise RuntimeError(f"{url} 请求失败: {last!r}")


def fix_url(url: str) -> str:
    """CDN 别名修正：cdnimg-v2 / api-cdn 被 WAF 拦，统一换成 cdnimg。"""
    if not url:
        return ""
    for bad in ("cdnimg-v2.gamekee.com", "api-cdn.gamekee.com"):
        url = url.replace(bad, "cdnimg.gamekee.com")
    return ("https:" + url) if url.startswith("//") else url


# ---------------------------------------------------------------- 表格解析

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


def row_images(row: list[dict]) -> list[str]:
    return [fix_url(c["value"]) for c in row
            if c.get("type") == "image" and isinstance(c.get("value"), str)]


def is_junk(text: str) -> bool:
    return text.startswith("←") or "素材似乎" in text or "没有用到" in text


def pick(rows: list[list[dict]], labels: tuple[str, ...], max_len: int = 60) -> str:
    for row in rows:
        if row_label(row) in labels:
            for text in row_texts(row):
                if text != row_label(row) and not is_junk(text) and len(text) <= max_len:
                    return text
    return ""


def norm_date(raw: str) -> str:
    """2021/7/29 / 2024-1-31 / 2021/02/04 -> 2021-07-29"""
    m = re.match(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})", raw or "")
    if not m:
        return raw or ""
    y, mo, d = m.groups()
    return f"{y}-{int(mo):02d}-{int(d):02d}"


def parse_sections(rows: list[list[dict]]) -> list[dict]:
    """裁剪后的字段表：丢语音行、丢 audio、丢全空行。

    注意：只有"标签"没有值/图的行不能丢 —— 像 "其他技能升级材料"、"专武"
    这类是结构性分隔符，后面的状态机靠它们判断分段边界。
    """
    out = []
    for row in rows:
        label = row_label(row)
        if label in VOICE_LABELS:
            continue
        texts = [t for t in row_texts(row) if t != label]
        images = row_images(row)
        if not label and not texts and not images:
            continue
        out.append({"label": label, "texts": texts, "images": images})
    return out


def parse_facts(rows: list[list[dict]], sections: list[dict]) -> dict:
    def first(labels: tuple[str, ...], max_len: int = 60) -> str:
        for sec in sections:
            if sec["label"] in labels:
                for text in sec["texts"]:
                    if not is_junk(text) and len(text) <= max_len:
                        return text
        return ""

    rarity_raw = first(("稀有度",))
    digits = "".join(ch for ch in rarity_raw if ch.isdigit())

    art = []
    for sec in sections:
        m = re.fullmatch(r"立绘(\d+)", sec["label"])
        if m and sec["images"]:
            art.append({
                "index": int(m.group(1)),
                "name": sec["texts"][0] if sec["texts"] else "",
                "url": sec["images"][0],
            })
    art.sort(key=lambda x: x["index"])

    return {
        "rarity": int(digits[0]) if digits else 0,
        "school": first(("所属学园",)),
        "club": first(("所属社团",)),
        "role": first(("作用",)),
        "attack_type": first(("攻击类型",)),
        "defense_type": first(("防御类型",)),
        "weapon": first(("武器类型",)),
        "release_date": norm_date(first(("实装日期",))),
        "full_name": first(("全名",)),
        "age": first(("年龄",)),
        "birthday": first(("生日",)),
        "height": first(("身高",)),
        "hobby": first(("兴趣爱好",)),
        "illustrator": first(("画师",)),
        "profile": first(("个人简介",), max_len=2000),
        "art": art,
    }


def parse_skills(sections: list[dict]) -> list[dict]:
    """按"技能类型"切块取技能名称与逐级数值。

    两个坑：
    1) 材料段里的 LV2/LV3 与技能等级同名，必须靠状态机区分开；
    2) 原表有 8 个"技能类型"行（前面 4 个是空的 EX 占位槽），材料段跟在
       空槽后面，按线性扫描没法可靠对应到是哪个技能的材料，所以材料数据
       整段丢弃 —— 挂错比缺失更糟。
    """
    skills: list[dict] = []
    cur = None
    mode = None  # None | "skill" | "material"

    for sec in sections:
        label = sec["label"]
        if label == "技能类型":
            cur = {"type": sec["texts"][0] if sec["texts"] else "",
                   "name": "", "icon": "", "levels": []}
            skills.append(cur)
            mode = "skill"
            continue
        if label.endswith("升级材料"):
            mode = "material"
            continue
        if mode is None or cur is None:
            continue

        if mode == "material":
            # 材料段里只可能是 LVn / 所需个数 / 无标签图片行，
            # 出现别的标签说明这一段结束（专武、爱用品、技能名词…）
            if not (label == "" or label == "所需个数" or re.fullmatch(r"LV\d+", label)):
                mode = None
            continue

        if label == "技能名称":
            if sec["texts"]:
                cur["name"] = sec["texts"][0]
        elif label == "技能图标":
            if sec["images"]:
                cur["icon"] = sec["images"][0]
        elif re.fullmatch(r"LV\d+", label):
            level = int(label[2:])
            cur["levels"].append({"lv": level,
                                  "text": sec["texts"][0] if sec["texts"] else ""})
        elif label == "技能COST":
            if sec["texts"] and cur["levels"]:
                cur["levels"][-1]["cost"] = sec["texts"][0]

    return [s for s in skills if s["name"] or any(l["text"] for l in s["levels"])]


def parse_one(node: dict) -> tuple[dict | None, list[dict]]:
    """返回 (详情记录, 立绘下载项)。"""
    content_id = node.get("content_id")
    if not content_id:
        return None, []

    payload = fetch_json(CONTENT_URL.format(gid=GAME_ID, cid=content_id))
    raw = payload.get("content")
    data = json.loads(raw) if isinstance(raw, str) else (raw or {})
    rows = data.get("baseData") or []

    sections = parse_sections(rows)
    facts = parse_facts(rows, sections)
    skills = parse_skills(sections)

    record = {
        "id": node["id"],
        "name": node.get("name", ""),
        "alias": node.get("name_alias", ""),
        "content_id": content_id,
        "source_url": f"https://www.gamekee.com/ba/{node['id']}.html",
        "bind_updated": node.get("bind_updated", 0),
        "avatar_url": fix_url(node.get("icon") or ""),
        "facts": facts,
        "skills": skills,
        "sections": sections,
    }

    art_jobs = []
    for item in facts["art"]:
        art_jobs.append({
            "id": node["id"],
            "name": node.get("name", ""),
            "index": item["index"],
            "art_name": item["name"],
            "url": item["url"],
        })
    return record, art_jobs


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                           # noqa: BLE001
            pass

    DATA.mkdir(parents=True, exist_ok=True)
    DETAIL.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    tree = fetch_json(TREE_URL, extra={"game-alias": GAME_ALIAS,
                                       "X-Requested-With": "XMLHttpRequest"})
    if tree.get("code") != 0:
        print(f"树接口失败 code={tree.get('code')} msg={tree.get('msg')}")
        return 1

    def walk(nodes):
        for node in nodes:
            if node.get("id") == NODE_STUDENT:
                return node
            found = walk(node.get("child") or [])
            if found:
                return found
        return None

    root = walk(tree["data"]["entry_list"])
    nodes = root.get("child") or []
    print(f"students in tree: {len(nodes)}", flush=True)

    avatars, art_items, ok, fail = {}, [], 0, 0
    done = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for rec, arts in pool.map(_safe_parse, nodes):
            done += 1
            if rec is None:
                fail += 1
            else:
                ok += 1
                (DETAIL / f"{rec['id']}.json").write_text(
                    json.dumps(rec, ensure_ascii=False), encoding="utf-8")
                if rec["avatar_url"]:
                    avatars[str(rec["id"])] = rec["avatar_url"]
                art_items.extend(arts)
            if done % 25 == 0 or done == len(nodes):
                print(f"  parsed {done}/{len(nodes)}", flush=True)

    MANIFEST.write_text(json.dumps({
        "avatars": avatars,
        "art": art_items,
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    size = sum(f.stat().st_size for f in DETAIL.glob("*.json"))
    print(f"\n详情已写 {ok} 份，失败 {fail}")
    print(f"data/detail 合计 {size / 1024 / 1024:.1f} MB")
    print(f"立绘清单 {len(art_items)} 张，头像 {len(avatars)} 张 -> {MANIFEST.name}")
    print(f"耗时 {time.time() - t0:.1f}s")
    return 0


def _safe_parse(node: dict):
    try:
        return parse_one(node)
    except Exception as exc:                        # noqa: BLE001
        print(f"  FAIL {node.get('id')}: {exc!r}", flush=True)
        return None, []


if __name__ == "__main__":
    raise SystemExit(main())
