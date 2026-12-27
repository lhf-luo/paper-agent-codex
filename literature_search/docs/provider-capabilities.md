# Provider 特殊能力

单篇、双向引用、作者作品和会议检索已接入 [统一收集器](../README.md#统一-python-入口)，下表说明可单独调用的来源接口。
单个 Provider 不调用其他提供商，不补全缺失字段，不自动消歧作者。

## 方法清单

| Provider | 方法 | 输入 | 输出 |
|---|---|---|---|
| arXiv | `lookup(arxiv_id)` | arXiv ID，可带 `vN` | `ProviderPaper \| None` |
| arXiv | `lookup_many(arxiv_ids)` | ID 序列，自动按 100 分批 | `tuple[LookupItem, ...]` |
| arXiv | `search_author_pages(author, ...)` | 作者姓名、可选提交日期与预算 | 异步 `SearchPage` 流 |
| arXiv | `search_category_pages(categories, ...)` | 分类 OR、可选提交日期与预算 | 异步 `SearchPage` 流 |
| DBLP | `lookup(key)` | DBLP Key | `ProviderPaper \| None` |
| DBLP | `search_authors(name, ...)` | 作者姓名 | 异步 `AuthorPage` 候选流 |
| DBLP | `author_papers(pid, ...)` | 已确定的作者 PID | 异步 `SearchPage` 流 |
| DBLP | `search_venue_pages(venue, year=..., ...)` | 会议/期刊名称，可选单年 | 异步 `SearchPage` 流 |
| OpenAlex | `lookup(identifier)` | Work ID / DOI / PMID / PMCID / MAG | `ProviderPaper \| None` |
| OpenAlex | `search_authors(name, ...)` | 作者姓名 | 异步 `AuthorPage` 候选流 |
| OpenAlex | `author_papers(author_id, ...)` | `A...` 作者 ID 或 URL | 异步 `SearchPage` 流 |
| OpenAlex | `reference_pages(identifier, ...)` | Work ID 或 lookup 支持的标识符 | 异步参考文献流 |
| OpenAlex | `citation_pages(work_id, ...)` | `W...` Work ID 或 URL | 异步被引论文流 |
| Semantic Scholar | `lookup(identifier)` | paperId / DOI / ARXIV / MAG / ACL / PMID / PMCID / URL / CorpusId | `ProviderPaper \| None` |
| Semantic Scholar | `lookup_many(identifiers)` | 标识符序列，自动按 500 分批 | `tuple[LookupItem, ...]` |
| Semantic Scholar | `match_title(title)` | 已知标题，1—500 字符 | `TitleMatch` |
| Semantic Scholar | `search_authors(name, ...)` | 作者姓名 | 异步 `AuthorPage` 候选流 |
| Semantic Scholar | `author_papers(author_id, ...)` | 数字作者 ID | 异步 `SearchPage` 流 |
| Semantic Scholar | `reference_pages(identifier, ...)` | 论文标识符 | 异步参考文献流 |
| Semantic Scholar | `citation_pages(identifier, ...)` | 论文标识符 | 异步被引论文流 |

## 分页参数

论文列表与作者列表方法均接受独立的 `page_size=None, max_pages=None, max_results=None`，不构造虚假的文本 SearchRequest。
默认页大小 100，超过来源上限自动裁剪。S2 引用边端点保守限制为每页 100，作者论文和作者搜索沿用来源上限。

`search_category_pages` 和 `search_author_pages` 还接受 `submitted_from/to`（`datetime.date`）。

## 返回模型

位于 `providers/capability_models.py`：

- `Author(provider, source_id, name, url, extras)`：作者实体候选；不代表已确认的目标作者。
- `AuthorPage(provider, authors, total, page_number, request_url, truncated)`：作者分页。
- `LookupItem(identifier, paper)`：保留每个输入及其匹配；`paper=None` 是正常未命中。
- `TitleMatch(query, paper, score)`：标题最佳匹配；score 是来源评分，不可跨查询当置信概率。

HTTP 404 对单篇 lookup 和 match_title 转成正常未命中。403、429、网络错误继续抛 SDK 异常。
畸形 JSON/XML、反爬页面不伪装为未命中。批量返回长度不符也报错，不错配输入与响应。

## 调用示例

```python
from literature_search.providers.arxiv import ArxivProvider
from literature_search.providers.dblp import DblpProvider
from literature_search.providers.openalex import OpenAlexProvider
from literature_search.providers.semantic_scholar import SemanticScholarProvider

async def examples():
    async with ArxivProvider() as provider:
        paper = await provider.lookup("1706.03762v1")
        results = await provider.lookup_many(("1706.03762", "1810.04805"))
        async for page in provider.search_category_pages(("cs.CL", "cs.IR"), max_pages=1):
            print(page.papers)

    async with DblpProvider() as provider:
        async for page in provider.search_venue_pages("ICSE", year=2024, max_pages=1):
            print(page.papers)
        async for candidates in provider.search_authors("Yann LeCun", max_pages=1):
            print(candidates.authors)  # 人工选择 PID 后调用 author_papers(pid)

    async with OpenAlexProvider() as provider:
        paper = await provider.lookup("doi:10.7717/peerj.4375")
        async for page in provider.citation_pages("W2741809807", max_pages=1):
            print(page.papers)

    async with SemanticScholarProvider() as provider:
        result = await provider.match_title("Attention Is All You Need")
        batch = await provider.lookup_many(("ARXIV:1706.03762", "CorpusId:123456"))
```

## 来源边界

### arXiv

- 作者只是索引中的姓名字符串，不提供作者实体、ID 或消歧。
- 单个 ID 不带版本查询最新版本，带版本查询指定版本；批量保留顺序和重复项。
- API 可能整批报错；此时抛异常，而不是把每项伪装成 not_found。
- 部分未返回 ID 用 `LookupItem.paper=None` 标记。
- 原有私有 `_search_category_pages()` 暂保留；新增公开分类方法供直接调用，但顶层不接入。

### DBLP

- Key/PID 使用官方 XML，安全解析，不依赖未确认的 PID JSON 形态。
- PID XML 一次返回元数据，再本地切片；total 仅代表实际返回条数，不保证作者档案完整。
- venue 方法使用 `venue:` 词元和可选 `year:`，不是会议身份解析，也不保证与某一 DBLP stream 完全一致。
- 反爬页面继续抛 `ProviderBlockedError`，不绕过反爬、不切其他数据源。

### OpenAlex

- 姓名搜索使用 `/authors`；作者论文使用明确 Author ID 的过滤，不把姓名当 ID。
- 参考文献先读 referenced_works，再按 Work ID 在同一来源分批取详情；这属于该来源的关系展开，不是跨来源补全。
- `reference_pages.total` 是来源声明的参考 ID 数，实际返回的详情可能更少。
- 只有 DOI/ID 元数据，不还原摘要；所有新请求继续使用现有凭据并脱敏 URL。

### Semantic Scholar

- 引用边中 `citedPaper` 是参考文献，`citingPaper` 是引用目标论文的施引论文，方向不可颠倒。
- 引用边论文为 null 或不可用时不生成伪记录；仍按原始 next 继续分页。
- batch 采用只读 POST，与 GET 共用重试、限流和凭据；只重试整个查询批次，不会改变输入。
- match_title 不做二次模糊匹配、不本地挑选候选，保留来源结果和评分。

## 验证范围

新增自动测试均使用固定响应和 MockTransport，未用用户 API Key 发起联网查询。
本轮不声称已通过全部特殊端点的真实联调；DBLP 可访问性、作者档案完整度和外部配额仍由服务决定。
