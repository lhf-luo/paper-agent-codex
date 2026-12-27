"""Semantic Scholar JSON 映射；abstract 按 fields 请求返回。"""

import json
from typing import Any

from literature_search.errors import ProviderResponseError
from literature_search.models import OpenAccessLocation, PaperMetadata, ProviderPaper
from literature_search.providers.parse_guard import ensure_not_block_page


def parse_response(raw: str) -> tuple[tuple[ProviderPaper, ...], int, str | None]:
    """返回论文、来源总数和下一页 token。"""
    ensure_not_block_page(raw, "Semantic Scholar")
    try:
        payload = json.loads(raw)
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise ValueError("缺少 data 数组")
        total = nonnegative_int(payload.get("total"))
        token = payload.get("token")
        if token is not None and not isinstance(token, str):
            raise ValueError("token 必须是字符串")
        papers = tuple(parse_paper(item) for item in payload["data"])
        return papers, total, token or None
    except (ValueError, TypeError, KeyError) as error:
        raise ProviderResponseError(
            f"Semantic Scholar JSON 响应无效：{error}"
        ) from error


def parse_paper(item: Any) -> ProviderPaper:
    if not isinstance(item, dict):
        raise ValueError("论文条目必须是对象")
    paper_id = item.get("paperId")
    title = item.get("title")
    if not isinstance(paper_id, str) or not isinstance(title, str) or not title.strip():
        raise ValueError("Semantic Scholar 记录缺少 paperId/title")
    external = (
        item.get("externalIds") if isinstance(item.get("externalIds"), dict) else {}
    )
    doi = string_value(external.get("DOI"))
    arxiv_id = string_value(external.get("ArXiv"))
    pdf = open_access_pdf(item.get("openAccessPdf"))
    landing = (
        f"https://doi.org/{doi}"
        if doi
        else f"https://www.semanticscholar.org/paper/{paper_id}"
    )
    return ProviderPaper(
        provider="semanticscholar",
        source_id=paper_id,
        metadata=PaperMetadata(
            title=title.strip(),
            authors=author_names(item.get("authors")),
            abstract=string_value(item.get("abstract")),
            doi=doi.casefold() if doi else None,
            arxiv_id=arxiv_id,
            year=optional_int(item.get("year")),
            venue=string_value(item.get("venue")),
            external_urls=tuple(dict.fromkeys(url for url in (landing, pdf) if url)),
            landing_url=landing,
            pdf_url=pdf,
        ),
        citation_count=optional_int(item.get("citationCount")),
        best_oa_location=(OpenAccessLocation(pdf_url=pdf, is_oa=True) if pdf else None),
        extras={"semanticscholar": semantic_scholar_extras(item, external)},
    )


def semantic_scholar_extras(item: dict, external: dict) -> dict:
    tldr = item.get("tldr")
    tldr_text = tldr.get("text") if isinstance(tldr, dict) else None
    authors = item.get("authors") if isinstance(item.get("authors"), list) else []
    values = {
        "fields_of_study": tuple(
            value for value in item.get("fieldsOfStudy") or [] if isinstance(value, str)
        ),
        "tldr": tldr_text if isinstance(tldr_text, str) else None,
        "publication_date": item.get("publicationDate"),
        "influential_citation_count": item.get("influentialCitationCount"),
        "reference_count": item.get("referenceCount"),
        "external_ids": external,
        "authorships": tuple(
            {"name": name, "id": string_value(author.get("authorId"))}
            for author in authors
            if isinstance(author, dict) and (name := string_value(author.get("name")))
        ),
        "author_ids": tuple(
            author["authorId"]
            for author in authors
            if isinstance(author, dict) and isinstance(author.get("authorId"), str)
        ),
        "open_access_pdf": item.get("openAccessPdf"),
    }
    return {
        key: value
        for key, value in values.items()
        if value is not None and value != () and value != {}
    }


def author_names(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    names = []
    for author in value:
        name = author.get("name") if isinstance(author, dict) else None
        if isinstance(name, str) and name.strip():
            names.append(name.strip())
    return tuple(names)


def open_access_pdf(value: object) -> str | None:
    if isinstance(value, dict):
        return string_value(value.get("url"))
    return None


def string_value(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def optional_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def nonnegative_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("total 必须是非负整数")
    return value
