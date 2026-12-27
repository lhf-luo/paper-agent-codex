"""Workspace search, optional abstract review and one-shot screening publication."""

import argparse
import asyncio
import json
import sys

import runs
from get_papers import get_papers
from literature_search.cli import parse_plan
from literature_search.enrichment import AbstractEnricher
from literature_search.errors import LiteratureSearchError
from literature_search.providers.dblp_local.provider import (
    MIN_YEAR,
    URL_ENV,
    DblpLocalProvider,
    service_url,
)
from literature_search.search.related import OPERATIONS, RelatedRequest
from literature_search.transport.http import HttpTransport
from screen import load, numbers, print_titles, verify, visible_ids


def emit(value):
    print(json.dumps(value, ensure_ascii=False, separators=(",", ":")), flush=True)


def coverage(reports):
    summary = {}
    for row in reports:
        source = summary.setdefault(row["provider"], {"hits": 0, "queries": []})
        source["hits"] += row["count"]
        source["queries"].append(row["query"])
        if row["truncated"]:
            source.setdefault("truncated", []).append(row["query"])
        if row["error"]:
            source.setdefault("errors", {}).setdefault(row["error"], []).append(
                row["query"]
            )
    return summary


async def search(payload, strict=False, local_only=False):
    plan = dict(payload)
    question = plan.pop("question", None)
    if not isinstance(question, str) or not question.strip():
        raise ValueError("请提供 question 作为本地任务名称")
    request = parse_plan(plan)
    if isinstance(request, RelatedRequest):
        if local_only or strict:
            raise ValueError(
                "论文关系查询不支持 --local 或 --strict。仅查本地请使用 local 子命令。"
            )
        manifest = await runs.start(
            plan, question=question, local_only=plan.get("providers") == ["dblp_local"]
        )
        return show_results(manifest)
    if local_only or request.venues:
        if not service_url():
            raise ValueError(f"当前检索需要 DBLP Local，请检查 {URL_ENV}")
        if request.submitted_to and request.submitted_to.year < MIN_YEAR:
            raise ValueError(f"DBLP Local 仅收录 {MIN_YEAR} 年及以后记录")
        if not any(DblpLocalProvider.supports(q) for q in request.split()):
            raise ValueError(
                "本地库不支持该条件。仅支持 all/title，不含摘要；最多 10 个会议，每组 12 项，每项 300 字符。"
            )
    if (
        not local_only
        and not strict
        and not request.venues
        and not any(q.field == "all" for q in request.queries)
    ):
        raise ValueError(
            "普通主题检索需包含一条 all 综合查询；用户明确限定字段时用 --strict，不放宽条件"
        )
    manifest = await runs.start(plan, question=question, local_only=local_only)
    show_results(manifest)


def show_results(manifest):
    path = runs.folder(manifest["search_run_id"])
    payload = runs.read(path / "papers.json")
    reports = payload["reports"]
    details = {}
    if payload.get("plan", {}).get("operation") == "lookup":
        details["records"] = [item["metadata"] for item in payload["items"]]
    if any(r["provider"] == "dblp_local" for r in reports):
        details["dblp_local_since"] = MIN_YEAR
    emit(
        {
            "run": path.name,
            "batch": manifest["batch"],
            "status": manifest["status"],
            "count": manifest["count"],
            "unsupported": manifest["unsupported_queries"],
            "sources": coverage(reports),
            **details,
        }
    )
    if manifest["count"]:
        print_titles(*runs.candidates(path))


def checked(run_id, data):
    path = runs.folder(run_id)
    batch, rows = load(path / "papers.json", full=True)
    if batch != runs.read(path / "manifest.json").get("batch"):
        raise ValueError("候选文件与原批次不符")
    if "background" not in data:
        raise ValueError("请明确填写 background，没有背景文献时填空字符串")
    return path, rows, verify(batch, len(rows), data)


async def review(run_id, data, spec=None, offline=False):
    path, rows, groups = checked(run_id, data)
    ids = groups["check"] if spec is None else numbers(spec, len(rows))
    if not ids <= visible_ids(groups):
        raise ValueError("不能对已排除编号请求摘要")
    args = (path / "papers.json", data["batch"], rows, sorted(ids), ["abstract"])
    if offline or not ids or runs.read(path / "manifest.json").get("local_only"):
        return await get_papers(*args, offline=True)
    transport = HttpTransport(timeout=8, max_retries=0)
    try:
        async with asyncio.timeout(15):
            return await get_papers(*args, enricher=AbstractEnricher(transport))
    except TimeoutError:
        results = await get_papers(*args, offline=True)
        for item in results:
            if item["abstract_status"] == "offline":
                item["abstract_status"] = "timeout"
        return results
    finally:
        await transport.aclose()


def publish(run_id, data):
    path, _, groups = checked(run_id, data)
    items = data.get("items", {})
    expected = {str(i) for i in visible_ids(groups)}
    if not isinstance(items, dict) or set(items) != expected:
        raise ValueError("标注编号必须恰好覆盖直接相关、背景、待核三组")
    notes = {}
    for number, pair in items.items():
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or not all(isinstance(t, str) and t.strip() for t in pair)
        ):
            raise ValueError(f"第 {number} 篇需要 [研究重点,相关性依据]")
        notes[number] = {"focus": pair[0].strip(), "relevance": pair[1].strip()}
    # Keep one atomic snapshot; historical split decisions/annotations remain readable.
    snapshot = {k: data[k] for k in ("batch", *groups)}
    runs.write(path / "decisions.json", {**snapshot, "items": notes})
    return {name: len(values) for name, values in groups.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    for operation in OPERATIONS:
        commands.add_parser(operation.replace("_", "-"))
    start = commands.add_parser("search")
    start.add_argument("--strict", action="store_true")
    start.add_argument(
        "--local", action="store_true", help="仅使用 DBLP Local，后续不联网补摘要"
    )
    local = commands.add_parser("local").add_subparsers(dest="action", required=True)
    local.add_parser("status")
    authors = local.add_parser("authors")
    authors.add_argument("name")
    authors.add_argument("--limit", type=int, default=10)
    lookup = local.add_parser("lookup").add_mutually_exclusive_group(required=True)
    lookup.add_argument("--key")
    lookup.add_argument("--doi")
    browse = local.add_parser("papers")
    browse.add_argument("--author-id", type=int)
    browse.add_argument("--author-name")
    browse.add_argument("--venue", action="append", dest="venues", default=[])
    browse.add_argument("--venue-text")
    browse.add_argument("--year-from", type=int)
    browse.add_argument("--year-to", type=int)
    browse.add_argument("--question", required=True)
    for command in ("titles", "review", "publish"):
        cmd = commands.add_parser(command)
        cmd.add_argument("run")
        if command != "publish":
            cmd.add_argument("--ids")
        if command == "review":
            cmd.add_argument("--offline", action="store_true")
        if command == "publish":
            cmd.add_argument("--no-panel", action="store_true")
    commands.add_parser("panel").add_argument("run", nargs="?")
    args = parser.parse_args()
    if args.cmd == "local":
        from local_search import execute_local

        result = asyncio.run(execute_local(args))
        return show_results(result) if args.action == "papers" else emit(result)
    if args.cmd == "titles":
        return print_titles(*runs.candidates(runs.folder(args.run)), args.ids)
    if args.cmd == "panel":
        from panel import launch

        return emit({"url": launch(args.run)})
    data = json.load(sys.stdin)
    if not isinstance(data, dict):
        raise TypeError("请通过 stdin 传入 JSON 对象")
    if args.cmd.replace("-", "_") in OPERATIONS:
        if "operation" in data:
            raise ValueError("子命令已指定检索操作")
        return asyncio.run(search({**data, "operation": args.cmd.replace("-", "_")}))
    if args.cmd == "search":
        return asyncio.run(search(data, args.strict, args.local))
    if args.cmd == "review":
        results = asyncio.run(review(args.run, data, args.ids, args.offline))
        for row in results:
            emit(row)
        return emit({"reviewed": len(results), "batch": data["batch"]})
    result = publish(args.run, data)
    emit(result)
    if not args.no_panel:
        from panel import launch

        emit({"url": launch(args.run)})


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, LiteratureSearchError) as exc:
        sys.exit(f"操作未完成：{exc}")
