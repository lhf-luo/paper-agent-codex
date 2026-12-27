# 配置与凭据

## 原则

- 环境变量名由 Provider 自己声明，新增 Provider 不改中心配置表。
- `BaseProvider` 统一解析、校验并抛出 `ProviderConfigurationError`。
- 库不自动加载 `.env`；`.env` 只由 CLI/宿主应用加载。
- 密钥不进入 `Paper`、`extras`、日志或未脱敏 URL。

## 网络与诊断

`uv run --project literature_search paper-search doctor` 检查环境变量是否存在，并用固定公开检索词分别做匿名直连与代理测试，不输出凭据或查询 URL。`--offline` 只读取配置，`--with-keys` 在正常线路上额外使用已配置的密钥发起一次查询。诊断不自动重试，不会创建搜索任务，不写 Zotero。HTTP 429 表示当次被限流，不等同于密钥无效。

在线 Provider 在各自 `provider.py` 中用 `use_proxy = True/False` 控制搜索和详情查询，默认直连。代理地址来自 `LITERATURE_HTTP_PROXY`，例如 `http://127.0.0.1:7890`。启用但地址缺失或无效时报告配置错误，不回退。自建 HTTP 客户端不继承系统代理；显式注入的客户端由调用方控制线路。修改 SDK 后按 README 重新打包 Skill。

`LITERATURE_SEARCH_DBLP_LOCAL_URL` 必须是可访问的 HTTP(S) 服务根地址。空白或 `00.0.0`、`0.0.0.0` 等占位地址自动禁用；本地 DBLP 不使用在线代理。诊断仅检查检索来源。

本地服务只覆盖出版年份 2020 年起的记录。统一检索的 `all` 覆盖题名、作者、出版物名称；`title` 只搜题名，`abstract` 不路由到本地。`venues` 精确匹配书目名，页大小至多 100。仅本地收集使用 `collector.collect(request, providers=("dblp_local",))`。`DblpLocalProvider` 还支持 `dataset()`、`lookup(key)`、`lookup_doi(doi)`、`search_authors(name)`、`author_papers(author_id)`、`search_venue_pages(venue, year=...)` 和组合条件 `browse(...)`。DOI 返回所有同号记录，作者候选的 `source_id` 是当前库内数字编号，`extras.identity_verified` 为假时不能假定同名即同一人。服务不可用时不自动转发到公网。

## Provider 声明

```python
class OpenAlexProvider(BaseProvider):
    provider_id = "openalex"
    environment_variables = {
        "api_key": "LITERATURE_SEARCH_OPENALEX_API_KEY",
        "mailto": "LITERATURE_SEARCH_OPENALEX_MAILTO",
    }
    required_credentials = ()
```

`environment_variables` 的键是逻辑凭据名，值是环境变量名。

`required_credentials` 列出的逻辑名缺失时，构造 Provider 直接失败。

## 当前变量

| Provider | 逻辑名 | 环境变量 | 必需 |
|---|---|---|---|
| OpenAlex | `api_key` | `LITERATURE_SEARCH_OPENALEX_API_KEY` | 否 |
| OpenAlex | `mailto` | `LITERATURE_SEARCH_OPENALEX_MAILTO` | 否 |
| Semantic Scholar | `api_key` | `LITERATURE_SEARCH_SEMANTIC_SCHOLAR_API_KEY` | 否 |
| CORE（未实现） | `api_key` | `LITERATURE_SEARCH_CORE_API_KEY` | 是 |
| Unpaywall（未实现） | `email` | `LITERATURE_SEARCH_UNPAYWALL_EMAIL` | 是 |
| Exa（未实现） | `api_key` | `LITERATURE_SEARCH_EXA_API_KEY` | 否 |

## 注入与优先级

```python
provider = OpenAlexProvider(
    credentials={"api_key": "explicit"},
    environ={"LITERATURE_SEARCH_OPENALEX_MAILTO": "me@example.org"},
)
```

顺序：

```text
显式 credentials
  > environ
  > 缺失
```

测试可传 `environ={}` 避免宿主环境影响。

## 缺失凭据

直接构造：

```python
CoreProvider(environ={})
# ProviderConfigurationError: core 缺少必需凭据：
# api_key（环境变量 LITERATURE_SEARCH_CORE_API_KEY）
```

通过收集器：

```text
该来源 status=failed
其他来源继续执行
最终 CollectionResult.status=partial
```

异常只包含变量名，不包含值。

## 脱敏

- HTTP 请求头不会进入 `SearchPage.request_url`。
- 查询参数中的 `api_key`、`mailto`、`email` 会被替换为 `REDACTED`。
- `ProviderConfigurationError` 不输出密钥值。
- 不要把 `self._credentials` 直接写入日志。

## `.env`

CLI 可以选择：

```python
from dotenv import load_dotenv

load_dotenv()
```

或者直接使用：

```bash
uv run --env-file .env python examples/cli.py --provider openalex
```

SDK 核心依赖不包含 `python-dotenv`。
