"""Read a PDF and pass its identity to the shared notes module."""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

import paper_cache
import pypdfium2 as pdfium
import understanding
from reader import pdf_path


def _context(state):
    fields = (
        "source",
        "path",
        "title",
        "page",
        "doi",
        "arxiv_id",
        "zotero_key",
        "attachment",
        "run",
        "batch",
        "id",
        "year",
        "venue",
    )
    return {key: state[key] for key in fields if key in state}


def _active():
    root = Path.cwd().resolve() / "data/search_runs"
    desk = root / ".desk.json"
    if desk.is_file():
        state = json.loads(desk.read_text(encoding="utf-8")).get("current")
        if not state:
            raise ValueError("面板当前没有正在阅读的 PDF，请先切换到论文标签。")
        path = Path(state["path"])
        if (
            not path.is_absolute()
            or path.suffix.lower() != ".pdf"
            or not path.is_file()
        ):
            raise ValueError("原文文件不可用，请重新打开论文。")
        return state
    marker = root / ".reading.json"
    if not marker.is_file():
        raise ValueError("当前工作区还没有阅读记录，请先打开一篇 PDF。")
    state = json.loads(marker.read_text(encoding="utf-8"))
    if not re.fullmatch(r"SR_\d{8}_\d{6}_[0-9a-f]{8}", state["run"]):
        raise ValueError("无效的检索编号")
    folder = root / state["run"]
    path = pdf_path(folder, state["batch"], state["id"])
    if not path.is_file():
        raise ValueError("原文缓存不存在，请从清单重新打开。")
    return {**state, "path": str(path)}


def current():
    import research_notes

    state = _active()
    try:
        folder = paper_cache.paper(Path(state["path"]))
        state["pdf_sha256"] = folder.name
        cached = understanding.hint(folder)
    except (OSError, ValueError):
        cached = {"status": "unavailable"}
    return {
        **_context(state),
        "note": research_notes.note_hint(state),
        "understanding": cached,
    }


def resolve(source):
    if not source:
        return Path(_active()["path"])
    if source.startswith("file:"):
        uri = urlsplit(source)
        if uri.netloc not in ("", "localhost"):
            raise ValueError("需要本机 PDF")
        source = url2pathname(uri.path)
    path = Path(source).expanduser().resolve(strict=True)
    if path.suffix.lower() != ".pdf":
        raise ValueError("请指定 PDF 文件")
    return path


def pages(spec, total):
    result = []
    for part in spec.split(","):
        match = re.fullmatch(r"(\d+)(?:-(\d+))?", part.strip())
        if not match:
            raise ValueError("页码示例：1,3-5")
        first, last = int(match[1]), int(match[2] or match[1])
        if not 1 <= first <= last <= total:
            raise ValueError(f"页码范围为 1 到 {total}")
        result.extend(range(first, last + 1))
    return list(dict.fromkeys(result))


def note(args):
    import research_notes

    if args.pdf:
        args.pdf = resolve(args.pdf)
    else:
        state = _active()
        args.pdf = Path(state["path"])
        if "doi" not in state:
            # Older reading markers recorded only the title and the row number.
            source = args.pdf.parent.parent / "papers.json"
            raw = source.read_bytes() if source.is_file() else b""
            if hashlib.sha256(raw).hexdigest()[:16] == state["batch"]:
                row = json.loads(raw)["items"][state["id"] - 1]
                meta = row.get("metadata", row)
                state.update(doi=meta.get("doi"), arxiv_id=meta.get("arxiv_id"))
        args.title = args.title or state.get("title")
        args.doi = args.doi or state.get("doi")
        args.arxiv_id = args.arxiv_id or state.get("arxiv_id")
        args.zotero_key = args.zotero_key or state.get("zotero_key")
        args.collection_key = args.collection_key or state.get("collection_key")
        args.year = args.year or state.get("year")
        args.venue = args.venue or state.get("venue")
    args.title = args.title or args.pdf.stem
    return research_notes.note(research_notes.vault(), args)


def excerpts(doc, selected, args):
    offset, remaining = args.offset, args.max_chars
    if offset < 0 or remaining < 1:
        raise ValueError("offset 不能为负，max-chars 必须为正")
    for n in selected:
        page = doc[n - 1]
        try:
            text = page.get_textpage().get_text_bounded().replace("\r\n", "\n")
        finally:
            page.close()
        if args.cmd == "find":
            text = " ".join(text.split())
            match = re.search(re.escape(args.query), text, re.I)
            if not match:
                continue
            text = text[max(0, match.start() - 100) : match.end() + 150]
        text = text.strip() or "无文本层，请查看原页图像"
        if offset >= len(text):
            offset -= len(text)
            continue
        part = text[offset : offset + remaining]
        if part:
            print(f"\n[PDF p.{n}]\n{part}")
        remaining -= len(part)
        if offset + len(part) < len(text):
            print(f"\n[未完，原命令加 --offset {args.offset + args.max_chars} 继续]")
            return
        offset = 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    commands.add_parser("current")
    understanding.arguments(commands.add_parser("understanding"))
    for name in ("info", "text", "find", "render"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--pdf")
        if name in ("text", "render"):
            cmd.add_argument("pages")
        if name in ("text", "find"):
            cmd.add_argument("--max-chars", type=int, default=8000)
            cmd.add_argument("--offset", type=int, default=0)
        if name == "find":
            cmd.add_argument("query")
    sys.path.insert(
        0, str(Path(__file__).resolve().parents[2] / "research-notes/scripts")
    )
    import research_notes

    research_notes.note_arguments(commands.add_parser("note"))
    args = parser.parse_args()
    if args.cmd == "current":
        return current()
    if args.cmd == "note":
        return note(args)
    if args.cmd == "understanding" and args.action != "update":
        sources = args.pdf if args.action == "compare" else [args.pdf]
        return understanding.retrieve(
            [resolve(source) for source in sources],
            args.sections,
            detail=args.detail,
            offset=args.offset,
            max_chars=args.max_chars,
        )
    path = resolve(args.pdf)
    with pdfium.PdfDocument(path) as doc:
        if args.cmd == "understanding":
            return understanding.update(
                paper_cache.paper(path), json.load(sys.stdin), len(doc)
            )
        if args.cmd == "info":
            return {
                "path": str(path),
                "pages": len(doc),
                "title": doc.get_metadata_value("Title"),
                "outline": [
                    [index + 1, p.get_title()]
                    for p in doc.get_toc()
                    if (dest := p.get_dest()) is not None
                    and (index := dest.get_index()) is not None
                    and 0 <= index < len(doc)
                ],
            }
        selected = (
            range(1, len(doc) + 1)
            if args.cmd == "find"
            else pages(args.pages, len(doc))
        )
        if args.cmd != "render":
            return excerpts(doc, selected, args)
        folder = paper_cache.paper(path)
        for n in selected:
            page = doc[n - 1]
            try:
                print(paper_cache.render(folder, page, n))
            finally:
                page.close()


if __name__ == "__main__":
    try:
        result = main()
        if result is not None:
            print(json.dumps(result, ensure_ascii=False))
    except (ValueError, OSError, KeyError, pdfium.PdfiumError) as exc:
        sys.exit(f"阅读未完成：{exc}")
