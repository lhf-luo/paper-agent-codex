---
name: paper-reading
description: "打开、阅读和比较论文。整篇阅读默认按用户的提问回答研究问题、方法和局限。按名称打开 PDF 时，先单独读取本入口，禁止并行运行 rg、列目录或搜索 Zotero 存储目录。只用 locate.py 定位。"
---

## 只打开 PDF

已知路径直接 `open_in_codex`（`placement: right`，`target.type: file`）。只给论文名时，以下命令已查工作区、Zotero 和缓存。不要在它之前、之后或并行运行任何额外搜索。`$s` 为本文件所在目录：

```powershell
$s = '<本模块绝对路径>'
uv run -q --isolated --frozen --project "$s/../zotero" python -E -B -X utf8 "$s/scripts/locate.py" '论文名'
```

`found` 直接打开 `pdf_path` 并简短确认；`ambiguous` 请用户选；`missing_pdf` 表示已找到 Zotero 条目，但本机没有可读 PDF。请用户自行获取并将 PDF 附到原条目，或提供本地文件，然后停止，不联网找全文、不打开浏览器、不写入附件。`not_found` 请补充路径或标题；若 `zotero: unavailable`，说明未能检查文库，不推断缺附件。限定 Zotero 时加 `--source zotero`。不另搜目录、不读正文或其他指南。

## 按需加载

打开统一右侧面板或浏览 Zotero 文库请用 `paper-panel`。回答“这一页、正在看的论文”前，每轮先用 `read.py current` 检查当前面板标签和物理页，切换标签后不能复用上轮的论文路径。无活动论文时不要猜测。

要求每篇新建独立会话时用 `paper-dispatch`。在当前会话读论文、指定清单编号、续读、解释、精读或比较时读 [阅读指南](references/reading.md)。写笔记时才读 [笔记指南](references/notes.md)。

`current.understanding` 仅表示 AI 对这份 PDF 已缓存的维度和状态，不代表用户读到哪里。只问位置或打开 PDF 时不要读取或生成理解。讨论或比较时按阅读指南复用和补充，不自动写笔记。

`current.note` 命中时包含笔记的仓库相对路径和 `related_rq_count`。普通阅读无需再查笔记或加载正文；只有用户询问既往思考、关联问题或要求更新笔记时才按需读取。`null` 表示未匹配，`review` 表示需核对，`unavailable` 表示无法查询。不同 PDF 版本先核对。不要据此推断阅读标记。
