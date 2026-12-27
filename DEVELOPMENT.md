# Paper Agent 模块开发

所有开发命令都从此仓库根目录执行。使用 Python 3.12 或更高版本和 uv。

| 修改内容 | 位置 |
| --- | --- |
| 面板、阅读、检索流程、笔记、Zotero | `plugins/paper-agent/skills/<模块名>/` |
| Windows 命令行入口 | `plugins/paper-agent/cli/` |
| 检索 SDK | `literature_search/src/literature_search/` |
| GitHub 首页 | `README.md` |
| 两个 ZIP 的使用说明 | `plugins/paper-agent/README.md` |

## GitHub 分发与本地打包

GitHub 安装直接使用 `plugins/paper-agent/` 中的文件。修改检索 SDK 后，按 [SDK 说明](literature_search/README.md) 更新插件内的 wheel 和锁文件。修改面板和插件脚本无需生成 ZIP。

仓库根目录的 `scripts/`、`tests/` 和 `dist/` 仅保留在维护者本机。下列打包命令及文中涉及这些目录的工具仅供本地维护使用。各模块内部的 `scripts/` 随插件分发。

```powershell
python -X utf8 scripts/build.py
```

构建会对照源码检查 SDK 和锁文件，并在 `dist/` 下生成插件 ZIP、市场 ZIP 和展开目录。发布时使用版本对应的 ZIP，避免混入展开目录中以前的文件。GitHub 安装直接读取仓库中的插件目录，新增运行文件时请同时更新对应的 `bundle.json`，确保 ZIP 也包含它们。

本机保留的 `tests/` 和 `literature_search/tests/` 由 Git 忽略。构建不需要这些目录。两套测试均在本地时，可执行以下命令。

```powershell
uv run --with pyyaml --frozen --project literature_search python -X utf8 -m pytest --import-mode=importlib -q tests literature_search/tests
```

## 版本提交

每次更新版本并完成验证后，检查 `git diff --cached`，为该版本单独创建本地 Git 提交。只暂存本次更新相关的文件，排除本地测试、根目录维护脚本和构建产物。

提交标题使用插件清单中的版本号和主要功能，例如“Paper Agent 0.12.0 支持按 Zotero 分类同步 Obsidian 笔记”。正文列出新增功能、修复和需要用户注意的用法变化。提交后用 `git log -1` 和 `git status --short` 核对结果。仅在用户明确要求时推送。

## 模块说明

分类索引由 `research-notes/scripts/paper_index.py` 管理。提取结果用 Zotero 条目键与摘要指纹校验，Markdown 副本与笔记共用 `note_sync.py` 的备份和回滚。仅显式同步时重排已有索引，单篇笔记写入不会触发全库索引扫描。分类整理使用 `zotero/scripts/organize.py` 预览与校验方案，确认后逐条写入并回读核对。Zotero 端没有整批回滚，部分失败时请先核对实际状态。

插件清单位于 `plugins/paper-agent/.codex-plugin/plugin.json`，市场条目 `paper-agent@paper-agent-local` 位于 `.agents/plugins/marketplace.json`。当前模块为 `paper-panel`、`paper-search`、`paper-reading`、`paper-dispatch`、`research-notes` 和 `zotero`。

`paper-reading/scripts/reading_prompt.py` 输出用户的纯文本阅读提问，个人文件缺失或空白时读内置文件。普通阅读和分发共用此入口。`paper-dispatch/scripts/plan.py` 调用 `research-notes` 的 `note_sync.snapshot`、`paper_identity.Identity.groups` 和本地 PDF 定位接口，返回 `papers` 与 `review`，无需配置笔记仓库。建会话由 Codex 桌面端按用户明确要求执行。

`paper-panel/scripts/panel_server.py` 负责本机服务，用 `--open` 在任意工作区启动。`library_view.py` 通过文库模块读取书目和附件，`desk.py` 存储活动标签和位置。`paper-search/scripts/panel.py` 仅保留旧命令入口。`python tests/desk_smoke.py` 使用临时文库、两篇 PDF 和真实阅读命令验证标签切换和重启恢复。

`paper-reading/scripts/reader.py` 负责 PDF 缓存与前端资源，复用清单面板的本机端口。`read.py` 用独立锁定的 PDFium 提取文字和渲染，笔记命令向 `research-notes/scripts/research_notes.py` 传入已知论文标识与 PDF 路径。笔记模块通过 `note_sync.py` 按需读取 Zotero 分类，使用 `paper-agent sync --dry-run` 预览变更，使用 `paper-agent sync` 执行同步。`python scripts/vendor_pdfjs.py <pdfjs-dist 6.2.108 目录>` 可重新生成离线资源，保留上游许可。`python tests/reader_smoke.py` 用 Chrome、Playwright 和 ReportLab 在临时目录测试 UI 和笔记。

文库接口是 `zotero/scripts/desktop_zotero.py` 的 `LocalLibrary`，只接收 Zotero 条目和分类，不读检索目录。`paper-search/scripts/zotero_local.py` 负责把论文转为条目，记录每次检索的 `zotero.json`。面板和对话共用该适配器。`zotero/scripts/library.py` 可单独运行，更新其依赖后执行 `uv lock --project plugins/paper-agent/skills/zotero`。

搜索对话入口为 `paper-search/scripts/workflow.py`。`search` 读 stdin 中的带 question 的计划，`review` 读批次和四组编号，`publish` 再接收标注。后者把分组和标注原子写入 `decisions.json`，优先于旧版独立 `annotations.json`。`--no-panel` 只发布数据。仅 `panel` 或默认 `publish` 会启动面板；独立 uv 子进程沿用工作区、端口复用及空闲退出机制。低层 `runs.py` 和 `screen.py` 保留兼容。

1. 新功能在 `plugins/paper-agent/skills/<模块名>/` 下创建独立的 `SKILL.md`，写明 `name`、`description`、适用范围和操作流程。目录名用小写字母、数字及短横线，和 `name` 一致。只放实际可用的模块。
2. `agents/openai.yaml` 可选。需要分发的脚本、模板、参考文件在该模块的 `bundle.json` 中列出，例如 `["scripts/read.py", "assets/template.md"]`。路径相对于模块目录。仅有指令的模块不用写此文件。不要打包密钥、用户论文或运行缓存。
3. 检索和面板状态保存在调用方工作区。`paper-reading` 的 `paper_cache.py` 管理按 PDF 内容共享的用户级目录和截图，`understanding.py` 管理理解维度；接口见 `references/understanding.md`。各模块只读取明确约定的文件或 ID，不依赖其他模块的内部实现。搜索模块的 SDK 更新见 `literature_search/README.md`。
4. 发布前更新插件清单中的版本和功能说明。构建脚本会自动发现模块，新增模块无需增加市场条目。
