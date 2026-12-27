# 去重与组内合并

## 调用

```python
result = await collector.collect(request)  # 默认分组并合并
for paper in result.unique_papers:
    print(paper.metadata.title, [(s.provider, s.citation_count) for s in paper.sources])

print(result.deduplicated.group_count)
```

独立使用：

```python
from literature_search.dedup import DedupPolicy, deduplicate
from literature_search.providers.base import BaseProvider

result = deduplicate(
    papers,
    DedupPolicy(provider_priority=dict(BaseProvider.provider_priorities)),
)
```

## 流程

```text
Sequence[ProviderPaper]
    → _exact_groups()：按匹配键分阶段合并，每次先检查整组标识符
    → merge_group()：每组生成一个新的 Paper
    → DeduplicatedResult(papers=...)
```

依次使用以下匹配键。每个键独立提供合并依据，不需要作者匹配。

1. 同一 `provider` 下相同的非空 `source_id`。不同来源之间不能只看原生 ID。
2. DOI 去除 `doi:` 或 DOI 链接前缀并统一大小写。
3. arXiv ID 去除前缀、链接包装和版本号。arXiv 来源缺少该字段时，也尝试解析其 `source_id`。原版本信息仍保留在 `sources` 中。
4. 非空标题经 NFKC、casefold、标点与空白规范化后完全相同。保留数字和词尾的 `+`、`#`，区分 `C`、`C++`、`C#`。

所有阶段都以整组已有的 DOI 和 arXiv ID 为准。如果同一匹配键下某类标识符有多个不同的已知值，就按该标识符分开，缺失该字段的记录另成一组。比如同名记录分别有 DOI A、DOI B、无 DOI 时，不能按输入顺序把第三条归到 A 或 B。若只有 DOI A 和无 DOI 两条，且没有其他冲突，就可以合并。

## 返回

- `papers`：每组一篇合并论文。
- `group_count`：合并论文数量。
- `warnings`：预留的去重警告，目前为空。

**不返回 groups 或 reasons**。内部的 `_exact_groups()`、`PaperGroup`、`MatchReason` 仍保留，调试时可以直接调用；原始来源记录仍由 `CollectionResult.reports` 保存。

## 合并规则

优先级：OpenAlex 40、Semantic Scholar 30、DBLP 和内网 DBLP 20、arXiv 10；同优先级保持输入顺序。

1. **sources**：按优先级保留每条 `ProviderPaper`，原生 ID、版本、引用数、参考文献、开放获取信息和 `extras` 不再合并。引用数 `0` 和 `None` 分别表示零引用和未知。
2. **external_urls**：所有记录的外链按优先级顺序取有序并集。
3. **其他公共字段**：按优先级取第一个有效值；None、数值 0、空白字符串、空集合向下回退。作者数组整体选择，不拼接。
4. 若所有记录都没有有效值，保留最高优先级记录的原值。单条记录复用其元数据。

## 风险与边界

- 不使用作者、模糊相似度或 AI 判断。标题相同且没有冲突标识符的不同论文仍有误合并可能。
- 不做外部网络补全；只合并当前已经收集到的数据。
- 不返回字段冲突报告；可从 `paper.sources` 查阅各来源原值。

## 文件

```text
dedup/
├── models.py     结果模型、策略和内部调试分组
├── identity.py   来源键、DOI、arXiv ID 与标题规范化
├── service.py    分组及合并调用入口
└── merge.py      合并元数据、保留各条来源记录
```
