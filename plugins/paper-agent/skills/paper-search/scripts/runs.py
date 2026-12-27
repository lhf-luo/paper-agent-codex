"""Store a search, reopen it offline, or recover the pages of an interrupted run."""

import argparse
import asyncio
import hashlib
import json
import re
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from get_papers import _json_date, _source
from literature_search.cli import execute, parse_plan
from literature_search.dedup import DedupPolicy, deduplicate
from literature_search.providers.base import BaseProvider
from screen import load, verify

from literature_search import LiteratureCollector

RUN_ID = re.compile(r"SR_\d{8}_\d{6}_[0-9a-f]{8}")


def run_root():
    """Resolve history against the caller's workspace, not the installed skill."""
    workspace = Path.cwd().resolve()
    root = workspace / "data" / "search_runs"
    if workspace.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("请从用户的工作目录运行，不要从 Skill 目录运行")
    if root.resolve() != root:
        raise ValueError("检索目录被重定向，已停止")
    return root


def list_runs():
    root = run_root()
    for path in sorted(root.glob("SR_*"), reverse=True):
        if not RUN_ID.fullmatch(path.name) or path.resolve() != path:
            continue
        manifest = path / "manifest.json"
        if manifest.is_file() and manifest.resolve().parent == path:
            yield read(manifest)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, value):
    text = json.dumps(value, ensure_ascii=False, default=_json_date)
    with NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    ) as temp:
        temp.write(text)
    Path(temp.name).replace(path)


def folder(run_id):
    if not RUN_ID.fullmatch(run_id):
        raise ValueError("无效的 search_run_id")
    path = run_root() / run_id
    if path.resolve() != path or not path.is_dir():
        raise ValueError("找不到本地检索任务")
    return path


def create(plan, *, recovered_from=None, question=None, local_only=False):
    now = datetime.now().astimezone()
    run_id = f"SR_{now:%Y%m%d_%H%M%S}_{uuid4().hex[:8]}"
    root = run_root()
    root.mkdir(parents=True, exist_ok=True)
    try:
        with (root / ".gitignore").open("x", encoding="utf-8") as ignore:
            ignore.write("*\n!.gitignore\n")
    except FileExistsError:
        pass
    path = root / run_id
    path.mkdir()
    write(path / "plan.json", plan)
    write(
        path / "manifest.json",
        {
            "search_run_id": run_id,
            "question": question,
            "local_only": local_only,
            "created_at": now.isoformat(),
            "status": "incomplete",
            "recovered_from": recovered_from,
        },
    )
    return path


def checkpoint(path, number, page):
    pages = path / "pages"
    pages.mkdir(exist_ok=True)
    write(
        pages / f"{number:04d}_{page.provider}_{page.page_number:05d}.json",
        {
            "query": number,
            "provider": page.provider,
            "page": page.page_number,
            "papers": [asdict(p) for p in page.papers],
        },
    )


def finish(path, payload):
    target = path / "papers.json"
    if target.exists():
        raise ValueError("不可覆盖已有候选清单")
    write(target, payload)
    return finalize_manifest(path, payload)


def finalize_manifest(path, payload):
    target = path / "papers.json"
    batch = hashlib.sha256(target.read_bytes()).hexdigest()[:16]
    manifest = read(path / "manifest.json")
    manifest.update(
        status=payload["status"],
        count=len(payload["items"]),
        batch=batch,
        unsupported_queries=payload.get("unsupported_queries", []),
        issues=[r for r in payload["reports"] if r["status"] != "succeeded"],
    )
    write(path / "manifest.json", manifest)
    return manifest


async def start(plan, *, question=None, local_only=False):
    parse_plan(plan)
    if local_only and "providers" in plan and plan["providers"] != ["dblp_local"]:
        raise ValueError("本地任务不能使用在线来源")
    path = create(plan, question=question, local_only=local_only)
    print(f"search_run_id={path.name}", file=sys.stderr, flush=True)
    async with LiteratureCollector(
        on_page=lambda n, page: checkpoint(path, n, page)
    ) as collector:
        providers = ("dblp_local",) if local_only and "providers" not in plan else None
        return finish(path, await execute(plan, collector, providers=providers))


def recover(run_id):
    path = folder(run_id)
    if (path / "papers.json").exists():
        raise ValueError("清单已经生成，请直接打开原任务")
    pages = [read(p) for p in sorted((path / "pages").glob("*.json"))]
    if not pages:
        raise ValueError("还没有保存任何检索页")
    LiteratureCollector.available_providers()
    records = [_source(row) for page in pages for row in page["papers"]]
    result = deduplicate(
        records, DedupPolicy(provider_priority=BaseProvider.provider_priorities)
    )
    plan = read(path / "plan.json")
    # Never race an active writer or change an existing batch's row numbers.
    manifest = read(path / "manifest.json")
    dest = create(
        plan,
        recovered_from=run_id,
        question=manifest.get("question"),
        local_only=manifest.get("local_only", False),
    )
    return finish(
        dest,
        {
            "plan": plan,
            "status": "partial",
            "reports": [],
            "recovered_from": run_id,
            "page_count": len(pages),
            "items": [asdict(p) for p in result.papers],
        },
    )


def candidates(path):
    batch, rows = load(path / "papers.json")
    if read(path / "manifest.json").get("batch") != batch:
        raise ValueError("候选文件与原批次不符")
    return batch, rows


def show(run_id):
    path = folder(run_id)
    result = read(path / "manifest.json")
    if result["status"] == "incomplete" and (path / "papers.json").exists():
        result = finalize_manifest(path, read(path / "papers.json"))
    result["plan"] = read(path / "plan.json")
    result["directory"] = str(path)
    result["pages"] = len(list((path / "pages").glob("*.json")))
    if result.get("count"):
        batch, rows = candidates(path)
        if (path / "decisions.json").exists():
            groups = verify(batch, len(rows), read(path / "decisions.json"))
            result["screening"] = {k: len(v) for k, v in groups.items()}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    begin = commands.add_parser("start")
    begin.add_argument("plan", help="计划文件，或 - 从标准输入读取 JSON")
    begin.add_argument("--question", help="面板中显示的研究问题，不传给外部来源")
    commands.add_parser("list")
    for name in ("show", "recover"):
        commands.add_parser(name).add_argument("run_id")
    args = parser.parse_args()
    if args.command == "list":
        for data in list_runs():
            print(
                json.dumps(
                    {
                        k: data.get(k)
                        for k in (
                            "search_run_id",
                            "question",
                            "created_at",
                            "status",
                            "count",
                        )
                    }
                )
            )
        return
    if args.command == "start":
        plan = json.load(sys.stdin) if args.plan == "-" else read(Path(args.plan))
        result = asyncio.run(start(plan, question=args.question))
    elif args.command == "recover":
        result = recover(args.run_id)
    else:
        result = show(args.run_id)
    print(json.dumps(result, ensure_ascii=False))
    if args.command == "start" and result["status"] == "failed":
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, OSError) as exc:
        sys.exit(str(exc))
