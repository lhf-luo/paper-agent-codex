"""Semantic Scholar 的标识符、标题解析、作者及引用能力。"""

from collections.abc import Sequence
from dataclasses import replace
from urllib.parse import quote

from literature_search.errors import ProviderRequestError, ProviderResponseError
from literature_search.providers.author_pagination import AuthorBatch, iterate_authors
from literature_search.providers.capability_models import (
    AuthorPage,
    LookupItem,
    TitleMatch,
    budget_for,
    decode,
    text_input,
)
from literature_search.search.models import SearchPage
from literature_search.search.pagination import PageBatch, iterate_pages

from .capability_parser import (
    author_response,
    batch_papers,
    paper_identifier,
    paper_page,
    title_match,
)
from .parser import parse_paper
from .query import FIELDS


class SemanticScholarCapabilities:
    async def _cap_request(self, path, params=None, *, body=None):
        headers = {}
        if key := self.credential("api_key"):
            headers["x-api-key"] = key
        url = f"https://api.semanticscholar.org/graph/v1/{path}"
        options = dict(
            provider=self.provider_id,
            use_proxy=self.use_proxy,
            min_interval=1.0,
            accept="application/json",
            headers=headers,
        )
        if body is not None:
            return await self._transport.request_text(
                "POST", url, params or {}, json_body=body, **options
            )
        return await self._transport.get_text(url, params or {}, **options)

    async def lookup(self, identifier: str):
        """paperId/DOI/ARXIV/MAG/ACL/PMID/PMCID/URL/CorpusId，404 为未命中。"""
        identifier = paper_identifier(identifier)
        try:
            raw, _ = await self._cap_request(
                f"paper/{quote(identifier, safe='')}", {"fields": FIELDS}
            )
        except ProviderRequestError as error:
            if error.status_code == 404:
                return None
            raise
        return decode(raw, "Semantic Scholar", parse_paper)

    async def lookup_many(self, identifiers: Sequence[str]) -> tuple[LookupItem, ...]:
        """分批 POST /paper/batch，每批最多 500；保持输入顺序及 null 未命中。"""
        if isinstance(identifiers, str) or not identifiers:
            raise ValueError("identifiers 必须是非空标识符序列")
        ids = tuple(paper_identifier(value) for value in identifiers)
        results = []
        for offset in range(0, len(ids), 500):
            chunk = ids[offset : offset + 500]
            raw, _ = await self._cap_request(
                "paper/batch", {"fields": FIELDS}, body={"ids": list(chunk)}
            )
            records = decode(raw, "Semantic Scholar", batch_papers)
            if len(records) != len(chunk):
                raise ProviderResponseError("Semantic Scholar 批量查询响应条数不一致")
            results.extend(
                LookupItem(original, record)
                for original, record in zip(
                    identifiers[offset : offset + 500], records, strict=True
                )
            )
        return tuple(results)

    async def match_title(self, title: str) -> TitleMatch:
        """返回单个最佳标题匹配及来源评分；相似度不足的 404 返回空匹配。"""
        title = text_input(title, "标题")
        if len(title) > 500:
            raise ValueError("标题匹配最多 500 字符")
        try:
            raw, _ = await self._cap_request(
                "paper/search/match", {"query": title, "fields": FIELDS}
            )
        except ProviderRequestError as error:
            if error.status_code == 404:
                return TitleMatch(title, None)
            raise
        paper, score = decode(raw, "Semantic Scholar", title_match)
        return TitleMatch(title, paper, score)

    def search_authors(
        self, name: str, *, page_size=None, max_pages=None, max_results=None
    ):
        """姓名查询返回作者候选，不自动消歧。"""
        name = text_input(name, "作者姓名")
        budget = budget_for(self, page_size, max_pages, max_results)

        async def fetch(token, size):
            offset = int(token) if token else 0
            raw, url = await self._cap_request(
                "author/search",
                {
                    "query": name,
                    "fields": "name,url,affiliations,externalIds,paperCount",
                    "limit": size,
                    "offset": offset,
                },
            )
            authors, total, following = decode(raw, "Semantic Scholar", author_response)
            if following is not None and following <= offset:
                raise ProviderResponseError("Semantic Scholar 作者 offset 未推进")
            page = AuthorPage(self.provider_id, authors, total, 1, url)
            return AuthorBatch(page, str(following) if following is not None else None)

        return iterate_authors(budget, fetch)

    def author_papers(
        self, author_id: str, *, page_size=None, max_pages=None, max_results=None
    ):
        """按明确的 Semantic Scholar 作者 ID 查询其论文。"""
        if not isinstance(author_id, str) or not author_id.isdigit():
            raise ValueError("需要 Semantic Scholar 数字作者 ID")
        return self._offset_papers(
            f"author/{author_id}/papers",
            budget_for(self, page_size, max_pages, max_results),
        )

    def reference_pages(
        self, identifier: str, *, page_size=None, max_pages=None, max_results=None
    ):
        """返回参考文献详情；无详情的引用边不捏造 ProviderPaper，但继续按远端 next 翻页。"""
        key = quote(paper_identifier(identifier), safe="")
        budget = budget_for(self, page_size, max_pages, max_results)
        budget = replace(budget, page_size=min(budget.page_size, 100))
        return self._offset_papers(f"paper/{key}/references", budget, "citedPaper")

    def citation_pages(
        self, identifier: str, *, page_size=None, max_pages=None, max_results=None
    ):
        """返回被引论文详情，与参考文献方向相反。"""
        key = quote(paper_identifier(identifier), safe="")
        budget = budget_for(self, page_size, max_pages, max_results)
        budget = replace(budget, page_size=min(budget.page_size, 100))
        return self._offset_papers(f"paper/{key}/citations", budget, "citingPaper")

    def _offset_papers(self, path, budget, edge=None):
        async def fetch(token, size):
            offset = int(token) if token else 0
            raw, url = await self._cap_request(
                path, {"fields": FIELDS, "limit": min(size, 1000), "offset": offset}
            )
            records, total, following = decode(
                raw, "Semantic Scholar", lambda value: paper_page(value, edge)
            )
            if following is not None and following <= offset:
                raise ProviderResponseError("Semantic Scholar 论文 offset 未推进")
            page = SearchPage(self.provider_id, records, total, 1, size, url)
            return PageBatch(page, str(following) if following is not None else None)

        return iterate_pages(budget, fetch)
