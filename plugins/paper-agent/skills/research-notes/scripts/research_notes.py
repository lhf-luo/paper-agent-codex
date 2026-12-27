"""Find or save a paper note using the shared vault's Markdown metadata."""

import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path
from urllib.parse import quote

import note_sync
import paper_identity
import paper_index
import questions

CONFIG = Path.home() / ".config/paper-agent/notes.json"
DEFAULT = Path(".paper-agent/notes.json")


def config(path):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}


def configure(path, key, value):
    settings = config(path)
    settings[key] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def vault():
    value = os.getenv("PAPER_AGENT_VAULT") or config(CONFIG).get("vault")
    if not value:
        raise ValueError("请先用 vault 命令指定共享仓库")
    root = Path(value).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("共享仓库不存在，请检查路径")
    return root.resolve()


def category(root, folder, base="Papers"):
    path = Path(folder.replace("\\", "/"))
    if (
        path.anchor
        or not path.parts
        or any(s.startswith(".") or ":" in s for s in path.parts)
    ):
        raise ValueError("分类应为仓库内的相对目录")
    if path.parts[0].casefold() != base.casefold():
        path = Path(base) / path
    target = root / path
    if target.resolve() != target:
        raise ValueError("分类目录被重定向")
    return target


def identities(data):
    def field(name):
        value = str(data.get(name) or "").strip()
        return "" if value.lower() in ("null", "~") else value

    doi = re.sub(
        r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", field("doi").casefold()
    ).rstrip("/")
    arxiv = re.sub(
        r"^(?:arxiv:\s*|https?://(?:www\.)?arxiv\.org/(?:abs|pdf)/)",
        "",
        field("arxiv_id").casefold(),
    )
    arxiv = re.sub(r"v\d+$", "", arxiv.split("?")[0].removesuffix(".pdf"))
    ids = {}
    if field("paper_id"):
        ids["paper_id"] = field("paper_id")
    if re.fullmatch(r"10\.\d+/\S+", doi):
        ids["doi"] = doi
        if not arxiv and doi.startswith("10.48550/arxiv."):
            arxiv = re.sub(r"v\d+$", "", doi.removeprefix("10.48550/arxiv."))
    if re.fullmatch(r"\d{4}\.\d{4,5}|[a-z][a-z.\d-]*/\d{7}", arxiv):
        ids["arxiv_id"] = arxiv
    if field("zotero_key"):
        ids["zotero_key"] = field("zotero_key").upper()
        ids["zotero_library"] = field("zotero_library") or "users/0"
    if re.fullmatch(r"[a-fA-F0-9]{64}", field("pdf_sha256")):
        ids["pdf_sha256"] = field("pdf_sha256").lower()
    return ids


def title_key(text):
    return re.sub(r"[^\w+#]", "", unicodedata.normalize("NFKC", str(text)).casefold())


def metadata(path):
    import yaml

    with path.open("r", encoding="utf-8-sig") as f:
        if f.readline(1024).strip() != "---":
            return {}
        lines = []
        for line in f:
            if line.strip() in ("---", "..."):
                # Read arXiv numbers verbatim, including trailing zeros.
                data = yaml.load("".join(lines), Loader=yaml.BaseLoader)
                return data if isinstance(data, dict) else {}
            if len(lines) >= 500:
                break
            lines.append(line)
    return {}


def catalog(root):
    import yaml

    for folder, dirs, files in root.walk():
        # Never traverse sync backups, hidden folders or redirected directories.
        dirs[:] = [
            d
            for d in dirs
            if not d.startswith(".") and (folder / d).resolve() == folder / d
        ]
        for name in files:
            if name.startswith(".") or not name.lower().endswith(".md"):
                continue
            path = folder / name
            if path.is_symlink() or not path.is_file() or path.resolve() != path:
                continue
            try:
                data = metadata(path)
            except (yaml.YAMLError, UnicodeError):
                continue
            if data.get("type") != "paper_index":
                yield path, data


def lookup(root, ids, title, entries=None):
    matches, suggestions = [], []
    wanted = title_key(title)
    for path, data in catalog(root) if entries is None else entries:
        if data.get("type") in ("research_question", "comparison", "paper_embed"):
            continue
        other = identities(data)
        if not other and data.get("type") != "paper":
            continue
        common = ids.keys() & other.keys()
        same = [
            k
            for k in ("paper_id", "doi", "arxiv_id", "zotero_key", "pdf_sha256")
            if k in common and ids[k] == other[k]
        ]
        if "zotero_key" in same and ids["zotero_library"] != other["zotero_library"]:
            same.remove("zotero_key")
        history = data.get("previous_zotero_keys")
        if (
            isinstance(history, list)
            and ids.get("zotero_library") == "users/0"
            and other.get("zotero_library") == "users/0"
            and ids.get("zotero_key") in history
        ):
            same.append("previous_zotero_keys")
        conflicts = [
            k
            for k in ("paper_id", "doi", "arxiv_id")
            if k in common and ids[k] != other[k]
        ]
        row = {"path": str(path), "title": data.get("title", path.stem)}
        if other.get("paper_id"):
            row["paper_id"] = other["paper_id"]
        if same:
            matches.append(
                {
                    **row,
                    "matched_by": same,
                    "conflicts": conflicts,
                    "different_pdf": "pdf_sha256" in common
                    and "pdf_sha256" not in same,
                }
            )
        elif wanted and wanted == title_key(row["title"]):
            suggestions.append(row)
    if len(matches) == 1 and not matches[0]["conflicts"]:
        return {"status": "found", **matches[0]}
    if matches or suggestions:
        return {"status": "review", "candidates": matches or suggestions}
    return {"status": "not_found"}


def note_hint(paper):
    """Only return a vault-relative pointer and link count to the reader."""
    try:
        root = vault()
        entries = list(catalog(root))
        ids = identities(paper)
        if "pdf_sha256" not in ids and any(
            meta.get("pdf_sha256") for _, meta in entries
        ):
            with Path(paper["path"]).open("rb") as pdf:
                ids["pdf_sha256"] = hashlib.file_digest(pdf, "sha256").hexdigest()
        result = lookup(root, ids, paper.get("title", ""), entries)
        if result["status"] == "not_found":
            return None
        if result["status"] == "review":
            return {"status": "review"}
        path = Path(result["path"])
        hint = {
            "exists": True,
            "path": path.relative_to(root).as_posix(),
            "related_rq_count": len(questions.related(root, path, entries)),
        }
        if result["different_pdf"]:
            hint["different_pdf"] = True
        return hint
    except (OSError, ValueError, TypeError, AttributeError):
        return {"status": "unavailable"}


def note(root, args):
    import yaml

    ids = identities(vars(args))
    if ids.get("zotero_key") and not note_sync.KEY.fullmatch(ids["zotero_key"]):
        raise ValueError("请提供八位 Zotero 条目键")
    for key in ("doi", "arxiv_id"):
        if getattr(args, key) and key not in ids:
            raise ValueError(f"无效的 {key}")
    if args.pdf:
        with args.pdf.open("rb") as source:
            ids["pdf_sha256"] = hashlib.file_digest(source, "sha256").hexdigest()
    title = " ".join((args.title or "").split())
    if not ids and not title:
        raise ValueError("请提供论文标识符、PDF 或标题")
    entries = list(catalog(root))
    result = lookup(root, ids, title, entries)
    if result["status"] == "review":
        if args.body or args.open or args.rq or args.comparison:
            raise ValueError("仅标题相符、标识冲突或有多份笔记，请先查找并人工核对")
        return result
    if ids.get("paper_id") and result["status"] == "not_found":
        if args.body or args.open or args.rq or args.comparison:
            raise ValueError("未找到指定 paper_id，不能用自定义 ID 创建笔记")
        return result
    found = result["status"] == "found"
    tree = None
    layout = {}
    warning = None
    if found:
        dest = Path(result["path"])
    else:
        folder = args.folder or config(DEFAULT).get(
            "default_note_folder", "Papers/Inbox"
        )
        if args.notes_dir:
            folder = args.notes_dir.resolve().relative_to(root).as_posix()
        directory = category(root, folder)
        if ids.get("zotero_key"):
            path, tree, warning = note_sync.placement(
                ids, getattr(args, "collection_key", None)
            )
            directory = note_sync.checked(root, Path("Papers") / (path or "Inbox"))
        clean = re.sub(r'[<>:"/\\|?*#\[\]^\x00-\x1f]', " ", title)
        stem = " ".join(clean.split())[:96].strip(" .") or "Paper"
        dest = directory / (stem + ".md")
        if dest.exists():
            raise ValueError(f"同名文件存在，未覆盖：{dest}")
    linked = [questions.resolve(root, entries, ref) for ref in args.rq]
    comparisons = [
        questions.resolve(root, entries, ref, "comparison") for ref in args.comparison
    ]
    linked.extend(comparisons)
    if args.body:
        body = questions.body_text(args.body)
        if not body or not ids:
            raise ValueError("保存需要笔记正文和 PDF 或论文标识符")
        if found:
            if not args.append:
                raise ValueError(f"已有笔记，未覆盖：{dest}")
            if result["different_pdf"] and not args.confirm_version:
                raise ValueError("PDF 版本不同，请核对后再补充")
            questions.append(dest, body)
        else:
            if args.append or not title:
                raise ValueError("未找到可追加的笔记，新建需要标题")
            result["paper_id"] = paper_identity.new_id()
            fields = {
                "type": "paper",
                "paper_id": result["paper_id"],
                "title": title,
                **ids,
                "created": date.today().isoformat(),
                "updated": date.today().isoformat(),
                "tags": ["paper"],
            }
            if args.year:
                fields["year"] = args.year
            if args.venue:
                fields["venue"] = args.venue
            front = yaml.safe_dump(fields, sort_keys=False, allow_unicode=True)
            links = []
            if args.pdf:
                links.append(f"[原始 PDF]({args.pdf.resolve().as_uri()})")
            if "doi" in ids:
                links.append(f"[DOI](https://doi.org/{quote(ids['doi'])})")
            if "arxiv_id" in ids:
                links.append(f"[arXiv](https://arxiv.org/abs/{ids['arxiv_id']})")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("x", encoding="utf-8") as f:
                f.write(f"---\n{front}---\n\n# {title}\n\n")
                if links:
                    f.write(" · ".join(links) + "\n\n")
                f.write(body + "\n")
        result["status"] = "appended" if found else "created"
    if linked and not dest.is_file():
        raise ValueError("请先创建论文笔记再关联研究问题")
    for rq in linked:
        questions.link(root, dest, rq, "comparison" if rq in comparisons else "rq")
    if (args.body and not found and tree) or linked:
        targets = [*linked]
        if args.body and not found and tree:
            targets.append(dest)
        layout = note_sync.after_write(root, targets, tree=tree)
        dest = note_sync.moved(root, dest, layout)
        entries = list(catalog(root))
    if args.open:
        questions.open_note(dest)
    related = questions.related(root, dest, entries) if dest.is_file() else []
    return {
        **result,
        "path": str(dest),
        "written": bool(args.body or linked),
        "related_questions": related,
        **({"sync": layout} if layout else {}),
        **({"warning": warning} if warning else {}),
        "folder": dest.parent.relative_to(root).as_posix(),
        "exists": dest.is_file(),
        "obsidian": "obsidian://open?path=" + quote(str(dest), safe="")
        if found or args.body
        else None,
    }


def note_arguments(cmd):
    for option in (
        "paper-id",
        "title",
        "doi",
        "arxiv-id",
        "zotero-key",
        "zotero-library",
        "collection-key",
        "folder",
    ):
        cmd.add_argument("--" + option)
    cmd.add_argument("--pdf")
    cmd.add_argument("--year", type=int)
    cmd.add_argument("--venue")
    cmd.add_argument("--open", action="store_true")
    cmd.add_argument("--rq", action="append", default=[])
    cmd.add_argument("--comparison", action="append", default=[])
    cmd.add_argument("--notes-dir", type=Path, help="仓库内已有的论文分类路径")
    cmd.add_argument("--body", type=Path)
    cmd.add_argument("--append", action="store_true")
    cmd.add_argument("--confirm-version", action="store_true")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("vault").add_argument("path", type=Path)
    commands.add_parser("default").add_argument("folder")
    commands.add_parser("status")
    sync = commands.add_parser("sync")
    sync.add_argument("--dry-run", action="store_true")
    duplicates = commands.add_parser("duplicates")
    duplicates.add_argument("--collection")
    duplicates.add_argument("--recursive", action="store_true")
    paper_index.add_commands(commands)
    questions.add_commands(commands)
    for name in ("note", "inspect", "save", "open"):
        note_arguments(commands.add_parser(name))
    args = parser.parse_args()
    if args.command == "vault":
        if not args.path.is_dir():
            raise ValueError("请指定已存在的仓库目录")
        configure(CONFIG, "vault", str(args.path.resolve()))
    root = vault()
    if args.command == "sync":
        return note_sync.sync(root, dry_run=args.dry_run)
    if args.command == "duplicates":
        tree = note_sync.snapshot(
            None, collection=args.collection, recursive=args.recursive, audit=True
        )
        entries = {path.relative_to(root): data for path, data in catalog(root)}
        return paper_identity.duplicates(tree, entries)
    if args.command == "index":
        return paper_index.execute(root, args)
    if args.command in ("rq", "comparison"):
        return questions.execute(root, args, list(catalog(root)), category)
    if args.command in ("note", "inspect", "save", "open"):
        if args.command in ("inspect", "open") and (
            args.body or args.rq or args.comparison or args.append
        ):
            raise ValueError("只读操作不接受写入参数")
        if args.command == "save" and not args.body:
            raise ValueError("请提供 --body 文件或 --body -")
        args.open = args.open or args.command == "open"
        if args.pdf:
            args.pdf = Path(args.pdf)
        return note(root, args)
    if args.command == "default":
        configure(
            DEFAULT,
            "default_note_folder",
            category(root, args.folder).relative_to(root).as_posix(),
        )
    folder = config(DEFAULT).get("default_note_folder", "Papers/Inbox")
    return {"vault": str(root), "default": str(category(root, folder))}


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (OSError, ValueError) as exc:
        sys.exit(f"笔记操作未完成：{exc}")
