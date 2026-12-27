"""DBLP JSON 响应映射；兼容单对象/数组形式，保留缺失而不捏造摘要。"""

import json
import re
from html import unescape

from literature_search.errors import ProviderResponseError
from literature_search.models import PaperMetadata, ProviderPaper
from literature_search.providers.parse_guard import ensure_not_block_page


def parse_response(raw: str, offset: int) -> tuple[tuple[ProviderPaper, ...], int, int]:
    """返回原始候选论文、官方候选总数、已读取原始条数。"""
    ensure_not_block_page(raw, "DBLP")
    try:
        payload = json.loads(raw)
        result = payload["result"]
        hits = result["hits"]
        total = nonnegative_int(hits["@total"])
        first = nonnegative_int(hits["@first"])
        sent = nonnegative_int(hits["@sent"])
        if first != offset:
            raise ValueError("响应 @first 与请求偏移量不一致")
        raw_hits = hits.get("hit", [])
        if isinstance(raw_hits, dict):
            raw_hits = [raw_hits]
        if not isinstance(raw_hits, list) or len(raw_hits) != sent:
            raise ValueError("hit 条数与 @sent 不一致")
        if sent and first + sent > total:
            raise ValueError("当前页候选数量超出声明的总数")
        if not sent and offset < total:
            raise ValueError("空页却仍声明有候选结果，无法推进分页")
        papers = tuple(parse_hit(hit) for hit in raw_hits)
        return papers, total, sent
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise ProviderResponseError(f"DBLP JSON 响应无效：{error}") from error


def parse_hit(hit: dict) -> ProviderPaper:
    info = hit["info"]
    key = info["key"]
    title = text(info["title"])
    if not isinstance(key, str) or not key.strip() or not title:
        raise ValueError("DBLP 记录缺少有效 key/title")
    author_container = info.get("authors", {})
    authors, author_pids = author_entries(author_container.get("author"))
    urls = tuple(
        url for url in values(info.get("ee")) if url.startswith(("http://", "https://"))
    )
    doi = text(info.get("doi"))
    if doi:
        doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi, flags=re.I)
    else:
        doi_url = next(
            (url for url in urls if re.match(r"https?://(?:dx\.)?doi\.org/", url)), None
        )
        doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi_url) if doi_url else None
    year = text(info.get("year"))
    return ProviderPaper(
        provider="dblp",
        source_id=key,
        metadata=PaperMetadata(
            title=title,
            authors=authors,
            doi=doi.casefold() if doi else None,
            year=int(year) if year else None,
            venue=text(info.get("venue")),
            external_urls=urls,
            landing_url=text(info.get("url")) or f"https://dblp.org/rec/{key}",
            pdf_url=next(
                (url for url in urls if re.search(r"\.pdf(?:[?#]|$)", url, re.I)), None
            ),
        ),
        extras={
            "dblp": {
                key_: value
                for key_, value in {
                    "dblp_key": key,
                    "author_pids": author_pids,
                    "volume": text(info.get("volume")),
                    "number": text(info.get("number")),
                    "pages": text(info.get("pages")),
                    "publisher": text(info.get("publisher")),
                }.items()
                if value
            }
        },
    )


def author_entries(value: object) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """作者名与 PID 分开保留；DBLP 不保证每个作者都有 PID。"""
    entries = value if isinstance(value, list) else [value]
    names: list[str] = []
    pids: list[str] = []
    for entry in entries:
        name = text(entry)
        if name:
            names.append(name)
        if isinstance(entry, dict):
            pid = entry.get("@pid")
            if isinstance(pid, str) and pid.strip():
                pids.append(pid.strip())
    return tuple(names), tuple(pids)


def nonnegative_int(value: object) -> int:
    if isinstance(value, bool) or not re.fullmatch(r"\d+", str(value)):
        raise ValueError("计数必须是非负整数")
    return int(value)


def text(value: object) -> str | None:
    if isinstance(value, dict):
        value = value.get("text") or value.get("name") or value.get("value")
    if not isinstance(value, str):
        return None
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", value)).split()) or None


def values(value: object) -> tuple[str, ...]:
    if isinstance(value, list):
        return tuple(item for entry in value for item in values(entry))
    item = text(value)
    return (item,) if item else ()
