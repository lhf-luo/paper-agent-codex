# literature-search

独立 Python 文献检索 SDK，支持 **arXiv、DBLP、OpenAlex、Semantic Scholar** 和可选的内网 DBLP。

## 更新 Skill 内置版本

这里是开发源码。`paper-search` 运行时只使用 `assets/sdk/` 内的 wheel 与锁文件，检索任务保存在调用方工作目录的 `data/search_runs/`。修改 SDK 后，从本仓库根目录执行：

```powershell
uv build --wheel literature_search --out-dir plugins/paper-agent/skills/paper-search/assets/sdk
uv lock --project plugins/paper-agent/skills/paper-search/assets/sdk --refresh-package literature-search
uv lock --check --project plugins/paper-agent/skills/paper-search/assets/sdk
```

推荐每次发布升级版本号并同步更新 `assets/sdk/pyproject.toml` 的 wheel 文件名，发布目录只保留当前版本。若同版本重新构建，须核对 `uv.lock` 中本地 wheel 的 SHA-256 是否已刷新。整个 Skill 可独立部署，不要打包 `.venv`、`__pycache__`、个人配置或工作区数据。

## 统一 Python 入口

每次可直接传入标识符。SDK 自动解析各来源的论文和作者 ID，保留来源记录，复用收集器的去重和错误报告。

```python
import asyncio
from literature_search import LiteratureCollector

async def main():
    doi = "10.7717/peerj.4375"
    async with LiteratureCollector() as client:
        topic = await client.search("open access", max_pages=1)
        paper = await client.lookup(doi)
        citing = await client.citations(doi, max_pages=1)
        cited = await client.references(doi, max_pages=1)
        others = await client.author_papers(doi, "Heather A. Piwowar", max_results=50)
        venue = await client.venue_papers("ICSE", 2024, max_pages=1)
        for result in (topic, paper, citing, cited, others, venue):
            print(result.status, len(result.unique_papers))
            for report in result.reports:
                print(report.provider, report.status, report.error_type)

asyncio.run(main())
```

单篇、引用和作者接口可将 DOI 换成关键字参数 `arxiv_id="1706.03762"`。按 arXiv ID 查单篇使用 arXiv 和 Semantic Scholar，引用或作者查询只使用 Semantic Scholar 的基础 ID。按 DOI 使用 OpenAlex 和 Semantic Scholar。每个来源按指定论文的署名匹配作者，支持大小写、空格及“姓, 名”写法。缺少 ID、重名或找不到完整署名将产生单来源错误，其他来源继续。结果排除原论文。作者档案仍可能有合并或拆分错误。

所有方法返回 `CollectionResult`。用 `providers=["openalex"]` 等限定兼容来源。列表查询的 `max_results`、`max_pages`、`page_size` 按来源计算，`candidate_budget` 限制去重前总量。会议查询使用在线 DBLP 和已配置的 DBLP Local，2020 年以前默认只用在线 DBLP。在线会议检索按词元匹配。

## 统一检索计划

`uv run python -m literature_search plan.json papers.json`（或 `uv run literature-search plan.json papers.json`）。主题查询沿用原 JSON。其他查询例子如下，每行是独立的一份计划。

```jsonl
{"operation":"lookup","doi":"10.7717/peerj.4375"}
{"operation":"citations","arxiv_id":"1706.03762","max_results":20}
{"operation":"references","doi":"10.7717/peerj.4375","providers":["openalex"]}
{"operation":"author_papers","doi":"10.7717/peerj.4375","author":"Heather A. Piwowar"}
{"operation":"venue_papers","venue":"ICSE","year":2024}
```

主题计划示例：

```json
{
  "queries": [
    {"field": "title", "all_of": [{"text": "graph learning", "phrase": true}], "none_of": ["survey"]},
    {"field": "abstract", "any_of": ["GNN", "collaborative filtering"]},
    {"all_of": ["recommendation", "graph"]}
  ],
  "year_from": 2023,
  "year_to": 2026
}
```

`field` 从 `TextTerm` 移到 `TextQuery`，统一作用于三个条件组。字符串等价于 `{"text": "...", "phrase": false}`。`all` 为默认综合范围，`title` 和 `abstract` 对范围有硬性要求。不同查询取并集，一条的排除词不会作用于另一条。`year_from/year_to` 为共享的起止年份（含两端），沿用各来源日期映射。

设置环境变量 `LITERATURE_SEARCH_DBLP_LOCAL_URL` 为内网 DBLP 服务根地址即可启用 `dblp_local`。可选 `venues` 为精确会议名称数组，目前仅内网 DBLP 支持；它不支持摘要。没有符合条件的来源时不放宽搜索范围。默认会向所有支持的已启用来源发送检索词。

命令行每个组合最多 5 页，在可执行组合间分配 500 条去重前预算。输出文件需不存在，`items` 为去重结果，`reports` 为执行摘要，`unsupported_queries` 为无来源可用的查询序号（从 1 开始）。部分成功或截断为 `partial`，全部失败时写入诊断并返回退出码 1。SDK 直接调用 `await collector.collect(SearchRequest(**plan), candidate_budget=500)`；单条 `query=` 写法仍可用，直接调用 Provider 时只能传一条查询。

## 初筛后按需补摘要

检索和去重不会触发额外查询。上层先根据标题初筛，只将选中的 `Paper` 传给独立的补全模块：

```python
from literature_search.enrichment import AbstractEnricher

# 在异步函数中，selected 是需要核对的 Paper 序列
results = await AbstractEnricher().enrich(selected, offline=False)
for item in results:
    print(item.status, item.paper.metadata.abstract)
```

结果与输入顺序一致。先使用已有摘要，再通过 DOI 批量查询 Semantic Scholar；缺 DOI 或未补到且有 arXiv ID 时，按 ID 查询 arXiv。指定了 arXiv 版本时只查询该版本。标识符不符不采纳，不做标题匹配。仅 `metadata.abstract` 和 `sources` 发生变化；原始对象不变。`offline=True` 只检查本地记录。

项目里的 `paper-search` Skill 通过 `screen.py get_papers` 核对批次和筛选结果，按需缓存成功的来源记录。缓存与原文件分开，不会改变批次哈希。旧的 `abstracts` 子命令只查看原始文件。

## Python 用法

```bash
uv sync
uv run python examples/cli.py --provider openalex
uv run python examples/collect.py --list
```

```python
from literature_search import SearchRequest, TextQuery, TextTerm
from literature_search.providers.openalex import OpenAlexProvider

request = SearchRequest(
    query=TextQuery(all_of=(TextTerm("graph learning"),)),
    page_size=10,
    max_pages=2,
)

async def main():
    async with OpenAlexProvider() as provider:
        async for page in provider.search_pages(request):
            for paper in page.papers:
                print(paper.metadata.title, paper.metadata.authors)

# 在异步环境中调用 main()
```

所有 Provider 使用相同的异步页面接口，分页状态在内部维护；`page_size` 省略时默认 100，超过各来源上限时截断。

`LiteratureCollector.collect()` 返回原始 `papers`（`ProviderPaper`）和合并后的 `unique_papers`（`Paper`）。两者都通过 `.metadata` 访问公共字段。合并论文的 `.sources` 逐条保留来源、原生 ID、引用数、原始书目信息及扩展字段。命令行 JSON 也使用 `items[].metadata` 和 `items[].sources`。

- [四家 Provider 能力与映射](docs/providers.md)
- [Provider 特殊能力：ID、作者、会议及引用](docs/provider-capabilities.md)
- [Paper 模型与来源信息缺口](docs/paper.md)
- [确定去重](docs/dedup.md)
- [配置与凭据](docs/configuration.md)
- [异步分页接口](docs/pagination.md)
- [多来源收集器与元类注册](docs/collection.md)
- [arXiv 查询说明](docs/arxiv-search.md)
- [Provider 目录约定](src/literature_search/providers/README.md)

已知边界：

- 在线 DBLP 在本地校验排除词和短语，访问可能被拦截。
- OpenAlex 不返回摘要；提交日期被映射为出版日期。
- Semantic Scholar 仅参与 ALL，bulk 不保证相关性排序。
- 单一 Provider 不回填缺失字段；补全由上层负责。
- 主题检索用 `SearchRequest`，其他入口用 `RelatedRequest`。分类、作者候选和批量 ID 查询仍可直接调用 Provider。

## 本地检查

测试目录仅在开发机保留，克隆仓库后可直接运行构建和源码检查。以下命令在 `literature_search/` 下执行。

```bash
uvx ruff check src examples
uvx ruff format --check src examples
uv build
```
