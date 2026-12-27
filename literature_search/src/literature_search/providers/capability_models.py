"""Provider 专用能力的轻量返回类型，不接入 SearchRequest 或顶层调度。"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field

from literature_search.errors import ProviderRequestError, ProviderResponseError
from literature_search.models import ProviderPaper
from literature_search.providers.parse_guard import ensure_not_block_page
from literature_search.search.pagination import PageBudget


@dataclass(frozen=True)
class Author:
    """来源作者候选；姓名相同不代表同一人，不自动消歧。"""

    provider: str
    source_id: str
    name: str
    url: str | None = None
    extras: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class AuthorPage:
    provider: str
    authors: tuple[Author, ...]
    total: int | None
    page_number: int
    request_url: str
    truncated: bool = False


@dataclass(frozen=True)
class LookupItem:
    """批量查询中的单个输入；paper=None 为未命中，不代表执行失败。"""

    identifier: str
    paper: ProviderPaper | None


@dataclass(frozen=True)
class TitleMatch:
    """标题最佳匹配，不保证字符级相等；评分来自提供商，不跨查询比较。"""

    query: str
    paper: ProviderPaper | None
    score: float | None = None


def decode[T](raw: str, provider: str, convert: Callable[[object], T]) -> T:
    """共用 JSON 解析与反爬识别；结构异常不伪装成未命中。"""
    ensure_not_block_page(raw, provider)
    try:
        return convert(json.loads(raw))
    except (ValueError, TypeError, KeyError, AttributeError, IndexError) as error:
        raise ProviderResponseError(f"{provider} 响应无法解析：{error}") from error


def object_value(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValueError("期望 JSON 对象")
    return value


def text_input(value: str, label: str = "查询") -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label}不能为空")
    return value.strip()


def budget_for(
    provider, page_size=None, max_pages=None, max_results=None
) -> PageBudget:
    """Provider 能力的独立分页参数，不构造虚假的文本 SearchRequest。"""
    size = provider.default_page_size if page_size is None else page_size
    if type(size) is not int or size < 1:
        raise ValueError("page_size 必须是正整数")
    return PageBudget(min(size, provider.max_page_size), max_pages, max_results)


def is_not_found(error: ProviderRequestError) -> bool:
    return error.status_code == 404
