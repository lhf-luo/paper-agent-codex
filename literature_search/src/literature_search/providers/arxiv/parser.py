"""arXiv Atom XML 解析；保留分页游标和窗口截断信息。"""

import re
from datetime import datetime
from xml.etree import ElementTree as ET

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring

from literature_search.errors import ProviderResponseError
from literature_search.models import PaperMetadata, ProviderPaper
from literature_search.providers.parse_guard import ensure_not_block_page
from literature_search.search.models import SearchPage
from literature_search.search.pagination import PageBatch

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
    "os": "http://a9.com/-/spec/opensearch/1.1/",
}
ID_PATTERN = re.compile(r"(?:https?://(?:export\.)?arxiv\.org/abs/)(.+?)(?:v(\d+))?$")
WINDOW_LIMIT = 30_000


def parse_feed(
    xml: str,
    request_url: str,
    *,
    offset: int,
    page_size: int,
) -> PageBatch:
    """安全解析 XML，按原始 entry 数推进内部偏移量并报告窗口截断。"""
    ensure_not_block_page(xml, "arXiv")
    try:
        feed = fromstring(xml, forbid_dtd=True)
        if feed.tag != f"{{{NS['atom']}}}feed":
            raise ProviderResponseError("arXiv 响应不是 Atom feed")
        entries = feed.findall("atom:entry", NS)
        papers = tuple(parse_entry(entry) for entry in entries)
        total = read_count(feed, "totalResults")
        server_offset = read_count(feed, "startIndex")
        server_size = read_count(feed, "itemsPerPage")
        if server_offset is not None and server_offset != offset:
            raise ProviderResponseError("arXiv 响应偏移量与请求不一致")
        following = offset + len(entries)
        has_more = following < total if total is not None else len(entries) == page_size
        if not entries and has_more:
            raise ProviderResponseError("arXiv 返回空页但声明仍有结果，无法推进分页")
        next_token = (
            str(following)
            if entries and has_more and following < WINDOW_LIMIT
            else None
        )
        page = SearchPage(
            provider="arxiv",
            papers=papers,
            total=total,
            source_total=total,
            page_number=1,
            page_size=server_size if server_size is not None else page_size,
            request_url=request_url,
            truncated=has_more and following >= WINDOW_LIMIT,
        )
        return PageBatch(page, next_token)
    except (ET.ParseError, DefusedXmlException, ValueError) as error:
        raise ProviderResponseError(f"arXiv XML 响应无效：{error}") from error


def parse_entry(entry: ET.Element) -> ProviderPaper:
    """提取论文元数据；识别 HTTP 200 中的 API 错误条目，不静默丢记录。"""
    source_id = text(entry, "atom:id") or ""
    title = text(entry, "atom:title") or ""
    if "/api/errors" in source_id or (source_id == "" and title.lower() == "error"):
        raise ProviderResponseError(
            f"arXiv API 错误：{text(entry, 'atom:summary') or title}"
        )
    match = ID_PATTERN.fullmatch(source_id)
    if not title or not match:
        raise ProviderResponseError("arXiv entry 缺少有效标题或论文 ID")
    pdf = next(
        (
            link.get("href")
            for link in entry.findall("atom:link", NS)
            if link.get("type") == "application/pdf" or link.get("title") == "pdf"
        ),
        None,
    )
    primary = entry.find("arxiv:primary_category", NS)
    authors = entry.findall("atom:author", NS)
    categories = tuple(
        category.get("term")
        for category in entry.findall("atom:category", NS)
        if category.get("term")
    )
    updated_at = read_date(entry, "atom:updated")
    extras = {
        "arxiv": {
            "categories": categories,
            "primary_category": primary.get("term") if primary is not None else None,
            "journal_reference": text(entry, "arxiv:journal_ref"),
            "comment": text(entry, "arxiv:comment"),
            "submitted_at": read_date(entry, "atom:published"),
            "updated_at": updated_at,
            "affiliations": tuple(
                value
                for author in authors
                if (value := text(author, "arxiv:affiliation"))
            ),
            "report_number": text(entry, "arxiv:report-no"),
        }
    }
    return ProviderPaper(
        provider="arxiv",
        source_id=source_id,
        metadata=PaperMetadata(
            title=title,
            authors=tuple(
                name for author in authors if (name := text(author, "atom:name"))
            ),
            year=updated_at.year if updated_at is not None else None,
            abstract=text(entry, "atom:summary"),
            doi=text(entry, "arxiv:doi"),
            arxiv_id=match.group(1),
            landing_url=source_id,
            pdf_url=pdf,
        ),
        version=int(match.group(2)) if match.group(2) else None,
        extras=extras,
    )


def text(element: ET.Element, path: str) -> str | None:
    child = element.find(path, NS)
    if child is None:
        return None
    return " ".join("".join(child.itertext()).split()) or None


def read_count(feed: ET.Element, name: str) -> int | None:
    value = text(feed, f"os:{name}")
    if value is None:
        return None
    count = int(value)
    if count < 0:
        raise ValueError(f"{name} 不能为负数")
    return count


def read_date(entry: ET.Element, path: str) -> datetime | None:
    value = text(entry, path)
    return datetime.fromisoformat(value) if value else None
