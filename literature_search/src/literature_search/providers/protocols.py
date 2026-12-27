"""文本检索能力协议；不强制要求提供商具备其他能力。"""

from collections.abc import AsyncIterator
from typing import Protocol

from literature_search.search.models import SearchPage, SearchRequest


class TextSearchProvider(Protocol):
    def search_pages(self, request: SearchRequest) -> AsyncIterator[SearchPage]:
        """按需产出页面；游标由内部维护，不支持的条件必须显式拒绝。"""
        ...
