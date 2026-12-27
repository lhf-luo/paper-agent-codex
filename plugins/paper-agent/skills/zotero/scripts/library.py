"""Paper Agent library CLI. Adapted from OpenAI Zotero 0.1.2, see NOTICE.md."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import httpx
from desktop_zotero import LocalLibrary


def creators_from_item(data: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for creator in data.get("creators", []) or []:
        name = creator.get("name") or " ".join(
            part for part in [creator.get("firstName"), creator.get("lastName")] if part
        )
        if name:
            names.append(name)
    return names


def year_from_date(raw: str | None) -> str | None:
    if not raw:
        return None
    match = re.search(r"(\d{4})", raw)
    return match.group(1) if match else None


def summarize_item(item: dict[str, Any]) -> dict[str, Any]:
    data = item.get("data", item)
    return {
        "key": item.get("key") or data.get("key"),
        "itemType": data.get("itemType"),
        "title": data.get("title"),
        "creators": creators_from_item(data),
        "year": year_from_date(data.get("date")),
    }


def summarize_tag(tag: dict[str, Any]) -> dict[str, Any]:
    return {"tag": tag.get("tag"), "numItems": (tag.get("meta") or {}).get("numItems")}


def summarize_group(group: dict[str, Any]) -> dict[str, Any]:
    data = group.get("data", group)
    return {
        "id": group.get("id") or data.get("id"),
        "name": data.get("name"),
        "type": data.get("type"),
    }


def extract_bibtex_keys(text: str) -> list[str]:
    return re.findall(r"@\w+\s*\{\s*([^,\s]+)", text)


def export_bibtex(lib, key=None):
    if key:
        return lib.get("items", itemKey=key, format="bibtex").text
    chunks = []
    for start in range(0, 100000, 100):
        res = lib.get(
            "items/top",
            format="bibtex",
            sort="title",
            direction="asc",
            limit=100,
            start=start,
        )
        if res.text.strip():
            chunks.append(res.text.strip())
        total = res.headers.get("Total-Results")
        if (total and start + 100 >= int(total)) or (
            not total and len(extract_bibtex_keys(res.text)) < 100
        ):
            return "\n\n".join(chunks) + ("\n" if chunks else "")
    raise ValueError("导出规模过大，未写入文件")


def cite(lib, args):
    target = Path(args.tex or args.markdown).resolve()
    bib = Path(args.bib).resolve()
    if target == bib or not args.marker:
        raise ValueError("需指定独立的草稿、参考文献和插入标记")
    text = target.read_bytes().decode("utf-8")
    if text.count(args.marker) != 1:
        raise ValueError("请在草稿中指定唯一标记")
    entry = export_bibtex(lib, args.item_key).strip()
    keys = extract_bibtex_keys(entry)
    if len(keys) != 1:
        raise ValueError("无法确定唯一的 BibTeX 引用键")
    key = keys[0]
    existing = bib.read_bytes().decode("utf-8") if bib.exists() else ""
    added = key not in extract_bibtex_keys(existing)
    if not added and entry.replace("\r\n", "\n") not in existing.replace("\r\n", "\n"):
        raise ValueError("已有同名引用键但条目不同，请核对参考文献")
    citation = f"\\cite{{{key}}}" if args.tex else f"[@{key}]"
    if added:
        bib.parent.mkdir(parents=True, exist_ok=True)
        with bib.open("ab") as f:
            f.write((("\n\n" if existing else "") + entry + "\n").encode("utf-8"))
    target.write_bytes(text.replace(args.marker, citation, 1).encode("utf-8"))
    return {
        "edited_file": str(target),
        "inserted": citation,
        "bib_path": str(bib),
        "bib_entry_added": added,
    }


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    organize = commands.add_parser("organize", help="预览或确认按研究问题细分分类")
    organize.add_argument("--collection", required=True, help="Zotero 父分类键")
    organize.add_argument("--confirm")
    for name in ("status", "collections", "tags", "groups", "selected-target"):
        commands.add_parser(name)
    for name in ("search", "inventory", "citations"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--limit", type=int, default=30)
        cmd.add_argument("--start", type=int, default=0)
        if name == "search":
            cmd.add_argument("query")
            cmd.add_argument("--with-bibtex-keys", action="store_true")
        if name == "citations":
            cmd.add_argument("--style", default="apa")
    for name in ("children", "file-url", "fulltext"):
        cmd = commands.add_parser(name)
        cmd.add_argument("item_key")
        if name == "fulltext":
            cmd.add_argument("--out")
    export = commands.add_parser("export-bibtex")
    export.add_argument("--item-key")
    export.add_argument("--out")
    sync = commands.add_parser("sync-bib")
    sync.add_argument("--out", default="references.bib")
    edit = commands.add_parser("cite")
    edit.add_argument("--item-key", required=True)
    dest = edit.add_mutually_exclusive_group(required=True)
    dest.add_argument("--tex")
    dest.add_argument("--markdown")
    edit.add_argument("--bib", default="references.bib")
    edit.add_argument("--marker", required=True)
    for kind in ("bibtex", "ris"):
        cmd = commands.add_parser("import-" + kind)
        cmd.add_argument("--file", type=Path, required=True)
        cmd.add_argument("--confirm")
    return parser


def execute(lib, args):
    cmd = args.command
    if cmd == "organize":
        from organize import organize

        return organize(lib, args.collection, json.load(sys.stdin), args.confirm)
    key = getattr(args, "item_key", None)
    if key is not None and not re.fullmatch(r"[A-Za-z0-9]{8}", key):
        raise ValueError("请指定一个 Zotero 条目键")
    if cmd == "status":
        return lib.status()
    if cmd == "collections":
        return lib.destinations()
    if cmd in ("tags", "groups"):
        summarize = summarize_tag if cmd == "tags" else summarize_group
        return [summarize(row) for row in lib.pages(cmd)]
    if cmd in ("search", "inventory", "citations"):
        if not 1 <= args.limit <= 100 or args.start < 0:
            raise ValueError("limit 为 1 到 100，start 非负")
        params = {"limit": args.limit, "start": args.start}
        if cmd == "search":
            params.update(q=args.query)
        if cmd == "citations":
            params.update(include="data,citation", style=args.style)
        response = lib.get("items/top", **params)
        rows = []
        for item in response.json():
            row = summarize_item(item)
            if cmd == "citations":
                row["citation"] = item.get("citation")
            if getattr(args, "with_bibtex_keys", False):
                keys = extract_bibtex_keys(export_bibtex(lib, row["key"]))
                row["bibtexKey"] = keys[0] if len(keys) == 1 else None
            rows.append(row)
        return {"total": response.headers.get("Total-Results"), "items": rows}
    if cmd == "children":
        return [summarize_item(row) for row in lib.pages(f"items/{key}/children")]
    if cmd == "file-url":
        return lib.get(f"items/{key}/file/view/url").text
    if cmd == "fulltext":
        text = lib.get(f"items/{key}/fulltext").json()["content"]
    elif cmd in ("export-bibtex", "sync-bib"):
        text = export_bibtex(lib, key)
    elif cmd == "cite":
        return cite(lib, args)
    elif cmd == "selected-target":
        return lib.selected_target()
    elif cmd in ("import-bibtex", "import-ris"):
        text = args.file.read_text(encoding="utf-8-sig")
        if not text.strip():
            raise ValueError("导入内容为空")
        target = lib.selected_target()
        source = str(args.file.resolve())
        token = hashlib.sha256(
            json.dumps([cmd, source, text, target], sort_keys=True).encode()
        ).hexdigest()[:16]
        if args.confirm is None:
            return {"file": source, "target": target, "confirmation": token}
        if args.confirm != token:
            raise ValueError("文件或目标已变化，请重新预览")
        return lib.import_records(text, target)
    else:
        raise ValueError("未知命令")
    if not args.out:
        return text
    path = Path(args.out).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return (
        {"path": str(path), "chars": len(text)}
        if cmd == "fulltext"
        else {"path": str(path), "entries": len(extract_bibtex_keys(text))}
    )


if __name__ == "__main__":
    args = build_parser().parse_args()
    try:
        with httpx.Client(trust_env=False, timeout=30) as client:
            result = execute(LocalLibrary(client), args)
        print(
            result
            if isinstance(result, str)
            else json.dumps(result, ensure_ascii=False)
        )
    except httpx.HTTPStatusError as exc:
        sys.exit(
            f"Zotero HTTP {exc.response.status_code}，请检查本地 API 或 Connector。"
        )
    except httpx.HTTPError:
        sys.exit("无法连接 Zotero 或操作超时，请先核对本地状态。")
    except (ValueError, KeyError, OSError) as exc:
        sys.exit(f"操作未完成：{exc}")
