"""仅对调用方选中的论文补摘要；与搜索和去重流程独立。"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from literature_search.dedup.identity import normalize_arxiv_id
from literature_search.errors import LiteratureSearchError
from literature_search.models import Paper
from literature_search.providers.arxiv import ArxivProvider
from literature_search.providers.semantic_scholar import SemanticScholarProvider
from literature_search.transport.http import HttpTransport

from .merge import identifiers, matches, with_abstract

type Status = Literal[
    "existing",
    "enriched",
    "no_identifier",
    "not_found",
    "no_abstract",
    "identity_mismatch",
    "request_failed",
    "offline",
]


@dataclass(frozen=True)
class AbstractResult:
    paper: Paper
    status: Status


class AbstractEnricher:
    def __init__(self, transport: HttpTransport | None = None):
        self.transport = transport

    async def enrich(
        self, papers: Sequence[Paper], *, offline: bool = False
    ) -> tuple[AbstractResult, ...]:
        """结果与入参一一对应；同一标识符只查询一次。"""
        results = []
        dois: dict[str, list[int]] = {}
        arxivs: dict[str, list[int]] = {}
        for i, paper in enumerate(papers):
            if not (paper.metadata.abstract or "").strip():
                for source in paper.sources:
                    if (source.metadata.abstract or "").strip():
                        paper = with_abstract(paper, source)
                        break
            if (paper.metadata.abstract or "").strip():
                results.append(AbstractResult(paper, "existing"))
                continue
            doi, arxiv = identifiers(paper)
            if not doi and not arxiv:
                results.append(AbstractResult(paper, "no_identifier"))
                continue
            if offline:
                results.append(AbstractResult(paper, "offline"))
                continue
            results.append(AbstractResult(paper, "not_found"))
            # 带版本的 arXiv 记录只能按指定版本查，不用 DOI 换成其他版本。
            if doi and arxiv == normalize_arxiv_id(arxiv):
                dois.setdefault(doi, []).append(i)
            if arxiv:
                arxivs.setdefault(arxiv, []).append(i)

        if dois:
            await self._lookup(SemanticScholarProvider, dois, 500, results)
        # DOI 未补到时，仍可使用同篇论文的已知 arXiv ID。
        remaining = {}
        for key, positions in arxivs.items():
            pending = [i for i in positions if results[i].status != "enriched"]
            if pending:
                remaining[key] = pending
        if remaining:
            await self._lookup(ArxivProvider, remaining, 100, results)
        return tuple(results)

    async def _lookup(self, provider_type, jobs, size, results):
        # 来源内部也会分批；在此划分失败边界，单批错误不影响已成功的批次。
        keys = list(jobs)
        async with provider_type(transport=self.transport) as provider:
            for start in range(0, len(keys), size):
                chunk = keys[start : start + size]
                try:
                    records = await provider.lookup_many(chunk)
                except (LiteratureSearchError, ValueError, TimeoutError):
                    for key in chunk:
                        for i in jobs[key]:
                            results[i] = AbstractResult(
                                results[i].paper, "request_failed"
                            )
                    continue
                for key, item in zip(chunk, records, strict=True):
                    for i in jobs[key]:
                        paper = results[i].paper
                        source = item.paper
                        if source is None:
                            continue
                        if not matches(paper, source, provider.provider_id):
                            results[i] = AbstractResult(paper, "identity_mismatch")
                        elif not (source.metadata.abstract or "").strip():
                            if results[i].status == "not_found":
                                results[i] = AbstractResult(paper, "no_abstract")
                        else:
                            results[i] = AbstractResult(
                                with_abstract(paper, source), "enriched"
                            )
