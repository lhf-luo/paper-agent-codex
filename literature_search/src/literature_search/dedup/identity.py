"""确定去重的标识符与标题键；规范化规则由所有 Provider 共用。"""

import re
import unicodedata

from literature_search.models import ProviderPaper

_DOI_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_ARXIV_PREFIX = re.compile(
    r"^(?:arxiv:\s*|https?://(?:www\.|export\.)?arxiv\.org/(?:abs|pdf)/)", re.I
)
_ARXIV_ID = re.compile(r"(\d{4}\.\d{4,5}|[a-z][a-z.\-\d]*/\d{7})(?:v\d+)?")


def normalize_doi(value: str | None) -> str | None:
    """去除 DOI 前缀、空白并统一小写；非法或空值返回 None。"""
    if not isinstance(value, str):
        return None
    text = _DOI_PREFIX.sub("", value.strip()).strip().rstrip("/")
    return text.casefold() if re.fullmatch(r"10\.\d+/\S+", text) else None


def normalize_arxiv_id(value: str | None, *, keep_version: bool = False) -> str | None:
    """去重用基础 ID；按指定版本查询时保留版本号。"""
    if not isinstance(value, str):
        return None
    text = _ARXIV_PREFIX.sub("", value.strip()).casefold()
    text = re.split(r"[?#]", text, maxsplit=1)[0].rstrip("/").removesuffix(".pdf")
    match = _ARXIV_ID.fullmatch(text)
    if not match:
        return None
    return match[0] if keep_version else match[1]


def arxiv_from_doi(value: str | None, *, keep_version: bool = False) -> str | None:
    doi = normalize_doi(value)
    if doi and doi.startswith("10.48550/arxiv."):
        return normalize_arxiv_id(
            doi.removeprefix("10.48550/arxiv."), keep_version=keep_version
        )
    return None


def normalize_title(value: str) -> str:
    """统一排版标点和空白，区分 C、C++、C# 等技术名称。

    该函数是去重专用规范；Provider 解析时仍可做来源特有的清理，
    但不能各自实现一套去重规范化。
    """
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value).casefold()
    tokens = re.findall(r"[^\W_]+[+#]*", text, re.UNICODE)
    return " ".join(tokens)


def dedup_keys(paper: ProviderPaper) -> tuple[str, ...]:
    """按匹配优先级生成键。来源原生 ID 只在其所属来源内有效。"""
    keys: list[str] = []
    source_id = paper.source_id.strip()
    if paper.provider.strip() and source_id:
        keys.append(f"source:{paper.provider}:{source_id}")
    doi = normalize_doi(paper.metadata.doi)
    if doi:
        keys.append(f"doi:{doi}")
    arxiv_id = normalize_arxiv_id(paper.metadata.arxiv_id)
    if not arxiv_id and paper.provider == "arxiv":
        arxiv_id = normalize_arxiv_id(source_id)
    if not arxiv_id:
        arxiv_id = arxiv_from_doi(doi)
    if arxiv_id:
        keys.append(f"arxiv:{arxiv_id}")
    title = normalize_title(paper.metadata.title)
    if title:
        keys.append(f"title:{title}")
    return tuple(keys)
