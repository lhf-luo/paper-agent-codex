"""去重模型；PaperGroup 保留用于内部调试，公开结果为合并后的论文。"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from literature_search.models import Paper, ProviderPaper


class MatchReason(StrEnum):
    """两条记录被判定为同一组的依据。"""

    SOURCE = "source"
    DOI = "doi"
    ARXIV = "arxiv"
    TITLE = "title"


@dataclass(frozen=True)
class DedupPolicy:
    """身份分组完成后用于选择展示字段，不改变标识符冲突规则。

    provider_priority 可由 BaseProvider.provider_priorities 注入；
    数值越大越优先用于逐字段取值，同优先级按原始出现顺序。
    """

    provider_priority: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "provider_priority", dict(self.provider_priority))


@dataclass(frozen=True)
class PaperGroup:
    """同一篇工作的多条来源记录；primary 必须来自这些记录。"""

    papers: tuple[ProviderPaper, ...]
    primary: ProviderPaper
    reasons: tuple[MatchReason, ...] = ()

    def __post_init__(self) -> None:
        if not self.papers:
            raise ValueError("PaperGroup 至少需要一条记录")
        object.__setattr__(self, "papers", tuple(self.papers))
        if not any(self.primary is paper for paper in self.papers):
            raise ValueError("primary 必须是 papers 中的一条记录")

    @property
    def providers(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(paper.provider for paper in self.papers))

    @property
    def size(self) -> int:
        return len(self.papers)


@dataclass(frozen=True)
class DeduplicatedResult:
    """去重合并结果；不返回分组或 reasons，不修改原始记录。"""

    papers: tuple[Paper, ...]
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def group_count(self) -> int:
        """一个原始分组对应一篇合并论文。"""
        return len(self.papers)
