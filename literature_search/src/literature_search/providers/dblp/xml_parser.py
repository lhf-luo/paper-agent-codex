"""DBLP 单条书目及 PID XML；不假设 PID JSON 存在稳定格式。"""

from xml.etree import ElementTree as ET

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring

from literature_search.errors import ProviderResponseError
from literature_search.models import ProviderPaper
from literature_search.providers.parse_guard import ensure_not_block_page

from .parser import parse_hit

_TYPES = {
    "article",
    "inproceedings",
    "proceedings",
    "book",
    "incollection",
    "phdthesis",
    "mastersthesis",
    "www",
    "data",
}


def parse_records(raw: str) -> tuple[ProviderPaper, ...]:
    """支持 /rec/{key}.xml 和 /pid/{pid}.xml；保留全部实际返回条目。"""
    ensure_not_block_page(raw, "DBLP")
    try:
        root = fromstring(raw)
        if root.tag not in ("dblp", "dblpperson") and root.tag not in _TYPES:
            raise ValueError("不是 DBLP 记录或作者 XML")
        records = (
            [root]
            if root.tag in _TYPES
            else [node for node in root.iter() if node.tag in _TYPES]
        )
        return tuple(record(node) for node in records)
    except (
        ValueError,
        TypeError,
        KeyError,
        ET.ParseError,
        DefusedXmlException,
    ) as error:
        raise ProviderResponseError(f"DBLP XML 响应无法解析：{error}") from error


def record(node: ET.Element) -> ProviderPaper:
    def texts(tag: str) -> list[str]:
        return ["".join(child.itertext()).strip() for child in node.findall(tag)]

    def first(tag: str) -> str | None:
        values = texts(tag)
        return values[0] if values else None

    info = {
        "key": node.get("key"),
        "title": first("title"),
        "authors": {"author": texts("author") or texts("editor")},
        "year": first("year"),
        "venue": first("booktitle") or first("journal"),
        "ee": texts("ee"),
        "doi": first("doi"),
        "volume": first("volume"),
        "number": first("number"),
        "pages": first("pages"),
        "publisher": first("publisher"),
    }
    return parse_hit({"info": info})
