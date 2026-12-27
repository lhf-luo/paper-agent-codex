"""Semantic Scholar 综合查询构造。"""

from datetime import date

from literature_search.search.models import SearchRequest, TextField, TextTerm

FIELDS = (
    "title,year,abstract,authors,venue,"
    "externalIds,openAccessPdf,citationCount,referenceCount"
)


def build_query(request: SearchRequest) -> str:
    """统一条件转换为 + / | / - 与双引号短语。"""
    query = request.single_query()
    if query.field != TextField.ALL:
        raise ValueError("Semantic Scholar 只支持 all 检索")
    parts = [atom(term) for term in query.all_of]
    if query.any_of:
        parts.append("(" + " | ".join(atom(term) for term in query.any_of) + ")")
    expression = " + ".join(parts)
    excluded = [atom(term) for term in query.none_of]
    if excluded:
        negation = "-(" + " | ".join(excluded) + ")"
        expression = f"{expression} {negation}" if expression else negation
    return expression


def atom(term: TextTerm) -> str:
    """每个普通词元单独引用，避免 * ~ + | - ( ) 被当作原生运算符。"""
    if term.phrase:
        return f'"{term.text}"'
    return " + ".join(f'"{word}"' for word in term.text.split())


def date_parameter(request: SearchRequest) -> str | None:
    """映射为 publicationDateOrYear；端点是否包含边界尚未验证。"""
    start, end = request.submitted_from, request.submitted_to
    if start is None and end is None:
        return None
    return f"{format_date(start)}:{format_date(end)}"


def format_date(value: date | None) -> str:
    return value.isoformat() if value is not None else ""
