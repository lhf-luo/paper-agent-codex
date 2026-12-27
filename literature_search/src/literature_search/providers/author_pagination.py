"""作者候选分页共用循环；游标仅在 Provider 内部流转。"""

from dataclasses import dataclass, replace

from literature_search.errors import ProviderResponseError
from literature_search.providers.capability_models import AuthorPage


@dataclass(frozen=True)
class AuthorBatch:
    page: AuthorPage
    next_token: str | None = None


async def iterate_authors(budget, fetch):
    """作者流与论文流分开；保持预算、空页、游标循环和取消语义一致。"""
    token = None
    seen = set()
    emitted = number = 0
    while True:
        batch = await fetch(token, budget.page_size)
        following = batch.next_token
        if following is not None:
            if following in seen:
                raise ProviderResponseError("作者分页游标未推进或出现循环")
            seen.add(following)
        number += 1
        authors = batch.page.authors
        remaining = (
            budget.max_results - emitted
            if budget.max_results is not None
            else len(authors)
        )
        selected = authors[:remaining]
        emitted += len(selected)
        stop = (budget.max_pages is not None and number >= budget.max_pages) or (
            budget.max_results is not None and emitted >= budget.max_results
        )
        yield replace(
            batch.page,
            authors=selected,
            page_number=number,
            truncated=len(selected) < len(authors) or (following is not None and stop),
        )
        if following is None or stop:
            return
        token = following
