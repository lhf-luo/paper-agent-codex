"""DBLP 作者、作者论文、记录 Key 与会议检索能力。"""

import re
from collections.abc import AsyncIterator
from urllib.parse import quote

from literature_search.errors import ProviderRequestError, ProviderResponseError
from literature_search.providers.author_pagination import AuthorBatch, iterate_authors
from literature_search.providers.capability_models import (
    Author,
    AuthorPage,
    budget_for,
    decode,
    text_input,
)
from literature_search.search.models import SearchPage
from literature_search.search.pagination import PageBatch, iterate_pages

from .parser import parse_response, text
from .xml_parser import parse_records


class DblpCapabilities:
    async def _cap_request(self, path: str, params=None, *, accept="application/json"):
        return await self._transport.get_text(
            f"https://dblp.org/{path}",
            params or {},
            provider=self.provider_id,
            use_proxy=self.use_proxy,
            min_interval=1.6,
            accept=accept,
        )

    async def lookup(self, key: str):
        """按 DBLP Key 读原始书目 XML；404 返回 None，不通过标题猜测。"""
        key = safe_key(key)
        try:
            raw, _ = await self._cap_request(
                f"rec/{quote(key, safe='/')}.xml", accept="application/xml"
            )
        except ProviderRequestError as error:
            if error.status_code == 404:
                return None
            raise
        papers = parse_records(raw)
        return next((p for p in papers if p.source_id == key), None)

    def search_authors(
        self, name: str, *, page_size=None, max_pages=None, max_results=None
    ):
        """姓名查询返回候选作者页，不自动进行同名消歧。"""
        name = text_input(name, "作者姓名")
        budget = budget_for(self, page_size, max_pages, max_results)

        async def fetch(token, size):
            offset = int(token) if token else 0
            raw, url = await self._cap_request(
                "search/author/api",
                {"q": name, "h": size, "f": offset, "format": "json"},
            )
            authors, total, sent, first = decode(raw, "DBLP", parse_authors)
            if first != offset or (not sent and offset < total):
                raise ProviderResponseError("DBLP 作者分页没有推进或偏移不一致")
            following = offset + sent
            page = AuthorPage(self.provider_id, authors, total, 1, url)
            return AuthorBatch(page, str(following) if following < total else None)

        return iterate_authors(budget, fetch)

    def author_papers(
        self, pid: str, *, page_size=None, max_pages=None, max_results=None
    ) -> AsyncIterator[SearchPage]:
        """读取作者 PID XML，再本地分页；只保证包含服务器实际返回的记录。"""
        pid = safe_key(pid)
        budget = budget_for(self, page_size, max_pages, max_results)
        papers = None
        url = ""

        async def fetch(token, size):
            nonlocal papers, url
            if papers is None:
                raw, url = await self._cap_request(
                    f"pid/{quote(pid, safe='/')}.xml", accept="application/xml"
                )
                papers = parse_records(raw)
            offset = int(token) if token else 0
            following = offset + size
            page = SearchPage(
                self.provider_id,
                papers[offset:following],
                len(papers),
                1,
                size,
                url,
                warnings=("总数仅为 PID XML 实际返回的记录数，不保证作者档案完整。",),
            )
            return PageBatch(page, str(following) if following < len(papers) else None)

        return iterate_pages(budget, fetch)

    def search_venue_pages(
        self,
        venue: str,
        *,
        year: int | None = None,
        page_size=None,
        max_pages=None,
        max_results=None,
    ):
        """按会议/期刊名称词元查询；非严格 venue 身份解析，可限定单年。"""
        tokens = re.findall(r"[^\W_]+", text_input(venue, "会议/期刊"))
        if not tokens:
            raise ValueError("会议名称必须包含字母或数字")
        query = " ".join(f"venue:{token}" for token in tokens)
        if year is not None:
            if type(year) is not int or not 1 <= year <= 9999:
                raise ValueError("year 必须是有效年份")
            query += f" year:{year}"
        budget = budget_for(self, page_size, max_pages, max_results)

        async def fetch(token, size):
            offset = int(token) if token else 0
            raw, url = await self._cap_request(
                "search/publ/api",
                {"q": query, "h": size, "f": offset, "format": "json"},
            )
            papers, total, sent = parse_response(raw, offset)
            page = SearchPage(
                self.provider_id, papers, total, 1, size, url, source_total=total
            )
            return PageBatch(
                page, str(offset + sent) if offset + sent < total else None
            )

        return iterate_pages(budget, fetch)


def safe_key(value: str) -> str:
    value = text_input(value, "DBLP Key/PID")
    if not re.fullmatch(r"[A-Za-z0-9_.:/-]+", value) or any(
        part in (".", "..", "") for part in value.split("/")
    ):
        raise ValueError("DBLP Key/PID 格式不合法")
    return value


def parse_authors(payload):
    hits = payload["result"]["hits"]
    total, sent = int(hits["@total"]), int(hits["@sent"])
    entries = hits.get("hit", [])
    if isinstance(entries, dict):
        entries = [entries]
    if not isinstance(entries, list) or len(entries) != sent or min(total, sent) < 0:
        raise ValueError("DBLP 作者响应条数不一致")
    authors = []
    for entry in entries:
        info = entry["info"]
        url, name = text(info.get("url")), text(info.get("author"))
        if not url or "/pid/" not in url or not name:
            raise ValueError("DBLP 作者缺少 PID 或名称")
        pid = url.split("/pid/", 1)[1].removesuffix(".html")
        authors.append(Author("dblp", pid, name, url, {"dblp": info}))
    return tuple(authors), total, sent, int(hits["@first"])
