"""多来源收集结果；错误、截断和空结果分开表达。"""

from dataclasses import dataclass
from typing import Literal

from literature_search.dedup.models import DeduplicatedResult
from literature_search.models import Paper, ProviderPaper
from literature_search.search.models import SearchPage

CollectionStatus = Literal["succeeded", "partial", "failed"]


@dataclass(frozen=True)
class ProviderReport:
    """一次来源执行报告；中途失败保留已返回的页面。"""

    provider: str
    status: CollectionStatus
    pages: tuple[SearchPage, ...]
    elapsed_seconds: float
    error_type: str | None = None
    error_message: str | None = None
    query_number: int = 1

    @property
    def papers(self) -> tuple[ProviderPaper, ...]:
        return tuple(paper for page in self.pages for paper in page.papers)

    @property
    def truncated(self) -> bool:
        return any(page.truncated for page in self.pages)


@dataclass(frozen=True)
class CollectionResult:
    """按请求来源顺序组织结果，不拼接不同来源的相关性分数。

    papers 未去重，不能把不同来源总数相加当作唯一论文总数。
    succeeded 包括正常的零匹配结果；全部来源失败时明确为 failed。
    """

    reports: tuple[ProviderReport, ...]
    deduplicated: DeduplicatedResult | None = None
    unsupported_queries: tuple[int, ...] = ()

    @property
    def papers(self) -> tuple[ProviderPaper, ...]:
        """原始论文，未去重；用于追溯和重新执行去重。"""
        return tuple(paper for report in self.reports for paper in report.papers)

    @property
    def unique_papers(self) -> tuple[Paper, ...]:
        """始终返回 Paper；未启用去重时一条来源记录对应一篇论文。"""
        if self.deduplicated is not None:
            return self.deduplicated.papers
        return tuple(Paper(p.metadata, (p,)) for p in self.papers)

    @property
    def status(self) -> CollectionStatus:
        statuses = {report.status for report in self.reports}
        if statuses == {"succeeded"} and not self.unsupported_queries:
            return "succeeded"
        if not statuses or statuses == {"failed"}:
            return "failed"
        return "partial"
