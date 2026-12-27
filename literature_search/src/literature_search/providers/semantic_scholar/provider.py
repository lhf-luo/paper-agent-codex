"""Semantic Scholar 文本搜索：bulk 端点，token 分页并本地切分页。"""

from collections.abc import AsyncIterator

from literature_search.errors import ProviderResponseError
from literature_search.models import ProviderPaper
from literature_search.providers.base import BaseProvider, SearchCapabilities
from literature_search.search.models import SearchPage, SearchRequest
from literature_search.search.pagination import PageBatch, iterate_pages

from .capabilities import SemanticScholarCapabilities
from .parser import parse_response
from .query import FIELDS, build_query, date_parameter


class SemanticScholarProvider(SemanticScholarCapabilities, BaseProvider):
    """使用 /paper/search/bulk；单次请求固定返回最多 1000 条。

    bulk 不支持 limit 参数，因此这里缓存远端批次并按 page_size 本地切片。
    仅支持 ALL；提交日期映射为 publicationDateOrYear。
    """

    provider_id = "semanticscholar"
    use_proxy = False
    capabilities = SearchCapabilities(phrase=True, year=True)
    environment_variables = {
        "api_key": "LITERATURE_SEARCH_SEMANTIC_SCHOLAR_API_KEY",
    }
    dedup_priority = 30
    max_page_size = 1000
    supports_author_search = True

    def search_pages(self, request: SearchRequest) -> AsyncIterator[SearchPage]:
        if not isinstance(request, SearchRequest):
            raise TypeError("request 必须是 SearchRequest")
        self.require_supported(request)
        budget = self.page_budget(request)
        query = build_query(request)
        dates = date_parameter(request)
        buffer: list[ProviderPaper] = []
        state: dict[str, object] = {
            "cursor": None,
            "finished": False,
            "total": None,
            "page": 0,
            "url": "",
        }

        async def remote() -> None:
            papers, total, cursor, url = await self._bulk_page(
                query, dates, state["cursor"]
            )
            if cursor is not None and cursor == state["cursor"]:
                raise ProviderResponseError("Semantic Scholar 分页 token 未推进")
            state.update(total=total, cursor=cursor, url=url)
            if not papers or cursor is None:
                state["finished"] = True
            buffer.extend(papers)

        async def fetch(_token: str | None, size: int) -> PageBatch:
            while len(buffer) < size and not state["finished"]:
                await remote()
            chunk = tuple(buffer[:size])
            del buffer[:size]
            more = bool(buffer) or not state["finished"]
            state["page"] = int(state["page"]) + 1
            page = SearchPage(
                provider=self.provider_id,
                papers=chunk,
                total=state["total"] if isinstance(state["total"], int) else None,
                source_total=state["total"]
                if isinstance(state["total"], int)
                else None,
                page_number=1,
                page_size=size,
                request_url=str(state["url"]),
                warnings=(
                    "提交日期映射为出版日期范围；"
                    "bulk 不保证相关性排序，page_size 由本地切片实现。",
                ),
            )
            return PageBatch(page, f"chunk-{state['page']}" if more else None)

        return iterate_pages(budget, fetch)

    def _build_search_params(self, request: SearchRequest) -> dict[str, str | int]:
        """供调试查看首次请求参数；不含 token。"""
        params: dict[str, str | int] = {
            "query": build_query(request),
            "fields": FIELDS,
        }
        dates = date_parameter(request)
        if dates:
            params["publicationDateOrYear"] = dates
        return params

    async def _bulk_page(self, query, dates, cursor):
        params = {"query": query, "fields": FIELDS}
        if cursor:
            params["token"] = str(cursor)
        if dates:
            params["publicationDateOrYear"] = dates
        raw, url = await self._cap_request("paper/search/bulk", params)
        papers, total, following = parse_response(raw)
        return papers, total, following, url
