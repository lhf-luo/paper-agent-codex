"""Vault-local research questions and explicit, idempotent links to paper notes."""

import os
import re
import sys
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote
from uuid import uuid4

import note_sync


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


def questions(root, entries, kind="rq"):
    for path, data in entries:
        rel = path.relative_to(root)
        if kind == "comparison":
            match = data.get("type") == "comparison" or (
                not data and rel.parts[0] == "Comparisons"
            )
        else:
            match = data.get("type") == "research_question" or (
                not data
                and rel.parts[0] == "Ideas"
                and re.match(r"RQ\d+\b", path.stem, re.I)
            )
        if match:
            yield (
                path,
                dict(
                    id=data.get("id"),
                    title=data.get("title") or path.stem,
                    path=rel.as_posix(),
                ),
            )


def resolve(root, entries, ref, kind="rq"):
    ref = ref.replace("\\", "/")
    hits = [
        p
        for p, r in questions(root, entries, kind)
        if ref in (r["id"], r["path"], p.stem)
    ]
    if len(hits) != 1:
        raise ValueError("关联笔记不存在或重名，请用 list 返回的 ID 或相对路径")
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


def link(root, paper, rq, kind="rq"):
    heading = "关联研究问题" if kind == "rq" else "关联对比"
    for path, other, heading in [(paper, rq, heading), (rq, paper, "关联论文")]:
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
    for kind in ("rq", "comparison"):
        add_kind(commands, kind)


def add_kind(commands, kind):
    sub = commands.add_parser(kind).add_subparsers(dest="action", required=True)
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
            cmd.add_argument("--paper", action="append", default=[])
            cmd.add_argument("--zotero-key", action="append", default=[])


def execute(root, args, entries, category):
    import yaml

    comparison = args.command == "comparison"
    if args.action == "list":
        return [
            row
            for _, row in questions(root, entries, args.command)
            if args.query.casefold() in (row["path"] + " " + row["title"]).casefold()
        ]
    papers = {(root / p).resolve() for p in getattr(args, "paper", [])}
    keys = {k.upper() for k in getattr(args, "zotero_key", [])}
    if any(not note_sync.KEY.fullmatch(k) for k in keys):
        raise ValueError("请使用个人库的八位 Zotero 条目键")
    if args.action == "link" and not (papers or keys):
        raise ValueError("请指定 --paper 或 --zotero-key")
    index = dict(entries)
    if any(index.get(p, {}).get("type") != "paper" for p in papers):
        raise ValueError("请指定仓库内已有的论文笔记")
    for key in keys:
        hits = [
            p
            for p, d in entries
            if d.get("type") == "paper" and note_sync.paper_key(d) == key
        ]
        if len(hits) > 1:
            raise ValueError("同一条目有多份笔记，请核对")
        papers.update(hits)
    if args.action == "create":
        folder = category(root, args.folder, "Comparisons" if comparison else "Ideas")
        title = " ".join(args.title.split())
        stem = re.sub(r'[<>:"/\\|?*#\[\]^\x00-\x1f]', " ", title)[:110].strip(" .")
        if not stem:
            raise ValueError("请填写笔记标题")
        path = folder / (stem + ".md")
        body = body_text(args.body)
        today = date.today().isoformat()
        uid = ("cmp-" if comparison else "rq-") + uuid4().hex[:16]
        fields = dict(
            type="comparison" if comparison else "research_question",
            id=uid,
            title=title,
            status="exploring",
            created=today,
            updated=today,
            tags=["comparison" if comparison else "research-question"],
        )
        if keys:
            fields["related_papers"] = ["users/0:" + k for k in sorted(keys)]
        folder.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as f:
            f.write(
                "---\n"
                + yaml.safe_dump(fields, allow_unicode=True, sort_keys=False)
                + f"---\n\n# {title}\n\n{body}\n"
            )
    else:
        path = resolve(root, entries, args.ref, args.command)
        if keys:
            old = index[path].get("related_papers", [])
            if not isinstance(old, list) or not all(isinstance(v, str) for v in old):
                raise ValueError("关联字段格式错误，请核对")
            refs = sorted(set(old) | {"users/0:" + k for k in keys})
            if refs != old:
                original = path.read_bytes()
                values = {
                    "related_papers": refs,
                    "type": "comparison" if comparison else "research_question",
                }
                updated = note_sync.patch_fields(original.decode("utf-8"), values)
                rel = path.relative_to(root)
                note_sync.commit(root, {rel: original}, {rel: updated.encode("utf-8")})
        uid = dict(entries)[path].get("id")
        if args.action == "append":
            append(path, body_text(args.body))
        elif args.action == "open":
            open_note(path)
    for paper in sorted(papers):
        link(root, paper, path, args.command)
    summary = {}
    if args.action != "open":
        summary = note_sync.after_write(root, [path])
        path = note_sync.moved(root, path, summary)
    return dict(
        sync=summary,
        id=uid,
        path=str(path),
        linked=bool(papers or keys),
        written=args.action != "open",
        obsidian=uri(path),
    )
