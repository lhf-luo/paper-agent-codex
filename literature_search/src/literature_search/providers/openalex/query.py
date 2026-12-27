"""OpenAlex 查询构造：ALL 走 search，TITLE/ABSTRACT 走 filter。"""

from dataclasses import dataclass
from datetime import date

from literature_search.search.models import SearchRequest, TextField, TextTerm


@dataclass(frozen=True)
class OpenAlexQuery:
    search: str | None
    filters: tuple[str, ...]


def build_query(request: SearchRequest) -> OpenAlexQuery:
    """先生成完整布尔式，再把整个表达式限定到一个检索范围。"""
    query = request.single_query()
    parts = [search_atom(term) for term in query.all_of]
    if query.any_of:
        parts.append(
            "(" + " OR ".join(search_atom(term) for term in query.any_of) + ")"
        )
    expression = " AND ".join(parts)
    excluded = [search_atom(term) for term in query.none_of]
    if excluded:
        expression += " AND NOT (" + " OR ".join(excluded) + ")"
    filters = date_filters(request)
    if query.field == TextField.ALL:
        return OpenAlexQuery(expression, filters)
    return OpenAlexQuery(None, (f"{query.field.value}.search:{expression}", *filters))


def search_atom(term: TextTerm) -> str:
    if term.phrase:
        return f'"{term.text}"'
    words = term.text.split()
    expression = " AND ".join(f'"{word}"' for word in words)
    return f"({expression})" if len(words) > 1 else expression


def date_filters(request: SearchRequest) -> tuple[str, ...]:
    clauses = []
    if request.submitted_from:
        clauses.append(f"from_publication_date:{iso(request.submitted_from)}")
    if request.submitted_to:
        clauses.append(f"to_publication_date:{iso(request.submitted_to)}")
    return tuple(clauses)


def iso(value: date) -> str:
    return value.isoformat()
