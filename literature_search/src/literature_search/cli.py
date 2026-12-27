"""Run a bounded JSON search plan and export a candidate file for paper-search."""

import argparse
import asyncio
import json
from dataclasses import asdict
from datetime import date
from pathlib import Path

from literature_search.client import LiteratureCollector
from literature_search.search.models import SearchRequest
from literature_search.search.related import RelatedRequest


def parse_plan(data: object) -> SearchRequest | RelatedRequest:
    if isinstance(data, dict) and "operation" in data:
        params = dict(data)
        providers = params.pop("providers", None)
        allowed = {
            "operation",
            "doi",
            "arxiv_id",
            "author",
            "venue",
            "year",
            "max_results",
        }
        if not params.keys() <= allowed:
            raise ValueError(
                "不支持的参数：" + ", ".join(sorted(params.keys() - allowed))
            )
        request = RelatedRequest(**params, max_pages=5)
        if providers is not None and (
            not isinstance(providers, list)
            or not providers
            or any(p not in request.sources() for p in providers)
        ):
            raise ValueError("请使用支持此查询的来源：" + ", ".join(request.sources()))
        return request
    allowed = {"queries", "year_from", "year_to", "venues"}
    if not isinstance(data, dict) or not data.keys() <= allowed:
        raise ValueError("计划只能包含 queries、year_from、year_to、venues")
    return SearchRequest(**data, max_pages=5)


def _iso(value):
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"不能序列化 {type(value).__name__}")


async def execute(plan, collector, *, limit=500, providers=None):
    request = parse_plan(plan)
    if isinstance(request, RelatedRequest):
        if providers is not None and plan.get("providers") is not None:
            raise ValueError("不能同时指定两组来源")
        if providers is None:
            providers = plan.get("providers")
    result = await collector.collect(
        request, providers=providers, candidate_budget=limit
    )
    return {
        "plan": plan,
        "status": result.status,
        "unsupported_queries": result.unsupported_queries,
        "reports": [
            {
                "query": r.query_number,
                "provider": r.provider,
                "status": r.status,
                "truncated": r.truncated,
                "count": len(r.papers),
                "error": r.error_type,
            }
            for r in result.reports
        ],
        "items": [asdict(p) for p in result.unique_papers],
    }


async def _run(plan):
    async with LiteratureCollector() as collector:
        return await execute(plan, collector)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("结果文件已存在，请换一个文件名")
    try:
        plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        payload = asyncio.run(_run(plan))
        content = json.dumps(payload, ensure_ascii=False, default=_iso)
        with args.output.open("x", encoding="utf-8") as target:
            target.write(content)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    issues = [r for r in payload["reports"] if r["status"] != "succeeded"]
    print(
        json.dumps(
            {
                "status": payload["status"],
                "count": len(payload["items"]),
                "unsupported_queries": payload["unsupported_queries"],
                "issues": issues,
            }
        )
    )
    if payload["status"] == "failed":
        raise SystemExit(1)
