"""OpenAlex 文本搜索：cursor 分页，ALL 用 search，字段条件用 filter。"""

from collections.abc import AsyncIterator

from literature_search.providers.base import BaseProvider, SearchCapabilities
from literature_search.search.models import SearchPage, SearchRequest
from literature_search.search.pagination import PageBatch, iterate_pages

from .capabilities import OpenAlexCapabilities
from .parser import parse_response
from .query import build_query


class OpenAlexProvider(OpenAlexCapabilities, BaseProvider):
    """搜索 OpenAlex works；不返回 abstract，也不做倒排索引还原。

    默认每页 100，单页上限 100。提交日期会被映射为出版日期范围。
    """

    provider_id = "openalex"
    use_proxy = False
    capabilities = SearchCapabilities(title=True, abstract=True, year=True, phrase=True)
    environment_variables = {
        "api_key": "LITERATURE_SEARCH_OPENALEX_API_KEY",
        "mailto": "LITERATURE_SEARCH_OPENALEX_MAILTO",
    }
    dedup_priority = 40
    max_page_size = 100
    supports_author_search = True

    def search_pages(self, request: SearchRequest) -> AsyncIterator[SearchPage]:
        if not isinstance(request, SearchRequest):
            raise TypeError("request 必须是 SearchRequest")
        self.require_supported(request)
        budget = self.page_budget(request)
        expression = build_query(request)

        async def fetch(token: str | None, size: int) -> PageBatch:
            params = self._build_search_params(expression, token or "*", size)
            raw, url = await self._transport.get_text(
                "https://api.openalex.org/works",
                params,
                provider=self.provider_id,
                use_proxy=self.use_proxy,
                min_interval=0.2,
                accept="application/json",
                sensitive_params=("api_key", "mailto"),
            )
            papers, total, cursor = parse_response(raw)
            page = SearchPage(
                provider=self.provider_id,
                papers=papers,
                total=total,
                source_total=total,
                page_number=1,
                page_size=size,
                request_url=url,
                warnings=(
                    "submitted_from/to 已映射为 OpenAlex 出版日期范围；"
                    "abstract 不返回。",
                ),
            )
            return PageBatch(page, cursor if papers else None)

        return iterate_pages(budget, fetch)

    def _build_search_params(self, expression, cursor: str, size: int):
        """构造单页参数；cursor 由适配器内部维护。"""
        if not 1 <= size <= self.max_page_size:
            raise ValueError(f"OpenAlex page_size 必须在 1—{self.max_page_size} 之间")
        params: dict[str, str | int] = {"per-page": size, "cursor": cursor}
        if expression.search:
            params["search"] = expression.search
        if expression.filters:
            params["filter"] = ",".join(expression.filters)
        if api_key := self.credential("api_key"):
            params["api_key"] = api_key
        if mailto := self.credential("mailto"):
            params["mailto"] = mailto
        return params
