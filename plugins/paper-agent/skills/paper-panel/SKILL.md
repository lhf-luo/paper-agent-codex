---
name: paper-panel
description: "打开 Paper Agent 右侧面板、Zotero 文献库或工作区多标签阅读界面。用户问当前打开哪篇、正在看第几页时查询活动标签。无需先搜索。"
---

# Paper Agent 面板

个人阅读标记只供用户在面板操作。不要查看标记文件、调用标记接口、读取界面标记或根据进度推断用户是否读完；不要代用户改标记。

在当前工作区执行一次，`$s` 为本文件所在目录。普通打开不先查历史、附件、工具或文件目录。

```powershell
$s = '<本模块绝对路径>'
uv run -q --isolated --frozen --project "$s/../paper-search/assets/sdk" python -E -B -X utf8 "$s/scripts/panel_server.py" --open
```

用 `open_in_codex` 的 `browser` 目标和 `placement: right` 打开输出的本机 URL，简短确认。默认恢复标签，新工作区进入文库；用户明确指定文库或清单时加 `--view library` 或 `--view search`。不要替用户打开其他论文、修改文库或检索。

用户问正在读哪篇、当前页或解释“这里”时，先用同插件 `paper-reading` 的 `read.py current` 确认活动标签。每次提问重新确认，不沿用上一轮路径；没有活动论文时请用户切到对应标签。不会实时获取选区。阅读和记录笔记按各自模块处理。

用户问当前论文是否有笔记时直接使用 `current` 返回的 `note`，无需额外扫描或打开文件。仅 `note.exists=true` 是确定命中；`note=null` 是未匹配，`note.status` 若为 `review` 或 `unavailable` 则不能断言没有笔记。
