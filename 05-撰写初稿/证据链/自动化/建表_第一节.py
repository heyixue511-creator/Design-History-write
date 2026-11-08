# -*- coding: utf-8 -*-
"""重建《报告—章节映射总表》第一节「框架需求台账」。

数据源：04-教材框架/章节框架/第N章/第N章_写作内容框架.md
辅助源：05-撰写初稿/证据链/第N章-证据链.md（只取已编号的 X.Y-E## 条数）

两种体例：
  A 型（第一至三章）：每节一张四列横表「时段｜重点维度｜论点｜接口与去向」，表体一行；
                     另一张两列表「维度｜案例内容」列七维度。
  B 型（第四至十四章）：每节一张两列竖表「项目｜写作规定」（键含 时段/论点/接口 等）；
                     另一张两列表「维度｜写作案例内容」列七维度。

只做机械抽取，不新增语义判断。
"""
import os
import re
import glob

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
FRAME = os.path.join(ROOT, "04-教材框架", "章节框架")
CHAIN = os.path.join(ROOT, "05-撰写初稿", "证据链")
OUT = os.path.join(CHAIN, "00-报告—章节映射总表.md")

CN = "零一二三四五六七八九十"
CHAP_CN = ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三", "十四"]


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def is_sep(line):
    return bool(re.fullmatch(r"\|[\s:\-\|]+\|", line.strip()))


def tables(lines):
    """把一段行切成若干表，每表为 [header, row, row, ...]。"""
    if isinstance(lines, str):
        lines = lines.splitlines()
    out, cur = [], []
    for ln in lines:
        if ln.strip().startswith("|"):
            cur.append(ln.rstrip())
        else:
            if cur:
                out.append(cur)
                cur = []
    if cur:
        out.append(cur)
    res = []
    for t in out:
        hdr = cells(t[0])
        body = [cells(r) for r in t[1:] if not is_sep(r)]
        res.append((hdr, body))
    return res


def parse_section(block):
    """返回 (论点, 时段, 重点, 接口, 案例列表[(维度, 内容)])。"""
    ts = tables(block)
    point = period = key = iface = ""
    cases = []
    for hdr, body in ts:
        if len(hdr) >= 4 and "重点维度" in hdr and "论点" in hdr:
            # A 型四列横表
            if body:
                r = body[0]
                period = r[0] if len(r) > 0 else ""
                key = r[1] if len(r) > 1 else ""
                point = r[2] if len(r) > 2 else ""
                iface = r[3] if len(r) > 3 else ""
        elif len(hdr) == 2 and hdr[0] in ("项目", "节") and hdr[1] in ("写作规定", "内容", "写作内容"):
            # B 型两列竖表（键名各章不统一：时段／范围；接口／内容边界）
            for r in body:
                if len(r) < 2:
                    continue
                k, v = r[0], r[1]
                if k in ("时段", "范围", "时期"):
                    period = v
                elif k == "论点":
                    point = v
                elif k in ("接口", "接口与去向", "接口与切角色"):
                    iface = v
                elif k == "内容边界" and not iface:
                    iface = "〔内容边界〕" + v
        elif len(hdr) == 2 and hdr[0] in ("维度", "七维度") and "案例" in hdr[1]:
            for r in body:
                if len(r) >= 2 and r[0] != "观念与话语":
                    cases.append((r[0], r[1]))
    return point, period, key, iface, cases


def e_counts(ch):
    """统计第 ch 章证据链文件里各节的 X.Y-E## 条数。"""
    p = os.path.join(CHAIN, "第%s章-证据链.md" % CHAP_CN[ch - 1])
    stat = {}
    if not os.path.exists(p):
        return stat
    txt = open(p, encoding="utf-8").read()
    for m in re.finditer(r"^\|\s*([\u4e00-\u9fa5A-Za-z0-9\.]{1,8})-E(\d+)[^|]*\|", txt, re.M):
        sec = m.group(1)
        stat.setdefault(sec, set()).add(int(m.group(2)))
    return {k: (len(v), min(v), max(v)) for k, v in stat.items()}


def esc(s):
    return s.replace("|", "／").replace("\n", " ").strip()


def parse_concept(block):
    """观念栏：只取核心问题与接口。材料一律复用本章各节，不另查。"""
    point = iface = ""
    for hdr, body in tables(block):
        if len(hdr) == 2 and hdr[0] == "项目":
            for r in body:
                if len(r) < 2:
                    continue
                if r[0] == "核心问题":
                    point = r[1]
                elif r[0] == "接口":
                    iface = r[1]
                elif r[0] == "与正文分工" and not iface:
                    iface = "〔与正文分工〕" + r[1]
    if not point:
        # 第一至三章为编号条目
        m = re.search(r"^\s*1\.\s*定义[：:]\s*(.+)$", block, re.M)
        if m:
            point = m.group(1).strip()
        m = re.search(r"^\s*\d+\.\s*接口[：:]\s*(.+)$", block, re.M)
        if m:
            iface = m.group(1).strip()
    return point, iface


def build():
    lines_out = []
    lines_out.append("## 一、框架需求台账")
    lines_out.append("")
    lines_out.append("> 由 14 份《写作内容框架》机械抽取（2026-11-08 重建）：论点、时段、接口取框架原文；「七维度案例」取前六维的案例名目（观念与话语栏不入本表，完整表述见框架原文件）；「待证硬事实」为该章证据链文件里已编号的 `X.Y-E##` 条目数，**只作索引，不代写内容**。")
    lines_out.append("> 范围共 **105 行**＝编号节 77＋中国栏 14＋观念栏 14。观念栏按既定口径不单独查找，材料复用本章各节，故只记核心问题与接口。")
    lines_out.append("> 框架有两种体例：第一至三章每节一张四列横表「时段｜重点维度｜论点｜接口与去向」，★ 标重点维度；第四至十四章每节一张两列竖表「项目｜写作规定」，键名各章不统一（时段／范围、接口／内容边界），已统一归位，**A 型的重点维度以〔重点：…〕标在论点前**。")
    lines_out.append("> 用途是跨章查重与切角色控制：同一案例若在两节都出现，读本表即可发现，不必翻 14 份章文件。")
    lines_out.append("")

    total_sec = 0
    stat_line = []
    for ch in range(1, 15):
        d = os.path.join(FRAME, "第%s章" % CHAP_CN[ch - 1])
        fs = glob.glob(os.path.join(d, "*写作内容框架*.md"))
        if not fs:
            lines_out.append("### 第%s章" % CHAP_CN[ch - 1])
            lines_out.append("")
            lines_out.append("> 框架文件缺失。")
            lines_out.append("")
            continue
        txt = open(fs[0], encoding="utf-8").read()
        # 按 ### 切段：编号节、中国栏、观念栏
        parts = re.split(r"^###\s+(\d{1,2}\.\d|中国|观念)[：:]?\s*(.*)$", txt, flags=re.M)
        secs = []
        for i in range(1, len(parts), 3):
            no, title, body = parts[i], parts[i + 1].strip(), parts[i + 2]
            # 截到下一个二级标题
            body = re.split(r"^##\s", body, flags=re.M)[0]
            secs.append((no, title, body))

        ec = e_counts(ch)
        lines_out.append("### 第%s章" % CHAP_CN[ch - 1])
        lines_out.append("")
        lines_out.append("| 节 | 论点 | 时段 | 七维度案例（前六维） | 待证硬事实 | 接口与切角色 |")
        lines_out.append("| --- | --- | --- | --- | --- | --- |")
        for no, title, body in secs:
            if no == "观念":
                point, iface = parse_concept(body)
                cnt = "**复用各节**（不单列）"
                case_txt = "复用本章各节已核条目；观念栏不单独查找"
                period = "—"
                label = "观念"
                key = ""
            else:
                point, period, key, iface, cases = parse_section(body)
                case_txt = "；".join("%s：%s" % (esc(k), esc(v)) for k, v in cases)
                label = no if no != "中国" else "中国"
                if no in ec:
                    n, lo, hi = ec[no]
                    cnt = "**%d 条**（%s-E%02d—E%02d）" % (n, no, lo, hi)
                elif no == "中国" and "中国栏" in ec:
                    n, lo, hi = ec["中国栏"]
                    cnt = "**%d 条**（中国栏-E%02d—E%02d）" % (n, lo, hi)
                elif no == "中国":
                    cnt = "**未编号**（材料见章文件中国栏段）"
                else:
                    cnt = "**0 条（章文件尚未编号）**"
            if key:
                point = "〔重点：%s〕%s" % (esc(key), esc(point))
            else:
                point = esc(point)
            lines_out.append("| %s %s | %s | %s | %s | %s | %s |" % (
                label, esc(title), point, esc(period), case_txt, cnt, esc(iface)))
            total_sec += 1
        lines_out.append("")
        stat_line.append("第%s章 %d 节" % (CHAP_CN[ch - 1], len(secs)))

    return lines_out, total_sec, stat_line


def main():
    new_sec, total, stat = build()
    print(" / ".join(stat))
    print("合计节数", total)

    old = open(OUT, encoding="utf-8").read()
    a = old.index("## 一、框架需求台账")
    b = old.index("## 二、逐份通读记录")
    head, tail = old[:a], old[b:]
    open(OUT, "w", encoding="utf-8").write(head + "\n".join(new_sec) + "\n" + tail)
    print("已写入")


if __name__ == "__main__":
    main()
