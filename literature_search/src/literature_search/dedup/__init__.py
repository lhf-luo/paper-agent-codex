"""去重与分组能力；当前仅提供接口框架。"""

from literature_search.dedup.models import (
    DeduplicatedResult,
    DedupPolicy,
    MatchReason,
    PaperGroup,
)
from literature_search.dedup.service import deduplicate

__all__ = [
    "DedupPolicy",
    "DeduplicatedResult",
    "MatchReason",
    "PaperGroup",
    "deduplicate",
]
