"""Stateless lookups and paper discovery from a seed paper or venue."""

import unicodedata
from dataclasses import dataclass, replace

from literature_search.dedup.identity import normalize_arxiv_id, normalize_doi
from literature_search.errors import LiteratureSearchError, ProviderResponseError
from literature_search.providers.capability_models import text_input
from literature_search.search.models import SearchPage
from literature_search.search.pagination import PageBudget

OPERATIONS = ("lookup", "citations", "references", "author_papers", "venue_papers")


class SeedNotFound(LiteratureSearchError):
    """The source could not resolve the seed, so the relationship is unknown."""


class AuthorNotFound(LiteratureSearchError):
    """No complete author name matched on this paper."""


class AmbiguousAuthor(LiteratureSearchError):
    """Multiple authors on the seed have the requested name."""


class MissingAuthorId(LiteratureSearchError):
    """The matching author has no usable source ID."""


@dataclass(frozen=True)
class RelatedRequest:
    operation: str
    doi: str | None = None
    arxiv_id: str | None = None
    author: str | None = None
    venue: str | None = None
    year: int | None = None
    page_size: int = 100
    max_pages: int | None = None
    max_results: int | None = None

    def __post_init__(self):
        if self.operation not in OPERATIONS:
            raise ValueError("未知检索操作")
        PageBudget(self.page_size, self.max_pages, self.max_results)
        if self.operation == "venue_papers":
            if any(x is not None for x in (self.doi, self.arxiv_id, self.author)):
                raise ValueError("会议查询不能指定论文或作者")
            text_input(self.venue, "会议或期刊")
            if self.year is not None and (
                type(self.year) is not int or not 1 <= self.year <= 9999
            ):
                raise ValueError("year 必须是有效年份")
            return
        if self.venue is not None or self.year is not None:
            raise ValueError("仅 venue_papers 接受 venue 和 year")
        if self.operation == "author_papers":
            text_input(self.author, "作者姓名")
        elif self.author is not None:
            raise ValueError("仅 author_papers 接受 author")
        if (self.doi is None) == (self.arxiv_id is None):
            raise ValueError("请提供一个 DOI 或 arXiv ID")
        if self.doi is not None:
            doi = normalize_doi(self.doi)
            if not doi:
                raise ValueError("无效的 DOI")
            object.__setattr__(self, "doi", doi)
        else:
            aid = normalize_arxiv_id(self.arxiv_id, keep_version=True)
            if not aid:
                raise ValueError("无效的 arXiv ID")
            object.__setattr__(self, "arxiv_id", aid)

    def sources(self):
        if self.operation == "venue_papers":
            if self.year is not None and self.year < 2020:
                return ("dblp",)
            return ("dblp", "dblp_local")
        if self.arxiv_id:
            return (
                ("semanticscholar", "arxiv")
                if self.operation == "lookup"
                else ("semanticscholar",)
            )
        return ("openalex", "semanticscholar")

    async def pages(self, provider):
        name = provider.provider_id
        options = dict(
            page_size=self.page_size,
            max_pages=self.max_pages,
            max_results=self.max_results,
        )
        if self.max_results is not None:
            options["page_size"] = min(self.page_size, self.max_results)
            if self.operation == "author_papers":
                # The seed itself can occupy the first result on the author's profile.
                options["max_results"] += 1
                options["page_size"] = min(self.page_size, options["max_results"])
        if self.operation == "venue_papers":
            async for page in provider.search_venue_pages(
                self.venue, year=self.year, **options
            ):
                yield page
            return

        identifier = self.doi or self.arxiv_id
        if self.arxiv_id and name == "semanticscholar":
            identifier = "ARXIV:" + normalize_arxiv_id(self.arxiv_id)
        seed = await provider.lookup(identifier)
        if seed is not None:
            meta = seed.metadata
            if self.doi and meta.doi and normalize_doi(meta.doi) != self.doi:
                raise ProviderResponseError("返回论文的 DOI 与请求不一致")
            if (
                self.arxiv_id
                and meta.arxiv_id
                and normalize_arxiv_id(meta.arxiv_id)
                != normalize_arxiv_id(self.arxiv_id)
            ):
                raise ProviderResponseError("返回论文的 arXiv ID 与请求不一致")
        if self.operation == "lookup":
            papers = (seed,) if seed else ()
            yield SearchPage(name, papers, len(papers), 1, 1, "")
            return
        if seed is None:
            raise SeedNotFound("该来源未找到指定论文")
        if self.operation == "citations":
            stream = provider.citation_pages(seed.source_id, **options)
        elif self.operation == "references":
            if name == "openalex":
                stream = provider.references_for_work(seed, **options)
            else:
                stream = provider.reference_pages(seed.source_id, **options)
        else:
            stream = provider.author_papers(
                resolve_author(seed, self.author), **options
            )
        remaining = self.max_results
        async for page in stream:
            # Filter before checkpointing so recovery gives the same candidates.
            papers = tuple(p for p in page.papers if not same_paper(p, seed))
            if remaining is not None:
                if len(papers) > remaining:
                    yield replace(page, papers=papers[:remaining], truncated=True)
                    return
                remaining -= len(papers)
            yield replace(page, papers=papers)


def same_paper(paper, seed):
    a, b = paper.metadata, seed.metadata
    doi = normalize_doi(b.doi)
    aid = normalize_arxiv_id(b.arxiv_id)
    return (
        paper.source_id == seed.source_id
        or (doi is not None and normalize_doi(a.doi) == doi)
        or (aid is not None and normalize_arxiv_id(a.arxiv_id) == aid)
    )


def _name(value):
    text = unicodedata.normalize("NFKC", value).casefold()
    if text.count(",") == 1:
        last, first = text.split(",")
        text = first + " " + last
    return " ".join(text.split())


def resolve_author(seed, name):
    rows = seed.extras.get(seed.provider, {}).get("authorships", ())
    target = _name(name)
    matches = [a for a in rows if _name(a["name"]) == target]
    if not matches:
        raise AuthorNotFound("请核对该论文上的完整作者姓名")
    if len(matches) > 1:
        raise AmbiguousAuthor("同一篇论文有多位同名作者，无法自动确认")
    if not matches[0]["id"]:
        raise MissingAuthorId("作者匹配成功，但该来源未提供 ID")
    return matches[0]["id"]
