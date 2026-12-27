# 多来源收集与元类注册

## 使用收集器

```python
from literature_search import LiteratureCollector, SearchRequest, TextQuery, TextTerm

request = SearchRequest(
    query=TextQuery(all_of=(TextTerm("graph learning"),)),
    page_size=10,
    max_pages=2,
    max_results=20,
)

# 放在异步函数中：
print(LiteratureCollector.available_providers())  # 当前内置 arxiv/dblp/openalex/semanticscholar
async with LiteratureCollector(concurrency=2) as collector:
    result = await collector.collect(request, providers=("arxiv", "dblp"))

for paper in result.unique_papers:  # 去重合并后的论文
    print(paper.metadata.title, [(s.provider, s.source_id) for s in paper.sources])

if result.deduplicated is not None:
    print("去重后组数：", result.deduplicated.group_count)

for report in result.reports:
    print(report.provider, report.status, len(report.pages), report.truncated)
    print(report.error_type, report.error_message)
```

- `providers=None` 在所有已注册来源中按能力路由；显式列表限制候选来源，不绕过 `supports()`。重复名称只执行一次。
- 未知名称、空列表等是调用方配置错误，发起请求前直接报错。
- `concurrency` 限制一次 collect 中同时执行的来源数量；每个来源内部仍按需逐页请求。
- `max_pages/max_results` 是每条查询在每个来源的独立预算。可用 `collect(..., candidate_budget=500)` 均分去重前总预算，仍不突破单项上限。
- `SearchRequest(queries=[...])` 由收集器按计划顺序分发，所有请求结束后统一去重。直接调用 `search_pages` 仅接受单条查询。
- 收集器使用同一 HTTP transport，因此同一实例内调用共享来源级限流；独立收集器不做跨进程限流。
- 默认在原始结果上附加确定去重视图；可用 `deduplicate=False` 关闭。
- 只合并已收集记录，不发起外部补全、不存储，也不把各来源分数混成全局排名。
- 每个来源仍收到原始统一查询；不支持的条件进入来源失败报告，不自动删掉条件或放宽查询。

## 返回值

`CollectionResult`：

- `papers`：按请求顺序汇总的 `ProviderPaper`，未去重。
- `unique_papers`：去重合并后的 `Paper`；关闭去重时仍返回 `Paper`，每篇只有一个来源记录。
- `deduplicated`：`DeduplicatedResult | None`，默认存在。
- `reports`：每条查询的各个可用来源的 `ProviderReport`，`query_number` 从 1 开始。
- `unsupported_queries`：没有可用来源的查询序号。全部不支持为 failed，部分不支持且其他查询有成功为 partial。
- `status`：全部正常结束为 succeeded；全部无页面即失败为 failed；其他不完整情况为 partial。

`ProviderReport` 包含来源、页面、论文、耗时、截断标记，以及错误类型和信息。
正常零结果仍为 succeeded；命中预算或来源限制为 partial；中途失败保留先前页面并标为 partial。
因此即便 `result.papers` 为空，也必须检查 status，不能把失败当作零匹配。

预期 SDK 错误和 Provider 参数 ValueError 会隔离到对应来源。编程错误不吞掉，TaskGroup 将取消其他任务并传播异常组。
外部取消不会变成失败报告，所有子任务会被取消并关闭页面流。需要整体时限时，可在外层使用 `asyncio.timeout(...)`。
调用必须处于收集器的 `async with` 中；退出时只关闭自建资源，注入 transport 的关闭责任属于调用方。

## 元类如何登记提供商

```text
具体 Provider 继承 BaseProvider
            ↓
ProviderMeta 在类创建时检查 provider_id 并登记 class
            ↓
注册表：{'arxiv': ArxivProvider, 'dblp': DblpProvider, ...}
            ↓
收集器按名称实例化并调用 search_pages(request)
```

元类不是自动扫描所有文件的工具：**模块必须被导入，类才会创建并注册**。
`load_builtin_providers()` 显式导入内置模块；以后新增内置模块需要在加载列表中加入名称。
空白占位模块不显示为已实现来源。外部自定义 Provider 由调用方显式导入，无需编辑内置列表。

注册表不保存客户端实例，抽象类不注册，具体类必须显式声明唯一的小写 provider_id；重复 ID 或缺失 ID 直接报错。
`registered_providers()` 返回已导入类的只读快照；`available_providers()` 会先加载内置模块。

## 扩展示例

```python
from literature_search import SearchPage
from literature_search.providers.base import BaseProvider

class ExampleProvider(BaseProvider):
    provider_id = "example"

    async def search_pages(self, request):
        # 示例：不分页且没有匹配结果，仅生成一个页面。
        yield SearchPage(
            provider=self.provider_id,
            papers=(),
            total=0,
            page_number=1,
            page_size=request.page_size,
            request_url="https://example.org/search",
        )
```

导入包含此类的模块后即可 `collect(request, providers=("example",))`。
子类若重写构造函数，应保留 `transport=` 注入契约；若有特殊必填配置，未来应增加显式工厂配置，不能偷偷读取宿主项目状态。

## 演示

```bash
uv run python examples/collect.py --list
uv run python examples/collect.py --providers arxiv dblp --query "graph learning"
```

`--list` 不请求网络。实际收集依赖外部可访问性；当前 DBLP 网络仍可能返回反机器人页面。
