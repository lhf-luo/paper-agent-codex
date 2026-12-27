"""OpenAlex JSON 映射；不还原 abstract_inverted_index。"""

import json
import re
from typing import Any

from literature_search.errors import ProviderResponseError
from literature_search.models import OpenAccessLocation, PaperMetadata, ProviderPaper
from literature_search.providers.parse_guard import ensure_not_block_page


def parse_response(raw: str) -> tuple[tuple[ProviderPaper, ...], int, str | None]:
    """返回论文、来源总数和下一页 cursor。"""
    ensure_not_block_page(raw, "OpenAlex")
    try:
        payload = json.loads(raw)
        if not isinstance(payload, dict) or not isinstance(
            payload.get("results"), list
        ):
            raise ValueError("缺少 results 数组")
        meta = payload.get("meta") or {}
        total = nonnegative_int(meta.get("count"))
        cursor = meta.get("next_cursor")
        if cursor is not None and not isinstance(cursor, str):
            raise ValueError("next_cursor 必须是字符串")
        papers = tuple(parse_work(work) for work in payload["results"])
        return papers, total, cursor or None
    except (ValueError, TypeError, KeyError) as error:
        raise ProviderResponseError(f"OpenAlex JSON 响应无效：{error}") from error


def parse_work(work: Any) -> ProviderPaper:
    if not isinstance(work, dict):
        raise ValueError("work 必须是对象")
    source_id = work.get("id")
    title = work.get("title") or work.get("display_name")
    if (
        not isinstance(source_id, str)
        or not isinstance(title, str)
        or not title.strip()
    ):
        raise ValueError("OpenAlex 记录缺少 id/title")
    primary = as_dict(work.get("primary_location"))
    best_oa = as_dict(work.get("best_oa_location"))
    source = as_dict(primary.get("source"))
    doi = normalize_doi(work.get("doi"))
    landing = first_string(
        primary.get("landing_page_url"),
        best_oa.get("landing_page_url"),
        f"https://doi.org/{doi}" if doi else None,
        source_id,
    )
    pdf = first_string(best_oa.get("pdf_url"), primary.get("pdf_url"))
    return ProviderPaper(
        provider="openalex",
        source_id=source_id.rsplit("/", 1)[-1],
        metadata=PaperMetadata(
            title=title.strip(),
            authors=author_names(work.get("authorships")),
            year=optional_int(work.get("publication_year")),
            venue=source.get("display_name")
            if isinstance(source.get("display_name"), str)
            else None,
            doi=doi,
            external_urls=unique_urls(landing, pdf),
            landing_url=landing,
            pdf_url=pdf,
        ),
        citation_count=optional_int(work.get("cited_by_count")),
        referenced_works=string_tuple(work.get("referenced_works")),
        best_oa_location=open_access_location(best_oa),
        extras={"openalex": openalex_extras(work)},
    )


def open_access_location(value: dict) -> OpenAccessLocation | None:
    if not value:
        return None
    is_oa = value.get("is_oa")
    return OpenAccessLocation(
        landing_url=first_string(value.get("landing_page_url")),
        pdf_url=first_string(value.get("pdf_url")),
        license=first_string(value.get("license")),
        version=first_string(value.get("version")),
        is_oa=is_oa if isinstance(is_oa, bool) else None,
    )


def string_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def openalex_extras(work: dict) -> dict:
    def names(key: str) -> tuple[str, ...]:
        items = work.get(key)
        if not isinstance(items, list):
            return ()
        return tuple(
            item["display_name"]
            for item in items
            if isinstance(item, dict) and isinstance(item.get("display_name"), str)
        )

    authorships = work.get("authorships")
    authors = (
        (as_dict(as_dict(row).get("author")) for row in authorships)
        if isinstance(authorships, list)
        else ()
    )
    values = {
        "authorships": tuple(
            {"name": name, "id": first_string(author.get("id"))}
            for author in authors
            if (name := first_string(author.get("display_name")))
        ),
        "language": work.get("language"),
        "publication_date": work.get("publication_date"),
        "topics": names("topics"),
        "keywords": names("keywords"),
        "biblio": work.get("biblio"),
        "fwci": work.get("fwci"),
        "is_retracted": work.get("is_retracted"),
        "indexed_in": string_tuple(work.get("indexed_in")),
        "ids": work.get("ids"),
        "open_access": work.get("open_access"),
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
    for authorship in value:
        author = as_dict(as_dict(authorship).get("author"))
        name = author.get("display_name")
        if isinstance(name, str) and name.strip():
            names.append(name.strip())
    return tuple(names)


def normalize_doi(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return re.sub(
        r"^https?://(?:dx\.)?doi\.org/", "", value.strip(), flags=re.I
    ).casefold()


def nonnegative_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("count 必须是非负整数")
    return value


def optional_int(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def as_dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def first_string(*values: object) -> str | None:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def unique_urls(*values: object) -> tuple[str, ...]:
    return tuple(dict.fromkeys(v for v in values if isinstance(v, str) and v))
