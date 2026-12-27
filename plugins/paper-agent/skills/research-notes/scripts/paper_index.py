"""Collection-local Markdown indexes. Only the agent interprets abstracts."""

import hashlib
import html
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import note_sync as ns

NAME = "_Index.md"
HEADER = "---\ntype: paper_index\nchecksum: "
FIELDS = {"object": "研究对象", "problem": "研究问题", "method": "核心方法"}
STATES = {
    "ready": "已提取",
    "uncertain": "待确认",
    "missing": "缺少摘要",
    "pending": "待提取",
}


def digest(text):
    return hashlib.sha256(text.encode("utf8")).hexdigest()


def literal(text):
    # Zotero titles and extracted text must not become HTML or Obsidian embeds.
    return html.escape(text, quote=False).replace("[", "&#91;")


def render(path, rows):
    lines = ["# " + literal(path.parent.name)]
    for key, row in sorted(rows.items()):
        lines.extend(
            [
                "",
                "## " + literal(row["title"]),
                f"- Zotero Key: {key}",
                "- 状态：" + STATES[row["status"]],
            ]
        )
        for field, label in FIELDS.items():
            for value in row.get(field, []):
                lines.append(f"- {label}：{literal(value)}")
        lines.append("<!-- abstract: " + row["source"] + " -->")
    body = "\n".join(lines) + "\n"
    return (HEADER + digest(body) + "\n---\n\n" + body).encode("utf8")


def parse(text):
    check, body = text.removeprefix(HEADER).split("\n---\n\n", 1)
    if digest(body) != check:
        raise ValueError("文件已手动编辑")
    labels = {v: k for k, v in FIELDS.items()}
    states = {v: k for k, v in STATES.items()}
    rows = {}
    for block in body.rstrip("\n").split("\n\n## ")[1:]:
        title, identity, state, *fields, comment = block.split("\n")
        key = identity.removeprefix("- Zotero Key: ")
        if not ns.KEY.fullmatch(key) or key in rows:
            raise ValueError("条目键无效或重复")
        row = {
            "title": html.unescape(title),
            "status": states[state.removeprefix("- 状态：")],
            "source": comment.removeprefix("<!-- abstract: ").removesuffix(" -->"),
        }
        for line in fields:
            label, value = line.removeprefix("- ").split("：", 1)
            row.setdefault(labels[label], []).append(html.unescape(value))
        rows[key] = row
    return rows


class Index:
    def __init__(self, root):
        self.root = root
        self.original = {}
        self.records = {}
        self.locations = defaultdict(set)
        papers = ns.checked(root, Path(ns.PAPER))
        if not papers.exists():
            return
        for folder, dirs, files in papers.walk():
            dirs[:] = [
                d
                for d in dirs
                if not d.startswith(".") and (folder / d).resolve() == folder / d
            ]
            for name in files:
                if name.casefold() != NAME.casefold():
                    continue
                path = (folder / name).relative_to(root)
                raw = ns.checked(root, path).read_bytes()
                if b"type: paper_index" not in raw[:100]:
                    continue
                text = raw.decode("utf-8-sig").replace("\r\n", "\n")
                if not text.startswith(HEADER):
                    raise ValueError(f"索引文件头异常，请核对 {path}")
                try:
                    rows = parse(text)
                except (KeyError, ValueError) as exc:
                    raise ValueError(
                        f"无法安全读取索引 {path}，请核对文件或备份"
                    ) from exc
                self.original[path] = raw
                for key, row in rows.items():
                    if self.records.setdefault(key, row) != row:
                        raise ValueError(f"{key} 的多份索引不一致，请核对 {path}")
                    self.locations[key].add(path)

    def current(self, tree, key):
        title, abstract = tree.details[key]
        source = digest(abstract)[:20]
        old = self.records.get(key)
        if old and old["source"] == source:
            return dict(old, title=title)
        return {
            "title": title,
            "source": source,
            "status": "pending" if abstract else "missing",
        }

    def assign(self, tree, key, row):
        self.records[key] = row
        paths = [tree.paths[c] for c in tree.items[key]] or [Path("Inbox")]
        if any(part.startswith(".") for p in paths for part in p.parts):
            raise ValueError("隐藏目录不能用于论文索引")
        self.locations[key] = {Path(ns.PAPER) / p / NAME for p in paths}

    def plan(self):
        grouped = defaultdict(dict)
        for key, paths in self.locations.items():
            for path in paths:
                grouped[path][key] = self.records[key]
        before, after = {}, {}
        for path in sorted(self.original.keys() | grouped.keys()):
            raw = self.original.get(path)
            if raw is None and ns.checked(self.root, path).exists():
                raise ValueError(f"已有同名文件，未覆盖：{path}")
            content = render(path, grouped[path]) if path in grouped else None
            if raw != content:
                before[path], after[path] = raw, content
        return before, after

    def refresh(self, tree):
        """Follow all memberships of tracked items, without inferring any new summaries."""
        removed = sorted(self.records.keys() - tree.items.keys())
        for key in removed:
            self.locations.pop(key)
        for key in self.locations:
            self.assign(tree, key, self.current(tree, key))
        return removed


def add_commands(commands):
    sub = commands.add_parser(
        "index", help="按研究问题检索和维护分类索引"
    ).add_subparsers(dest="action", required=True)
    for action, help_text in (
        ("status", "统计分类覆盖情况"),
        ("pending", "分批读取待分析摘要"),
        ("save", "从 stdin 接收 JSON 数组，更新 Markdown 索引"),
        ("list", "按字段列出论文"),
        ("search", "在标题与三个语义字段中查找关键词"),
    ):
        cmd = sub.add_parser(action, help=help_text)
        cmd.add_argument(
            "--collection", required=True, help="Zotero 分类完整路径或分类键"
        )
        cmd.add_argument("--recursive", action="store_true", help="包含子分类")
        if action == "save":
            cmd.add_argument("--dry-run", action="store_true")
        if action in ("list", "search", "pending"):
            cmd.add_argument("--start", type=int, default=0)
            cmd.add_argument(
                "--limit", type=int, default=10 if action == "pending" else 100
            )
        if action in ("list", "search"):
            cmd.add_argument(
                "--fields",
                default="title,object,problem,method",
                help="逗号分隔 title,object,problem,method,collections,abstract,source",
            )
            cmd.add_argument("--key", action="append", help="仅查看指定条目，可重复")
            cmd.add_argument("--status", choices=STATES)
        if action == "search":
            cmd.add_argument("query")


def extract(entry, row):
    if entry.get("source") != row["source"] or row["status"] == "missing":
        raise ValueError("摘要缺失或已变化，请重新读取")
    if set(entry) - {"key", "source", "status", *FIELDS}:
        raise ValueError("索引输入含未知字段")
    state = entry.get("status", "ready")
    if state not in ("ready", "uncertain"):
        raise ValueError("仅可提交 ready 或 uncertain")
    result = {"title": row["title"], "source": row["source"], "status": state}
    for field in FIELDS:
        values = entry.get(field, [])
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, list) or any(
            not isinstance(s, str) or not s.strip() for s in values
        ):
            raise ValueError(f"{field} 需要非空字符串或字符串数组")
        if values:
            result[field] = [" ".join(s.split()) for s in values]
    if state == "ready" and not result.get("problem"):
        raise ValueError("研究问题不明确时请标记 uncertain")
    return result


def save(index, tree, rows, args):
    entries = json.load(sys.stdin)
    if not isinstance(entries, list):
        raise ValueError("请提供 JSON 数组")
    seen = set()
    for entry in entries:
        key = entry.get("key") if isinstance(entry, dict) else None
        if not isinstance(key, str) or key not in rows or key in seen:
            raise ValueError("条目重复、无效或已移出指定分类")
        seen.add(key)
        rows[key] = extract(entry, rows[key])
    for key, row in rows.items():
        index.assign(tree, key, row)
    before, after = index.plan()
    result = {
        "dry_run": args.dry_run,
        "submitted": len(seen),
        "changed": len(after),
        "files": [p.as_posix() for p in after],
    }
    if after and not args.dry_run:
        result["backup"] = ns.commit(index.root, before, after)
    return result


def execute(root, args):
    tree = ns.snapshot(None, collection=args.collection, recursive=args.recursive)
    scope = tree.select(args.collection, args.recursive)
    index = Index(root)
    rows = {
        k: index.current(tree, k) for k in sorted(tree.items) if tree.items[k] & scope
    }
    if args.action == "status":
        counts = Counter(row["status"] for row in rows.values())
        return dict(total=len(rows), **{k: counts[k] for k in STATES})
    if args.action == "save":
        return save(index, tree, rows, args)
    if not 1 <= args.limit <= 500 or args.start < 0:
        raise ValueError("limit 范围 1 到 500，start 非负")
    if args.action == "pending":
        fields = {"title", "abstract", "source"}
    else:
        fields = set(args.fields.split(","))
        if fields - {"title", "abstract", "source", "collections", *FIELDS}:
            raise ValueError("未知的索引字段")
    query = getattr(args, "query", "").strip().casefold()
    selected = getattr(args, "key", None)
    state = "pending" if args.action == "pending" else args.status
    results = []
    for key, row in rows.items():
        if (selected and key not in selected) or (state and row["status"] != state):
            continue
        if (
            query
            and query
            not in "\n".join(
                [row["title"], *(s for f in FIELDS for s in row.get(f, []))]
            ).casefold()
        ):
            continue
        item = {"key": key, "status": row["status"]}
        for field in sorted(fields):
            if field == "abstract":
                item[field] = tree.details[key][1]
            elif field == "collections":
                item[field] = sorted(tree.paths[c].as_posix() for c in tree.items[key])
            elif field in row:
                item[field] = row[field]
        results.append(item)
    return {
        "total": len(results),
        "items": results[args.start : args.start + args.limit],
    }
