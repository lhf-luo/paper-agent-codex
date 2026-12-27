"""arXiv 文本搜索适配器：内部偏移量分页，对外统一异步页面流。"""

from collections.abc import AsyncIterator, Mapping, Sequence

from literature_search.providers.base import BaseProvider, SearchCapabilities
from literature_search.search.models import SearchPage, SearchRequest
from literature_search.search.pagination import PageBatch, PageBudget, iterate_pages

from .capabilities import ArxivCapabilities
from .parser import WINDOW_LIMIT, parse_feed
from .query import build_category_query, build_query


class ArxivProvider(ArxivCapabilities, BaseProvider):
    """搜索 arXiv 元数据；不绑定文献库，也不负责跨来源编排和去重。

    默认每页 100，单页上限 2000；默认每次请求至少间隔 3 秒。
    """

    provider_id = "arxiv"
    use_proxy = False
    capabilities = SearchCapabilities(title=True, abstract=True, year=True, phrase=True)
    dedup_priority = 10 #
    max_page_size = 2000 #单页最高返回的条数
    supports_author_search = True #是否支持作者查询
    supports_categories_search = True #是否支持分类查询

    def search_pages(self, request: SearchRequest) -> AsyncIterator[SearchPage]:
        """返回惰性异步页面流；每次 anext 才请求下一页，内部管理 offset。"""
        if not isinstance(request, SearchRequest):
            raise TypeError("request 必须是 SearchRequest")
        self.require_supported(request)
        return self._pages(build_query(request), self.page_budget(request))

    def _search_category_pages(
        self,
        categories: Sequence[str],
        *,
        page_size: int | None = None,
        max_pages: int | None = None,
        max_results: int | None = None,
    ) -> AsyncIterator[SearchPage]:
        """内部能力：按分类检索；暂不接入 SearchRequest 或收集器。"""
        size = self.default_page_size if page_size is None else page_size
        if type(size) is not int or size < 1:
            raise ValueError("page_size 必须是正整数")
        budget = PageBudget(min(size, self.max_page_size), max_pages, max_results)
        return self._pages(build_category_query(categories), budget)

    def _pages(
        self, search_query: str, budget: PageBudget
    ) -> AsyncIterator[SearchPage]:
        async def fetch(token: str | None, size: int) -> PageBatch:#size是每页的大小
            offset = int(token) if token is not None else 0#求解偏移
            size = min(size, WINDOW_LIMIT - offset)#取最小值
            params = self._build_search_params(search_query, offset, size)
            xml, request_url = await self._request(params)
            return parse_feed(xml, request_url, offset=offset, page_size=size)

        return iterate_pages(budget, fetch)

    def _build_search_params( #返回查询语句，每页的大小
        self, search_query: str, offset: int = 0, page_size: int = 100
    ) -> dict[str, str | int]:
        """构造单页参数；offset 仅由适配器内部使用。"""
        if not 1 <= page_size <= self.max_page_size:
            raise ValueError(f"arXiv 单页 page_size 必须在 1—{self.max_page_size} 之间")
        if offset < 0 or offset + page_size > WINDOW_LIMIT:
            raise ValueError("arXiv 请求超出 30000 条结果窗口，请缩小检索范围")
        return {
            "search_query": search_query,
            "start": offset,
            "max_results": page_size,
        }

    async def _request(self, params: Mapping[str, str | int]) -> tuple[str, str]:
        """只请求固定 arXiv 端点；网络策略交给 transport。"""
        return await self._transport.get_text(
            "https://export.arxiv.org/api/query",
            params,
            provider=self.provider_id,
            use_proxy=self.use_proxy,
            min_interval=3.0,
        )
