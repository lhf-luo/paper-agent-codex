# 异步分页检索

文本搜索统一返回 `AsyncIterator[SearchPage]`。已接入 arXiv、DBLP、OpenAlex、Semantic Scholar。

```python
import asyncio

from literature_search import SearchRequest, TextQuery, TextTerm
from literature_search.providers.openalex import OpenAlexProvider


async def main():
    request = SearchRequest(
        query=TextQuery(all_of=(TextTerm("graph learning"),)),
        page_size=50,      # 可省略；省略时使用 Provider 默认 100
        max_pages=3,
        max_results=120,
    )
    async with OpenAlexProvider() as provider:
        async for page in provider.search_pages(request):
            print(page.page_number, page.total, page.truncated)
            for paper in page.papers:
                print(paper.metadata.title)


asyncio.run(main())
```

## 请求模型

`SearchRequest` 只保留：

| 字段 | 含义 |
|---|---|
| `query` | 结构化 `all_of / any_of / none_of` |
| `submitted_from/to` | 提交日期范围；各来源映射方式不同 |
| `page_size` | 期望页大小；`None` 使用 Provider 默认值 100 |
| `max_pages` | 最多请求多少页 |
| `max_results` | 最多返回多少篇 |

不再包含 `categories`、`sort_by`、`sort_order`，也不包含作者条件。作者检索和分类检索后续单独设计。

## 页大小

- 默认页大小 100。
- 每个 Provider 声明 `max_page_size`；请求超过上限时**截断**，不报错。
- 当前上限：arXiv 2000、DBLP 1000、OpenAlex 100、Semantic Scholar 1000。
- Semantic Scholar 的 bulk 接口忽略 `limit`，实际固定返回最多 1000 条；Provider 会缓存并按 `page_size` 本地切片。

## 分页与预算

- 创建迭代器不会请求网络，只有 `anext()` / `async for` 需要下一页时才请求。
- offset、cursor、token 保留在每个迭代器的内部状态中。
- `max_pages` 限制请求页数；`max_results` 限制累计返回论文数。
- 命中预算且仍可能有下一页、裁剪当前批次或达到来源窗口时，最后一页 `truncated=True`。
- `total` 是来源声明的匹配总数；DBLP 本地过滤后通常为 `None`，只有来源零结果可信。
- `source_total` 是远端候选总数。
- 错误抛出异常，不生成假空页；中途失败不撤销已经返回的页面。
- 空 `papers` 不代表结束，应继续消费迭代器。
- 重复游标会报错；迭代应在 Provider 的 `async with` 内完成。

## 各来源分页方式

| Provider | 机制 | 备注 |
|---|---|---|
| arXiv | offset（`start`） | 结果窗口 30000 |
| DBLP | offset（`f`） | 单页最多 1000；深分页未验证 |
| OpenAlex | cursor（`cursor=*`） | 超过 1 万条必须用 cursor |
| Semantic Scholar | token（bulk） | 本地缓冲并按 `page_size` 切片 |

## 反爬识别

Provider 解析响应时如果发现 HTML、Anubis、验证码等特征，抛出 `ProviderBlockedError`，消息以“页面无法解析，可能受到反爬限制”开头。它继承 `ProviderResponseError`，不会伪装成空结果。

## 命令行示例

```bash
uv run python examples/cli.py --provider arxiv
uv run python examples/cli.py --provider dblp
uv run python examples/cli.py --provider openalex
uv run python examples/cli.py --provider semanticscholar
```
