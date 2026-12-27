"""Vault-local research questions and explicit, idempotent links to paper notes."""

import os
import re
import sys
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote
from uuid import uuid4


def body_text(path):
    value = (
        sys.stdin.read() if str(path) == "-" else path.read_text(encoding="utf-8-sig")
    )
    if not value.strip():
        raise ValueError("正文为空")
    return value.strip()


def uri(path):
    return "obsidian://open?path=" + quote(str(path), safe="")


def open_note(path):
    if not path.is_file():
        raise ValueError("未找到笔记")
    if not hasattr(os, "startfile"):
        raise ValueError("请在 Obsidian 中打开对应文件")
    os.startfile(uri(path))


def append(path, body):
    # Preserve user YAML, comments, line endings and arbitrary handwritten Markdown.
    before = path.read_bytes()
    text = before.decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    front = re.match(r"\A\ufeff?---\r?\n(.*?)^---[ \t]*\r?$", text, re.M | re.S)
    if front:
        old = front[1]
        updated = re.sub(
            r"(?m)^updated:[ \t]*['\"]?\d{4}-\d{2}-\d{2}['\"]?",
            f"updated: '{date.today()}'",
            old,
            count=1,
        )
        if not re.search(r"(?m)^updated:", old):
            updated += f"updated: '{date.today()}'" + newline
        text = text[: front.start(1)] + updated + text[front.end(1) :]
    value = (
        text + newline * 2 + body.replace("\r\n", "\n").replace("\n", newline) + newline
    )
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        f.write(value.encode("utf-8"))
    try:
        if path.read_bytes() != before:
            raise ValueError("笔记正在被修改，请重新核对后再写入")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def questions(root, entries):
    for path, data in entries:
        rel = path.relative_to(root)
        if data.get("type") == "research_question" or (
            not data
            and rel.parts[0] == "Ideas"
            and re.match(r"RQ\d+\b", path.stem, re.I)
        ):
            yield (
                path,
                dict(
                    id=data.get("id"),
                    title=data.get("title") or path.stem,
                    path=rel.as_posix(),
                ),
            )


def resolve(root, entries, ref):
    ref = ref.replace("\\", "/")
    hits = [
        p for p, r in questions(root, entries) if ref in (r["id"], r["path"], p.stem)
    ]
    if len(hits) != 1:
        raise ValueError("研究问题不存在或重名，请用 rq list 返回的 ID 或相对路径")
    return hits[0]


def target(root, path):
    return path.relative_to(root).with_suffix("").as_posix()


def links(path):
    with path.open(encoding="utf-8-sig") as stream:
        return {
            s.strip().removesuffix(".md")
            for line in stream
            if "[[" in line
            for s in re.findall(r"\[\[([^\]|#\n]+)", line)
        }


def related(root, paper, entries):
    refs = links(paper)
    return [
        r
        for p, r in questions(root, entries)
        if target(root, p) in refs or p.stem in refs
    ]


def link(root, paper, rq):
    for path, other, heading in [(paper, rq, "关联研究问题"), (rq, paper, "关联论文")]:
        ref = target(root, other)
        if ref not in links(path):
            append(
                path,
                f"## {heading}\n\n- [[{ref}]]"
                if f"## {heading}" not in path.read_text(encoding="utf-8")
                else f"- [[{ref}]]",
            )
    if target(root, rq) not in links(paper) or target(root, paper) not in links(rq):
        raise ValueError("双向链接未能完整写入，请检查两份笔记")


def add_commands(commands):
    sub = commands.add_parser("rq").add_subparsers(dest="action", required=True)
    sub.add_parser("list").add_argument("--query", default="")
    for name in ("create", "append", "link", "open"):
        cmd = sub.add_parser(name)
        if name == "create":
            cmd.add_argument("--title", required=True)
            cmd.add_argument("--folder", default="Inbox")
        else:
            cmd.add_argument("ref")
        if name in ("create", "append"):
            cmd.add_argument("--body", type=Path, required=True)
        if name != "open":
            cmd.add_argument("--paper", required=name == "link")


def execute(root, args, entries, category):
    import yaml

    if args.action == "list":
        return [
            row
            for _, row in questions(root, entries)
            if args.query.casefold() in (row["path"] + " " + row["title"]).casefold()
        ]
    paper = None
    if getattr(args, "paper", None):
        paper = (root / args.paper).resolve()
        if not any(p == paper and data.get("type") == "paper" for p, data in entries):
            raise ValueError("请指定仓库内已有的论文笔记")
    if args.action == "create":
        folder = category(root, args.folder, "Ideas")
        title = " ".join(args.title.split())
        stem = re.sub(r'[<>:"/\\|?*#\[\]^\x00-\x1f]', " ", title)[:110].strip(" .")
        if not stem:
            raise ValueError("研究问题需要标题")
        path = folder / (stem + ".md")
        body = body_text(args.body)
        today = date.today().isoformat()
        uid = "rq-" + uuid4().hex[:16]
        fields = dict(
            type="research_question",
            id=uid,
            title=title,
            status="exploring",
            created=today,
            updated=today,
            tags=["research-question"],
        )
        folder.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as f:
            f.write(
                "---\n"
                + yaml.safe_dump(fields, allow_unicode=True, sort_keys=False)
                + f"---\n\n# {title}\n\n{body}\n"
            )
    else:
        path = resolve(root, entries, args.ref)
        uid = dict(entries)[path].get("id")
        if args.action == "append":
            append(path, body_text(args.body))
        elif args.action == "open":
            open_note(path)
    if paper:
        link(root, paper, path)
    return dict(
        id=uid,
        path=str(path),
        linked=bool(paper),
        written=args.action != "open",
        obsidian=uri(path),
    )
