"""按来源、DOI、arXiv、标题分阶段合并，不跨越强标识符冲突。"""

from collections.abc import Sequence

from literature_search.dedup.identity import dedup_keys
from literature_search.dedup.merge import merge_group
from literature_search.dedup.models import (
    DeduplicatedResult,
    DedupPolicy,
    MatchReason,
    PaperGroup,
)
from literature_search.models import ProviderPaper


def deduplicate(
    papers: Sequence[ProviderPaper],
    policy: DedupPolicy | None = None,
) -> DeduplicatedResult:
    """对 ProviderPaper 序列分组，再逐组合并，不依赖 CollectionResult。

    每个组至多含一个规范化 DOI 和一个不含版本的 arXiv ID。
    各字段按来源优先级取首个有效值；原始组和 reasons 只保留内部调试。
    """
    resolved = policy or DedupPolicy()
    groups = _exact_groups(tuple(papers), resolved)
    merged = tuple(merge_group(group, resolved) for group in groups)
    return DeduplicatedResult(papers=merged)


def _exact_groups(
    papers: tuple[ProviderPaper, ...],
    policy: DedupPolicy,
) -> tuple[PaperGroup, ...]:
    """先收集同键的全部候选，再合并，避免缺 ID 的记录被首个冲突组抢占。"""
    if not papers:
        return ()
    parent = list(range(len(papers)))
    reasons: list[set[MatchReason]] = [set() for _ in papers]
    indexes: dict[MatchReason, dict[str, list[int]]] = {r: {} for r in MatchReason}
    identifiers: list[dict[MatchReason, str]] = [{} for _ in papers]
    for position, paper in enumerate(papers):
        for key in dedup_keys(paper):
            prefix, _, value = key.partition(":")
            reason = MatchReason(prefix)
            indexes[reason].setdefault(value, []).append(position)
            if reason in (MatchReason.DOI, MatchReason.ARXIV):
                identifiers[position][reason] = value

    def find(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for reason, index in indexes.items():
        for key in sorted(index):
            positions = index[key]
            if len(positions) < 2:
                continue
            roots = sorted({find(i) for i in positions})
            for partition in _compatible_partitions(roots, identifiers):
                if len(partition) < 2:
                    continue
                root = partition[0]
                reasons[root].add(reason)
                for other in partition[1:]:
                    parent[other] = root
                    reasons[root].update(reasons[other])
                    identifiers[root].update(identifiers[other])

    buckets: dict[int, list[int]] = {}
    for position in range(len(papers)):
        buckets.setdefault(find(position), []).append(position)

    groups = []
    for root, positions in buckets.items():
        members = tuple(papers[position] for position in positions)
        group_reasons = tuple(
            sorted(reasons[find(root)], key=lambda reason: reason.value)
        )
        groups.append(
            PaperGroup(
                members,
                _choose_primary(members, policy),
                group_reasons,
            )
        )
    return tuple(groups)


def _compatible_partitions(
    roots: list[int], identifiers: list[dict[MatchReason, str]]
) -> list[list[int]]:
    """只按有冲突的字段分区。唯一已知值允许补全；多值时缺失者单独成组。"""
    conflicts = []
    for field in (MatchReason.DOI, MatchReason.ARXIV):
        known = {identifiers[i][field] for i in roots if field in identifiers[i]}
        if len(known) > 1:
            conflicts.append(field)
    partitions: dict[tuple[str | None, ...], list[int]] = {}
    for root in roots:
        signature = tuple(identifiers[root].get(field) for field in conflicts)
        partitions.setdefault(signature, []).append(root)
    return list(partitions.values())


def _choose_primary(
    papers: tuple[ProviderPaper, ...], policy: DedupPolicy
) -> ProviderPaper:
    """优先级最高者胜出；同优先级保留 papers 中的原始顺序。"""
    best = papers[0]
    best_priority = policy.provider_priority.get(best.provider, 0)
    for paper in papers[1:]:
        priority = policy.provider_priority.get(paper.provider, 0)
        if priority > best_priority:
            best, best_priority = paper, priority
    return best
