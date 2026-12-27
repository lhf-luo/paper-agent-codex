"""arXiv 查询表达式构造；只处理统一条件到原生语法的映射。"""

import re
from collections.abc import Sequence
from datetime import date

from literature_search.search.models import SearchRequest, TextField, TextTerm

FIELD_NAMES = {
    TextField.ALL: "all",
    TextField.TITLE: "ti",
    TextField.ABSTRACT: "abs",
}

#arxiv的参数构造
def build_query(request: SearchRequest) -> str:
    """统一 all/any/none 转换为 AND/OR/ANDNOT，并添加提交日期条件。"""
    query = request.single_query()
    field = FIELD_NAMES[query.field]
    clauses = [render_term(term, field) for term in query.all_of]
    if query.any_of:
        clauses.append("(" + " OR ".join(render_term(t, field) for t in query.any_of) + ")")
    expression = " AND ".join(clauses) #整体的结果
    if request.submitted_from or request.submitted_to:
        start = request.submitted_from or date.min
        end = request.submitted_to or date.max
        lower = f"{start.year:04d}{start.month:02d}{start.day:02d}0000"
        upper = f"{end.year:04d}{end.month:02d}{end.day:02d}2359"
        expression = f"({expression}) AND submittedDate:[{lower} TO {upper}]"
    for term in query.none_of:
        expression = f"({expression}) ANDNOT {render_term(term, field)}"
    return expression


def build_category_query(categories: Sequence[str]) -> str:
    """内部能力：按学科分类检索；暂不接入统一 SearchRequest。"""
    if isinstance(categories, str):
        raise ValueError("categories 必须是分类序列，不能是字符串")
    values = tuple(categories)
    if not values or any(
        not isinstance(value, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9.-]*", value)
        for value in values
    ):
        raise ValueError("arXiv 分类格式不合法")
    values = tuple(dict.fromkeys(values))
    return "(" + " OR ".join(f"cat:{value}" for value in values) + ")"


def render_term(term: TextTerm, field: str) -> str:
    """短语整体引用；普通多词拆为 AND，各词引用以免变成原生查询语法。"""
    words = (term.text,) if term.phrase else term.text.split()
    parts = [f'{field}:"{word}"' for word in words]
    return parts[0] if len(parts) == 1 else "(" + " AND ".join(parts) + ")"
