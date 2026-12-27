"""DBLP 文本搜索：内部偏移量分页，对外统一异步页面流。"""

from collections.abc import AsyncIterator

from literature_search.providers.base import BaseProvider, SearchCapabilities
from literature_search.search.models import SearchPage, SearchRequest
from literature_search.search.pagination import PageBatch, iterate_pages

from .capabilities import DblpCapabilities
from .parser import parse_response
from .query import build_candidate_query, matches_query


class DblpProvider(DblpCapabilities, BaseProvider):
    """接入 DBLP 书目搜索，不提供摘要、作者身份消歧或作者主页抓取。

    默认每页 100，单页上限 1000；短语和 none_of 在本地校验。
    """

    provider_id = "dblp"
    use_proxy = False
    capabilities = SearchCapabilities(title=True, phrase=True, year=True)
    dedup_priority = 20
    max_page_size = 1000
    supports_author_search = True

    def search_pages(self, request: SearchRequest) -> AsyncIterator[SearchPage]:
        """按需获取候选页；本地过滤后为空也继续推进原始分页。"""
        if not isinstance(request, SearchRequest):
            raise TypeError("request 必须是 SearchRequest")
        self.require_supported(request)
        budget = self.page_budget(request)

        async def fetch(token: str | None, size: int) -> PageBatch:
            offset = int(token) if token is not None else 0
            params = self._build_search_params(request, offset, size)
            raw, url = await self._transport.get_text(
                "https://dblp.org/search/publ/api",
                params,
                provider=self.provider_id,
                use_proxy=self.use_proxy,
                min_interval=1.6,
                accept="application/json",
            )
            candidates, source_total, count = parse_response(raw, offset)
            papers = tuple(p for p in candidates if matches_query(p, request))
            following = offset + count
            page = SearchPage(
                provider=self.provider_id,
                papers=papers,
                # 本地过滤后无法确定最终匹配总数；只有来源零结果可信。
                total=0 if source_total == 0 else None,
                source_total=source_total,
                page_number=1,
                page_size=size,
                request_url=url,
                warnings=("DBLP 本地校验查询条件；source_total 是过滤前候选数。",),
            )
            return PageBatch(page, str(following) if following < source_total else None)

        return iterate_pages(budget, fetch)

    def _build_search_params(
        self, request: SearchRequest, offset: int = 0, page_size: int = 100
    ) -> dict[str, str | int]:
        """映射为 q/h/f/format；h 上限为 1000。"""
        if not 1 <= page_size <= self.max_page_size:
            raise ValueError(f"DBLP page_size 必须在 1—{self.max_page_size} 之间")
        if offset < 0:
            raise ValueError("DBLP 内部偏移量不能为负数")
        return {
            "q": build_candidate_query(request),
            "h": page_size,
            "f": offset,
            "format": "json",
        }
