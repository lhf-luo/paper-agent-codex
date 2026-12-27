"""统一多 Provider 收集入口；默认附加确定去重视图，不绑定数据库/UI/授权。"""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import replace
from time import monotonic
from typing import Self

from literature_search.dedup import DedupPolicy
from literature_search.dedup import deduplicate as deduplicate_papers
from literature_search.errors import LiteratureSearchError
from literature_search.providers.base import BaseProvider
from literature_search.providers.registry import (
    get_provider,
    load_builtin_providers,
    registered_providers,
)
from literature_search.search.collection_models import CollectionResult, ProviderReport
from literature_search.search.models import SearchPage, SearchRequest, TextQuery
from literature_search.search.related import RelatedRequest
from literature_search.transport.http import HttpTransport


class LiteratureCollector:
    """通过注册表实例化来源，并发消费其页面流，返回结构化执行报告。

    必须在 async with 内 collect；共享 transport 支持来源级限流。
    max_pages/max_results 均是每查询、每来源预算，而非合计预算。
    collect() 默认在原始结果上附加 DeduplicatedResult，原始结果不丢失。
    """

    def __init__(
        self,
        transport: HttpTransport | None = None,
        *,
        concurrency: int = 3,
        on_page: Callable[[int, SearchPage], None] | None = None,
    ) -> None:
        if type(concurrency) is not int or concurrency < 1:
            raise ValueError("concurrency 必须是正整数")
        load_builtin_providers()
        self._transport = transport
        self._owns_transport = transport is None
        self._concurrency = concurrency
        self._on_page = on_page
        self._active = False

    @staticmethod
    def available_providers() -> tuple[str, ...]:
        """加载已实现内置来源后，返回所有已注册的 Provider ID。"""
        load_builtin_providers()
        return tuple(sorted(registered_providers()))

    async def __aenter__(self) -> Self:
        if self._active:
            raise RuntimeError("同一收集器不能重复嵌套进入上下文")
        if self._owns_transport:
            self._transport = HttpTransport()
        self._active = True
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        try:
            if self._owns_transport and self._transport is not None:
                await self._transport.aclose()
        finally:
            if self._owns_transport:
                self._transport = None
            self._active = False

    async def search(
        self,
        query: str | TextQuery | SearchRequest,
        *,
        page_size=None,
        max_pages=None,
        max_results=None,
        **options,
    ) -> CollectionResult:
        """Search a text term, a structured query or an existing request."""
        if isinstance(query, str):
            query = TextQuery(all_of=(query,))
        if isinstance(query, TextQuery):
            query = SearchRequest(query=query)
        limits = {
            k: v
            for k, v in dict(
                page_size=page_size, max_pages=max_pages, max_results=max_results
            ).items()
            if v is not None
        }
        if isinstance(query, SearchRequest) and limits:
            query = replace(query, **limits)
        return await self.collect(query, **options)

    async def lookup(
        self, doi=None, *, arxiv_id=None, providers=None
    ) -> CollectionResult:
        return await self.collect(
            RelatedRequest("lookup", doi, arxiv_id), providers=providers
        )

    async def citations(
        self, doi=None, *, arxiv_id=None, **options
    ) -> CollectionResult:
        """Papers citing the seed paper."""
        return await self._related("citations", doi=doi, arxiv_id=arxiv_id, **options)

    async def references(
        self, doi=None, *, arxiv_id=None, **options
    ) -> CollectionResult:
        """Papers cited by the seed paper."""
        return await self._related("references", doi=doi, arxiv_id=arxiv_id, **options)

    async def author_papers(
        self, doi=None, author=None, *, arxiv_id=None, **options
    ) -> CollectionResult:
        """Resolve the full name on the seed in each source before listing other papers."""
        return await self._related(
            "author_papers", doi=doi, arxiv_id=arxiv_id, author=author, **options
        )

    async def venue_papers(self, venue, year=None, **options) -> CollectionResult:
        return await self._related("venue_papers", venue=venue, year=year, **options)

    async def _related(
        self, operation, *, providers=None, candidate_budget=None, **params
    ):
        request = RelatedRequest(operation, **params)
        return await self.collect(
            request, providers=providers, candidate_budget=candidate_budget
        )

    async def collect(
        self,
        request: SearchRequest | RelatedRequest,
        *,
        providers: Sequence[str] | None = None,
        deduplicate: bool = True,
        dedup_policy: DedupPolicy | None = None,
        candidate_budget: int | None = None,
    ) -> CollectionResult:
        """收集选定来源，None 表示所有已注册来源；名称错误在发请求前报错。

        预期网络/API/参数错误进入单来源报告；编程错误不伪装成正常失败。
        取消直接传播并清理其他任务。可对整个 collect 使用 asyncio.timeout。
        默认在原始结果上附加确定去重视图；deduplicate=False 可关闭。
        candidate_budget 可选，按支持的查询和来源组合均分去重前的候选预算。
        """
        if not self._active:
            raise RuntimeError("请在 async with LiteratureCollector() 中调用 collect")
        plan = []
        unsupported = []
        if isinstance(request, RelatedRequest):
            supported = request.sources()
            if providers is None:
                providers = supported
                if request.operation == "venue_papers":
                    from literature_search.providers.dblp_local.provider import (
                        service_url,
                    )

                    if not service_url():
                        providers = ("dblp",)
            for cls in self._resolve_providers(providers):
                if cls.provider_id not in supported:
                    raise ValueError(f"{cls.provider_id} 不支持此操作或标识符")
                plan.append((1, cls, request))
        elif isinstance(request, SearchRequest):
            classes = self._resolve_providers(providers)
            for number, single in enumerate(request.split(), 1):
                sources = [cls for cls in classes if cls.supports(single)]
                if not sources:
                    unsupported.append(number)
                plan.extend((number, cls, single) for cls in sources)
        else:
            raise TypeError("request 必须是 SearchRequest 或 RelatedRequest")
        if candidate_budget is not None:
            if type(candidate_budget) is not int or candidate_budget < max(
                1, len(plan)
            ):
                raise ValueError("候选预算必须是正整数且每个检索任务至少一条")
            quota, remainder = divmod(candidate_budget, max(1, len(plan)))
            for i, (number, cls, single) in enumerate(plan):
                limit = quota + (i < remainder)
                if single.max_results is not None:
                    limit = min(limit, single.max_results)
                plan[i] = (number, cls, replace(single, max_results=limit))
        semaphore = asyncio.Semaphore(self._concurrency)
        async with asyncio.TaskGroup() as group:
            tasks = [
                group.create_task(self._collect_one(cls, single, semaphore, number))
                for number, cls, single in plan
            ]
        result = CollectionResult(
            tuple(task.result() for task in tasks),
            unsupported_queries=tuple(unsupported),
        )
        if not deduplicate:
            return result
        policy = dedup_policy or DedupPolicy(
            provider_priority=dict(BaseProvider.provider_priorities)
        )
        return replace(
            result,
            deduplicated=deduplicate_papers(result.papers, policy),
        )

    def _resolve_providers(
        self, providers: Sequence[str] | None
    ) -> list[type[BaseProvider]]:
        if isinstance(providers, str):
            raise ValueError("providers 必须是名称序列，例如 ('arxiv', 'dblp')")
        names = (
            tuple(providers) if providers is not None else self.available_providers()
        )
        if not names or any(not isinstance(name, str) for name in names):
            raise ValueError("至少指定一个合法的 Provider 名称")
        return [get_provider(name) for name in dict.fromkeys(names)]

    async def _collect_one(
        self,
        cls: type[BaseProvider],
        request: SearchRequest | RelatedRequest,
        semaphore: asyncio.Semaphore,
        query_number: int,
    ) -> ProviderReport:
        async with semaphore:
            started = monotonic()
            pages = []
            error_type = error_message = None
            try:
                async with cls(transport=self._transport) as provider:
                    stream = (
                        request.pages(provider)
                        if isinstance(request, RelatedRequest)
                        else provider.search_pages(request)
                    )
                    await self._consume(stream, pages, query_number)
            except (LiteratureSearchError, ValueError) as error:
                error_type, error_message = type(error).__name__, str(error)
            status = "succeeded"
            if error_type:
                status = "partial" if pages else "failed"
            elif any(page.truncated for page in pages):
                status = "partial"
            return ProviderReport(
                cls.provider_id,
                status,
                tuple(pages),
                monotonic() - started,
                error_type,
                error_message,
                query_number,
            )

    async def _consume(self, iterator, pages, query_number):
        """保留收到的页面；正常、异常、取消时都关闭支持 aclose 的迭代器。"""
        try:
            async for page in iterator:
                pages.append(page)
                if self._on_page is not None:
                    self._on_page(query_number, page)
        finally:
            close = getattr(iterator, "aclose", None)
            if close is not None:
                await close()
