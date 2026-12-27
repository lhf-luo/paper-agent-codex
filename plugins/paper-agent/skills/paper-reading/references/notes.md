## 一篇论文，一份笔记

用户要求把本次阅读写成笔记时，沿用本次阅读的提问和回答结构。更新已有笔记时合并到相应小节，保留用户原文和已有结构。

笔记由同插件 `research-notes` 统一管理。先用 `Read-Paper note` 在整个共享仓库定位，只在用户要求记录时写。默认使用面板当前 PDF、标题和已知标识；独立文件必须显式传 `--pdf` 和实际 `--title`，有可靠来源时加 `--doi`、`--arxiv-id`、`--zotero-key` 与 `--zotero-library`。仅标题相同、标识冲突或多份匹配时先请用户核对。

先读已有笔记，保留人的原话和不同意见。写的是将来再看能想起**为什么读、哪里想通了、哪里还不信**的单篇笔记，不是对话流水账。标题下用一句可检验的结论；挑有价值的追问作小标题，写清直觉、例子、支持或反驳它的页码与图表、和当前研究的联系。只保留真正出现的内容，不补空章节或虚构用户观点。关键页可用 `[表 3](原始文件URI#page=7)`。跨篇比较不要混进某篇的作者结论。

一次查询即返回建议路径、关联 RQ；不用枚举目录或反复试路径。用 PowerShell 单引号 here-string 构造正文，直接执行 `$body | Read-Paper note --body -`，不要创建临时文件。保存时固定刚才核实的论文和标识，明确要求追加才用 `--append`，不同版本先核对并确认，再用 `--confirm-version`。来自 Zotero 的笔记使用父条目键，面板会传递打开论文时的分类。显式传入 PDF 时同时传已核实的 `--zotero-key`，有分类上下文时传 `--collection-key`。请勿指定猜测的目录。只在 `written` 为真时报告成功。用户要求研究问题笔记、多篇对比、分类同步或双向关联时用 `research-notes`。不读取或推断用户面板上的阅读标记。

从当前工作区执行。`$Skill` 是 `paper-reading/SKILL.md` 所在目录的绝对路径。

```powershell
$Skill = '<本模块目录>'
function Read-Paper {
    $input | uv run -q --isolated --frozen --project "$Skill" python -E -B -X utf8 "$Skill/scripts/read.py" @args
}
```
