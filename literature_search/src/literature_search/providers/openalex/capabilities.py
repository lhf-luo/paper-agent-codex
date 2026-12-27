"""OpenAlex 标识符、作者及引用关系能力；不还原摘要。"""

import re
from urllib.parse import quote

from literature_search.errors import ProviderRequestError
from literature_search.providers.author_pagination import AuthorBatch, iterate_authors
from literature_search.providers.capability_models import (
    Author,
    AuthorPage,
    budget_for,
    decode,
    object_value,
    text_input,
)
from literature_search.search.models import SearchPage
from literature_search.search.pagination import PageBatch, iterate_pages

from .parser import parse_response, parse_work


class OpenAlexCapabilities:
    async def _cap_request(self, path, params=None):
        params = dict(params or {})
        for key in ("api_key", "mailto"):
            if value := self.credential(key):
                params[key] = value
        return await self._transport.get_text(
            f"https://api.openalex.org/{path}",
            params,
            provider=self.provider_id,
            use_proxy=self.use_proxy,
            min_interval=0.2,
            accept="application/json",
            sensitive_params=("api_key", "mailto"),
        )

    async def lookup(self, identifier: str):
        """OpenAlex ID/DOI/PMID/PMCID/MAG；未命中返回 None，不补其他来源。"""
        identifier = work_identifier(identifier)
        try:
            raw, _ = await self._cap_request(f"works/{quote(identifier, safe='')}")
        except ProviderRequestError as error:
            if error.status_code == 404:
                return None
            raise
        return decode(raw, "OpenAlex", parse_work)

    def search_authors(
        self, name: str, *, page_size=None, max_pages=None, max_results=None
    ):
        """姓名查询返回作者实体候选，不自动消歧。"""
        name = text_input(name, "作者姓名")
        budget = budget_for(self, page_size, max_pages, max_results)

        async def fetch(token, size):
            raw, url = await self._cap_request(
                "authors", {"search": name, "per-page": size, "cursor": token or "*"}
            )
            authors, total, following = decode(raw, "OpenAlex", author_response)
            page = AuthorPage(self.provider_id, authors, total, 1, url)
            return AuthorBatch(page, following)

        return iterate_authors(budget, fetch)

    def author_papers(
        self, author_id: str, *, page_size=None, max_pages=None, max_results=None
    ):
        """按明确的 OpenAlex Author ID 获取论文，不根据姓名猜身份。"""
        author_id = entity_id(author_id, "A")
        return self._filter_pages(
            f"author.id:{author_id}",
            budget_for(self, page_size, max_pages, max_results),
        )

    def citation_pages(
        self, work_id: str, *, page_size=None, max_pages=None, max_results=None
    ):
        """查询引用了该 Work 的论文；输入必须为 Work ID。"""
        work_id = entity_id(work_id, "W")
        return self._filter_pages(
            f"cites:{work_id}", budget_for(self, page_size, max_pages, max_results)
        )

    async def reference_pages(
        self, identifier: str, *, page_size=None, max_pages=None, max_results=None
    ):
        """读取该来源 referenced_works，再仅在 OpenAlex 批量获取详情。"""
        paper = await self.lookup(identifier)
        if paper is not None:
            async for page in self.references_for_work(
                paper, page_size=page_size, max_pages=max_pages, max_results=max_results
            ):
                yield page

    async def references_for_work(
        self, paper, *, page_size=None, max_pages=None, max_results=None
    ):
        """Expand an already resolved OpenAlex work without another lookup."""
        budget = budget_for(self, page_size, max_pages, max_results)
        ids = tuple(entity_id(value, "W") for value in paper.referenced_works)

        async def fetch(token, size):
            offset = int(token) if token else 0
            chunk = ids[offset : offset + min(size, 100)]
            if chunk:
                raw, url = await self._cap_request(
                    "works",
                    {"filter": "openalex:" + "|".join(chunk), "per-page": len(chunk)},
                )
                records, _, _ = parse_response(raw)
            else:
                records, url = (), f"https://api.openalex.org/works/{paper.source_id}"
            page = SearchPage(
                self.provider_id,
                records,
                len(ids),
                1,
                size,
                url,
                truncated=len(records) < len(chunk),
                warnings=("total 为该记录的参考文献 ID 数；部分详情可能未返回。",),
            )
            following = offset + len(chunk)
            return PageBatch(page, str(following) if following < len(ids) else None)

        async for page in iterate_pages(budget, fetch):
            yield page

    def _filter_pages(self, condition, budget):
        async def fetch(token, size):
            raw, url = await self._cap_request(
                "works", {"filter": condition, "per-page": size, "cursor": token or "*"}
            )
            papers, total, following = parse_response(raw)
            page = SearchPage(
                self.provider_id, papers, total, 1, size, url, source_total=total
            )
            return PageBatch(page, following)

        return iterate_pages(budget, fetch)


def entity_id(value: str, prefix: str) -> str:
    value = re.sub(
        r"^https?://(?:api\.)?openalex\.org/", "", text_input(value), flags=re.I
    )
    if not re.fullmatch(f"{prefix}[0-9]+", value, re.I):
        raise ValueError(f"需要 OpenAlex {prefix} 类型 ID")
    return value.upper()


def work_identifier(value: str) -> str:
    value = text_input(value, "论文标识符")
    if re.match(r"https?://(?:api\.)?openalex\.org/", value, re.I) or re.fullmatch(
        r"W\d+", value, re.I
    ):
        return entity_id(value, "W")
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "doi:", value, flags=re.I)
    if value.startswith("10."):
        value = "doi:" + value
    if not re.fullmatch(
        r"(?:doi:10\.\S+/\S+|pmid:\d+|pmcid:PMC\d+|mag:\d+)", value, re.I
    ):
        raise ValueError("不支持的 OpenAlex 论文标识符")
    return value


def author_response(value):
    value = object_value(value)
    meta, records = value["meta"], value["results"]
    authors = []
    for record in records:
        name = record["display_name"]
        source_id = entity_id(record["id"], "A")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("作者缺少名称")
        authors.append(
            Author("openalex", source_id, name, record["id"], {"openalex": record})
        )
    total = meta["count"]
    if type(total) is not int or total < 0:
        raise ValueError("作者 count 无效")
    following = meta.get("next_cursor")
    if following is not None and not isinstance(following, str):
        raise ValueError("作者 next_cursor 必须是字符串")
    return tuple(authors), total, following or None
