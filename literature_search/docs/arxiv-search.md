# arXiv 文本搜索

四家对比见 [Provider 能力与映射](providers.md)。

## 使用示例

```python
import asyncio
from datetime import date

from literature_search import SearchRequest, TextField, TextQuery, TextTerm
from literature_search.providers.arxiv import ArxivProvider


async def main():
    request = SearchRequest(
        query=TextQuery(
            field=TextField.TITLE,
            all_of=(
                TextTerm("retrieval augmented generation", phrase=True),
                "security",
            ),
            any_of=(
                "retrieval",
                "generation",
            ),
            none_of=(TextTerm("image"),),
        ),
        submitted_from=date(2020, 1, 1),
        submitted_to=date(2025, 12, 31),
        page_size=20,
    )
    async with ArxivProvider() as provider:
        async for page in provider.search_pages(request):
            for paper in page.papers:
                print(paper.metadata.arxiv_id, paper.metadata.title, paper.metadata.pdf_url)


asyncio.run(main())
```

## 输入语义

- `TextField` 只有 `ALL / TITLE / ABSTRACT`；作者条件不在 `SearchRequest` 中。
- 普通多词拆成 AND；`phrase=True` 使用双引号短语。
- `submitted_from/to` 映射到 `submittedDate`，UTC、精确到分钟，端点是否闭合官方未承诺。
- `page_size=None` 使用默认值 100；超过 2000 截断。
- 不再发送排序参数，使用 arXiv 默认相关性顺序。

## 内部能力

`ArxivProvider._search_category_pages(categories, ...)` 支持按学科分类检索，但**不接入 `SearchRequest` 或收集器**，供后续上层设计使用。`supports_categories_search = True` 只是能力标志。

## 响应与错误

- Atom XML 使用安全解析器；保留 `totalResults`、`startIndex`、`itemsPerPage`。
- `year` 取论文条目 `<updated>` 的年份，表示返回版本的年份，不是首次提交年、正式出版年或抓取年；缺失时为 `None`。
- `abstract` 为纯文本；同时保留分类、主分类、DOI、发表说明、评论、页面/PDF 链接。
- 空结果是正常页；错误 feed 会抛出 `ProviderResponseError`。
- HTML/反爬页面抛出 `ProviderBlockedError`。
- 请求失败抛出 `ProviderRequestError`。
- 请求间隔至少 3 秒；结果窗口 30000。
