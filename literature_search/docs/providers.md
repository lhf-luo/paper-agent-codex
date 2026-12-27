# Provider 能力与映射

`SearchRequest.queries` 的每条查询只选一个 `field`，同时约束 `all_of / any_of / none_of`。`query=` 可用于单条查询。字符串是 `phrase=False` 的简写。日期、会议和分页预算由各查询共享配置；不支持的组合不发请求。

## 支持矩阵

图例：✅ 原生支持；⚠️ 降级/近似；❌ 不支持。

| 能力 | arXiv | DBLP | OpenAlex | Semantic Scholar |
|---|---|---|---|---|
| `all_of` | ✅ `AND` | ✅ 空格 | ✅ `AND` | ✅ `+` |
| `any_of` | ✅ `OR` | ✅ `\|` | ✅ `OR` | ✅ `\|` |
| `none_of` | ✅ `ANDNOT` | ⚠️ 只本地过滤 | ✅ `AND NOT` | ✅ `-` |
| `phrase=True` | ✅ 双引号 | ✅ 本地校验连续词元 | ✅ 双引号 | ✅ 双引号 |
| `ALL` | ✅ `all:` | ✅ 跨字段 | ✅ `search=` | ✅ `query=` |
| `TITLE` | ✅ `ti:` | ✅ 本地校验 | ✅ `title.search` | ❌ |
| `ABSTRACT` | ✅ `abs:` | ❌ | ✅ `abstract.search` | ❌ |
| `submitted_from/to` | ✅ 提交日期 | ⚠️ 转换为年份 | ⚠️ 转换为出版日期 | ⚠️ 转换为出版日期 |
| `abstract` 输出 | ✅ | ❌ 无 | ❌ 不返回 | ✅ |
| `citation_count` | ❌ | ❌ | ✅ | ✅ |
| `referenced_works` | ❌ | ❌ | ✅ | ❌ |
| `best_oa_location` | ❌ | ❌ | ✅ | ⚠️ 仅 PDF/是否 OA |
| 默认页大小 | 100 | 100 | 100 | 100 |
| 单页上限 | 2000 | 1000 | 100 | 1000 |
| 分页 | offset | offset | cursor | token + 本地切片 |
| 反爬风险 | 低 | **高** | 低 | 限流 429 |

## 各来源说明

### arXiv

- 原生支持结构化布尔和短语；`submittedDate` 是提交时间。
- 不返回引用数据；`all` 不是全文检索。
- `categories` 已从 `SearchRequest` 移除，现可通过 Provider 独立的 `search_category_pages()` 按分类和提交时间检索，不接入收集器。
- `supports_categories_search = True`。

### DBLP

- `phrase` 在单一字段内按规范化词元连续匹配；不跨标题、作者等字段。
- `none_of` 不发送到远端，只在候选结果上本地过滤。
- 不支持 `ABSTRACT`。单边年份限制在本地验证，不当成单年。
- 提交日期按年份展开：`year:2020|year:2021`。
- 不支持排序；`total` 因本地过滤通常为 `None`。
- 在线访问可能被反爬拦截，抛出 `ProviderBlockedError`。

### 内网 DBLP（可选）

`LITERATURE_SEARCH_DBLP_LOCAL_URL` 指定服务根地址，未配置时不参与收集。支持 `all`、`title`、短语、年份和精确的 `venues` 数组，不支持 `abstract`。适配器调用 `POST /v1/papers/search` 并处理游标，每页上限 100。原内网服务协议不变。

### OpenAlex

- `ALL` 进入 `search=` 布尔串；`TITLE/ABSTRACT` 进入 `filter`。
- 完整布尔式统一限定到指定字段。
- 提交日期映射为 `from_publication_date` / `to_publication_date`，语义变成出版日期。
- 不还原 `abstract_inverted_index`，`abstract=None`。
- 使用 cursor 分页，单页上限 100。

### Semantic Scholar

- 使用 `/paper/search/bulk`；只参与 `ALL` 查询。
- 布尔运算符：`+`、`|`、`-`、双引号短语。
- 普通词元逐个加引号，避免 `* ~ + | - ( )` 注入。
- 提交日期映射为 `publicationDateOrYear`。
- bulk 忽略 `limit`，Provider 缓冲远端批次后按 `page_size` 切片。
- 不保证相关性排序；无 Key 时容易触发 429。

## 能力标志

`BaseProvider.capabilities` 是 `SearchCapabilities`，由 `supports(request)` 检查标题、摘要、短语、年份和会议条件。子类可进一步限制组合；直接分页调用也拒绝不支持的输入。另有独立的作者和分类能力标志：

```python
supports_author_search: bool = False
supports_categories_search: bool = False
```

所有四家现在都声明 `supports_author_search=True`；arXiv 的作者能力为姓名字符串检索，另外三家返回作者实体候选。仅 arXiv 声明 `supports_categories_search=True`（arXiv 学科分类，不等同于其他来源主题体系）。详细独立方法见 [Provider 特殊能力](provider-capabilities.md)。

## 通用异常

- `ProviderRequestError`：HTTP/网络错误，含状态码。
- `ProviderResponseError`：响应损坏或 API 报错。
- `ProviderBlockedError`：疑似反爬/人机验证页面。
