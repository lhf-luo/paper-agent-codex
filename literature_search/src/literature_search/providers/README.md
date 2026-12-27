# Provider 目录约定

```text
providers/
├── README.md        # 本约定
├── __init__.py
├── base.py          # BaseProvider：公共生命周期
├── registry.py      # ProviderMeta、注册表、内置加载
├── protocols.py     # 跨 Provider 的能力协议
├── arxiv/           # 一个 Provider 一个子包
│   ├── __init__.py  # 导出 Provider 类，导入即注册
│   ├── provider.py  # 请求编排、参数构造
│   ├── query.py     # 统一条件 → 来源查询语法
│   └── parser.py    # 原始响应 → 统一模型
└── dblp/
    ├── __init__.py
    ├── provider.py
    ├── query.py
    └── parser.py
```

## registry.py

- `ProviderMeta`:元类，负责管理注册的provider

## protocols.py

- 无实现

## base.py

- 定义`BaseProvider` ,只需要实现`search_pages(self, request: SearchRequest) -> AsyncIterator[SearchPage]`,后续需要更改

## 规则

- **共享基础设施留在 `providers/` 顶层**，不要复制到各子包。
- **每个已实现 Provider 独占一个子包**，包名即导入路径，不要求等于 `provider_id`。
- `__init__.py` 只导出稳定入口（如 `ArxivProvider`），导入包即触发元类注册。
- `provider.py` 负责编排与网络请求；查询构造、响应解析按复杂度拆分。
- 不预建空 Provider 文件。新增来源时建子包；空白占位不会出现在可用列表，只会制造噪声。
- 子包之间不得相互导入；共享逻辑上移到 `providers/` 或 `search/`。
- 新内置 Provider 需在 `registry.load_builtin_providers()` 的显式列表中增加子包名；外部 Provider 由调用方自行导入。
- 文件建议不超过 300 行，函数不超过 40 行；超过时应继续拆分，而不是压缩代码。
