"""arXiv 非通用文本能力：ID 查询、作者字符串、分类和提交日期。"""

import re
from collections.abc import AsyncIterator, Sequence
from datetime import date

from literature_search.errors import ProviderRequestError
from literature_search.models import ProviderPaper
from literature_search.providers.capability_models import (
    LookupItem,
    budget_for,
    text_input,
)

from .parser import parse_feed
from .query import build_category_query

_ID = re.compile(
    r"(?:\d{4}\.\d{4,5}|[a-z][a-z.-]*(?:\.[A-Z]{2})?/\d{7})(?:v[1-9]\d*)?$"
)


class ArxivCapabilities:
    """不是独立 Provider，只作为能力实现复用，不参与元类注册。"""

    async def lookup(self, arxiv_id: str) -> ProviderPaper | None:
        """查询最新或指定版本；保留输入的 vN，未返回该 ID 时返回 None。"""
        return (await self.lookup_many((arxiv_id,)))[0].paper

    async def lookup_many(self, arxiv_ids: Sequence[str]) -> tuple[LookupItem, ...]:
        """保留输入顺序及重复项；分批取回，不假设 API 响应顺序。

        非法 ID 在发请求前失败；API 整体报错会传播，不伪装成部分未命中。
        """
        if isinstance(arxiv_ids, str) or not arxiv_ids:
            raise ValueError("arxiv_ids 必须是非空 ID 序列")
        ids = tuple(normalize_id(value) for value in arxiv_ids)
        found: dict[str, ProviderPaper] = {}
        unique = tuple(dict.fromkeys(ids))
        for start in range(0, len(unique), 100):
            chunk = unique[start : start + 100]
            try:
                xml, url = await self._request(
                    {"id_list": ",".join(chunk), "max_results": len(chunk)}
                )
            except ProviderRequestError as error:
                if error.status_code == 404:
                    continue
                raise
            page = parse_feed(xml, url, offset=0, page_size=len(chunk)).page
            for paper in page.papers:
                if paper.metadata.arxiv_id:
                    previous = found.get(paper.metadata.arxiv_id)
                    if previous is None or (paper.version or 0) > (
                        previous.version or 0
                    ):
                        found[paper.metadata.arxiv_id] = paper
                    if paper.version:
                        found[f"{paper.metadata.arxiv_id}v{paper.version}"] = paper
        return tuple(
            LookupItem(original, found.get(key))
            for original, key in zip(arxiv_ids, ids, strict=True)
        )

    def search_author_pages(
        self,
        author: str,
        *,
        submitted_from: date | None = None,
        submitted_to: date | None = None,
        page_size: int | None = None,
        max_pages: int | None = None,
        max_results: int | None = None,
    ) -> AsyncIterator:
        """按作者字符串搜索，不是作者实体或消歧；支持提交日期范围。"""
        expression = f'au:"{literal(author)}"'
        expression += date_suffix(submitted_from, submitted_to)
        return self._pages(
            expression, budget_for(self, page_size, max_pages, max_results)
        )

    def search_category_pages(
        self,
        categories: Sequence[str],
        *,
        submitted_from: date | None = None,
        submitted_to: date | None = None,
        page_size: int | None = None,
        max_pages: int | None = None,
        max_results: int | None = None,
    ) -> AsyncIterator:
        """按分类 OR 检索，可与提交日期范围组合；不接入顶层收集器。"""
        expression = build_category_query(categories) + date_suffix(
            submitted_from, submitted_to
        )
        return self._pages(
            expression, budget_for(self, page_size, max_pages, max_results)
        )


def normalize_id(value: str) -> str:
    text = text_input(value, "arXiv ID")
    text = re.sub(r"^https?://(?:export\.)?arxiv\.org/(?:abs|pdf)/", "", text)
    text = text.removesuffix(".pdf")
    if not _ID.fullmatch(text):
        raise ValueError("arXiv ID 格式不合法")
    return text


def literal(value: str) -> str:
    value = text_input(value, "作者")
    return value.replace("\\", "\\\\").replace('"', '\\"')


def date_suffix(start: date | None, end: date | None) -> str:
    if start is None and end is None:
        return ""
    if any(value is not None and type(value) is not date for value in (start, end)):
        raise ValueError("日期必须是 datetime.date")
    if start and end and start > end:
        raise ValueError("起始日期不能晚于结束日期")
    lower, upper = start or date.min, end or date.max
    return (
        f" AND submittedDate:[{lower.year:04d}{lower.month:02d}{lower.day:02d}0000"
        f" TO {upper.year:04d}{upper.month:02d}{upper.day:02d}2359]"
    )
