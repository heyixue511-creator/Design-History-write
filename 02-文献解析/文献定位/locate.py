"""Local literal search over Markdown transcriptions and analysis reports."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = hashlib.sha256(os.fsencode(ROOT)).hexdigest()[:16]
CACHE = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "DesignHistory" / WORKSPACE
INDEX = CACHE / "locator-v1.sqlite"
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(\S.*)$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def inventory():
    groups = {
        "book": ROOT / "01-基础文献/books",
        "paper": ROOT / "01-基础文献/papers",
        "report": ROOT / "02-文献解析/book-reports",
    }
    for kind, directory in groups.items():
        for path in sorted(directory.rglob("*.md")):
            if kind == "report" and "分析报告" not in path.parts and "分析报告" not in path.stem:
                continue
            stat = path.stat()
            yield kind, path.relative_to(ROOT).as_posix(), stat.st_size, stat.st_mtime_ns


def markdown_lines(path):
    headings = []
    fence = None
    with path.open(encoding="utf-8-sig") as source:
        for number, raw in enumerate(source, 1):
            line = raw.rstrip("\r\n")
            marker = FENCE.match(line)
            if marker:
                marks, suffix = marker.groups()
                if fence is None:
                    fence = marks
                    continue
                if marks[0] == fence[0] and len(marks) >= len(fence) and not suffix.strip():
                    fence = None
                    continue
            heading = HEADING.match(line) if fence is None else None
            if heading:
                marks, title = heading.groups()
                level = len(marks)
                headings = [(depth, name) for depth, name in headings if depth < level]
                title = title.rstrip()
                suffix = title.rstrip("#")
                if suffix.endswith((" ", "\t")):
                    title = suffix.rstrip()
                headings.append((level, title))
            if line.strip():
                yield number, " > ".join(name for _, name in headings), line


def build():
    manifest = list(inventory())
    CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=CACHE, suffix=".tmp", delete=False) as temporary:
        candidate = Path(temporary.name)
    try:
        with closing(sqlite3.connect(candidate, autocommit=False)) as db, db:
            db.execute("CREATE TABLE files (id INTEGER PRIMARY KEY, kind TEXT, path TEXT, size INTEGER, mtime INTEGER)")
            db.execute("CREATE VIRTUAL TABLE lines USING fts5(text, file_id UNINDEXED, line UNINDEXED, section UNINDEXED, tokenize='trigram')")
            for file_id, record in enumerate(manifest, 1):
                _, path, _, _ = record
                db.execute("INSERT INTO files VALUES (?, ?, ?, ?, ?)", (file_id, *record))
                db.executemany(
                    "INSERT INTO lines VALUES (?, ?, ?, ?)",
                    ((text, file_id, line, section) for line, section, text in markdown_lines(ROOT / path)),
                )
                if file_id % 250 == 0:
                    print(f"已索引 {file_id}/{len(manifest)}", file=sys.stderr, flush=True)
            if manifest != list(inventory()):
                raise ValueError("索引期间有源文件变化，请重建。")
            totals = dict(db.execute("SELECT kind, count(*) FROM files GROUP BY kind"))
        candidate.replace(INDEX)
        print(json.dumps(totals, ensure_ascii=False))
    finally:
        candidate.unlink(missing_ok=True)


def search(terms, kinds):
    if not INDEX.is_file():
        raise ValueError("索引不存在，请先运行 build。")
    with closing(sqlite3.connect(INDEX.as_uri() + "?mode=ro", uri=True)) as db:
        manifest = list(db.execute("SELECT kind, path, size, mtime FROM files ORDER BY id"))
        if manifest != list(inventory()):
            raise ValueError("源文件清单或内容已变化，请先运行 build。")
        found = {}
        for term in dict.fromkeys(terms):
            if len(term) >= 3:
                condition = "lines MATCH ?"
                value = '"' + term.replace('"', '""') + '"'
            else:
                condition = "instr(lower(lines.text), lower(?)) > 0"
                value = term
            filters = ",".join("?" for _ in kinds)
            rows = db.execute(
                f"SELECT kind, path, line, section, text FROM lines JOIN files ON files.id = lines.file_id "
                f"WHERE {condition} AND kind IN ({filters})",
                (value, *kinds),
            )
            for kind, path, line, section, text in rows:
                entry = found.setdefault((path, line), dict(kind=kind, path=path, line=line, section=section, text=text, terms=[]))
                entry["terms"].append(term)
        for key in sorted(found):
            print(json.dumps(found[key], ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build")
    query = commands.add_parser("search")
    query.add_argument("terms", nargs="+")
    query.add_argument("--kind", choices=("book", "paper", "report"), action="append")
    args = parser.parse_args()
    try:
        if args.command == "build":
            build()
        else:
            if any(not term.strip() or "\n" in term or "\r" in term for term in args.terms):
                parser.error("检索词须为非空单行文字。")
            search(args.terms, args.kind or ("book", "paper", "report"))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
