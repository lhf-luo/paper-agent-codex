"""Adapter for the optional internal dblp_local_search service."""

import json
import os
import re
from collections.abc import AsyncIterator
from urllib.parse import urlsplit

from literature_search.dedup.identity import normalize_arxiv_id, normalize_doi
from literature_search.errors import ProviderConfigurationError, ProviderResponseError
from literature_search.models import PaperMetadata, ProviderPaper
from literature_search.providers.author_pagination import AuthorBatch, iterate_authors
from literature_search.providers.base import BaseProvider, SearchCapabilities
from literature_search.providers.capability_models import (
    Author,
    AuthorPage,
    budget_for,
    text_input,
)
from literature_search.search.models import SearchPage, SearchRequest
from literature_search.search.pagination import PageBatch, iterate_pages

URL_ENV = "LITERATURE_SEARCH_DBLP_LOCAL_URL"
MIN_YEAR = 2020


def service_url() -> str | None:
    value = os.getenv(URL_ENV, "").strip().rstrip("/")
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        if (
            parts.scheme not in ("http", "https")
            or not host
            or not host.strip("0.")
            or host == "::"
            or parts.port == 0
            or parts.username is not None
            or parts.query
            or parts.fragment
            or any(c.isspace() for c in host)
        ):
            return None
    except ValueError:
        return None
    return value


class DblpLocalProvider(BaseProvider):
    provider_id = "dblp_local"
    capabilities = SearchCapabilities(title=True, phrase=True, year=True, venue=True)
    dedup_priority = 20
    supports_author_search = True

    @classmethod
    def supports(cls, request: SearchRequest) -> bool:
        if not super().supports(request) or not service_url():
            return False
        q = request.single_query()
        return (
            (not request.submitted_to or request.submitted_to.year >= MIN_YEAR)
            and _valid_venues(request.venues)
            and all(
                len(group) <= 12
                and all(
                    len(t.text) <= 300 and re.search(r"[^\W_]", t.text) for t in group
                )
                for group in (q.all_of, q.any_of, q.none_of)
            )
        )

    async def _request(self, path, *, params=None, body=None):
        base = service_url()
        if not base:
            raise ProviderConfigurationError(
                self.provider_id, ("url",), {"url": URL_ENV}
            )
        raw, endpoint = await self._transport.request_text(
            "GET" if body is None else "POST",
            f"{base}/v1/{path}",
            params or {},
            provider=self.provider_id,
            min_interval=0,
            json_body=body,
            sensitive_params=("cursor", "name", "doi", "key"),
        )
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise ProviderResponseError("DBLP Local 响应不是有效 JSON") from exc
        if not isinstance(data, dict):
            raise ProviderResponseError("DBLP Local 响应必须为对象")
        return data, endpoint

    async def dataset(self):
        data, _ = await self._request("dataset")
        for field in ("paper_count", "author_count"):
            if type(data.get(field)) is not int or data[field] < 0:
                raise ProviderResponseError("DBLP Local 数据集计数无效")
        return data

    async def lookup(self, key: str) -> ProviderPaper | None:
        key = text_input(key, "DBLP Key")
        if len(key) > 1000:
            raise ValueError("DBLP Key 过长")
        data, _ = await self._request("papers/lookup", params={"key": key})
        records = _items(data)
        if not records:
            return None
        if len(records) != 1 or records[0].source_id != key:
            raise ProviderResponseError("DBLP Local 返回的 Key 不匹配")
        return records[0]

    async def lookup_doi(self, doi: str) -> tuple[ProviderPaper, ...]:
        """One DOI can have multiple DBLP keys; retain all exact matches."""
        value = normalize_doi(doi)
        if not value or len(value) > 1000:
            raise ValueError("无效的 DOI")
        data, _ = await self._request("papers/lookup", params={"doi": value})
        records = _items(data)
        if any(p.metadata.doi != value for p in records):
            raise ProviderResponseError("DBLP Local 返回的 DOI 不匹配")
        return records

    def search_authors(self, name, *, page_size=None, max_pages=None, max_results=None):
        name = text_input(name, "作者姓名")
        if len(name) > 300 or not re.search(r"[^\W_]", name):
            raise ValueError("无效的作者姓名")
        budget = budget_for(self, page_size, max_pages, max_results)

        async def fetch(token, size):
            params = {"name": name, "page_size": size}
            if token:
                params["cursor"] = token
            data, url = await self._request("authors/search", params=params)
            total, cursor = _page_info(data)
            authors = []
            for row in data["items"]:
                if (
                    not isinstance(row, dict)
                    or type(row.get("author_id")) is not int
                    or row["author_id"] < 1
                    or not isinstance(row.get("name"), str)
                    or not row["name"].strip()
                ):
                    raise ProviderResponseError("DBLP Local 作者记录无效")
                pid = row.get("pid")
                authors.append(
                    Author(
                        self.provider_id,
                        str(row["author_id"]),
                        row["name"],
                        extras={
                            "pid": pid,
                            "identity_verified": bool(pid)
                            and row.get("identity_verified") is True,
                        },
                    )
                )
            return AuthorBatch(
                AuthorPage(self.provider_id, tuple(authors), total, 1, url), cursor
            )

        return iterate_authors(budget, fetch)

    def author_papers(self, author_id, **options):
        if (
            not re.fullmatch(r"[1-9][0-9]{0,18}", str(author_id))
            or int(author_id) > 2**63 - 1
        ):
            raise ValueError("请使用本地作者候选返回的数字 ID")
        return self.browse(author_id=int(author_id), **options)

    def search_venue_pages(self, venue, *, year=None, **options):
        return self.browse(
            venues=[text_input(venue, "会议或期刊")],
            year_from=year,
            year_to=year,
            **options,
        )

    def browse(
        self,
        *,
        author_id=None,
        venues=(),
        year_from=None,
        year_to=None,
        author_name=None,
        venue_text=None,
        page_size=None,
        max_pages=None,
        max_results=None,
    ):
        """Filter-only queries use the local API, never a fabricated search term."""
        terms = []
        for field, value in (("authors", author_name), ("venue", venue_text)):
            if value is not None:
                text = text_input(value, field)
                if len(text) > 300 or not re.search(r"[^\W_]", text):
                    raise ValueError("作者或会议检索词无效")
                terms.append({"text": text, "field": field, "phrase": False})
        if (
            not terms
            and author_id is None
            and not venues
            and year_from is None
            and year_to is None
        ):
            raise ValueError("至少指定作者、会议期刊或年份")
        if author_id is not None and (
            type(author_id) is not int or not 1 <= author_id <= 2**63 - 1
        ):
            raise ValueError("无效的作者 ID")
        if not _valid_venues(venues):
            raise ValueError("会议期刊最多 10 个，每个 1 到 300 字符")
        if any(
            type(y) is not int or not 1 <= y <= 9999
            for y in (year_from, year_to)
            if y is not None
        ) or (year_from and year_to and year_from > year_to):
            raise ValueError("无效的年份范围")
        if year_to and year_to < MIN_YEAR:
            raise ValueError("DBLP Local 仅收录 2020 年及以后记录")
        body = {
            "author_id": author_id,
            "venues": [v.strip() for v in venues],
            "year_from": year_from,
            "year_to": year_to,
            "include_total": False,
        }
        body["query"] = {"all_of": terms}
        return self._pages(body, budget_for(self, page_size, max_pages, max_results))

    def search_pages(self, request: SearchRequest) -> AsyncIterator[SearchPage]:
        self.require_supported(request)
        q = request.single_query()
        # Only the DBLP wire format needs a field on each term.
        body = {
            "query": {
                name: [
                    {"text": t.text, "phrase": t.phrase, "field": q.field.value}
                    for t in getattr(q, name)
                ]
                for name in ("all_of", "any_of", "none_of")
            },
            "year_from": request.submitted_from.year
            if request.submitted_from
            else None,
            "year_to": request.submitted_to.year if request.submitted_to else None,
            "venues": list(request.venues),
            "include_total": False,
        }
        return self._pages(body, self.page_budget(request))

    def _pages(self, body, budget):
        async def fetch(token: str | None, size: int) -> PageBatch:
            data, endpoint = await self._request(
                "papers/search", body={**body, "cursor": token, "page_size": size}
            )
            total, cursor = _page_info(data)
            page = SearchPage(
                provider=self.provider_id,
                papers=_items(data),
                total=total,
                page_number=1,
                page_size=size,
                request_url=endpoint,
            )
            return PageBatch(page, cursor)

        return iterate_pages(budget, fetch)


def _valid_venues(venues):
    return (
        isinstance(venues, (tuple, list))
        and len(venues) <= 10
        and all(isinstance(v, str) and v.strip() and len(v) <= 300 for v in venues)
    )


def _page_info(data):
    total, cursor = data.get("total"), data.get("next_cursor")
    if not isinstance(data.get("items"), list):
        raise ProviderResponseError("DBLP Local 缺少 items 数组")
    if total is not None and (type(total) is not int or total < 0):
        raise ProviderResponseError("DBLP Local 总数无效")
    if cursor is not None and (
        not isinstance(cursor, str)
        or not cursor.strip()
        or len(cursor) > 8192
        or not data["items"]
    ):
        raise ProviderResponseError("DBLP Local 分页游标无效")
    return total, cursor


def _items(data):
    if not isinstance(data.get("items"), list):
        raise ProviderResponseError("DBLP Local 缺少 items 数组")
    return tuple(_paper(row) for row in data["items"])


def _paper(row: dict) -> ProviderPaper:
    if not isinstance(row, dict) or not all(
        isinstance(row.get(k), str) and row[k].strip() for k in ("dblp_key", "title")
    ):
        raise ProviderResponseError("DBLP Local 缺少论文标识或标题")
    authors = row.get("authors", [])
    urls = row.get("external_urls", [])
    if not all(
        isinstance(a, list) and all(isinstance(s, str) for s in a)
        for a in (authors, urls)
    ):
        raise ProviderResponseError("DBLP Local 作者或外链格式错误")
    if any(
        row.get(k) is not None and not isinstance(row[k], str)
        for k in ("doi", "venue", "record_url")
    ) or (row.get("year") is not None and type(row["year"]) is not int):
        raise ProviderResponseError("DBLP Local 书目字段格式错误")
    arxiv_id = next(
        (aid for url in urls if (aid := normalize_arxiv_id(url, keep_version=True))),
        None,
    )
    return ProviderPaper(
        provider="dblp_local",
        source_id=row["dblp_key"],
        metadata=PaperMetadata(
            title=row["title"],
            authors=tuple(authors),
            year=row.get("year"),
            venue=row.get("venue"),
            doi=normalize_doi(row.get("doi")),
            arxiv_id=arxiv_id,
            pdf_url=next(
                (
                    u
                    for u in urls
                    if re.match(r"https?://", u, re.I)
                    and re.search(r"\.pdf(?:[?#]|$)", u, re.I)
                ),
                None,
            ),
            landing_url=row.get("record_url"),
            external_urls=tuple(urls),
        ),
    )
