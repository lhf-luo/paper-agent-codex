"""Local-only DBLP operations outside the shared topic-query schema."""

from dataclasses import asdict

import runs
from literature_search.dedup import deduplicate
from literature_search.providers.dblp_local.provider import MIN_YEAR, DblpLocalProvider


async def execute_local(args):
    async with DblpLocalProvider() as provider:
        if args.action == "status":
            data = await provider.dataset()
            return {
                "since": MIN_YEAR,
                "papers": data["paper_count"],
                "authors": data["author_count"],
                "built_at": data.get("built_at"),
                "update": (data.get("update") or {}).get("state"),
            }
        if args.action == "lookup":
            if args.key is not None:
                record = await provider.lookup(args.key)
                records = [record] if record else []
            else:
                records = await provider.lookup_doi(args.doi)
            return [
                {
                    "key": r.source_id,
                    "title": r.metadata.title,
                    "authors": r.metadata.authors,
                    "year": r.metadata.year,
                    "venue": r.metadata.venue,
                    "doi": r.metadata.doi,
                    "url": r.metadata.landing_url,
                }
                for r in records
            ]
        if args.action == "authors":
            if not 1 <= args.limit <= 100:
                raise ValueError("候选作者上限为 1 到 100")
            page = await anext(
                provider.search_authors(args.name, page_size=args.limit, max_pages=1)
            )
            return {
                "total": page.total,
                "truncated": page.truncated,
                "items": [
                    {"author_id": a.source_id, "name": a.name, **a.extras}
                    for a in page.authors
                ],
            }

        filters = {
            k: getattr(args, k)
            for k in (
                "author_id",
                "author_name",
                "venues",
                "venue_text",
                "year_from",
                "year_to",
            )
        }
        pages = provider.browse(**filters, max_results=500, max_pages=5)
        plan = {"local_filters": filters}
        path = runs.create(plan, question=args.question, local_only=True)
        records = []
        async for page in pages:
            runs.checkpoint(path, 1, page)
            records.extend(page.papers)
        status = "partial" if page.truncated else "succeeded"
        return runs.finish(
            path,
            {
                "plan": plan,
                "status": status,
                "reports": [
                    dict(
                        query=1,
                        provider=provider.provider_id,
                        status=status,
                        truncated=page.truncated,
                        count=len(records),
                        error=None,
                    )
                ],
                "items": [asdict(p) for p in deduplicate(records).papers],
            },
        )
