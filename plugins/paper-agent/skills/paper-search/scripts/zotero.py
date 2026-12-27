"""Preview and explicitly save selected search results to Zotero Desktop."""

import argparse
import hashlib
import json
import sys

import httpx
import runs
from panel_data import panel_data
from screen import numbers
from zotero_local import SearchLibrary, item_data


def selection(run_id, spec, target):
    data = panel_data(run_id)
    ids = numbers(spec, data["total"])
    papers = [p for p in data["papers"] if p["id"] in ids]
    if not ids or len(papers) != len(ids):
        raise ValueError("请明确选择保留或待核的论文编号")
    if target is not None and (not any(target.values()) or len(target["name"]) > 150):
        raise ValueError("请选择或新建分类")
    plan = {
        "search_run_id": run_id,
        "batch": data["batch"],
        "collection": target if target is not None else ["Paper Agent", run_id],
        "saveAttachments": False,
        "items": [
            {
                "id": p["id"],
                "title": p["title"],
                "identifier": p["doi"] or p["arxiv_id"],
            }
            for p in papers
        ],
    }
    payload = [plan, [item_data(p) for p in papers]]
    plan["confirmation"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()
    ).hexdigest()[:16]
    return plan, papers


def preview(run_id, spec, target=None):
    return selection(run_id, spec, target)[0]


def save(library, run_id, spec, confirmation, target=None):
    plan, papers = selection(run_id, spec, target)
    if confirmation != plan["confirmation"]:
        raise ValueError("论文、批次或分类已改变，请重新预览并确认")
    return library.save(runs.folder(run_id), plan["batch"], papers, target=target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    commands.add_parser("collections")
    for name in ("preview", "save"):
        cmd = commands.add_parser(name)
        cmd.add_argument("run_id")
        cmd.add_argument("--ids", required=True)
        cmd.add_argument("--collection-key", help="已有分类或新分类的父分类 key")
        cmd.add_argument("--new-collection", help="新分类名；省略父分类时放在根目录")
        if name == "save":
            cmd.add_argument("--confirm", required=True)
    args = parser.parse_args()
    target = None
    if args.command in ("preview", "save"):
        if args.collection_key is not None or args.new_collection is not None:
            target = {
                "key": (args.collection_key or "").strip(),
                "name": (args.new_collection or "").strip(),
            }
    if args.command == "preview":
        result = preview(args.run_id, args.ids, target)
    else:
        with httpx.Client(trust_env=False, timeout=30) as client:
            library = SearchLibrary(client)
            if args.command == "status":
                result = library.library.status()
            elif args.command == "collections":
                result = library.destinations()
            else:
                result = save(library, args.run_id, args.ids, args.confirm, target)
    print(json.dumps(result, ensure_ascii=False))
    if args.command == "save" and not set(result.values()) <= {
        "imported",
        "exists",
        "already_saved",
    }:
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except httpx.HTTPError:
        sys.exit("Zotero 请求未完成，请核对桌面端授权及已保存条目，不要自动重试。")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"Zotero 操作未完成：{exc}")
