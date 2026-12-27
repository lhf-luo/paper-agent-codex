# Paper Agent

Codex 本地科研助手。`paper-panel` 提供统一面板，`paper-search` 负责检索和筛选，`paper-reading` 负责阅读 PDF，`paper-dispatch` 负责分会话阅读，`research-notes` 负责共享 Markdown 笔记，`zotero` 负责文库、收藏、引用及导入。文库命令改编自 OpenAI Zotero 0.1.2，说明见 [Zotero NOTICE](plugins/paper-agent/skills/zotero/NOTICE.md)。

## 从 GitHub 安装

准备好 Git、支持 `codex plugin` 的 Codex CLI、uv 和 Python 3.12+。如果已经通过 ZIP 添加过同名市场，先用 `codex plugin marketplace list` 检查来源，避免重复添加。

```powershell
codex plugin marketplace add lhf-luo/paper-agent-codex
codex plugin add paper-agent@paper-agent-local
codex plugin list --marketplace paper-agent-local
```

安装后，在自己的研究目录新建 Codex 对话并选择 Paper Agent。开发和打包步骤见 [开发说明](DEVELOPMENT.md)。

## 从 ZIP 安装

需要支持 `codex plugin` 的 Codex CLI、`uv` 和 Python 3.12+。首次运行可能需要联网下载 Python 依赖。搜索和恢复历史不需要 Zotero。

使用带市场的 ZIP 时，先完整解压到一个准备长期保留的目录。在含 `.agents` 和 `plugins` 的目录打开 PowerShell：

```powershell
codex plugin marketplace add (Get-Location).Path
codex plugin add paper-agent@paper-agent-local
codex plugin list --marketplace paper-agent-local
```

如果已经有 `paper-agent-local`，先用 `codex plugin marketplace list` 确认来源，不要重复添加。纯插件 ZIP 的根目录是 `.codex-plugin`、`assets`、`skills`，适合放入已有市场的 `plugins/paper-agent/`，不等于市场根目录。

## Windows 全局命令（可选）

启动器和安装脚本位于插件包的 `cli/` 内。安装 `paper-agent@paper-agent-local` 后，在解压的市场根目录执行 `python -I .\plugins\paper-agent\cli\install.py`，纯插件包则执行 `python -I .\cli\install.py`。每台机器的当前用户注册一次，重新打开终端即可用。需要 `python` 和 `uv` 在 PATH 上。不需要管理员权限，插件本身不会自动修改 PATH。

```powershell
paper-agent --version
paper-agent panel
paper-agent panel --library
paper-agent panel --search
paper-agent panel --browser
```

命令使用终端当前目录，启动或复用其面板并打印本机链接。默认恢复上次视图；`--library` 打开文库视图，`--search` 指向搜索清单。两者都可以加 `--browser`，这会打开系统默认浏览器，不会控制 Codex 右侧。要在 Codex 内查看，使用输出的链接。无须模型调用。入口按已安装插件解析版本，不依赖源码目录。升级插件后不必修改路径；更新启动器时重跑注册脚本即可。卸载命令时在安装脚本后加 `--uninstall`，不会删除插件或工作区数据。

## 使用

在目标工作区新建一个本地对话，在插件选择器中选择 **Paper Agent**，然后描述研究问题：

- 搜索近三年图协同过滤去噪论文，区分直接相关、背景与待核，在右侧展示。
- 查 DOI 10.7717/peerj.4375 的参考文献，在右侧展示。
- 哪些论文引用了这篇论文？按相关性筛选后打开清单。
- 查这篇论文中 Heather A. Piwowar 的其他作品，排除原论文。
- 打开上次的论文清单，不重新检索。
- 仅检查本地环境配置，不联网。
- 把清单中第 3、17 篇收藏到 Zotero 的 Fuzz 分类，先给我预览。
- 从我的 Zotero 文库查找 Transformer 论文，列出引用键。
- 将我选定的条目引用到 paper.tex 的指定标记处，并更新 references.bib。

根据 DOI 查找引用、参考文献和作者作品时，SDK 会把 DOI 发送给 OpenAlex 和 Semantic Scholar，在返回的署名中按完整姓名定位作者，再向各自来源查询。仅有 arXiv ID 时，引用和作者查询使用 Semantic Scholar。结果沿用同一面板、历史和筛选流程。数据库覆盖、限流和分页限制可能导致清单不完整。

检索会把查询词发送给适用的公开数据源；缺摘要时按需发送 DOI 或 arXiv ID。检索记录在调用方的 `data/search_runs/` 下，按工作区隔离，不会随插件更新删除。不要在插件安装目录发起研究任务。面板只监听本机，关闭所有页面约 15 分钟后退出，也可手动停止。CCF 依据内置 2026 目录，未确定的不标等级。

可选变量：`LITERATURE_SEARCH_OPENALEX_API_KEY`、`LITERATURE_SEARCH_OPENALEX_MAILTO`、`LITERATURE_SEARCH_SEMANTIC_SCHOLAR_API_KEY`、`LITERATURE_SEARCH_DBLP_LOCAL_URL`、`LITERATURE_HTTP_PROXY`。内网 DBLP 未部署时留空；带主题的限定会议检索和精确场所匹配依赖该服务。无主题的会议浏览也可用在线 DBLP 按词元查询。不要把密钥填入插件文件。在线数据库可能限流，注意面板的部分结果提示。

文库操作只需运行 Zotero 桌面端并开启本地 API。两个入口都直连 `127.0.0.1:23119`，不用另装插件。面板和对话可选择已有分类或新建子分类，预览并确认后才会保存。导入 BibTeX/RIS 使用桌面端当前选中的分类，确认后请保持选择不变，直至完成。

**Windows 写入授权**　从 0.13.1 起，第一次向 Zotero 本地 API 写入时，选择“始终允许”即可将长期授权保存在当前用户的 Windows 凭据管理器中。收藏论文和整理分类按 Zotero 数据库共用授权，重启和升级后可继续使用。旧版未保存的授权需要重新授予一次。选择“允许”仅对一次写入有效，批量操作可能多次提示。其他系统或凭据管理器不可用时，长期授权仅在当前进程中复用。

如需移除本机保存的授权，可在 Windows 凭据管理器的“Windows 凭据”中删除对应的 `Paper Agent/Zotero/` 普通凭据。要撤销所有应用的本地写入授权，请使用 Zotero 设置中的“高级 → 清除写入授权”。已撤销的凭据在下次写入被拒绝后会触发重新授权。可选环境变量 `ZOTERO_LOCAL_API_KEY` 和 `ZOTERO_SERVER_ID` 匹配当前数据库时优先使用，不会复制到凭据管理器。请勿将密钥写入项目。

普通主题检索使用综合查询，必要时补充标题或摘要查询。指定检索字段或会议时不会自动放宽。按标题和必要的摘要筛选，不自动精读全文。新清单单独显示「直接相关」「背景」「待核」，排除项不展示。旧版三组清单保留原来的「保留」含义，不推断其相关程度。只有确认收藏时才写入 Zotero。

## DBLP Local

`LITERATURE_SEARCH_DBLP_LOCAL_URL` 指向已启动服务的根地址。普通检索按能力接入本地和在线来源；说“只查本地 DBLP”会将检索和摘要核对限制在本地。支持标题、词组、排除词、年份、精确会议或期刊、作者及 DOI 和 DBLP Key 查询。本地库从 2020 年起，不含摘要和全文。详见 `skills/paper-search/references/dblp-local.md`。

## 统一面板

在任意工作区说「@Paper Agent 打开右侧面板」。首次打开默认进入 Zotero 文库，无需先检索；左侧切换检索结果和文库，窄屏用分类按钮展开目录。单击看摘要，双击或点 PDF 图标在顶部开标签。文库读取本机 Zotero 个人库，不写入条目。附件图标表示有 PDF 记录，打开时才验证文件是否已在本机。

切换标签、翻页时，当前工作区 `data/search_runs/.desk.json` 保存标签、阅读位置和最近阅读记录。Zotero 附件直接读取，不复制到工作区。问「我现在在看哪篇论文的第几页？」时助手按需读取当前面板状态；这不等同于读取原生文件预览的页码或选区。建议每个工作区保留一个面板窗口。返回清单或文库后不再把之前的 PDF 当作活动论文。

## 论文理解缓存

按问题复用同一份 PDF 的概览、研究问题、洞察、方法、实验和局限。只打开论文不会自动生成总结。深入讨论后，助手按需保存有原文页码的摘要、事实及待确认项；比较多篇时先取同一维度的短摘要。重要细节仍需核对原文。缓存不是用户笔记，也不表示用户是否读完。

首次写入时在当前用户主目录创建 `~/.paper-agent/cache`。可通过 `PAPER_AGENT_CACHE_DIR` 指定其他绝对路径，未设置或留空则使用默认目录。更换目录不会迁移旧数据。`papers/<PDF SHA-256>/understanding/` 按维度保存 JSON，`renders/` 只存按需渲染的页面。两者均为本机普通文件；同一用户下跨工作区复用，改名不影响，文件内容变更则分开。可删除对应缓存重建，不影响原 PDF、检索清单、Zotero 或笔记。建议选择私人、非同步目录。

## 默认提问与分会话阅读

说“帮我读一下这篇论文”时，默认按**研究问题、方法、局限**三部分回答，关键依据附 PDF 页码。想换提问，在 `~/.config/paper-agent/reading-prompt.txt` 中用 UTF-8 写一段自己的话即可。文件不存在或为空时使用内置提问。这个文件跨项目生效，升级不会覆盖它。本次明确提出的问题优先，追问和只打开 PDF 时不套用整篇提纲。

在支持新建会话的 Codex 桌面端，可以这样说。

> @Paper Agent 把 Zotero 的 Fuzz 分类和子分类下的论文，每篇单独新建一个会话，按默认提问阅读。

默认只取指定分类本层。也可以先说“只预览分发清单”。明确要求分会话后，主会话统一提问、分发并汇报结果，各新会话只收到自己的论文信息和相同的阅读要求。缺少本地 PDF、条目标识有歧义或存在不同 PDF 版本时会列出待核对项。结果留在各会话里，想写入 Obsidian 可追加“同时保存单篇论文笔记”。

## 阅读和笔记

`read.py current` 按需查询当前论文的笔记。`note` 命中时仅返回 `exists`、仓库相对路径 `path` 和关联研究问题数量 `related_rq_count`，文件版本不同时增加 `different_pdf`。无匹配返回 `null`，有歧义或仓库不可用时返回 `status: review` 或 `status: unavailable`。不向对话返回笔记正文、问题列表或阅读标记。

PDF 在面板里首次渲染成功时自动标为「阅读中」。在阅读器顶部、文库或清单中手动改为「已读完」或「未读」。阅读标记独立存放在当前笔记仓库的 `.paper-agent/reading.json`，同仓库的工作区共享。不会写进 `current`、搜索记录、Markdown 或 Zotero。此隔离针对常规插件接口，不是操作系统级权限隔离。没有配置仓库时隐藏标记，不影响阅读。旧笔记不会推断阅读状态。

「有笔记」独立于阅读标记。论文笔记和研究问题可以单独保存、按需双向关联。新建的 RQ 使用稳定 ID 和 `Ideas` 下的分类，已有无 ID 的 `RQ1 - …` 可按相对路径选择。支持用标准输入直接提交 Markdown，详见 `skills/research-notes/SKILL.md`。

只需打开 PDF 时，可以直接说“在右侧打开某篇论文的 PDF”。按名称依次匹配当前工作区的 PDF、本机 Zotero 文库中已下载的附件、当前工作区的阅读缓存。只查本地，不读取正文，不搜索其他工作区。多个候选会请你选择。

在线原文使用 `LITERATURE_HTTP_PROXY`（未设置则直连）。本地 PDF 和已缓存的原文不走代理。

从清单收藏只保存书目元数据，不查找、下载或上传 PDF。点击「阅读原文」优先复用缓存；本次清单已收藏的论文仅检查原 Zotero 条目的本机附件，缺失时请自行获取并附到原条目后重开，或选择本地 PDF。未收藏的搜索结果仍可在主动点击时预览公开 HTTPS 原文。面板文件上限 64 MB，检索原文缓存和页码在 `data/search_runs/<任务>/pdf/`。独立本地文件也可在对话中直接指定路径打开。

可直接问“这一页的公式在约束什么？”或“把刚才关于图 3 的讨论补进笔记”。只有要求记录时才保存。

将已有文件夹作为 Obsidian 仓库打开，在对话中指定它为共享笔记仓库。配置存在 `~/.config/paper-agent/notes.json`，可用 `PAPER_AGENT_VAULT` 临时指定其他仓库。搜索历史仍按工作区隔离。未绑定 Zotero 的新笔记默认保存到 `Papers/Inbox`，可用工作区 `.paper-agent/notes.json` 设置默认分类。

笔记查找扫描仓库非隐藏目录中的 Markdown 文件头，识别 DOI、arXiv 编号、Zotero 文库与条目键、PDF 指纹。保留文件头即可自行移动或重命名。已有笔记优先；仅标题相同、存在冲突或多份匹配时需核对。旧版笔记不会自动迁移，带 `pdf_sha256` 的旧笔记放入新库后可以按原 PDF 识别。无需另建索引。

## 按研究问题查找和整理 Zotero 论文

先打开 Zotero 桌面端，启用本地 API，并配置共享 Obsidian 仓库。对 Paper Agent 说“给 Fuzz 和子分类建立论文索引”，或“在 Fuzz 下找出研究系统调用依赖的论文”。索引使用 Markdown，不需要数据库或单篇阅读笔记。

每个分类的 `Papers/<分类路径>/_Index.md` 只记录直接属于它的论文。AI 分批从摘要中提取**研究对象、研究问题、核心方法**，主要问题排在第一位。摘要没变时复用结果。多分类副本统一维护，递归查询按 Zotero 条目键去重。请通过插件更新索引，手改文件或同名冲突会阻止覆盖。

```powershell
paper-agent index status --collection Fuzz --recursive
paper-agent index pending --collection Fuzz --recursive --limit 10
paper-agent index list --collection Fuzz --recursive --fields problem
paper-agent index search "系统调用依赖" --collection Fuzz --recursive
```

这些命令只读。默认仅查分类直属条目，`--recursive` 包含子分类，`--start` 和 `--limit` 控制分页。查询会读取本机 Zotero 核对归属和摘要变化。关键词按子串匹配。状态包括 ready（已提取）、pending（待提取）、missing（无摘要）和 uncertain（问题待确认）。`pending` 输出待分析的摘要，AI 处理后通过 `index save` 写入，具体格式见 [研究笔记技能](plugins/paper-agent/skills/research-notes/SKILL.md)。不会自动阅读 PDF。

要细分大分类，可以说“按主要研究问题整理 Fuzz，先给我预览”。缺摘要或问题仍不明确的条目默认建议放入 `Uncertain`。你确认后，插件将方案中的条目移到各自对应的直接子分类，保留分支外的归属和原有分类目录，再同步笔记与索引。手动调整分类后可运行 `paper-agent sync`，新增或更新的摘要需要再让 AI 补齐索引。

## 重复论文和笔记恢复

运行下列命令即可查找重复记录、核对 Obsidian 绑定及预览修复。使用旧版全局命令的用户请重新运行启动器安装脚本。

```powershell
paper-agent duplicates --collection Fuzz --recursive
paper-agent index list --collection Fuzz --recursive --by-item
paper-agent sync --dry-run
```

`duplicates` 省略分类时检查整个 Zotero 个人库。它比对书目标识、标题和本地 PDF 指纹，列出条目键、分类、笔记、关联问题、对比、附件与批注情况。优先推荐绑定正文的主条目，再考虑关联笔记、批注、PDF、书目信息完整度和创建时间。仅同名、标识冲突、多个版本或多份笔记会提示核对。命令不合并、不删除。决定合并时请使用 Zotero 的合并条目功能，完成后再同步。

索引查询默认把类型一致且 DOI 或 arXiv ID 匹配、标识无冲突的记录汇总展示，`zotero_keys` 列出各条目键。按键查看或加 `--by-item` 可返回原始记录。分类文件保留逐条记录，摘要指纹相同时可复用提取结果。

## 按 Zotero 分类同步 Obsidian

在 Zotero 个人库手动调整分类后，对 Paper Agent 说“同步笔记”，或使用下面的命令。旧版全局启动器需要重新执行安装脚本，详见上文。预览不写文件。

```powershell
paper-agent sync --dry-run
paper-agent sync
```

AI 按你的要求调整 Zotero 分类后，会按技能指令整批调用一次同步。打开面板或重启时不会同步，也没有轮询。同步只读取本机个人库，不改 Zotero。

- **Papers** 通过 Zotero 父条目键定位。优先保留有效主分类，新建时优先从打开论文的分类保存，其次选最深分类，同深度按分类键排序。其余分类生成嵌入链接。编辑正文即可，勿修改带“链接”后缀的文件。无分类的条目使用 Inbox。
- **Ideas 与 Comparisons** 从关联论文的全部分类及祖先中取交集，选最深的公共分类。并列时优先保留有效位置，否则按分类键选择。没有公共分类就放在各自区域的根目录。通过插件新增关联后立即重算这一篇的位置。手动新增论文双链后可运行同步。
- **身份恢复** 新建论文笔记会生成稳定的 `paper_id`，旧笔记在成功同步绑定时补齐。显式同步会读取个人库书目和附件信息，检查重复候选。旧键失效时，只有唯一且无冲突的 DOI、arXiv ID 或 PDF 指纹匹配才会自动恢复。原键写入 `previous_zotero_keys`，相关问题、对比、嵌入入口和托管索引一并更新。只有本地 PDF 内容一致时才替换可识别的旧文件链接，保留页码。
- **保护与备份** 缺少条目键、身份不确定、依赖不完整或入口被编辑时保留笔记原位置并报告待核对。路径冲突不会覆盖。移动时更新可识别的内部链接。变更前在仓库 `.paper-agent/sync-backups/` 按时间备份受影响的文件，`changes.json` 记录文件操作。首次同步建议先预览。

## 卸载

```powershell
codex plugin remove paper-agent@paper-agent-local
```

卸载不会删除本地检索记录或已保存的 Zotero 条目。
