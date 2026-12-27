"""DBLP 宽搜候选，再在本地校验范围、短语及排除词。"""

import re
import unicodedata
from datetime import date

from literature_search.models import ProviderPaper
from literature_search.search.models import SearchRequest, TextField, TextTerm

_MAX_YEAR_SPAN = 100


def words(text: str) -> tuple[str, ...]:
    """按 Unicode 词元匹配，忽略大小写和标点；不做词干或语义扩展。"""
    return tuple(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def build_candidate_query(request: SearchRequest) -> str:
    """生成候选集：文本词元 + 年份范围；none_of 不发送到远端。

    远端拆词获取候选，本地验证词序与连续性。
    DBLP 的 | 与空格优先级没有公开契约，复杂条件仍可能损失召回。
    """
    query = request.single_query()
    if query.field == TextField.ABSTRACT:
        raise ValueError("DBLP 不支持摘要检索")
    terms = query.all_of + query.any_of + query.none_of
    for term in terms:
        if not words(term.text):
            raise ValueError("DBLP 检索文本必须包含字母或数字")
    positive = query.all_of or query.any_of
    tokens = dict.fromkeys(word for term in positive for word in words(term.text))
    joiner = " " if query.all_of else "|"
    clauses = [joiner.join(tokens)]
    year_clause = build_year_clause(request.submitted_from, request.submitted_to)
    if year_clause:
        clauses.append(year_clause)
    return " ".join(clauses)


def build_year_clause(start: date | None, end: date | None) -> str | None:
    """把提交日期范围降级为 DBLP 年份条件，例如 year:2020|year:2021。"""
    if start is None or end is None:
        return None
    first, last = start.year, end.year
    if last - first + 1 > _MAX_YEAR_SPAN:
        raise ValueError(f"DBLP 年份范围不能超过 {_MAX_YEAR_SPAN} 年")
    years = range(first, last + 1)
    return "|".join(f"year:{year}" for year in years)


def matches_query(paper: ProviderPaper, request: SearchRequest) -> bool:
    """在当前候选上执行 all/any/none；none_of 只在此处生效。"""
    query = request.single_query()
    if request.submitted_from and (
        paper.metadata.year is None or paper.metadata.year < request.submitted_from.year
    ):
        return False
    if request.submitted_to and (
        paper.metadata.year is None or paper.metadata.year > request.submitted_to.year
    ):
        return False

    def matches(term):
        return matches_term(paper, term, query.field)

    return (
        all(map(matches, query.all_of))
        and (not query.any_of or any(map(matches, query.any_of)))
        and not any(map(matches, query.none_of))
    )


def matches_term(
    paper: ProviderPaper, term: TextTerm, field: TextField = TextField.ALL
) -> bool:
    """短语必须在同一字段内连续出现。"""
    if field == TextField.ABSTRACT:
        raise ValueError("DBLP 不支持摘要检索")
    if field == TextField.TITLE:
        texts = (paper.metadata.title,)
    else:
        texts = (
            paper.metadata.title,
            *paper.metadata.authors,
            paper.metadata.venue or "",
            str(paper.metadata.year or ""),
            paper.extras.get("dblp", {}).get("dblp_key", ""),
            paper.metadata.doi or "",
        )
    wanted = words(term.text)
    if term.phrase:
        for text in texts:
            tokens = words(text)
            if any(tokens[i : i + len(wanted)] == wanted for i in range(len(tokens))):
                return True
        return False
    available = {token for text in texts for token in words(text)}
    return all(token in available for token in wanted)
