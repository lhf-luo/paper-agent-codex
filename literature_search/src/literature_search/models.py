"""各提供商共用的文献结果，不包含文献库业务状态。"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class OpenAccessLocation:
    """开放获取位置；字段缺失时保持 None，不推断许可或版本。"""

    landing_url: str | None = None
    pdf_url: str | None = None
    license: str | None = None
    version: str | None = None
    is_oa: bool | None = None


@dataclass(frozen=True)
class PaperMetadata:
    """来源记录和合并结果共用的书目信息。"""

    title: str
    authors: tuple[str, ...] = ()
    year: int | None = None
    venue: str | None = None
    external_urls: tuple[str, ...] = ()
    abstract: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    landing_url: str | None = None
    pdf_url: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "authors", tuple(self.authors))
        object.__setattr__(self, "external_urls", tuple(self.external_urls))


@dataclass(frozen=True)
class ProviderPaper:
    """一个来源的一条记录。统计、版本、原生引用 ID 和扩展字段不跨来源拼接。"""

    provider: str
    source_id: str
    metadata: PaperMetadata
    version: int | None = None
    citation_count: int | None = None
    referenced_works: tuple[str, ...] = ()
    best_oa_location: OpenAccessLocation | None = None
    extras: dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.metadata, PaperMetadata):
            raise TypeError("metadata 必须是 PaperMetadata")
        object.__setattr__(self, "referenced_works", tuple(self.referenced_works))
        object.__setattr__(self, "extras", dict(self.extras))


@dataclass(frozen=True)
class Paper:
    """供展示和筛选的论文；sources 引用全部参与合并的来源记录。"""

    metadata: PaperMetadata
    sources: tuple[ProviderPaper, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.metadata, PaperMetadata):
            raise TypeError("metadata 必须是 PaperMetadata")
        sources = tuple(self.sources)
        if not sources or not all(isinstance(s, ProviderPaper) for s in sources):
            raise ValueError("sources 必须包含至少一条 ProviderPaper 记录")
        object.__setattr__(self, "sources", sources)
