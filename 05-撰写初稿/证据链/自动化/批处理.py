#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
《现当代设计史》阶段二「文献分析报告通读」批处理驱动。

它做机械部分：按第四节 R 编号索引枚举 589 个单位（book 517 ＋ paper 72）、
判断哪些已读（按去重口径）、算出下一批读哪 15 个、探测报告体例与行数、
预标疑似同源、生成可直接投喂的批次清单（md ＋ json），
并在结果回来后自动写入总表台账、重算累计表、同步进度文件。

它不做语义判定。哪一章哪一节、支持还是限定，必须由读报告的人写。
这是 Claude.md 的硬约束，程序不得代劳。

用法：
    python 批处理.py status                # 进度、去重覆盖、下一批
    python 批处理.py plan                  # 生成下一批清单
    python 批处理.py plan --n 3            # 一次生成接下来 3 批
    python 批处理.py verify 批次/第32批.csv # 校验 CSV 是否齐 15 行六列
    python 批处理.py register 批次/第32批.csv
    python 批处理.py dedup                 # 全书同源/同名扫描
    python 批处理.py check                 # 一致性自查

CSV 格式（UTF-8，六列，首行可为表头）：
    R,读毕,命中,相关度,支持限定,原文线索
    R260,整体 141 行全读,9.6（主）,高,……,……
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
REPORTS = os.path.join(ROOT, "02-文献解析")
LIBS = [("B", "book-reports"), ("P", "paper-reports")]
LEDGER = os.path.join(ROOT, "05-撰写初稿", "证据链", "00-报告—章节映射总表.md")
PROGRESS = os.path.join(ROOT, "04-教材框架", "全量阅读进度.md")
AUTO = os.path.join(ROOT, "05-撰写初稿", "证据链", "自动化")

TOTAL = 589
BATCH_SIZE = 15

# 同源合并：这些编号在索引中保留位置，但不单独登记条目，也不计入待读。
# 依据见总表第二节相应批次说明（第 10 批：R025/R032「各读其一」；第 29 批：R224/R225 为同名重复）。
ALIAS = {
    "R025": "R023",   # Dunne & Raby《Speculative Everything》2013 同一著作
    "R032": "R031",   # Escobar《Designs for the Pluriverse》2018 同一著作
    "R224": "R187",   # Heskett《Design: A Very Short Introduction》同名重复条目
    "R225": "R188",   # Heskett《Industrial Design》1980 同名重复条目
}


# ---------------------------------------------------------------- 基础设施

def read(path):
    with io.open(path, encoding="utf-8") as f:
        return f.read()


def write(path, text):
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _count(path):
    try:
        with io.open(path, "rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


# ---------------------------------------------------------------- 枚举单位

def index_rows(text=None):
    """解析总表第四节 R 编号索引，返回 [(R, 库, 行数, 目录名)]。这是唯一权威基准。"""
    t = text if text is not None else read(LEDGER)
    i = t.find("## 四、R 编号索引")
    seg = t[i:] if i >= 0 else t
    rows = re.findall(r"^\|\s*(R\d{3})\s*\|\s*([BP])\s*\|\s*(\d+)\s*\|\s*(.*?)\s*\|$", seg, flags=re.M)
    return [(r, lib, int(ln), name) for r, lib, ln, name in rows]


def enum_units():
    """按索引的库与顺序定位实际目录，并核对目录名首段，不符即报错。"""
    rows = index_rows()
    if len(rows) != TOTAL:
        raise SystemExit("索引行数 %d ≠ %d，先修索引再跑。" % (len(rows), TOTAL))
    buckets = {}
    for lib, sub in LIBS:
        d = os.path.join(REPORTS, sub)
        buckets[lib] = sorted([x for x in os.listdir(d) if os.path.isdir(os.path.join(d, x))])

    units = []
    cursor = {"B": 0, "P": 0}
    for r, lib, ln, name in rows:
        pool = buckets[lib]
        k = cursor[lib]
        if k >= len(pool):
            raise SystemExit("%s 所属 %s 目录已用尽，索引与库不符。" % (r, lib))
        folder = pool[k]
        if not folder.startswith(name[:30]):
            # 目录名可能被索引截断，做双向包含校验
            if name[:30] not in folder and folder[:30] not in name:
                raise SystemExit("%s 索引记「%s」，实际目录「%s」，编号错位，停止。" % (r, name[:40], folder[:40]))
        cursor[lib] += 1
        units.append(make_unit(r, lib, folder, ln))
    return units


def make_unit(r, lib, folder, idx_lines=0):
    d = os.path.join(REPORTS, dict(LIBS)[lib], folder)
    single = os.path.join(d, "分析报告.md")
    whole = os.path.join(d, "分析报告", "00_整体分析报告.md")
    parts = os.path.join(d, "分析报告")
    u = {"r": r, "lib": lib, "folder": folder, "path": d, "struct": "??", "lines": 0, "parts": 0, "report": None}
    has_single = os.path.isfile(single)
    has_whole = os.path.isfile(whole)
    if has_single and has_whole:
        u["struct"] = "BOTH"
        u["single_lines"] = _count(single)
        u["whole_lines"] = _count(whole)
        # BOTH 体例取两者较大者作「可读内容量」，避免整体报告被低估为偏薄
        u["lines"] = max(u["single_lines"], u["whole_lines"])
        u["report"] = whole
    elif has_single:
        u["struct"] = "MD"
        u["lines"] = _count(single)
        u["report"] = single
    elif has_whole:
        u["struct"] = "DIR"
        u["lines"] = _count(whole)
        u["report"] = whole
    if os.path.isdir(parts):
        u["parts"] = len([x for x in os.listdir(parts) if x.endswith(".md")])
    return u


def linetxt(u):
    """BOTH 体例显示为「单文件行数/整体报告行数」，其余直接给行数。"""
    if u.get("struct") == "BOTH":
        return "%d/%d" % (u.get("single_lines", 0), u.get("whole_lines", 0))
    return str(u.get("lines", 0))


def head_of(unit, n=16):
    p = unit.get("report")
    if not p or not os.path.isfile(p):
        return []
    out = []
    try:
        with io.open(p, encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f):
                if i >= n:
                    break
                s = line.rstrip()
                if s:
                    out.append(s[:180])
    except OSError:
        pass
    return out


# ---------------------------------------------------------------- 已读判定

def done_set(text=None):
    t = text if text is not None else read(LEDGER)
    start = t.find("## 二、逐份通读记录")
    end = t.find("### 已读累计")
    if start < 0:
        start = 0
    if end < 0:
        end = len(t)
    return set(re.findall(r"^\|\s*(R\d{3})\s*\|", t[start:end], flags=re.M))


def batch_numbers(text=None):
    t = text if text is not None else read(LEDGER)
    return sorted(int(x) for x in re.findall(r"^### 第 (\d+) 批", t, flags=re.M))


def coverage(done):
    """覆盖数口径。

    同源重复条目的两种处置状态都要算作「已交代」：
      · 已在台账登记判定行（如第 51 批的 4 条）——计入 len(done)；
      · 仅在 ALIAS 中声明、尚未登记判定行——按主证已读补计。
    不能再用「len(done) − 同源合并项」，那会让已登记的重复条目被倒扣一次，
    使覆盖数永远停在 585。
    """
    unlogged = sum(1 for a, t in ALIAS.items() if a not in done and t in done)
    return len(done) + unlogged


def merged_count(done):
    """已登记判定行的同源合并条目数，供状态显示。"""
    return sum(1 for r in ALIAS if r in done)


def pending_units():
    units = enum_units()
    done = done_set()
    skip = set(ALIAS) | set(ALIAS.values())
    pend = [u for u in units if u["r"] not in done and u["r"] not in ALIAS]
    return units, done, pend


# ---------------------------------------------------------------- 同源预标

def norm_title(s):
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("《", " ").replace("》", " ")
    s = re.sub(r"[：:，,。.、；;（）()\[\]【】\-\u2014\u2013_/]", " ", s)
    s = re.sub(r"\s+", " ", s).strip().lower()
    s = re.sub(r"\b(19|20)\d{2}\b", "", s)
    s = re.sub(r"\b(ed|eds|edition|vol|vols|trans|translated|by)\b", "", s)
    return re.sub(r"\s+", " ", s).strip()


def title_key(folder):
    s = folder
    for sep in ("：", ":"):
        if sep in s:
            s = s.split(sep, 1)[1]
            break
    s = re.sub(r"\b(19|20)\d{2}\b.*$", "", s)
    return norm_title(s)


def dedup_scan(units):
    groups = {}
    for u in units:
        k = title_key(u["folder"])
        if len(k) >= 6:
            groups.setdefault(k, []).append(u)
    out = [(k, us) for k, us in groups.items() if len(us) > 1]
    heads = {}
    for u in units:
        h = head_of(u, 10)
        if len(h) < 5:
            continue
        blob = re.sub(r"\s+", "", "\n".join(h))
        if len(blob) < 120:
            continue
        heads.setdefault(hashlib.md5(blob.encode("utf-8")).hexdigest(), []).append(u)
    out += [("HEAD:" + fp[:8], us) for fp, us in heads.items() if len(us) > 1]
    return out


# ---------------------------------------------------------------- 累计表重算

CUM_ROW = re.compile(r"^\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*\*{0,2}(\d+)\*{0,2}\s*\|(.*)$", flags=re.M)


def batch_rows_map(t):
    """批次号 -> 该批登记的 R 列表（按出现顺序）。"""
    s = t.find("## 二、逐份通读记录")
    e = t.find("### 已读累计")
    seg = t[s:e] if s >= 0 else t
    pos = [(m.start(), int(m.group(1))) for m in re.finditer(r"^### 第 (\d+) 批", seg, flags=re.M)]
    out = {}
    for i, (p, no) in enumerate(pos):
        end = pos[i + 1][0] if i + 1 < len(pos) else len(seg)
        out[no] = re.findall(r"^\|\s*(R\d{3})\s*\|", seg[p:end], flags=re.M)
    return out


def recompute_cumulative(t):
    """按批次顺序回放，重写累计表的「新增」与「累计」两列（去重口径）。返回 (新文本, 覆盖数)。"""
    bmap = batch_rows_map(t)
    seen = set()
    stat = {}
    for no in sorted(bmap):
        rs = bmap[no]
        new = [r for r in rs if r not in seen]
        seen |= set(rs)
        stat[no] = (len(new), len(seen))
    # 只保留累计表区域内的行改写
    i = t.find("### 已读累计")
    j = t.find("\n**余", i)
    if i < 0 or j < 0:
        return t, len(seen)
    head, body, tail = t[:i], t[i:j], t[j:]

    def repl(m):
        no = int(m.group(1))
        if no not in stat:
            return m.group(0)
        new, cum = stat[no]
        return "| %d | %d | **%d** |%s" % (no, new, cum, m.group(4))

    body = CUM_ROW.sub(repl, body)
    cov = stat[max(stat)][1] if stat else 0
    body = re.sub(r"### 已读累计（截至第 \d+ 批）", "### 已读累计（截至第 %d 批）" % (max(stat) if stat else 0), body, count=1)
    return head + body + tail, cov


def sync_remainder(t, cov):
    """改写余量段落。兼容两种措辞，避免改过措辞后正则失配。"""
    left = TOTAL - cov
    todo = left - sum(1 for r in ALIAS if r not in done_set(t))
    batches = -(-todo // BATCH_SIZE)
    t = re.sub(r"\*\*余 \d+ 个(?:单位未读|编号未登记)\*\*（589−\d+）",
               "**余 %d 个编号未登记**（589−%d）" % (left, cov), t, count=1)
    t = re.sub(r"\*\*实际待读 \d+ 个，约 \d+ 批\*\*",
               "**实际待读 %d 个，约 %d 批**" % (todo, batches), t, count=1)
    t = re.sub(r"\*\*余 \d+ 个单位未读\*\*（589−\d+）",
               "**余 %d 个单位未读**（589−%d）" % (left, cov), t, count=1)
    return t


# ---------------------------------------------------------------- 命令

def cmd_status(_args):
    units, done, pend = pending_units()
    cov = coverage(done)
    bs = batch_numbers()
    print("索引单位      %d（B %d ＋ P %d）" % (len(units), sum(1 for u in units if u["lib"] == "B"), sum(1 for u in units if u["lib"] == "P")))
    print("已登记编号    %d（其中同源合并 %d）" % (len(done), sum(1 for r in ALIAS if r in done)))
    print("去重覆盖      %d／%d" % (cov, TOTAL))
    print("待读          %d（约 %d 批）" % (len(pend), -(-len(pend) // BATCH_SIZE)))
    print("已有批次      %d（最后：第 %d 批）" % (len(bs), bs[-1] if bs else 0))
    if not pend:
        print("\n全部读完。")
        return
    chunk = pend[:BATCH_SIZE]
    print("\n下一批 %d 个：%s — %s" % (len(chunk), chunk[0]["r"], chunk[-1]["r"]))
    print("\n%-6s %-5s %-9s %-5s %s" % ("R", "体例", "行数", "分篇", "目录名"))
    for u in chunk:
        print("%-6s %-5s %-9s %-5s %s" % (u["r"], u["struct"], linetxt(u), u["parts"], u["folder"][:60]))


def cmd_plan(args):
    units, done, pend = pending_units()
    if not pend:
        print("全部读完，无需再排批。")
        return
    bs = batch_numbers()
    nb = (bs[-1] if bs else 0) + 1
    dups = dedup_scan(units)
    dupmap = {}
    for k, us in dups:
        rs = [u["r"] for u in us]
        for u in us:
            dupmap.setdefault(u["r"], []).append((k, [x for x in rs if x != u["r"]]))

    for b in range(args.n):
        chunk = pend[b * BATCH_SIZE:(b + 1) * BATCH_SIZE]
        if not chunk:
            break
        no = nb + b
        md = os.path.join(AUTO, "批次", "第%02d批.md" % no)
        js = os.path.join(AUTO, "批次", "第%02d批.json" % no)
        L = ["# 第 %d 批清单（%s — %s，%d 个单位）\n" % (no, chunk[0]["r"], chunk[-1]["r"], len(chunk)),
             "由 `批处理.py plan` 生成。结果写成六列 CSV 后用 `register` 登记。\n",
             "## 一、读取清单\n",
             "| R | 库 | 体例 | 整体行数 | 分篇数 | 目录名 |",
             "| --- | --- | --- | --- | --- | --- |"]
        for u in chunk:
            L.append("| %s | %s | %s | %s | %s | %s |" % (u["r"], u["lib"], u["struct"], linetxt(u), u["parts"], u["folder"]))
        L += ["",
              "体例：`MD`＝单文件 `分析报告.md`；`DIR`＝`分析报告/00_整体分析报告.md`＋分篇；`BOTH`＝两者并存，**两份都要读**（行数栏 `单/整` 为两份各自行数）。",
              "整体行数 < 120 且分篇数 > 12 的属「整体过简」，必须补读 2—3 个分篇，否则会整段丢掉作品、年份与人名。\n"]
        thin = [u for u in chunk if u["lines"] < 120 and u["parts"] > 12]
        if thin:
            L.append("**本批须补读分篇：** " + "、".join("%s（%s 行／%d 分篇）" % (u["r"], linetxt(u), u["parts"]) for u in thin) + "\n")

        L.append("## 二、同源预标（机器比对，须人工确认）\n")
        sus = [(u, dupmap[u["r"]]) for u in chunk if u["r"] in dupmap]
        if sus:
            for u, lst in sus:
                for k, others in lst:
                    L.append("- **%s** 与 %s 标题或头部高度相似（键 `%s`）——按「同源，不互证」处理，先核版权页与章目，再判是同书、同书异版还是同书异题。" % (u["r"], "、".join(others), k[:40]))
        else:
            L.append("本批未发现标题或头部相似的单位。**仍须逐份核首页**——历史错配多发生在标题不相似处（R057、R194、R241）。")
        L.append("")

        L.append("## 三、各份报告头部（用于识别书目错配）\n")
        for u in chunk:
            L.append("### %s　%s" % (u["r"], u["folder"]))
            L.append("```")
            h = head_of(u, 14)
            L.extend(h if h else ["（读不到正文，检查路径）"])
            L.append("```")
            L.append("")

        L.append("## 四、分组建议（三组并行）\n")
        for i in range(3):
            grp = chunk[i::3]
            if grp:
                L.append("- 第 %d 组：%s" % (i + 1, "、".join(u["r"] for u in grp)))
        L.append("")
        write(md, "\n".join(L))

        manifest = {"batch": no, "items": [
            {"R": u["r"], "lib": u["lib"], "struct": u["struct"], "lines": u["lines"],
             "single_lines": u.get("single_lines"), "whole_lines": u.get("whole_lines"),
             "parts": u["parts"], "folder": u["folder"],
             "report": os.path.relpath(u["report"], ROOT) if u["report"] else None,
             "dir": os.path.relpath(u["path"], ROOT)} for u in chunk]}
        write(js, json.dumps(manifest, ensure_ascii=False, indent=1))
        print("已生成 %s（＋同名 json）" % os.path.relpath(md, ROOT))


def cmd_dedup(_args):
    units = enum_units()
    dups = dedup_scan(units)
    if not dups:
        print("未发现同名或同头部单位。")
        return
    for k, us in dups:
        print("[%s] %s" % (k[:24], " / ".join("%s %s" % (u["r"], u["folder"][:55]) for u in us)))
    print("\n共 %d 组。机器比对，须逐组人工确认。" % len(dups))


def cmd_check(_args):
    units = enum_units()
    t = read(LEDGER)
    done = done_set(t)
    known = {u["r"] for u in units}
    cov = coverage(done)
    print("索引 %d ／ 目录 %d（已逐条核对名称）" % (len(units), len(units)))
    print("台账中库内不存在的编号：%s" % (sorted(done - known) or "无"))
    print("库内未登记的编号数：%d" % len(known - done))
    print("其中同源合并：%s" % ("、".join(sorted(r for r in ALIAS if r in known and r not in done)) or "无"))
    print("体例无法识别：%s" % ([u["r"] for u in units if u["struct"] == "??"] or "无"))
    print("报告为空：%s" % ([u["r"] for u in units if u["lines"] == 0] or "无"))
    bs = batch_numbers(t)
    gaps = [i for i in range(1, (bs[-1] if bs else 0) + 1) if i not in bs]
    print("批次缺号：%s" % (gaps or "无"))
    # 累计表是否与回放一致
    _, cov2 = recompute_cumulative(t)
    print("回放去重覆盖：%d ／ 现记 %d %s" % (cov2, cov, "一致" if cov2 == cov else "**不一致，须 register 重算**"))


def _load_csv(path):
    rows = []
    with io.open(path, encoding="utf-8-sig") as f:
        for rec in csv.reader(f):
            if not rec or len(rec) < 6:
                continue
            r = rec[0].strip()
            if not re.match(r"^R\d{3}$", r):
                continue
            rows.append([c.strip().replace("|", "／").replace("\n", " ") for c in rec[:6]])
    return rows


def cmd_verify(args):
    rows = _load_csv(args.csv)
    _, _, pend = pending_units()
    want = [u["r"] for u in pend[:BATCH_SIZE]]
    got = [x[0] for x in rows]
    print("CSV 行数 %d，应为 %d" % (len(rows), BATCH_SIZE))
    print("计划：%s" % "、".join(want))
    print("实收：%s" % "、".join(got))
    miss = [r for r in want if r not in got]
    extra = [r for r in got if r not in want]
    if miss:
        print("！缺：%s" % "、".join(miss))
    if extra:
        print("！多：%s" % "、".join(extra))
    blank = [x[0] for x in rows if any(not c for c in x)]
    if blank:
        print("！有空列：%s" % "、".join(blank))
    if not miss and not extra and not blank and len(rows) == len(want):
        print("校验通过。")
    else:
        print("校验未通过。")


def cmd_register(args):
    csv_path = args.csv
    if not os.path.isfile(csv_path):
        print("找不到 %s" % csv_path)
        sys.exit(1)
    rows = _load_csv(csv_path)
    if not rows:
        print("CSV 里没有可登记的六列行。")
        sys.exit(1)

    t = read(LEDGER)
    done = done_set(t)
    fresh = [x for x in rows if x[0] not in done and x[0] not in ALIAS]
    dup = [x[0] for x in rows if x[0] in done]
    if dup:
        print("已登记，跳过：%s" % "、".join(dup))
    if not fresh:
        print("没有新行需要登记。")
        return

    bs = batch_numbers(t)
    no = (bs[-1] if bs else 0) + 1
    first, last = fresh[0][0], fresh[-1][0]
    L = ["### 第 %d 批（按 R 编号顺序，%d 个单位｜%s—%s）" % (no, len(fresh), first, last), "",
         "| R | 读毕 | 命中 | 相关度 | 支持／限定 | 原文线索 |",
         "| --- | --- | --- | --- | --- | --- |"]
    for x in fresh:
        L.append("| %s | %s | %s | %s | %s | %s |" % tuple(x))
    L.append("")
    block = "\n".join(L)

    marker = "### 已读累计（截至第 %d 批）" % (bs[-1] if bs else 0)
    if marker not in t:
        print("找不到累计表标题「%s」，无法插入。" % marker)
        sys.exit(1)
    t = t.replace(marker, block + "\n### 已读累计（截至第 %d 批）" % no, 1)

    # 累计表追加一行占位，随后统一回放重算
    i = t.find("### 已读累计")
    j = t.find("\n**余", i)
    seg = t[i:j]
    m = list(CUM_ROW.finditer(seg))
    if not m:
        print("找不到累计表数据行。")
        sys.exit(1)
    add = "\n| %d | %d | **0** | 顺序补读（%s—%s） |" % (no, len(fresh), first, last)
    t = t[:i] + seg[:m[-1].end()] + add + seg[m[-1].end():] + t[j:]

    t, cov = recompute_cumulative(t)
    t = sync_remainder(t, cov)
    write(LEDGER, t)
    print("已登记第 %d 批 %d 行；去重覆盖 %d，余 %d。" % (no, len(fresh), cov, TOTAL - cov))

    try:
        p = read(PROGRESS)
        p = re.sub(r"\d+／589 个文献单位", "%d／589 个文献单位" % cov, p, count=1)
        p = re.sub(r"\*\*阶段二（报告通读）进度：\d+／589，余 \d+。\*\*",
                   "**阶段二（报告通读）进度：%d／589，余 %d。**" % (cov, TOTAL - cov), p, count=1)
        p = re.sub(r"续读 R\d{3} 之后", "续读 %s 之后" % last, p, count=1)
        write(PROGRESS, p)
        print("进度文件已更新。")
    except Exception as e:  # noqa: BLE001
        print("进度文件更新失败：%s" % e)


def cmd_repair(_args):
    """只重算累计表与余量，不登记新行。"""
    t = read(LEDGER)
    t, cov = recompute_cumulative(t)
    t = sync_remainder(t, cov)
    write(LEDGER, t)
    print("累计表已按去重口径重算：覆盖 %d，余 %d。" % (cov, TOTAL - cov))


# ---------------------------------------------------------------- 入口

def main():
    ap = argparse.ArgumentParser(description="阶段二报告通读批处理驱动")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("status")
    p_plan = sub.add_parser("plan")
    p_plan.add_argument("--n", type=int, default=1)
    sub.add_parser("dedup")
    sub.add_parser("check")
    sub.add_parser("repair")
    p_v = sub.add_parser("verify")
    p_v.add_argument("csv")
    p_r = sub.add_parser("register")
    p_r.add_argument("csv")

    args = ap.parse_args()
    fn = {"status": cmd_status, "plan": cmd_plan, "dedup": cmd_dedup, "check": cmd_check,
          "verify": cmd_verify, "register": cmd_register, "repair": cmd_repair}.get(args.cmd)
    fn(args) if fn else ap.print_help()


if __name__ == "__main__":
    main()
