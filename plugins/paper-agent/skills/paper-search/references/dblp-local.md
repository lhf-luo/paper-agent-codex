# 本地 DBLP

使用 `paper-search/SKILL.md` 中的 `Paper` 函数，从用户工作区运行。以下命令只查询 `LITERATURE_SEARCH_DBLP_LOCAL_URL` 指定的服务，不需要密钥，不走在线代理。不要把作者编号当成 DBLP PID。

```powershell
Paper local status
Paper local lookup --doi '10.1145/3539618.3592088'
Paper local lookup --key 'conf/sigir/GanHHZLZZZS23'
Paper local authors 'Chunjing Gan' --limit 10
Paper local papers --author-id $authorId --year-from 2023 --question '指定作者近年论文'
Paper local papers --venue SIGIR --year-from 2024 --year-to 2024 --question 'SIGIR 2024'
Paper local papers --venue-text SIGIR --author-name 'Chunjing Gan' --question '按会名和作者词元筛选'
'{"question":"SIGIR 图学习","queries":[{"field":"title","all_of":["graph"]}],"year_from":2020,"year_to":2025,"venues":["SIGIR"]}' | Paper search --local
```

`status`、`lookup`、`authors` 只返回简要结果，不建任务；DOI 可能匹配多个 DBLP Key。`authors` 先找候选，`identity_verified=false` 表示姓名标签可能混合了同名作者。候选不唯一时请用户选择，数据库更新后重新查数字 ID。

`local papers` 支持按作者、会议期刊、年份或组合浏览。`--venue` 可重复指定，精确匹配；`--venue-text` 和 `--author-name` 只按词元匹配，不代表精确身份。`search --local` 的 `all` 覆盖标题、作者、会议期刊，不含摘要或全文；`venues` 为精确名称列表，最多 10 个。每组条件最多 12 项，每项最多 300 字符。年份含两端，早于 2020 年的部分不在本地库内。结果按本地记录顺序，不是相关度排序；截断时报告并建议缩小范围。

两个检索入口都产生标准任务，后续沿用 `review`、`publish` 和 `panel`。本地任务不对外补摘要，不自动获取 PDF，也不因失败改查公网。用户明确要求打开外部原文时另行处理。
