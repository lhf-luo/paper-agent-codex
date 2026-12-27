# Paper 模型与来源信息缺口

`ProviderPaper` 和 `Paper` 都通过 `.metadata` 访问同一套 `PaperMetadata` 字段。前者是一条来源记录，后者是用于显示和筛选的合并结果。

```python
for paper in result.unique_papers:
    print(paper.metadata.title, paper.metadata.abstract)
    for source in paper.sources:
        print(source.provider, source.source_id, source.citation_count)
        print(source.metadata.title)
```

## PaperMetadata 公共字段

| 字段 | 类型 | 含义 |
|---|---|---|
| `title` | `str` | 标题 |
| `authors` | `tuple[str, ...]` | 作者姓名字符串，不含 ID/单位 |
| `year` | `int \| None` | 来源记录年份；arXiv 取当前返回版本 `<updated>` 的年份，其他来源取出版年份；不是抓取年份 |
| `venue` | `str \| None` | 会议或期刊名 |
| `external_urls` | `tuple[str, ...]` | 其他外链，未区分语义 |
| `abstract` | `str \| None` | 原始 DBLP/OpenAlex 不提供；合并后可取其他已有来源的摘要，不额外请求 |
| `doi` | `str \| None` | DOI |
| `arxiv_id` | `str \| None` | arXiv 编号 |
| `landing_url` | `str \| None` | 详情页 |
| `pdf_url` | `str \| None` | 明确 PDF 地址 |

## ProviderPaper 来源记录

| 字段 | 类型 | 含义 |
|---|---|---|
| `provider` | `str` | 单个来源名称 |
| `source_id` | `str` | 仅在本来源下解释的原生 ID |
| `metadata` | `PaperMetadata` | 此来源提供的标准化书目信息 |
| `version` | `int \| None` | arXiv 版本号 |
| `citation_count` | `int \| None` | 来源声明的引用数 |
| `referenced_works` | `tuple[str, ...]` | 来源原生参考文献 ID |
| `best_oa_location` | `OpenAccessLocation \| None` | 最佳开放获取位置 |
| `extras` | `dict[str, object]` | 按来源分组的未标准化信息 |

`OpenAccessLocation` 包含 `landing_url / pdf_url / license / version / is_oa`。

## Paper 合并结果

- `metadata` 是合并后的 `PaperMetadata`。普通字段按优先级取首个非空、非零值，不保证所有字段来自同一来源。
- `external_urls` 为全部外链的有序并集。
- `sources` 为非空的 `tuple[ProviderPaper, ...]`，逐条保留同一来源的多次命中。引用数、原生 ID、版本、开放位置和扩展字段不拼接。对象在内存中与原始结果共享，请勿修改其中可变的 `extras` 内容。
- `result.papers` 及各 Provider 的检索和查找结果为来源记录。`result.unique_papers` 始终为合并论文；关闭去重时每篇仅有一个来源。
- JSON 的 `items` 与合并模型一致。初筛只读 `items[i].metadata.title` 和 `items[i].metadata.abstract`，无需发送 `sources`。

## extras 约定

- 键为来源 ID，例如 `source.extras["openalex"]`。
- 结构不稳定，只供调试、后续设计或上层补全使用。
- 不保证跨来源同名键语义一致。

当前写入的典型内容：

- arXiv：分类、主分类、`journal_ref`、评论、提交/更新时间、作者单位、报告号。
- DBLP：`dblp_key`（通过 `source.extras["dblp"]["dblp_key"]` 访问）、作者 PID、volume、number、pages、publisher。
- OpenAlex：语言、出版日期、topics、keywords、biblio、FWCI、撤稿标记、索引来源、外部 IDs、开放获取状态。
- Semantic Scholar：研究领域、TLDR、出版日期、影响力引用数、参考文献数、外部 IDs、作者 ID、OA PDF 元数据。

## 仍未进入 Paper 的来源信息

### arXiv

作者单位、报告号等已进入 extras；没有引用数据。

### DBLP

作者 PID、卷期页码已进入 extras；没有摘要和引用数据。

### OpenAlex

引用数、参考文献、最佳 OA 位置已进入标准字段；以下仍在 extras 或未承载：

```text
related_works、topics、keywords、language、publication_date、biblio、
fwci、引用百分位、is_retracted、indexed_in、ids、open_access、
authorships 机构、counts_by_year、has_content
```

### Semantic Scholar

引用数、最佳 OA PDF 已进入标准字段；以下仍在 extras：

```text
reference_count、influential_citation_count、fields_of_study、tldr、
publication_date、external_ids、author_ids、open_access_pdf 状态
```

仍未承载：`authors.hIndex`、`embedding`、`publicationVenue` 详情、`referenceCount` 对应的实际参考文献列表。

## 后续设计建议

- `citation_count` 已跨 OpenAlex / Semantic Scholar 可用，保持可选。
- `referenced_works` 目前是来源原生 ID，跨来源合并前需要标识符映射。
- `best_oa_location` 在 OpenAlex 是完整位置对象，在 S2 只映射了 PDF URL 和 `is_oa`。
- 作者 ID、机构、主题等来源私有信息继续留在 extras，等来源足够多再决定是否提升为标准字段。
