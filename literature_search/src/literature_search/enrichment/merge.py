"""补全只接受标识符能核实的摘要，不使用标题相似度。"""

from dataclasses import replace

from literature_search.dedup.identity import normalize_arxiv_id, normalize_doi
from literature_search.models import Paper, ProviderPaper


def identifiers(paper: Paper) -> tuple[str | None, str | None]:
    """已合并的论文可能只在来源记录中保留了 arXiv URL。"""
    doi = normalize_doi(paper.metadata.doi)
    arxiv = normalize_arxiv_id(paper.metadata.arxiv_id, keep_version=True)
    for source in paper.sources:
        doi = doi or normalize_doi(source.metadata.doi)
        arxiv = arxiv or normalize_arxiv_id(source.metadata.arxiv_id, keep_version=True)
        if source.provider == "arxiv":
            native = normalize_arxiv_id(source.source_id, keep_version=True)
            arxiv = arxiv or native
            if arxiv and arxiv == normalize_arxiv_id(arxiv):
                if source.version:
                    arxiv = f"{arxiv}v{source.version}"
                elif native and normalize_arxiv_id(native) == arxiv:
                    arxiv = native
    return doi, arxiv


def matches(paper: Paper, source: ProviderPaper, provider: str) -> bool:
    """请求用的 ID 必须实际返回；另一种已知 ID 也不能冲突。"""
    if source.provider != provider:
        return False
    doi, arxiv = identifiers(paper)
    found_doi = normalize_doi(source.metadata.doi)
    found_arxiv = normalize_arxiv_id(source.metadata.arxiv_id)
    if doi and found_doi and doi != found_doi:
        return False
    base = normalize_arxiv_id(arxiv)
    if base and found_arxiv and base != found_arxiv:
        return False
    if arxiv != base:
        return provider == "arxiv" and arxiv == f"{found_arxiv}v{source.version}"
    if provider == "semanticscholar":
        return doi is not None and doi == found_doi
    return provider == "arxiv" and arxiv is not None and arxiv == found_arxiv


def with_abstract(paper: Paper, source: ProviderPaper) -> Paper:
    """只补摘要。保留原始来源快照和合并后的其他展示字段。"""
    if (paper.metadata.abstract or "").strip() or not (
        source.metadata.abstract or ""
    ).strip():
        return paper
    sources = paper.sources if source in paper.sources else (*paper.sources, source)
    return Paper(replace(paper.metadata, abstract=source.metadata.abstract), sources)
