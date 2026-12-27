"""只合并通用元数据，保留原始来源记录。"""

from dataclasses import fields, replace

from literature_search.dedup.identity import arxiv_from_doi
from literature_search.dedup.models import DedupPolicy, PaperGroup
from literature_search.models import Paper, PaperMetadata


def _with_arxiv(metadata: PaperMetadata) -> PaperMetadata:
    if not metadata.arxiv_id and (
        aid := arxiv_from_doi(metadata.doi, keep_version=True)
    ):
        return replace(metadata, arxiv_id=aid)
    return metadata


def merge_group(group: PaperGroup, policy: DedupPolicy) -> Paper:
    """在来源优先级相同时保留输入顺序，来源独有信息可从 sources 追溯。"""
    ordered = sorted(
        group.papers,
        key=lambda paper: policy.provider_priority.get(paper.provider, 0),
        reverse=True,
    )
    if len(ordered) == 1:
        return Paper(metadata=_with_arxiv(ordered[0].metadata), sources=tuple(ordered))
    metadata = [source.metadata for source in ordered]
    values = {}
    for descriptor in fields(PaperMetadata):
        name = descriptor.name
        if name == "external_urls":
            urls = (url for m in metadata for url in m.external_urls)
            values[name] = tuple(dict.fromkeys(urls))
        else:
            candidates = (getattr(m, name) for m in metadata)
            values[name] = next(
                (v for v in candidates if not is_missing(v)), getattr(metadata[0], name)
            )
    return Paper(metadata=_with_arxiv(PaperMetadata(**values)), sources=tuple(ordered))


def is_missing(value: object) -> bool:
    """False 不当成数值零；空集合允许向低优先级回退。"""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if type(value) in (int, float):
        return value == 0
    if isinstance(value, (tuple, list, dict, set, frozenset)):
        return not value
    return False
