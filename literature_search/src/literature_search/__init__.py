"""独立文献检索 SDK 的公共模型。"""

from literature_search.client import LiteratureCollector
from literature_search.models import Paper, PaperMetadata, ProviderPaper
from literature_search.providers.base import SearchCapabilities
from literature_search.search.collection_models import (
    CollectionResult,
    ProviderReport,
)
from literature_search.search.models import (
    SearchPage,
    SearchRequest,
    TextField,
    TextQuery,
    TextTerm,
)
from literature_search.search.related import RelatedRequest

__all__ = [
    "CollectionResult",
    "LiteratureCollector",
    "Paper",
    "PaperMetadata",
    "ProviderPaper",
    "ProviderReport",
    "RelatedRequest",
    "SearchCapabilities",
    "SearchPage",
    "SearchRequest",
    "TextField",
    "TextQuery",
    "TextTerm",
]


def main() -> None:
    from literature_search.cli import main as run

    run()
