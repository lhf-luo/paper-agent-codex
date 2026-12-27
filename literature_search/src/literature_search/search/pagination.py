"""内部分页控制：不假设游标类型，不让上层处理 offset/cursor。"""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, replace

from literature_search.errors import ProviderResponseError
from literature_search.search.models import SearchPage


@dataclass(frozen=True)
class PageBudget:
    """单次迭代的分页参数；page_size 是 Provider 解析后的实际页大小。"""

    page_size: int
    max_pages: int | None = None
    max_results: int | None = None

    def __post_init__(self) -> None:
        for name in ("page_size", "max_pages", "max_results"):
            value = getattr(self, name)
            if value is None and name != "page_size":
                continue
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} 必须是正整数")


@dataclass(frozen=True)
class PageBatch:
    """单次请求结果；next_token=None 代表来源已无下一批。"""

    page: SearchPage
    next_token: str | None = None


async def iterate_pages(
    budget: PageBudget,
    fetch: Callable[[str | None, int], Awaitable[PageBatch]],
) -> AsyncIterator[SearchPage]:
    """按需请求，执行调用方预算并检测游标循环；异常和取消原样传播。"""
    token = None
    seen: set[str] = set()
    emitted = 0
    number = 0
    while True:
        batch = await fetch(token, budget.page_size)
        number += 1
        following = batch.next_token
        if following is not None:
            if following in seen:
                raise ProviderResponseError("分页游标未推进或出现循环")
            seen.add(following)
        papers = batch.page.papers
        cut = False
        if budget.max_results is not None:
            remaining = budget.max_results - emitted
            cut = len(papers) > remaining
            papers = papers[:remaining]
        emitted += len(papers)#已编辑
        budget_end = (budget.max_pages is not None and number >= budget.max_pages) or (
            budget.max_results is not None and emitted >= budget.max_results
        )
        yield replace(
            batch.page,
            papers=papers,
            page_number=number,
            truncated=batch.page.truncated
            or cut
            or (budget_end and following is not None),
        )
        if budget_end or following is None:
            return
        token = following
