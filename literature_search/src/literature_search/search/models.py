"""提供商无关的文本查询结构和单页检索结果。"""

from dataclasses import InitVar, dataclass, replace
from datetime import date
from enum import StrEnum
from typing import Self

from literature_search.models import ProviderPaper


class TextField(StrEnum):
    """ALL 表示来源支持的跨字段搜索，不承诺搜索 PDF 正文。"""

    ALL = "all"
    TITLE = "title"
    ABSTRACT = "abstract"


@dataclass(frozen=True)
class TextTerm:
    """一项普通文本条件；phrase=True 表示精确短语，不接受原生查询语法。"""

    text: str
    phrase: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.text, str) or not self.text.strip():
            raise ValueError("检索文本不能为空")
        text = " ".join(self.text.split())
        if '"' in text or "\\" in text:
            raise ValueError("普通文本不支持双引号或反斜杠；短语请使用 phrase=True")
        if not isinstance(self.phrase, bool):
            raise ValueError("phrase 必须是布尔值")
        object.__setattr__(self, "text", text)

    @classmethod
    def parse(cls, value: object) -> Self:
        if isinstance(value, cls):
            return value
        if isinstance(value, str):
            return cls(value)
        if (
            isinstance(value, dict)
            and value.keys() <= {"text", "phrase"}
            and "text" in value
        ):
            return cls(**value)
        raise ValueError("词项只接受字符串或 {text, phrase}；field 请设在查询上")


@dataclass(frozen=True)
class TextQuery:
    """all_of 全部满足，any_of 至少满足一个，none_of 全部排除。

    同时提供 all_of 和 any_of 时，两组之间是 AND；不支持无限嵌套布尔树。
    """

    field: TextField = TextField.ALL
    all_of: tuple[TextTerm, ...] = ()
    any_of: tuple[TextTerm, ...] = ()
    none_of: tuple[TextTerm, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "field", TextField(self.field))
        for name in ("all_of", "any_of", "none_of"):
            terms = getattr(self, name)
            if not isinstance(terms, (tuple, list)):
                raise ValueError(f"{name} 必须是数组")
            object.__setattr__(self, name, tuple(TextTerm.parse(t) for t in terms))
        if not self.all_of and not self.any_of:
            raise ValueError("至少提供一个正向文本条件，不能只有排除条件")

    @classmethod
    def parse(cls, value: object) -> Self:
        if isinstance(value, cls):
            return value
        if isinstance(value, dict) and value.keys() <= {
            "field",
            "all_of",
            "any_of",
            "none_of",
        }:
            return cls(**value)
        raise ValueError(
            "查询必须是 TextQuery 或含有 field、all_of、any_of、none_of 的对象"
        )


@dataclass(frozen=True)
class SearchRequest:
    """迭代检索请求；page_size 为 None 时使用 Provider 的默认页大小。

    submitted_from/to 表示提交日期范围；各 Provider 映射到的远端字段不同，
    不能保证与原日期概念完全等价。分页游标由每次调用内部维护。
    """

    query: TextQuery | None = None
    submitted_from: date | None = None
    submitted_to: date | None = None
    page_size: int | None = None
    max_pages: int | None = None  # 每个查询与来源组合的页数上限
    max_results: int | None = None  # 每个组合返回的最大数量
    queries: tuple[TextQuery, ...] = ()
    year_from: InitVar[int | None] = None
    year_to: InitVar[int | None] = None
    venues: tuple[str, ...] = ()

    def __post_init__(self, year_from, year_to) -> None:
        if not isinstance(self.queries, (list, tuple)):
            raise ValueError("queries 必须是数组")
        queries = tuple(TextQuery.parse(q) for q in self.queries)
        if self.query is not None:
            single = TextQuery.parse(self.query)
            if queries and queries != (single,):
                raise ValueError("query 和 queries 不能指定不同内容")
            queries = (single,)
        if not queries:
            raise ValueError("至少需要一条查询")
        object.__setattr__(self, "queries", queries)
        object.__setattr__(self, "query", queries[0] if len(queries) == 1 else None)
        if not isinstance(self.venues, (list, tuple)) or any(
            not isinstance(v, str) or not v.strip() for v in self.venues
        ):
            raise ValueError("venues 必须是非空会议名组成的数组")
        object.__setattr__(self, "venues", tuple(v.strip() for v in self.venues))
        for name, year, month, day in (
            ("submitted_from", year_from, 1, 1),
            ("submitted_to", year_to, 12, 31),
        ):
            if year is not None:
                if type(year) is not int or getattr(self, name) is not None:
                    raise ValueError(f"年份必须为整数且不能同时指定 {name}")
                object.__setattr__(self, name, date(year, month, day))
        for name in ("page_size", "max_pages", "max_results"):
            value = getattr(self, name)
            if value is None:
                continue
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} 必须是正整数或 None")
        self._validate_dates()

    def split(self) -> tuple[Self, ...]:
        """按计划顺序拆成单条请求；保留日期、会议和每来源预算。"""
        return tuple(replace(self, query=q, queries=()) for q in self.queries)

    def single_query(self) -> TextQuery:
        if self.query is None:
            raise ValueError("多条查询请调用 LiteratureCollector.collect()")
        return self.query

    def _validate_dates(self) -> None:
        for value in (self.submitted_from, self.submitted_to):
            if value is not None and type(value) is not date:
                raise ValueError("提交日期必须是 datetime.date")
        if (
            self.submitted_from
            and self.submitted_to
            and self.submitted_from > self.submitted_to
        ):
            raise ValueError("提交起始日期不能晚于结束日期")


@dataclass(frozen=True)
class SearchPage:
    """提供商无关的一批结果；游标不向上层暴露。

    total 为来源声明的匹配总数；本地过滤后可能为 None。
    source_total 是远端候选总数；truncated 表示来源限制或预算截断。
    空 papers 不代表结束，上层应继续迭代直到 StopAsyncIteration。
    """

    provider: str
    papers: tuple[ProviderPaper, ...]
    total: int | None
    page_number: int
    page_size: int
    request_url: str
    source_total: int | None = None
    truncated: bool = False
    warnings: tuple[str, ...] = ()
