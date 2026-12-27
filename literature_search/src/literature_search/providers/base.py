"""文本搜索 Provider 基类；元类注册和公共资源生命周期。"""

import os
from abc import abstractmethod
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import ClassVar, Self

from literature_search.errors import ProviderConfigurationError
from literature_search.providers.registry import ProviderMeta
from literature_search.search.models import SearchPage, SearchRequest, TextField
from literature_search.search.pagination import PageBudget
from literature_search.transport.http import HttpTransport


@dataclass(frozen=True)
class SearchCapabilities:
    title: bool = False
    abstract: bool = False
    phrase: bool = False
    year: bool = False
    venue: bool = False


class BaseProvider(metaclass=ProviderMeta):
    """继承并声明 provider_id，实现 search_pages 即可注册。

    子类构造函数如需扩展，应保留 transport 注入契约供收集器使用。
    """
    #类实例属性
    provider_id: ClassVar[str] #id
    use_proxy: ClassVar[bool] = False
    environment_variables: ClassVar[Mapping[str, str]] = {} #未知
    required_credentials: ClassVar[tuple[str, ...]] = () #未知
    dedup_priority: ClassVar[int] = 0 #去重的优先级别，值越高，优先级越高
    provider_priorities: ClassVar[dict[str, int]] = {} #未知
    default_page_size: ClassVar[int] = 100 #未知
    max_page_size: ClassVar[int] = 100 #未知
    supports_author_search: ClassVar[bool] = False #未知
    supports_categories_search: ClassVar[bool] = False #未知
    capabilities: ClassVar[SearchCapabilities] = SearchCapabilities()

    @classmethod
    def supports(cls, request: SearchRequest) -> bool:
        """只检查单条查询。子类可额外限制字段组合，不能放宽请求。"""
        query = request.single_query()
        caps = cls.capabilities
        return (
            (query.field != TextField.TITLE or caps.title)
            and (query.field != TextField.ABSTRACT or caps.abstract)
            and (not request.venues or caps.venue)
            and (caps.year or not (request.submitted_from or request.submitted_to))
            and (caps.phrase or not any(
                t.phrase for t in query.all_of + query.any_of + query.none_of
            ))
        )

    @classmethod
    def require_supported(cls, request: SearchRequest) -> None:
        if not cls.supports(request):
            raise ValueError(f"{cls.provider_id} 不支持这组查询条件")

    def __init__(
        self,
        transport: HttpTransport | None = None,
        *,
        credentials: Mapping[str, str] | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        self._owns_transport = transport is None
        self._transport = transport or HttpTransport()
        self._credentials = self._resolve_credentials(credentials, environ)#存放凭据

    def _resolve_credentials(
        self,
        credentials: Mapping[str, str] | None,
        environ: Mapping[str, str] | None,
    ) -> Mapping[str, str]:
        """显式凭据优先于环境变量；缺失必需项时在构造阶段失败。"""
        env = os.environ if environ is None else environ#环境变量凭据，environ更多是用于.env加载
        resolved: dict[str, str] = {}
        for name, variable in self.environment_variables.items():
            value = (credentials or {}).get(name) or env.get(variable)
            if isinstance(value, str) and value.strip():
                resolved[name] = value.strip()
        for name, value in (credentials or {}).items():
            if isinstance(value, str) and value.strip():
                resolved[name] = value.strip()
        missing = tuple(
            name for name in self.required_credentials if name not in resolved
        )
        if missing:
            raise ProviderConfigurationError(
                self.provider_id, missing, dict(self.environment_variables)
            )
        return MappingProxyType(resolved)

    def credential(self, name: str) -> str | None:
        """读取已解析凭据；不要在日志或异常中输出返回值。"""
        return self._credentials.get(name)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """仅释放自己创建的 transport，不接管注入资源的所有权。"""
        if self._owns_transport:
            await self._transport.aclose()

    def resolve_page_size(self, request: SearchRequest) -> int:
        """请求未指定时用默认值；超过来源上限时截断而不是报错。"""
        requested = (
            request.page_size
            if request.page_size is not None
            else self.default_page_size
        )
        return min(requested, self.max_page_size)

    def page_budget(self, request: SearchRequest) -> PageBudget:
        """把统一请求转换成内部预算；页大小已经过来源上限裁剪。"""
        return PageBudget(
            self.resolve_page_size(request),
            request.max_pages,
            request.max_results,
        )

    @abstractmethod
    def search_pages(self, request: SearchRequest) -> AsyncIterator[SearchPage]:
        """惰性生成页面，不支持的输入必须显式拒绝，失败不得冒充正常结束。"""
        raise NotImplementedError
