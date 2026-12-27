"""预览参数，再用同一异步分页接口查询已接入的来源。"""

import argparse
import asyncio
import json
from dataclasses import asdict
from datetime import date, datetime

from literature_search import SearchPage, SearchRequest, TextQuery, TextTerm
from literature_search.errors import LiteratureSearchError
from literature_search.providers.arxiv import ArxivProvider
from literature_search.providers.dblp import DblpProvider
from literature_search.providers.openalex import OpenAlexProvider
from literature_search.providers.semantic_scholar import SemanticScholarProvider

PROVIDERS = {
    "arxiv": ArxivProvider,
    "dblp": DblpProvider,
    "openalex": OpenAlexProvider,
    "semanticscholar": SemanticScholarProvider,
}


def build_request() -> SearchRequest:
    """统一查询示例；未设置 page_size，由 Provider 使用默认值 100。"""
    return SearchRequest(
        query=TextQuery(
            all_of=(TextTerm("graph learning"),),
            any_of=(),
            none_of=(),
        ),
        submitted_from=date(2020, 1, 1),
        submitted_to=date(2025, 12, 31),
        max_pages=2,
        max_results=40,
    )


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=tuple(PROVIDERS), default="arxiv")
    args = parser.parse_args()
    request = build_request()
    async with PROVIDERS[args.provider]() as provider:
        print("=== 首次请求参数（尚未 URL 编码）===")
        print(json.dumps(first_params(provider, request), ensure_ascii=False, indent=2))
        print("\n=== 按需获取页面 ===")
        try:
            async for page in provider.search_pages(request):
                display_page(page)
        except LiteratureSearchError as error:
            print(f"检索失败（{type(error).__name__}）：{error}")
            return
        print("\n迭代结束；truncated=True 表示预算或来源限制导致截断。")


def first_params(provider, request: SearchRequest) -> dict:
    if isinstance(provider, ArxivProvider):
        from literature_search.providers.arxiv.query import build_query

        size = provider.resolve_page_size(request)
        return provider._build_search_params(build_query(request), 0, size)
    if isinstance(provider, DblpProvider):
        return provider._build_search_params(
            request, 0, provider.resolve_page_size(request)
        )
    if isinstance(provider, OpenAlexProvider):
        from literature_search.providers.openalex.query import build_query

        size = provider.resolve_page_size(request)
        return provider._build_search_params(build_query(request), "*", size)
    return provider._build_search_params(request)


def display_page(page: SearchPage) -> None:
    print(f"\n=== {page.provider} 第 {page.page_number} 页 ===")
    print("匹配总数：", page.total if page.total is not None else "未知")
    print("来源候选总数：", page.source_total)
    print("本页论文数：", len(page.papers))
    print("请求页大小：", page.page_size)
    print("是否截断：", page.truncated)
    print("实际请求地址：", page.request_url)
    for warning in page.warnings:
        print("提示：", warning)
    for index, paper in enumerate(page.papers, start=1):
        print(f"\n--- 本页第 {index} 条：{paper.metadata.title} ---")
        print(
            json.dumps(
                asdict(paper), ensure_ascii=False, indent=2, default=serialize_date
            )
        )


def serialize_date(value: object) -> str:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    raise TypeError(f"无法序列化类型：{type(value).__name__}")


if __name__ == "__main__":
    asyncio.run(main())
